"""Document text extraction for the knowledge base.

Supported: TXT, Markdown, CSV, JSON (native), PDF (pypdf optional),
DOCX (python-docx optional). Unknown extensions raise ValueError.
"""
from __future__ import annotations

import csv
import io
import json as jsonlib
import re
from pathlib import Path
from typing import Dict, List, Optional


def _extract_txt(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _extract_md(raw: bytes) -> str:
    return _extract_txt(raw)


def _extract_csv(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    lines = []
    for row in rows[:2000]:
        lines.append(" | ".join(cell.strip() for cell in row))
    return "\n".join(lines)


def _extract_json(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    try:
        return jsonlib.dumps(jsonlib.loads(text), ensure_ascii=False, indent=2)
    except Exception:
        return text


def _extract_pdf(raw: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("PDF support requires 'pypdf' (pip install pypdf)")
    reader = PdfReader(io.BytesIO(raw))
    pages = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    return "\n\n".join(pages)


def _extract_docx(raw: bytes) -> str:
    try:
        from docx import Document
    except ImportError:
        raise ValueError("DOCX support requires 'python-docx' (pip install python-docx)")
    doc = Document(io.BytesIO(raw))
    parts = []
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text)
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


EXTRACTORS: Dict[str, callable] = {
    ".txt": _extract_txt,
    ".md": _extract_md,
    ".markdown": _extract_md,
    ".csv": _extract_csv,
    ".json": _extract_json,
    ".pdf": _extract_pdf,
    ".docx": _extract_docx,
}


SUPPORTED_EXTENSIONS = sorted(EXTRACTORS.keys())


def extract_text(filename: str, raw: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    extractor = EXTRACTORS.get(suffix)
    if extractor is None:
        raise ValueError(
            f"Unsupported file type '{suffix}'. Supported: {', '.join(SUPPORTED_EXTENSIONS)}"
        )
    text = extractor(raw)
    if not text or not text.strip():
        raise ValueError("No readable text found in the uploaded file.")
    return text


def chunk_text(
    text: str,
    chunk_size: int = 1200,
    overlap: int = 150,
) -> List[str]:
    """Split text into overlapping chunks on paragraph / newline boundaries."""
    if len(text) <= chunk_size:
        return [text.strip()] if text.strip() else []

    paragraphs = re.split(r"\n\s*\n", text)
    chunks: List[str] = []
    current = ""
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        if not current:
            current = para
        elif len(current) + len(para) + 2 <= chunk_size:
            current += "\n\n" + para
        else:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            current = (tail + "\n\n" + para).strip()
    if current:
        chunks.append(current)
    return chunks