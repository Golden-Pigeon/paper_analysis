# latex_renderer.py
from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional
import os
import subprocess
from pathlib import Path

from schemas import ExperimentInput, Plan

def latex_escape(s: str) -> str:
    # 简单转义：够原型用（可继续补全）
    return (s.replace("\\", "\\textbackslash{}")
             .replace("&", "\\&")
             .replace("%", "\\%")
             .replace("$", "\\$")
             .replace("#", "\\#")
             .replace("_", "\\_")
             .replace("{", "\\{")
             .replace("}", "\\}")
             .replace("~", "\\textasciitilde{}")
             .replace("^", "\\textasciicircum{}"))

def render_results_table(exp: ExperimentInput) -> str:
    rows = ""
    for r in exp.results:
        rows += f"{latex_escape(str(r.method))} & {r.value:.4g} \\\\\n"
    table = r"""
\begin{table}[t]
\centering
\caption{%s}
\label{tab:main}
\begin{tabular}{l r}
\toprule
Method & %s \\
\midrule
%s
\bottomrule
\end{tabular}
\end{table}
""" % (latex_escape("Main results on " + exp.dataset),
       latex_escape(exp.metric),
       rows)
    return table

def render_ablation_table(exp: ExperimentInput) -> str:
    if not exp.ablations:
        return ""
    rows = ""
    for a in exp.ablations:
        rows += f"{latex_escape(str(a.setting))} & {a.value:.4g} \\\\\n"
    table = r"""
\begin{table}[t]
\centering
\caption{Ablation study on %s.}
\label{tab:ablation}
\begin{tabular}{l r}
\toprule
Setting & %s \\
\midrule
%s
\bottomrule
\end{tabular}
\end{table}
""" % (latex_escape(exp.dataset), latex_escape(exp.metric), rows)
    return table

def wrap_full_latex(exp: ExperimentInput, plan: Plan, results_body_latex: str, figure_files: List[str], use_tikz: bool = False) -> str:
    # figure_files: e.g. ["figures/main_bar.png", ...] relative to out_dir
    fig_blocks = ""
    for i, f in enumerate(figure_files, start=1):
        cap = plan.figure_captions[i-1] if i-1 < len(plan.figure_captions) else f"Figure {i}."
        if use_tikz and f.lower().endswith(".tex"):
            include_body = rf"\input{{{latex_escape(f)}}}"
        else:
            include_body = rf"\includegraphics[width=\linewidth]{{{latex_escape(f)}}}"

        fig_blocks += rf"""
            \begin{{figure}}[t]
            \centering
            {include_body}
            \caption{{{latex_escape(cap)}}}
            \label{{fig:{i}}}
            \end{{figure}}
            """


    main_table = render_results_table(exp)
    abla_table = render_ablation_table(exp)

    tex_lines = [
        "\\documentclass[UTF8]{ctexart}  % 用 xelatex 编译，中文最省心",
        "\\usepackage[a4paper,margin=1in]{geometry}",
        "\\usepackage{graphicx}",
        "\\usepackage{booktabs}",
        "\\usepackage{hyperref}",
        "\\usepackage{amsmath, amssymb}",
        "\\usepackage{tikz}",
        "\\usepackage{pgfplots}",
        "\\pgfplotsset{compat=1.18}",
        "",
        f"\\title{{{latex_escape('Auto-generated Research Report')}}}",
        f"\\author{{{latex_escape('Multimodal LLM Report Generator')}}}",
        "\\date{}",
        "",
        "\\begin{document}",
        "\\maketitle",
        "",
        "\\section{Task Setting}",
        f"\\noindent\\textbf{{Task}}: {latex_escape(exp.task)}\\\\",
        f"\\noindent\\textbf{{Dataset}}: {latex_escape(exp.dataset)}\\\\",
        f"\\noindent\\textbf{{Metric}}: {latex_escape(exp.metric)}\\\\",
        latex_escape(exp.notes or ""),
        "",
        main_table,
        abla_table,
        "",
        fig_blocks,
        "",
        "\\section{Results}",
        "% LLM 生成的 Results 正文（要求纯 LaTeX，可包含 \\ref{tab:main}, \\ref{fig:1} 等）",
        results_body_latex,
        "",
        "\\end{document}",
    ]
    tex = "\n".join(tex_lines)
    return tex.strip() + "\n"

def compile_xelatex(tex_path: str, out_dir: str, runs: int = 2) -> str:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    tex = Path(tex_path)

    # 确保 tex 文件在 out_dir 内（否则 cwd 切过去后找不到 tex）
    if tex.parent.resolve() != out.resolve():
        new_tex = out / tex.name
        new_tex.write_text(tex.read_text(encoding="utf-8"), encoding="utf-8")
        tex = new_tex

    cmd = [
        "xelatex",
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-file-line-error",
        tex.name,          # 注意：只传文件名
    ]

    for _ in range(runs):
        p = subprocess.run(
            cmd,
            cwd=str(out),    # 注意：在 out_dir 里编译
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if p.returncode != 0:
            raise RuntimeError("xelatex failed:\n" + p.stdout)

    return str(out / f"{tex.stem}.pdf")