import os
import re
import matplotlib.pyplot as plt
from schemas import ChartSpec


def _latex_escape(text: str) -> str:
    return (
        text.replace("\\", "\\textbackslash{}")
        .replace("&", "\\&")
        .replace("%", "\\%")
        .replace("$", "\\$")
        .replace("#", "\\#")
        .replace("_", "\\_")
        .replace("{", "\\{")
        .replace("}", "\\}")
    )


def _strip_refs(label: str) -> str:
    """Remove citation brackets and footnote markers from method names for cleaner plots."""
    s = re.sub(r"\s*\[[^\]]*\]", "", label)  # drop [12], [3,4]
    s = re.sub(r"\s*\([^)]*\d{2,4}[^)]*\)", "", s)  # drop (2023) or (CVPR'24)
    s = re.sub(r"\$\^\{[^}]*\}\$", "", s)  # drop $^{*}$ style superscripts
    s = re.sub(r"[\*\+\u2020\u2021\u00A7\u00B6\u00B0\u00B1]+$", "", s)  # trailing *, †, ‡, etc.
    s = re.sub(r"[\u00B2\u00B3\u00B9\u2070-\u2079]+$", "", s)  # superscript digits
    return s.strip()


def _render_tikz(spec: ChartSpec, out_dir: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    stem, _ext = os.path.splitext(spec.filename)
    path = os.path.join(out_dir, f"{stem}.tex")

    clean_x = [_strip_refs(x) for x in spec.x]
    clean_x_tikz = [_latex_escape(x).replace(",", "\\,") for x in clean_x]
    xcoords = ",".join(clean_x_tikz)

    is_bar = spec.chart_type == "bar"
    axis_opts = [
        "width=\\linewidth",
        f"xlabel={{{_latex_escape(spec.x_label)}}}",
        f"ylabel={{{_latex_escape(spec.y_label)}}}",
        f"title={{{_latex_escape(spec.title)}}}",
        "ymin=0"
    ]
    axis_opts.append("symbolic x coords={" + xcoords + "}")
    axis_opts.append("xtick=data")

    if is_bar:
        axis_opts.append("ybar")
        axis_opts.append("bar width=10pt")
        axis_opts.append("xticklabel style={rotate=20, anchor=east}")
        axis_opts.append("enlarge x limits=0.15")
    else:
        axis_opts.append("mark=*")
        axis_opts.append("xticklabel style={rotate=20, anchor=east}")

    axis_str = ",\n        ".join(axis_opts)

    plots = []
    if spec.y_multi and spec.series_names:
        for series, name in zip(spec.y_multi, spec.series_names):
            coords = " ".join([f"({x},{y})" for x, y in zip(clean_x_tikz, series)])
            plots.append(rf"\addplot coordinates {{{coords}}};\addlegendentry{{{_latex_escape(name)}}}")
        legend = "\n" + "\n".join(plots)
        tikz = rf"""
\begin{{tikzpicture}}
\begin{{axis}}[
        {axis_str},
        legend style={{at={{(0.02,0.98)}},anchor=north west}},
        legend cell align={{left}}
]
{legend}
\end{{axis}}
\end{{tikzpicture}}
"""
    else:
        coords = " ".join([f"({x},{y})" for x, y in zip(clean_x_tikz, spec.y or [])])
        tikz = rf"""
    \begin{{tikzpicture}}
    \begin{{axis}}[
        {axis_str}
    ]
    \addplot coordinates {{{coords}}};
    \end{{axis}}
    \end{{tikzpicture}}
    """

    with open(path, "w", encoding="utf-8") as f:
        f.write(tikz.strip() + "\n")
    return path


def render_chart(spec: ChartSpec, out_dir: str, use_tikz: bool = False) -> str:
    if use_tikz:
        return _render_tikz(spec, out_dir)

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, spec.filename)

    clean_x = [_strip_refs(x) for x in spec.x]

    plt.figure()
    y_multi = spec.y_multi or []
    series_names = spec.series_names or [f"Series {i+1}" for i in range(len(y_multi))]

    if y_multi and series_names:
        series_count = len(y_multi)
        if spec.chart_type == "bar":
            x_pos = list(range(len(clean_x)))
            width = 0.8 / max(series_count, 1)
            for idx, (series, name) in enumerate(zip(y_multi, series_names)):
                shifted = [p + idx * width for p in x_pos]
                plt.bar(shifted, series, width=width, label=name)
            mid_shift = width * (series_count - 1) / 2
            plt.xticks([p + mid_shift for p in x_pos], clean_x, rotation=20, ha="right")
        else:
            for series, name in zip(y_multi, series_names):
                plt.plot(clean_x, series, marker="o", label=name)
            plt.xticks(rotation=20, ha="right")
        plt.legend()
    else:
        if spec.chart_type == "bar":
            plt.bar(clean_x, spec.y or [])
            plt.xticks(rotation=20, ha="right")
        else:
            plt.plot(clean_x, spec.y or [], marker="o")
            plt.xticks(rotation=20, ha="right")

    plt.title(spec.title)
    plt.xlabel(spec.x_label)
    plt.ylabel(spec.y_label)
    plt.ylim(bottom=0)
    plt.tight_layout()
    plt.savefig(path, dpi=200)
    plt.close()
    return path