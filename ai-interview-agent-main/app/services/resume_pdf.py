from __future__ import annotations

from pathlib import Path


def extract_text_from_pdf(path: Path) -> str:
    import fitz  # PyMuPDF

    doc = fitz.open(path)
    parts: list[str] = []
    for page in doc:
        parts.append(page.get_text())
    doc.close()
    return "\n".join(parts).strip()


def draft_quality_ok(text: str) -> bool:
    t = text.strip()
    if len(t) < 80:
        return False
    return True
