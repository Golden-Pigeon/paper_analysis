# app.py
import os
import json
import base64
import argparse
import time
import uuid
import threading
import subprocess
import sys
import asyncio
from datetime import datetime
from dotenv import load_dotenv
from flask import Flask, request, jsonify, send_file, send_from_directory

from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage

from schemas import ExperimentInput, Plan
from prompts import PLANNER_SYSTEM, WRITER_SYSTEM, EXTRACTOR_SYSTEM
from plotter import render_chart
from consistency import build_evidence_numbers, check_numbers_in_evidence
from pdf_ingest import ingest_pdf
from latex_renderer import wrap_full_latex, compile_xelatex


# ---------------------------
# Progress / logging helpers
# ---------------------------
def ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def log(msg: str, verbose: bool = True) -> None:
    if verbose:
        print(f"[{ts()}] {msg}", flush=True)


def step(title: str, verbose: bool = True) -> float:
    log(f"==> {title}", verbose)
    return time.time()


def step_done(t0: float, verbose: bool = True, extra: str = "") -> None:
    dt = time.time() - t0
    suffix = f" ({dt:.2f}s)"
    if extra:
        suffix += f" | {extra}"
    log(f"<== Done{suffix}", verbose)


def b64_image(path: str) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def truncate(text: str, max_chars: int = 14000) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n\n[TRUNCATED]\n"


def results_markdown(exp: ExperimentInput) -> str:
    metrics = exp.metrics or []
    if not metrics and exp.metric:
        metrics = [exp.metric]

    # If rows carry metrics dict, union metric names
    detected = []
    for r in exp.results:
        if r.metrics:
            detected.extend(list(r.metrics.keys()))
    if detected:
        metrics = sorted(list(set(metrics + detected)))

    if not metrics:
        metrics = ["Value"]

    safe_metrics = [str(m) for m in metrics]
    header = "| Method | " + " | ".join(safe_metrics) + " |\n"
    header += "| " + " | ".join(["---"] * (len(safe_metrics) + 1)) + " |\n"

    row_lines = []
    for r in exp.results:
        cells = [str(r.method)]
        for m in safe_metrics:
            val = None
            if r.metrics and m in r.metrics:
                val = r.metrics[m]
            elif m == exp.metric and r.value is not None:
                val = r.value
            cells.append(f"{val:.4g}" if isinstance(val, (int, float, float)) else "")
        row_lines.append("| " + " | ".join(cells) + " |")

    return header + "\n".join(row_lines)


def ablation_markdown(exp: ExperimentInput) -> str:
    if not exp.ablations:
        return ""
    header = f"| Setting | {exp.metric} |\n| --- | --- |\n"
    rows = "\n".join([f"| {a.setting} | {a.value:.4g} |" for a in exp.ablations])
    return header + rows


def build_table_context_from_docling(tables) -> list:
    ctx = []
    for t in tables:
        ctx.append({
            "label": f"docling_table_{t.index}",
            "csv_path": t.csv_path,
            "markdown": truncate(t.markdown, 2800),
        })
    return ctx


def build_table_context_from_exp(exp: ExperimentInput) -> list:
    ctx = [{
        "label": "main_results",
        "csv_path": "",
        "markdown": results_markdown(exp),
    }]
    ab_md = ablation_markdown(exp)
    if ab_md:
        ctx.append({
            "label": "ablation",
            "csv_path": "",
            "markdown": ab_md,
        })
    return ctx


def refine_plan_labels(llm, plan: Plan) -> Plan:
    """Use LLM to clean chart tick labels/series names without touching numbers/order."""
    cleaner = llm.with_structured_output(Plan)
    prompt = (
        "请对下方 plan 进行“标签清洗”：\n"
        "- 只清洗图表的 x（方法/设置名）和 series_names；去掉文献引用编号、加号、脚注符号、上标、星号等，保持顺序不变。例如：AAA [12]改为AAA，[23]+BBB改为BBB，CCC[34]DDD改为CCC DDD\n"
        "- 不得更改 y/y_multi 数值、chart_type、filename、title、figure_captions、claims。\n"
        "- 若是消融实验的 x 标签，请简化为 w/ xxx, w/o xxx, + xxx 等简短形式。\n"
        "- 返回完全相同 schema 的 Plan。"
    )
    cleaned: Plan = cleaner.invoke([
        ("system", "你是严谨的后处理助手，只清洗标签，不改动数据。"),
        ("user", prompt + "\n\n原始 plan JSON:\n" + plan.model_dump_json())
    ])
    return cleaned


def prefer_bar_for_categorical(plan: Plan) -> Plan:
    """Convert line charts to bar when x is categorical (non-numeric) and no trend needed."""
    new_charts = []
    for c in plan.charts:
        if c.chart_type == "line":
            try:
                numeric_x = all(isinstance(x, (int, float)) or str(x).replace('.', '', 1).isdigit() for x in c.x)
            except Exception:
                numeric_x = False
            if not numeric_x:
                c = c.model_copy(update={"chart_type": "bar"})
        new_charts.append(c)
    return plan.model_copy(update={"charts": new_charts})


# ---------------------------
# Server mode (Flask)
# ---------------------------
JOBS = {}


def read_model_config():
    cfg_path = os.path.join(os.path.dirname(__file__), "config", "models.json")
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"models": ["gpt-4o"], "providers": {}}


def resolve_model_provider(model_name: str):
    cfg = read_model_config()
    alias = {
        "Qwen/Qwen2.5-VL-7B-Instruct": "gpt-4o",
    }
    actual_model = alias.get(model_name, model_name)

    providers = cfg.get("providers", {})
    prov = providers.get(actual_model, {})
    provider = prov.get("provider", "openai")
    base_url = prov.get("base_url") or os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE")
    # Prefer explicit api_key in config; fall back to environment for convenience
    api_key = prov.get("api_key") or os.getenv("OPENAI_API_KEY")
    return actual_model, provider, base_url, api_key


def run_job_subprocess(job_id: str, pdf_path: str, model: str, tikz: bool):
    out_dir = os.path.join("outputs", "jobs", job_id)
    os.makedirs(out_dir, exist_ok=True)

    cmd = [
        sys.executable,
        os.path.abspath(__file__),
        "--pdf",
        pdf_path,
        "--model",
        model,
        "--out_dir",
        out_dir,
    ]
    if tikz:
        cmd.append("--tikz")
    # Avoid --quiet so stdout carries stage markers (==>) for frontend status updates

    JOBS[job_id].update({"status": "running", "stage": "queued", "out_dir": out_dir, "log": []})

    def _run():
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in proc.stdout:
                JOBS[job_id]["log"].append(line.rstrip())
                if "==>" in line:
                    JOBS[job_id]["stage"] = line.strip()
            proc.wait()
            if proc.returncode == 0:
                JOBS[job_id]["status"] = "succeeded"
                pdf_path_out = os.path.join(out_dir, "report.pdf")
                if os.path.exists(pdf_path_out):
                    JOBS[job_id]["output_pdf"] = pdf_path_out
            else:
                JOBS[job_id]["status"] = "failed"
        except Exception as e:
            JOBS[job_id]["status"] = "failed"
            JOBS[job_id]["log"].append(str(e))

    threading.Thread(target=_run, daemon=True).start()


def start_server(args):
    app = Flask(__name__)

    frontend_dir = os.path.join(os.path.dirname(__file__), "frontend")
    dist_dir = os.path.join(frontend_dir, "dist")

    @app.route("/api/models", methods=["GET"])
    async def list_models():
        cfg = await asyncio.to_thread(read_model_config)
        return jsonify(cfg)

    @app.route("/api/upload", methods=["POST"])
    async def upload():
        if "file" not in request.files:
            return jsonify({"error": "no file"}), 400
        f = request.files["file"]
        if f.filename == "":
            return jsonify({"error": "empty filename"}), 400
        job_id = str(uuid.uuid4())
        save_dir = os.path.join("uploads")
        await asyncio.to_thread(os.makedirs, save_dir, 0o755, True)
        # Ensure directory is writable even if it already existed with restrictive perms
        try:
            await asyncio.to_thread(os.chmod, save_dir, 0o755)
        except Exception:
            pass
        pdf_path = os.path.join(save_dir, f"{job_id}.pdf")
        await asyncio.to_thread(f.save, pdf_path)
        return jsonify({"job_id": job_id, "pdf_path": pdf_path})

    @app.route("/api/analyze", methods=["POST"])
    async def analyze():
        data = request.get_json(force=True)
        pdf_path = data.get("pdf_path")
        model_cfg = await asyncio.to_thread(read_model_config)
        model = data.get("model") or model_cfg.get("models", ["gpt-4o"])[0]
        tikz = bool(data.get("tikz", False))
        exists = await asyncio.to_thread(os.path.exists, pdf_path) if pdf_path else False
        if not pdf_path or not exists:
            return jsonify({"error": "pdf_path missing or not found"}), 400
        job_id = str(uuid.uuid4())
        JOBS[job_id] = {"status": "pending", "stage": "init", "log": []}
        run_job_subprocess(job_id, pdf_path, model, tikz)
        return jsonify({"job_id": job_id})

    @app.route("/api/status/<job_id>", methods=["GET"])
    async def status(job_id):
        job = JOBS.get(job_id)
        if not job:
            return jsonify({"error": "not found"}), 404
        return jsonify(job)

    @app.route("/api/download/<job_id>", methods=["GET"])
    async def download(job_id):
        job = JOBS.get(job_id)
        if not job or job.get("status") != "succeeded" or not job.get("output_pdf"):
            return jsonify({"error": "not ready"}), 400
        return send_file(job["output_pdf"], as_attachment=True)

    @app.route("/api/preview/<job_id>", methods=["GET"])
    async def preview(job_id):
        job = JOBS.get(job_id)
        if not job or job.get("status") != "succeeded" or not job.get("output_pdf"):
            return jsonify({"error": "not ready"}), 400
        return send_file(job["output_pdf"], mimetype="application/pdf")

    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    async def serve_frontend(path):
        if path.startswith("api/"):
            return jsonify({"error": "not found"}), 404

        # Serve built assets if present
        if dist_dir and os.path.exists(dist_dir):
            candidate = os.path.join(dist_dir, path)
            if path and os.path.exists(candidate) and os.path.commonpath([dist_dir, os.path.abspath(candidate)]) == os.path.abspath(dist_dir):
                return send_from_directory(dist_dir, path)
            index_path = os.path.join(dist_dir, "index.html")
            if os.path.exists(index_path):
                return send_file(index_path)

        # Fallback to raw Vue source for dev/no-build scenarios
        candidate = os.path.join(frontend_dir, path)
        if path and os.path.exists(candidate):
            return send_from_directory(frontend_dir, path)
        return send_from_directory(frontend_dir, "index.html")

    app.run(host=args.host, port=args.port, debug=False)


def main():
    load_dotenv()

    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=None, help="results.json (optional if using --pdf)")
    ap.add_argument("--pdf", default=None, help="paper.pdf (optional)")
    ap.add_argument("--out_dir", default="outputs")
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--verbose", action="store_true", help="print progress logs")
    ap.add_argument("--quiet", action="store_true", help="suppress progress logs")
    ap.add_argument("--tikz", action="store_true", help="render charts with TikZ instead of matplotlib")
    ap.add_argument("--serve", action="store_true", help="start Flask API server (persistent deployment)")
    ap.add_argument("--host", default="0.0.0.0", help="Flask host for --serve")
    ap.add_argument("--port", type=int, default=5002, help="Flask port for --serve")
    args = ap.parse_args()

    if args.serve:
        start_server(args)
        return

    verbose = args.verbose and not args.quiet
    if not args.verbose and not args.quiet:
        # 默认打印（对作业演示更友好）
        verbose = True

    os.makedirs(args.out_dir, exist_ok=True)
    log(f"Output directory: {os.path.abspath(args.out_dir)}", verbose)
    log(f"Model: {args.model}", verbose)

    # ---- Init LLM ----
    t0 = step("Initialize LLM client", verbose)
    actual_model, provider, base_url, api_key = resolve_model_provider(args.model)
    llm = init_chat_model(actual_model, model_provider=provider, base_url=base_url, api_key=api_key)
    step_done(t0, verbose)

    # ---- A) Build ExperimentInput ----
    exp: ExperimentInput
    table_context = []

    if args.input:
        t0 = step("Load structured input JSON", verbose)
        with open(args.input, "r", encoding="utf-8") as f:
            exp = ExperimentInput.model_validate(json.load(f))
        step_done(t0, verbose, extra=f"Loaded: {args.input}")
        table_context = build_table_context_from_exp(exp)

    elif args.pdf:
        # 1) Docling parse
        t0 = step("Parse PDF with Docling (markdown/tables/images)", verbose)
        scratch = os.path.join(args.out_dir, "docling")
        os.makedirs(scratch, exist_ok=True)

        parsed = ingest_pdf(args.pdf, scratch, images_scale=2.0)
        step_done(
            t0,
            verbose,
            extra=f"md={os.path.relpath(parsed.md_path, args.out_dir)}, tables={len(parsed.tables)}, images={len(parsed.image_paths)}",
        )
        table_context = build_table_context_from_docling(parsed.tables)

        # 2) LLM extract ExperimentInput
        t0 = step("Extract structured results (ExperimentInput) via LLM", verbose)

        tables_blob = ""
        for t in parsed.tables:
            tables_blob += f"\n\n## Extracted Table {t.index}\nCSV: {t.csv_path}\n\n{t.markdown}\n"

        img_msgs = []
        for p in parsed.image_paths[:3]:
            img_msgs.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64_image(p)}"}
            })

        extractor = llm.with_structured_output(ExperimentInput)
        exp = extractor.invoke([
            ("system", EXTRACTOR_SYSTEM),
            HumanMessage(content=[
                {"type": "text", "text": "以下是Docling解析得到的Markdown（可能截断）：\n" + truncate(parsed.markdown)},
                {"type": "text", "text": "以下是Docling抽取的表格（markdown预览 + CSV路径）：\n" + truncate(tables_blob, 12000)},
                *img_msgs
            ])
        ])

        extracted_path = os.path.join(args.out_dir, "extracted_results.json")
        with open(extracted_path, "w", encoding="utf-8") as f:
            f.write(exp.model_dump_json(indent=2))

        step_done(t0, verbose, extra=f"Saved: {os.path.relpath(extracted_path, args.out_dir)}")

        if not table_context:
            table_context = build_table_context_from_exp(exp)

    else:
        raise SystemExit("Either --input results.json or --pdf paper.pdf must be provided.")

    log(
        f"ExperimentInput: task={exp.task} | dataset={exp.dataset} | metric={exp.metric} | "
        f"results={len(exp.results)} | ablations={len(exp.ablations or [])}",
        verbose
    )

    # ---- B) PLAN (structured output) ----
    t0 = step("Plan charts + claims (structured Plan) via LLM", verbose)
    planner = llm.with_structured_output(Plan)
    planner_input = {
        "task": exp.task,
        "dataset": exp.dataset,
        "metric": exp.metric,
        "metrics": exp.metrics or [],
        "results": [r.model_dump() for r in exp.results],
        "ablations": [a.model_dump() for a in (exp.ablations or [])],
        "notes": exp.notes or "",
        "table_context": table_context,
    }

    plan: Plan = planner.invoke([
        ("system", PLANNER_SYSTEM),
        ("user", "基于以下结构化结果 + 可视化表格，生成覆盖所有需要绘图内容的 plan：\n" + json.dumps(planner_input, ensure_ascii=False, indent=2))
    ])

    normalized_charts = []
    for i, c in enumerate(plan.charts, start=1):
        fname = c.filename or f"fig-{i}.png"
        normalized_charts.append(c.model_copy(update={"filename": fname}))

    figure_captions = list(plan.figure_captions)
    if len(figure_captions) < len(normalized_charts):
        for c in normalized_charts[len(figure_captions):]:
            figure_captions.append(c.title)
    elif len(figure_captions) > len(normalized_charts):
        figure_captions = figure_captions[:len(normalized_charts)]

    plan = plan.model_copy(update={"charts": normalized_charts, "figure_captions": figure_captions})

    # ---- B2) Label cleaning pass (LLM) ----
    plan = refine_plan_labels(llm, plan)

    # ---- B3) Prefer bar charts for categorical comparisons ----
    plan = prefer_bar_for_categorical(plan)

    plan_path = os.path.join(args.out_dir, "plan.json")
    with open(plan_path, "w", encoding="utf-8") as f:
        f.write(plan.model_dump_json(indent=2))

    step_done(
        t0,
        verbose,
        extra=f"charts={len(plan.charts)}, claims={len(plan.claims)} | Saved: {os.path.relpath(plan_path, args.out_dir)}",
    )

    # ---- C) PLOT ----
    t0 = step("Render charts (deterministic plotting)", verbose)
    fig_dir = os.path.join(args.out_dir, "figures")
    os.makedirs(fig_dir, exist_ok=True)

    fig_paths = []
    for i, c in enumerate(plan.charts, start=1):
        log(f"  - Rendering chart {i}/{len(plan.charts)}: {c.filename} ({'tikz' if args.tikz else 'matplotlib'})", verbose)
        fig_paths.append(render_chart(c, fig_dir, use_tikz=args.tikz))

    step_done(t0, verbose, extra=f"Saved under: {os.path.relpath(fig_dir, args.out_dir)}")

    # ---- D) WRITE Results body in LaTeX ----
    t0 = step("Generate Results section body (LaTeX) via LLM", verbose)

    def metric_value(row, metric_name):
        if row.metrics and metric_name in row.metrics:
            return row.metrics[metric_name]
        return row.value

    values = []
    for r in exp.results:
        if r.metrics:
            values.extend(r.metrics.values())
        elif r.value is not None:
            values.append(r.value)

    ablation_values = [a.value for a in (exp.ablations or [])]

    # Use primary metric for derived comparisons
    best_baseline = None
    ours = None
    for r in exp.results:
        val = metric_value(r, exp.metric)
        if val is None:
            continue
        if r.method.lower() == "ours":
            ours = val
        else:
            best_baseline = val if best_baseline is None else max(best_baseline, val)
    derived = []
    if best_baseline is not None and ours is not None:
        derived.append(round(ours - best_baseline, 4))

    chart_numbers = []
    for c in plan.charts:
        if c.y:
            chart_numbers.extend([round(float(v), 4) for v in c.y])
        if c.y_multi:
            for series in c.y_multi:
                chart_numbers.extend([round(float(v), 4) for v in series])

    writer_payload = {
        "task": exp.task,
        "dataset": exp.dataset,
        "metric": exp.metric,
        "claims": [cl.model_dump() for cl in plan.claims],
        "table_caption": plan.table_caption,
        "figure_captions": plan.figure_captions,
        "figure_files": [os.path.relpath(p, args.out_dir) for p in fig_paths],
        "allowed_numbers": sorted(list(set([round(v, 4) for v in values + ablation_values + derived] + chart_numbers)))
    }

    results_body_latex = llm.invoke([
        ("system", WRITER_SYSTEM),
        ("user",
         "请根据以下信息生成 Results 段落（不要写\\section{Results}，直接写LaTeX 正文，可用 \\ref{tab:main} 和 \\ref{fig:1} 等）：\n"
         + json.dumps(writer_payload, ensure_ascii=False, indent=2))
    ]).content

    body_path = os.path.join(args.out_dir, "results_body.tex")
    with open(body_path, "w", encoding="utf-8") as f:
        f.write(results_body_latex.strip() + "\n")

    step_done(t0, verbose, extra=f"Saved: {os.path.relpath(body_path, args.out_dir)}")

    # ---- E) Wrap full LaTeX -> report.tex ----
    t0 = step("Assemble full LaTeX document (report.tex)", verbose)
    tex_str = wrap_full_latex(
        exp=exp,
        plan=plan,
        results_body_latex=results_body_latex,
        figure_files=writer_payload["figure_files"],
        use_tikz=args.tikz,
    )

    tex_path = os.path.join(args.out_dir, "report.tex")
    with open(tex_path, "w", encoding="utf-8") as f:
        f.write(tex_str)

    step_done(t0, verbose, extra=f"Saved: {os.path.relpath(tex_path, args.out_dir)}")

    # ---- F) Compile xelatex -> report.pdf ----
    t0 = step("Compile LaTeX with xelatex -> report.pdf", verbose)
    try:
        pdf_path = compile_xelatex(tex_path, out_dir=args.out_dir, runs=2)
    except Exception as e:
        log("xelatex compilation failed. You can inspect report.tex and xelatex logs in output folder.", verbose)
        raise
    step_done(t0, verbose, extra=f"Generated: {os.path.relpath(pdf_path, args.out_dir)}")

    # ---- G) Consistency check ----
    t0 = step("Consistency check (numbers must be in evidence)", verbose)
    evidence_values = values + ablation_values + chart_numbers
    evidence = build_evidence_numbers(evidence_values, derived)
    check = check_numbers_in_evidence(results_body_latex, evidence_numbers=set([float(x) for x in evidence]))

    cons_path = os.path.join(args.out_dir, "consistency_report.json")
    with open(cons_path, "w", encoding="utf-8") as f:
        json.dump(check, f, ensure_ascii=False, indent=2)

    missing = check.get("missing_not_in_evidence", [])
    extra = f"missing_numbers={len(missing)} | Saved: {os.path.relpath(cons_path, args.out_dir)}"
    step_done(t0, verbose, extra=extra)

    # ---- Final summary ----
    log("ALL DONE ✅", verbose)
    log(f"- report.tex: {os.path.relpath(tex_path, args.out_dir)}", verbose)
    log(f"- report.pdf: {os.path.relpath(pdf_path, args.out_dir)}", verbose)
    log(f"- figures/:   {os.path.relpath(fig_dir, args.out_dir)}", verbose)
    log(f"- plan.json:  {os.path.relpath(plan_path, args.out_dir)}", verbose)
    if args.pdf:
        log(f"- docling/:   {os.path.relpath(os.path.join(args.out_dir, 'docling'), args.out_dir)}", verbose)
        log(f"- extracted_results.json: extracted_results.json", verbose)
    log(f"- consistency_report.json: {os.path.relpath(cons_path, args.out_dir)}", verbose)


if __name__ == "__main__":
    main()