# pdf_ingest.py
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Dict, Any

import pandas as pd

from docling_core.types.doc import ImageRefMode, PictureItem, TableItem
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption


@dataclass
class ExtractedTable:
    index: int
    csv_path: str
    markdown: str


@dataclass
class PdfIngestOutput:
    md_path: str
    markdown: str
    tables: List[ExtractedTable]
    image_paths: List[str]  # exported table/picture images


def ingest_pdf(
    pdf_path: str,
    out_dir: str,
    images_scale: float = 2.0,
    max_tables: int = 3,
    max_images: int = 6,
) -> PdfIngestOutput:
    """
    Parse a PDF with Docling and export:
      - Markdown (referenced images)
      - Tables as CSV (+ markdown preview)
      - Element images for tables/pictures as PNG

    Based on Docling official examples for figure/table export.  [oai_citation:5‡Docling Project](https://docling-project.github.io/docling/examples/export_figures/)
    """
    pdf_path_p = Path(pdf_path)
    out_dir_p = Path(out_dir)
    out_dir_p.mkdir(parents=True, exist_ok=True)

    pipeline_options = PdfPipelineOptions()
    pipeline_options.images_scale = images_scale
    pipeline_options.generate_page_images = True
    pipeline_options.generate_picture_images = True

    converter = DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
        }
    )

    conv_res = converter.convert(pdf_path_p)

    stem = pdf_path_p.stem

    # 1) Save markdown (referenced images)
    md_path = out_dir_p / f"{stem}.md"
    conv_res.document.save_as_markdown(md_path, image_mode=ImageRefMode.REFERENCED)
    markdown = md_path.read_text(encoding="utf-8", errors="ignore")

    # 2) Export tables
    tables: List[ExtractedTable] = []
    for i, table in enumerate(conv_res.document.tables[:max_tables], start=1):
        df: pd.DataFrame = table.export_to_dataframe(doc=conv_res.document)
        csv_path = out_dir_p / f"{stem}-table-{i}.csv"
        df.to_csv(csv_path, index=False)

        # pretty markdown preview (tabulate recommended by Docling table export example)  [oai_citation:6‡Docling Project](https://docling-project.github.io/docling/examples/export_tables/)
        try:
            md = df.to_markdown(index=False)
        except Exception:
            md = df.to_csv(index=False)

        tables.append(ExtractedTable(index=i, csv_path=str(csv_path), markdown=md))

    # 3) Export element images (tables + figures)
    image_paths: List[str] = []
    table_counter = 0
    picture_counter = 0

    for element, _level in conv_res.document.iterate_items():
        if len(image_paths) >= max_images:
            break

        if isinstance(element, TableItem):
            table_counter += 1
            p = out_dir_p / f"{stem}-table-image-{table_counter}.png"
            element.get_image(conv_res.document).save(p, "PNG")
            image_paths.append(str(p))

        elif isinstance(element, PictureItem):
            picture_counter += 1
            p = out_dir_p / f"{stem}-picture-{picture_counter}.png"
            element.get_image(conv_res.document).save(p, "PNG")
            image_paths.append(str(p))

    return PdfIngestOutput(
        md_path=str(md_path),
        markdown=markdown,
        tables=tables,
        image_paths=image_paths,
    )