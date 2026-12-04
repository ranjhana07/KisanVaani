"""Extract text from the knowledge documents into cited, section-level chunks.

Formats: text PDF (PyMuPDF, headings by font size), scanned PDF (Tesseract OCR),
DOCX (python-docx, headings by style, tables kept in body order), Markdown
(YAML front matter + '#' headings).

Metadata comes from knowledge/manifest.csv. A document is current unless the
manifest gives it `superseded_by`, or schemes.csv lists it as superseded; so the
2025 drip circular is ingested but flagged `is_current=False`.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

import docx
import pymupdf
import pytesseract
import yaml
from PIL import Image, ImageFilter

from kisanvaani.config import get_settings

MAX_CHARS = 1200  # sections longer than this are split on paragraph boundaries


@dataclass
class Section:
    heading: str
    text: str
    page: int | None = None


@dataclass
class Chunk:
    id: str
    text: str
    metadata: dict = field(default_factory=dict)


# ---------- metadata ----------

def load_manifest(data_pack: Path) -> dict[str, dict]:
    with (data_pack / "knowledge" / "manifest.csv").open(encoding="utf-8-sig", newline="") as f:
        manifest = {r["path"]: r for r in csv.DictReader(f)}
    superseded = set()
    with (data_pack / "structured" / "schemes.csv").open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            superseded.update(p for p in r["superseded_documents"].split("|") if p)
    for path, row in manifest.items():
        row["is_current"] = not row["superseded_by"] and path not in superseded
    return manifest


# ---------- extractors ----------

_LIST_MARKER = re.compile(r"^(\d+\.|•|-)$")


def _join_markers(lines: list[str]) -> list[str]:
    """PyMuPDF puts list markers ('1.', '•') on their own line; join them to the item."""
    out: list[str] = []
    pending = ""
    for ln in lines:
        if _LIST_MARKER.match(ln):
            pending = ln + " "
            continue
        out.append(pending + ln)
        pending = ""
    return out


def extract_pdf_text(path: Path) -> tuple[str, list[Section]]:
    """Headings are detected by font size: largest = title, next size = section heading."""
    doc = pymupdf.open(path)
    lines: list[tuple[float, str, int]] = []
    for pno, page in enumerate(doc, start=1):
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                t = "".join(s["text"] for s in line["spans"]).strip()
                if t:
                    lines.append((round(max(s["size"] for s in line["spans"]), 1), t, pno))
    if not lines:
        return "", []
    sizes = sorted({s for s, _, _ in lines}, reverse=True)
    body = max(set(s for s, _, _ in lines), key=lambda x: sum(1 for s, _, _ in lines if s == x))
    title_size = sizes[0]
    heading_size = next((s for s in sizes[1:] if s > body), None)

    title = " ".join(t for s, t, _ in lines if s == title_size and t not in "—-")
    sections: list[Section] = []
    cur_head, cur_lines, cur_page, prev_was_head = "Introduction", [], 1, False
    for size, text, pno in lines:
        if size == title_size:
            continue
        if heading_size and size == heading_size:
            if prev_was_head:  # heading wrapped across lines
                cur_head += " " + text
            else:
                if cur_lines:
                    sections.append(Section(cur_head, "\n".join(_join_markers(cur_lines)), cur_page))
                cur_head, cur_lines, cur_page = text, [], pno
            prev_was_head = True
            continue
        prev_was_head = False
        cur_lines.append(text)
    if cur_lines:
        sections.append(Section(cur_head, "\n".join(_join_markers(cur_lines)), cur_page))
    for s in sections:
        s.heading = re.sub(r"^(\d+\.)\s*", r"\1 ", s.heading).strip()
    return title, sections


_OCR_HEADING = re.compile(r"^(\d+)\s*[.,]\s*([A-Za-z][A-Za-z ]{1,30})$")


def ocr_pdf(path: Path) -> tuple[str, float]:
    """OCR each page. Returns (text, mean word confidence 0-100)."""
    s = get_settings()
    if s.tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = s.tesseract_cmd
    texts, confs = [], []
    for page in pymupdf.open(path):
        pix = page.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        # The scan has speckle noise: median filter + threshold gave the cleanest
        # text in manual comparison (see README, OCR section).
        img = img.filter(ImageFilter.MedianFilter(3)).point(lambda p: 255 if p > 150 else 0)
        texts.append(pytesseract.image_to_string(img, lang="eng", config="--psm 4"))
        data = pytesseract.image_to_data(img, lang="eng", config="--psm 4",
                                         output_type=pytesseract.Output.DICT)
        confs += [float(c) for c, w in zip(data["conf"], data["text"]) if w.strip() and float(c) >= 0]
    return "\n".join(texts), (sum(confs) / len(confs) if confs else 0.0)


def sections_from_plain_text(text: str) -> tuple[str, list[Section]]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return "", []
    title, rest = lines[0], lines[1:]
    sections: list[Section] = []
    head, buf = "Introduction", []
    for ln in rest:
        m = _OCR_HEADING.match(ln)
        if m:
            if buf:
                sections.append(Section(head, "\n".join(buf), 1))
            head, buf = f"{m.group(1)}. {m.group(2).strip()}", []
        else:
            buf.append(ln)
    if buf:
        sections.append(Section(head, "\n".join(buf), 1))
    return title, sections


def extract_docx(path: Path) -> tuple[str, list[Section]]:
    d = docx.Document(path)
    title, sections = "", []
    head, buf = "Introduction", []
    # Walk the body in order so tables stay under their heading.
    for el in d.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = docx.text.paragraph.Paragraph(el, d)
            text, style = p.text.strip(), p.style.name if p.style is not None else ""
            if not text:
                continue
            if style == "Heading 1" and not title:
                title = text
            elif style.startswith("Heading"):
                if buf:
                    sections.append(Section(head, "\n".join(buf)))
                head, buf = text, []
            else:
                buf.append(("- " if style in ("Compact", "List Paragraph") else "") + text)
        elif tag == "tbl":
            t = docx.table.Table(el, d)
            buf += [" | ".join(c.text.strip() for c in row.cells) for row in t.rows]
    if buf:
        sections.append(Section(head, "\n".join(buf)))
    return title, sections


def extract_markdown(path: Path) -> tuple[str, list[Section], dict]:
    raw = path.read_text(encoding="utf-8")
    front = {}
    m = re.match(r"^---\n(.*?)\n---\n", raw, re.S)
    if m:
        front = yaml.safe_load(m.group(1)) or {}
        raw = raw[m.end():]
    title, sections, head, buf = front.get("title", ""), [], "Introduction", []
    for ln in raw.splitlines():
        h = re.match(r"^(#+)\s+(.*)", ln)
        if h and len(h.group(1)) == 1:
            title = title or h.group(2).strip()
        elif h:
            if buf:
                sections.append(Section(head, "\n".join(buf).strip()))
            head, buf = h.group(2).strip(), []
        elif ln.strip():
            buf.append(ln.strip())
    if buf:
        sections.append(Section(head, "\n".join(buf).strip()))
    return title, sections, front


# ---------- chunking ----------

def _split(text: str, limit: int = MAX_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for para in text.split("\n"):
        if cur and len(cur) + len(para) + 1 > limit:
            parts.append(cur)
            cur = ""
        cur = f"{cur}\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return parts


def process_document(rel_path: str, meta: dict, data_pack: Path) -> list[Chunk]:
    path = data_pack / rel_path
    fmt = meta["format"]
    extra = {"extraction": "text"}
    if fmt == "pdf":
        title, sections = extract_pdf_text(path)
    elif fmt == "scanned_pdf":
        text, conf = ocr_pdf(path)
        title, sections = sections_from_plain_text(text)
        extra = {"extraction": "ocr", "ocr_mean_confidence": round(conf, 1)}
    elif fmt == "docx":
        title, sections = extract_docx(path)
    elif fmt == "md":
        title, sections, front = extract_markdown(path)
        if front.get("doc_id") and front["doc_id"] != meta["doc_id"]:
            raise ValueError(f"{rel_path}: front matter doc_id {front['doc_id']} != manifest {meta['doc_id']}")
    else:
        raise ValueError(f"Unsupported format {fmt} for {rel_path}")
    if not sections:
        raise ValueError(f"No text extracted from {rel_path}")

    chunks = []
    for si, sec in enumerate(sections):
        for pi, piece in enumerate(_split(sec.text)):
            md = {
                "doc_id": meta["doc_id"],
                "path": rel_path,
                "title": meta["title"],              # manifest title (clean); extracted title kept below
                "extracted_title": title or "",
                "format": fmt,
                "language": meta["language"],
                "domain": meta["domain"],
                "state": meta["state"],
                "crop": meta["crop"],
                "version": int(meta["version"]),
                "effective_from": meta["effective_from"],
                "superseded_by": meta["superseded_by"],
                "is_current": bool(meta["is_current"]),
                "section": sec.heading,
                "page": sec.page or 0,
                "chunk_index": pi,
                **extra,
            }
            chunks.append(Chunk(f"{meta['doc_id']}::{si:02d}::{pi:02d}", piece, md))
    return chunks


def process_all(data_pack: Path | None = None) -> list[Chunk]:
    data_pack = data_pack or get_settings().data_pack
    manifest = load_manifest(data_pack)
    on_disk = {p.relative_to(data_pack).as_posix() for p in (data_pack / "knowledge").rglob("*")
               if p.is_file() and p.name != "manifest.csv"}
    if on_disk != set(manifest):
        raise RuntimeError(f"Manifest mismatch. not in manifest={on_disk - set(manifest)} "
                           f"missing on disk={set(manifest) - on_disk}")
    chunks: list[Chunk] = []
    for rel, meta in sorted(manifest.items()):
        chunks += process_document(rel, meta, data_pack)
    return chunks
