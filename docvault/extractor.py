"""Multi-format local document text extractor (zero external services).

Supports Markdown, TXT, LOG, RTF, HTML, CSV, DOCX, XLSX, PPTX, EPUB, PDF,
and legacy OLE2 Office formats (.doc, .xls, .ppt) with zip-bomb bounds,
bounded reads, automatic UTF-8/GB18030/GBK/UTF-16 decoding, and PDF timeouts.
"""
from __future__ import annotations

import csv
import html
import io
import logging
import re
import struct
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .config import (
    MAX_EXTRACT_FILE_BYTES,
    MAX_INDEX_CHARS,
    MAX_PDF_EXTRACT_BYTES,
    MAX_PREVIEW_CHARS,
    PDF_EXTRACT_TIMEOUT_SEC,
)

try:
    import pypdf  # type: ignore

    logging.getLogger("pypdf").setLevel(logging.ERROR)
except ImportError:  # pragma: no cover - optional dependency
    pypdf = None  # type: ignore

try:
    import olefile  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    olefile = None  # type: ignore

try:
    import xlrd  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    xlrd = None  # type: ignore

try:
    from bs4 import BeautifulSoup  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    BeautifulSoup = None  # type: ignore


@dataclass
class ExtractResult:
    title: str = ""
    text: str = ""
    summary: str = ""
    page_count: int = 0
    extract_status: str = "ok"  # ok | partial | metadata_only | error
    extract_note: str = ""
    structured: dict[str, Any] = field(default_factory=dict)


_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
MAX_ZIP_ENTRY_BYTES = 32 * 1024 * 1024  # 32 MB per-entry decompression cap to prevent zip-bomb OOM


def _read_head(path: Path, n: int = 16) -> bytes:
    with path.open("rb") as fp:
        return fp.read(n)


def _read_bounded_bytes(path: Path, max_bytes: int) -> tuple[bytes, bool]:
    with path.open("rb") as fp:
        data = fp.read(max_bytes + 1)
    if len(data) > max_bytes:
        return data[:max_bytes], True
    return data, False


def _read_zip_member(
    zf: zipfile.ZipFile,
    name: str,
    max_bytes: int | None = None,
) -> bytes:
    limit_bytes = MAX_ZIP_ENTRY_BYTES if max_bytes is None else max_bytes
    info = zf.getinfo(name)
    if info.file_size > limit_bytes:
        raise ValueError(
            f"ZIP entry {name} uncompressed size exceeds safety limit ({info.file_size} > {limit_bytes} bytes)"
        )
    with zf.open(info, "r") as fp:
        data = fp.read(limit_bytes + 1)
    if len(data) > limit_bytes:
        raise ValueError(
            f"ZIP entry {name} actual uncompressed stream exceeds safety limit ({limit_bytes} bytes)"
        )
    return data


def _clean_text(raw: str, limit: int = MAX_INDEX_CHARS) -> str:
    if not raw:
        return ""
    s = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    lines = [_SPACE_RE.sub(" ", ln).strip() for ln in s.split("\n")]
    s = "\n".join(lines)
    s = _MULTI_NL_RE.sub("\n\n", s).strip()
    if len(s) > limit:
        return s[:limit]
    return s


def _make_summary(text: str, max_len: int = 240) -> str:
    if not text:
        return ""
    flat = re.sub(r"\s+", " ", text).strip()
    if len(flat) <= max_len:
        return flat
    return flat[:max_len].rstrip() + "…"


def _decode_bytes(data: bytes, *, truncated: bool = False) -> str:
    trim_attempts = (0, 1, 2, 3) if truncated else (0,)
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "utf-16"):
        for trim in trim_attempts:
            if trim and trim >= len(data):
                continue
            chunk = data[:-trim] if trim else data
            try:
                return chunk.decode(enc)
            except UnicodeDecodeError:
                continue
    return data.decode("utf-8", errors="replace")


def _extract_markdown_title(text: str, fallback: str) -> str:
    for ln in text.splitlines()[:25]:
        s = ln.strip()
        if s.startswith("#"):
            title = s.lstrip("#").strip()
            if title:
                return title[:120]
    return fallback


def _extract_text_file(path: Path, limit: int, *, preserve_raw: bool = False) -> ExtractResult:
    max_bytes = max(1024 * 1024, limit * 6)
    data, truncated = _read_bounded_bytes(path, max_bytes)
    raw = _decode_bytes(data, truncated=truncated)
    ext = path.suffix.lower()
    title = _extract_markdown_title(raw, path.stem) if ext in (".md", ".markdown") else path.stem
    cleaned = _clean_text(raw, limit)
    structured: dict[str, Any] = {}
    if preserve_raw and ext in (".md", ".markdown"):
        structured["raw_markdown"] = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")[:limit]
    return ExtractResult(
        title=title,
        text=cleaned,
        summary=_make_summary(cleaned),
        page_count=max(1, raw.count("\n") // 45 + 1),
        extract_status="partial" if truncated else "ok",
        extract_note="Large text file; extracted leading content only" if truncated else "",
        structured=structured,
    )


def _has_lxml() -> bool:
    try:
        import lxml  # noqa: F401
        return True
    except ImportError:
        return False


def _extract_html_file(path: Path, limit: int) -> ExtractResult:
    max_bytes = max(2 * 1024 * 1024, limit * 16)
    data, truncated = _read_bounded_bytes(path, max_bytes)
    raw = _decode_bytes(data, truncated=truncated)
    title = path.stem
    if BeautifulSoup is not None:
        soup = BeautifulSoup(raw, "lxml" if _has_lxml() else "html.parser")
        if soup.title and soup.title.string:
            title = soup.title.string.strip()[:120] or title
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = _clean_text(soup.get_text("\n"), limit)
    else:
        text = _clean_text(html.unescape(_HTML_TAG_RE.sub(" ", raw)), limit)
    return ExtractResult(
        title=title,
        text=text,
        summary=_make_summary(text),
        page_count=1,
        extract_status="partial" if truncated else "ok",
        extract_note="Large HTML document; extracted leading content only" if truncated else "",
    )


def _extract_csv(path: Path, limit: int, include_structured: bool = False) -> ExtractResult:
    max_bytes = max(1024 * 1024, limit * 8)
    data, truncated = _read_bounded_bytes(path, max_bytes)
    raw = _decode_bytes(data, truncated=truncated).replace("\x00", "")
    reader = csv.reader(io.StringIO(raw, newline=""))
    rows: list[list[str]] = []
    lines: list[str] = []
    total_chars = 0
    try:
        for idx, row in enumerate(reader):
            if include_structured and idx < 200:
                rows.append([c[:200] for c in row[:30]])
            line = " | ".join(c.strip() for c in row if c.strip())
            if line:
                lines.append(line)
                total_chars += len(line) + 1
            if total_chars >= limit and (not include_structured or idx >= 200):
                break
    except csv.Error:
        for idx, raw_line in enumerate(raw.splitlines()):
            parts = [c.strip() for c in raw_line.split(",")]
            if include_structured and idx < 200 and len(rows) < 200:
                rows.append([c[:200] for c in parts[:30]])
            line = " | ".join(c for c in parts if c)
            if line:
                lines.append(line)
                total_chars += len(line) + 1
            if total_chars >= limit and (not include_structured or idx >= 200):
                break
    text = _clean_text("\n".join(lines), limit)
    structured = {"sheets": [{"name": path.stem, "rows": rows}]} if include_structured else {}
    return ExtractResult(
        title=path.stem,
        text=text,
        summary=_make_summary(text),
        page_count=1,
        extract_status="partial" if truncated else "ok",
        extract_note="Large CSV file; extracted leading rows only" if truncated else "",
        structured=structured,
    )


def _extract_docx(path: Path, limit: int) -> ExtractResult:
    """Stdlib-only Word .docx extractor (paragraphs, tables, headers, footers)."""
    paragraphs: list[str] = []
    total_chars = 0
    oversized = False
    with zipfile.ZipFile(path, "r") as zf:
        xml_targets = [
            n for n in zf.namelist()
            if n == "word/document.xml"
            or (n.startswith("word/header") and n.endswith(".xml"))
            or (n.startswith("word/footer") and n.endswith(".xml"))
        ]
        xml_targets.sort(key=lambda n: (0 if n == "word/document.xml" else 1, n))
        for target in xml_targets:
            if total_chars >= limit:
                break
            try:
                raw_xml = _read_zip_member(zf, target)
                root = ET.fromstring(raw_xml)
            except ValueError:
                oversized = True
                continue
            except ET.ParseError:
                continue
            for p in root.iter():
                if p.tag.endswith("}p"):
                    chunks = [
                        t.text for t in p.iter()
                        if t.tag.endswith("}t") and t.text
                    ]
                    if chunks:
                        line = "".join(chunks).strip()
                        if line:
                            paragraphs.append(line)
                            total_chars += len(line) + 1
                            if total_chars >= limit:
                                break
    text = _clean_text("\n".join(paragraphs), limit)
    title = path.stem
    for p in paragraphs[:5]:
        if 2 <= len(p) <= 80:
            title = p
            break
    if oversized:
        status = "partial" if text else "metadata_only"
        note = "Some document XML entries exceeded the safety size limit and were skipped"
    else:
        status = "ok" if text else "partial"
        note = "" if text else "Document body is empty or contains images only"
    return ExtractResult(
        title=title,
        text=text,
        summary=_make_summary(text),
        page_count=max(1, len(paragraphs) // 25 + 1),
        extract_status=status,
        extract_note=note,
    )


def _col_ref_to_idx(ref: str) -> int:
    col = "".join(ch for ch in ref if ch.isalpha()).upper()
    idx = 0
    for ch in col:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def _extract_xlsx(path: Path, limit: int, include_structured: bool = False) -> ExtractResult:
    """Stdlib-only Excel .xlsx extractor with sharedStrings, multi-sheet, bounds, and early-stop."""
    sheets_out: list[dict[str, Any]] = []
    text_parts: list[str] = []
    total_chars = 0
    oversized = False

    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            try:
                sroot = ET.fromstring(_read_zip_member(zf, "xl/sharedStrings.xml"))
                for si in sroot.iter():
                    if si.tag.endswith("}si"):
                        parts = [t.text for t in si.iter() if t.tag.endswith("}t") and t.text]
                        shared.append("".join(parts))
            except ValueError:
                oversized = True
            except ET.ParseError:
                pass

        sheet_names: list[str] = []
        if "xl/workbook.xml" in names:
            try:
                wb_root = ET.fromstring(_read_zip_member(zf, "xl/workbook.xml"))
                for elem in wb_root.iter():
                    if elem.tag.endswith("}sheet") and elem.attrib.get("name"):
                        sheet_names.append(elem.attrib["name"])
            except (ET.ParseError, ValueError):
                pass

        sheet_files = sorted(
            [n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)],
            key=lambda x: int(re.search(r"(\d+)", Path(x).stem).group(1)),  # type: ignore[union-attr]
        )

        for idx, sf in enumerate(sheet_files):
            if not include_structured and total_chars >= limit:
                break
            sname = sheet_names[idx] if idx < len(sheet_names) else f"Sheet{idx + 1}"
            rows_preview: list[list[str]] = []
            try:
                root = ET.fromstring(_read_zip_member(zf, sf))
            except ValueError:
                oversized = True
                continue
            except ET.ParseError:
                continue

            if total_chars < limit:
                header = f"[Sheet: {sname}]"
                text_parts.append(header)
                total_chars += len(header) + 1

            for r_idx, row_el in enumerate(el for el in root.iter() if el.tag.endswith("}row")):
                if total_chars >= limit and (not include_structured or r_idx >= 150):
                    break
                row_vals: list[str] = []
                for c_el in row_el:
                    if not c_el.tag.endswith("}c"):
                        continue
                    c_type = c_el.attrib.get("t", "")
                    ref = c_el.attrib.get("r", "")
                    val = ""
                    if c_type == "s":
                        v_el = next((x for x in c_el if x.tag.endswith("}v")), None)
                        if v_el is not None and v_el.text and v_el.text.isdigit():
                            si_i = int(v_el.text)
                            if 0 <= si_i < len(shared):
                                val = shared[si_i]
                    elif c_type == "inlineStr":
                        val = "".join(t.text for t in c_el.iter() if t.tag.endswith("}t") and t.text)
                    else:
                        v_el = next((x for x in c_el if x.tag.endswith("}v")), None)
                        if v_el is not None and v_el.text:
                            val = v_el.text
                    val = val.strip()
                    if include_structured and r_idx < 150:
                        col_i = _col_ref_to_idx(ref) if ref else len(row_vals)
                        if col_i < 25:
                            while len(row_vals) <= col_i:
                                row_vals.append("")
                            row_vals[col_i] = val[:200]
                    elif val:
                        row_vals.append(val)

                non_empty = [x for x in row_vals if x]
                if include_structured and r_idx < 150 and non_empty:
                    rows_preview.append(row_vals)
                if non_empty and total_chars < limit:
                    line = " | ".join(non_empty)
                    text_parts.append(line)
                    total_chars += len(line) + 1

            if include_structured:
                sheets_out.append({"name": sname, "rows": rows_preview})

    text = _clean_text("\n".join(text_parts), limit)
    structured = {"sheets": sheets_out} if include_structured else {}
    if oversized:
        status = "partial" if text else "metadata_only"
        note = "Some worksheet XML entries exceeded the safety size limit and were skipped"
    else:
        status = "ok" if text else "partial"
        note = "" if text else "Workbook contains no text cells"
    return ExtractResult(
        title=path.stem,
        text=text,
        summary=_make_summary(text),
        page_count=max(1, len(sheet_files)),
        extract_status=status,
        extract_note=note,
        structured=structured,
    )


def _extract_pptx(path: Path, limit: int, include_structured: bool = False) -> ExtractResult:
    """Stdlib-only PowerPoint .pptx extractor (preserves slide order and extracts cover title)."""
    slides_out: list[dict[str, Any]] = []
    text_parts: list[str] = []
    first_line = ""
    total_chars = 0
    oversized = False
    with zipfile.ZipFile(path, "r") as zf:
        slide_files = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda x: int(re.search(r"(\d+)", Path(x).stem).group(1)),  # type: ignore[union-attr]
        )
        for idx, sf in enumerate(slide_files, start=1):
            if not include_structured and total_chars >= limit:
                break
            try:
                root = ET.fromstring(_read_zip_member(zf, sf))
            except ValueError:
                oversized = True
                continue
            except ET.ParseError:
                continue
            lines: list[str] = []
            for p_el in root.iter():
                if p_el.tag.endswith("}p"):
                    chunks = [t.text for t in p_el.iter() if t.tag.endswith("}t") and t.text]
                    ln = "".join(chunks).strip()
                    if ln:
                        lines.append(ln)
            if not first_line and lines:
                first_line = lines[0]
            slide_text = "\n".join(lines).strip()
            if slide_text and total_chars < limit:
                block = f"[Slide {idx}]\n{slide_text}"
                text_parts.append(block)
                total_chars += len(block) + 2
            if include_structured:
                slides_out.append({"page": idx, "lines": lines})

    text = _clean_text("\n\n".join(text_parts), limit)
    title = path.stem
    if 2 <= len(first_line) <= 80:
        title = first_line
    if oversized:
        status = "partial" if text else "metadata_only"
        note = "Some slide XML entries exceeded the safety size limit and were skipped"
    else:
        status = "ok" if text else "partial"
        note = "" if text else "No text extracted from slides (may contain images only)"
    return ExtractResult(
        title=title,
        text=text,
        summary=_make_summary(text),
        page_count=len(slide_files),
        extract_status=status,
        extract_note=note,
        structured={"slides": slides_out} if include_structured else {},
    )


PageOCR = Callable[[Path, int, float], str]


def _extract_pdf(path: Path, limit: int, file_size: int = 0, ocr: PageOCR | None = None) -> ExtractResult:
    """Extract selectable PDF text using pypdf with size cap and timeout fallback."""
    if file_size > MAX_PDF_EXTRACT_BYTES:
        mb = round(file_size / (1024 * 1024), 1)
        return ExtractResult(
            title=path.stem,
            text="",
            summary="",
            page_count=0,
            extract_status="metadata_only",
            extract_note=f"Large PDF ({mb} MB); indexed by metadata with native embedded preview",
        )
    if pypdf is None:
        return ExtractResult(
            title=path.stem,
            text="",
            summary="",
            page_count=0,
            extract_status="metadata_only",
            extract_note="pypdf is not installed; indexed by filename/path (native PDF preview still available)",
        )
    try:
        started = time.monotonic()
        with path.open("rb") as pdf_fh:
            reader = pypdf.PdfReader(pdf_fh, strict=False)
            if reader.is_encrypted:
                try:
                    reader.decrypt("")
                except Exception:
                    return ExtractResult(
                        title=path.stem,
                        page_count=0,
                        extract_status="metadata_only",
                        extract_note="PDF is password-protected; open externally to view",
                    )
            num_pages = len(reader.pages)
            meta_title = ""
            try:
                if reader.metadata and reader.metadata.title:
                    meta_title = str(reader.metadata.title).strip()
            except Exception:
                pass
            title = meta_title[:120] if (meta_title and len(meta_title) >= 2) else path.stem

            parts: list[str] = []
            total = 0
            max_pages = min(num_pages, 80)
            deadline = started + (60 if ocr else PDF_EXTRACT_TIMEOUT_SEC)
            failed = recognized = 0
            truncated = False
            for i in range(max_pages):
                remaining = limit - total - int(i > 0)
                if remaining <= 0 or (i and time.monotonic() >= deadline):
                    break
                try:
                    page_txt = reader.pages[i].extract_text() or ""
                except Exception:
                    page_txt = ""
                    if not ocr:
                        failed += 1
                if ocr and not page_txt.strip():
                    try:
                        page_txt = ocr(path, i + 1, deadline)
                        recognized += int(bool(page_txt.strip()))
                    except OSError:
                        failed += 1
                # Clean first so only real page breaks can introduce a form feed.
                cleaned = _clean_text(page_txt, remaining + 1)
                truncated = len(cleaned) > remaining
                parts.append(cleaned[:remaining])
                total += len(parts[-1]) + int(i > 0)
        text = "\f".join(parts) if any(parts) else ""
        if text and num_pages > 1 and len(parts) == 1:
            # A long first page alone can exhaust the budget. Mark its end
            # so readers can distinguish it from a legacy unpaginated index.
            text = text[:limit - 1] + "\f"
        partial = truncated or len(parts) < num_pages or failed > 0
        notes = []
        if not text:
            notes.append("No text found" if ocr else "No selectable text. Try docvault scan --ocr")
        if partial:
            notes.append(f"Partial extraction ({len(parts)}/{num_pages} pages visited)")
        if recognized:
            notes.append(f"Local OCR: {recognized} pages")
        if failed:
            notes.append(f"Failed pages: {failed}")
        return ExtractResult(
            title=title,
            text=text,
            summary=_make_summary(text),
            page_count=num_pages,
            extract_status="metadata_only" if not text else "partial" if partial else "ok",
            extract_note=". ".join(notes),
            structured={"ocr_pages": recognized, "failed_pages": failed},
        )
    except Exception as exc:
        return ExtractResult(
            title=path.stem,
            text="",
            summary="",
            page_count=0,
            extract_status="error",
            extract_note=f"PDF extraction failed: {str(exc)[:120]}",
        )


def _extract_epub(path: Path, limit: int) -> ExtractResult:
    parts: list[str] = []
    total = 0
    with zipfile.ZipFile(path, "r") as zf:
        html_files = sorted(
            n for n in zf.namelist()
            if n.lower().endswith((".xhtml", ".html", ".htm"))
        )
        for hf in html_files[:80]:
            try:
                raw = _decode_bytes(_read_zip_member(zf, hf))
            except ValueError:
                continue
            txt = _clean_text(html.unescape(_HTML_TAG_RE.sub(" ", raw)), limit - total)
            if txt:
                parts.append(txt)
                total += len(txt)
                if total >= limit:
                    break
    text = _clean_text("\n\n".join(parts), limit)
    return ExtractResult(
        title=path.stem,
        text=text,
        summary=_make_summary(text),
        page_count=len(html_files),
        extract_status="ok" if text else "metadata_only",
    )


_DOC_CTRL_RE = re.compile(r"[\x00-\x06\x08\x0e-\x1f]")
_PPT_MASTER_NOISE = (
    "Click to edit Master title style",
    "Click to edit Master text styles",
    "Click to edit Master subtitle styles",
    "Second level\nThird level\nFourth level\nFifth level",
    "单击此处编辑母版标题样式",
    "单击此处编辑母版文本样式",
    "单击此处编辑母版副标题样式",
    "第二级\n第三级\n第四级\n第五级",
)


def _extract_doc_legacy(path: Path, limit: int) -> ExtractResult:
    """Pure-Python legacy OLE2 .doc extractor (MS-DOC Piece Table) with ZIP/HTML sniffing."""
    head = _read_head(path, 16)
    if head.startswith(b"PK\x03\x04"):
        return _extract_docx(path, limit)
    if head.lstrip().startswith((b"<", b"\xef\xbb\xbf<")):
        return _extract_html_file(path, limit)
    if olefile is None or not head.startswith(b"\xd0\xcf\x11\xe0"):
        return ExtractResult(
            title=path.stem,
            extract_status="metadata_only",
            extract_note="Non-standard OLE2 .doc file or olefile not installed; indexed by metadata",
        )
    try:
        with olefile.OleFileIO(str(path)) as ole:
            if not ole.exists("WordDocument"):
                return ExtractResult(
                    title=path.stem,
                    extract_status="metadata_only",
                    extract_note="OLE2 container is missing the WordDocument stream",
                )
            wd = ole.openstream("WordDocument").read()
            if len(wd) < 0x01AA:
                return ExtractResult(title=path.stem, extract_status="metadata_only")
            flags = struct.unpack_from("<H", wd, 0x000A)[0]
            if flags & 0x0100:
                return ExtractResult(
                    title=path.stem,
                    extract_status="metadata_only",
                    extract_note="Legacy .doc file is encrypted; open with your default office app",
                )
            tbl_name = "1Table" if (flags & 0x0200) else "0Table"
            if not ole.exists(tbl_name):
                return ExtractResult(title=path.stem, extract_status="metadata_only")
            tbl = ole.openstream(tbl_name).read()
            fc_clx, lcb_clx = struct.unpack_from("<II", wd, 0x01A2)
            clx = tbl[fc_clx : fc_clx + lcb_clx]
            pos = 0
            while pos < len(clx) and clx[pos] == 0x01:
                if pos + 3 > len(clx):
                    break
                cb = struct.unpack_from("<H", clx, pos + 1)[0]
                pos += 3 + cb
            if pos + 5 > len(clx) or clx[pos] != 0x02:
                return ExtractResult(
                    title=path.stem,
                    extract_status="metadata_only",
                    extract_note="Could not locate a standard MS-DOC Piece Table",
                )
            lcb_pcdt = struct.unpack_from("<I", clx, pos + 1)[0]
            pcdt = clx[pos + 5 : pos + 5 + lcb_pcdt]
            n = (len(pcdt) - 4) // 12
            if n <= 0:
                return ExtractResult(title=path.stem, extract_status="metadata_only")
            cps = [struct.unpack_from("<I", pcdt, i * 4)[0] for i in range(n + 1)]
            pcd_base = (n + 1) * 4
            chunks: list[str] = []
            acc = 0
            for i in range(n):
                cp_len = max(0, cps[i + 1] - cps[i])
                if cp_len == 0:
                    continue
                fc_raw = struct.unpack_from("<I", pcdt, pcd_base + i * 8 + 2)[0]
                compressed = bool(fc_raw & 0x40000000)
                fc = fc_raw & 0x3FFFFFFF
                if compressed:
                    byte_off = fc // 2
                    piece = wd[byte_off : byte_off + cp_len].decode("cp1252", errors="ignore")
                else:
                    piece = wd[fc : fc + cp_len * 2].decode("utf-16-le", errors="ignore")
                chunks.append(piece)
                acc += len(piece)
                if acc >= limit + 4000:
                    break
        raw = "".join(chunks)
        # Strip Word field codes (\x13 ... \x14 display text \x15) and table cell delimiters (\x07)
        raw = re.sub(r"\x13[^\x14\x15]*\x14", "", raw)
        raw = re.sub(r"\x13[^\x15]*\x15", "", raw)
        raw = raw.replace("\x07", " | ").replace("\x0b", "\n").replace("\x0c", "\n").replace("\r", "\n")
        raw = _DOC_CTRL_RE.sub("", raw)
        text = _clean_text(raw, limit)
        title = path.stem
        for ln in text.splitlines()[:5]:
            s = ln.strip(" |*")
            if 2 <= len(s) <= 80:
                title = s
                break
        return ExtractResult(
            title=title,
            text=text,
            summary=_make_summary(text),
            page_count=max(1, len(text) // 1200 + 1),
            extract_status="ok" if text else "metadata_only",
            extract_note="" if text else "Legacy .doc body is empty or contains images only",
        )
    except Exception as exc:
        return ExtractResult(
            title=path.stem,
            extract_status="metadata_only",
            extract_note=f"Legacy .doc fallback: {str(exc)[:80]}",
        )


def _format_xls_cell(cell_val: Any, ctype: int, datemode: int) -> str:
    if ctype == 0 or cell_val == "":
        return ""
    if ctype == 3:  # XL_CELL_DATE
        try:
            dt = xlrd.xldate_as_datetime(cell_val, datemode)
            return dt.strftime("%Y-%m-%d")
        except Exception:
            return str(cell_val)
    if ctype == 2 and isinstance(cell_val, float) and cell_val.is_integer():
        return str(int(cell_val))
    return str(cell_val).strip()


def _extract_xls_legacy(path: Path, limit: int, include_structured: bool = False) -> ExtractResult:
    """Pure-Python legacy .xls extractor via xlrd, with ZIP (.xlsx) and HTML sniffing."""
    head = _read_head(path, 16)
    if head.startswith(b"PK\x03\x04"):
        return _extract_xlsx(path, limit, include_structured=include_structured)
    if head.lstrip().startswith((b"<", b"\xef\xbb\xbf<")):
        return _extract_html_file(path, limit)
    if xlrd is None:
        return ExtractResult(
            title=path.stem,
            extract_status="metadata_only",
            extract_note="xlrd is not installed; cannot parse legacy .xls spreadsheets",
        )
    try:
        wb = xlrd.open_workbook(str(path), on_demand=False)
        sheets_out: list[dict[str, Any]] = []
        text_parts: list[str] = []
        total_chars = 0
        for sh in wb.sheets():
            if not include_structured and total_chars >= limit:
                break
            rows_preview: list[list[str]] = []
            if total_chars < limit:
                header = f"[Sheet: {sh.name}]"
                text_parts.append(header)
                total_chars += len(header) + 1
            for r_idx in range(sh.nrows):
                if total_chars >= limit and (not include_structured or r_idx >= 150):
                    break
                row_vals = [
                    _format_xls_cell(sh.cell_value(r_idx, c_i), sh.cell_type(r_idx, c_i), wb.datemode)
                    for c_i in range(min(sh.ncols, 25))
                ]
                non_empty = [v for v in row_vals if v]
                if include_structured and r_idx < 150 and non_empty:
                    rows_preview.append([v[:200] for v in row_vals])
                if non_empty and total_chars < limit:
                    line = " | ".join(non_empty)
                    text_parts.append(line)
                    total_chars += len(line) + 1
            if include_structured:
                sheets_out.append({"name": sh.name, "rows": rows_preview})
        text = _clean_text("\n".join(text_parts), limit)
        return ExtractResult(
            title=path.stem,
            text=text,
            summary=_make_summary(text),
            page_count=max(1, wb.nsheets),
            extract_status="ok" if text else "partial",
            extract_note="" if text else "Workbook contains no text cells",
            structured={"sheets": sheets_out} if include_structured else {},
        )
    except Exception as exc:
        return ExtractResult(
            title=path.stem,
            extract_status="metadata_only",
            extract_note=f"Legacy .xls fallback: {str(exc)[:80]}",
        )


def _extract_ppt_legacy(path: Path, limit: int, include_structured: bool = False) -> ExtractResult:
    """Pure-Python legacy OLE2 .ppt extractor (PowerPoint Document TLV stream)."""
    head = _read_head(path, 16)
    if head.startswith(b"PK\x03\x04"):
        return _extract_pptx(path, limit, include_structured=include_structured)
    if olefile is None or not head.startswith(b"\xd0\xcf\x11\xe0"):
        return ExtractResult(title=path.stem, extract_status="metadata_only")
    try:
        with olefile.OleFileIO(str(path)) as ole:
            if not ole.exists("PowerPoint Document"):
                return ExtractResult(
                    title=path.stem,
                    extract_status="metadata_only",
                    extract_note="Legacy .ppt is missing PowerPoint Document stream (possibly encrypted)",
                )
            data = ole.openstream("PowerPoint Document").read()

        slides_lines: list[list[str]] = []
        current_slide: list[str] = []

        def _clean_ppt_chunk(raw_s: str) -> list[str]:
            s = raw_s.replace("\x0b", "\n").replace("\r", "\n")
            s = _DOC_CTRL_RE.sub("", s)
            for noise in _PPT_MASTER_NOISE:
                s = s.replace(noise, "")
            out: list[str] = []
            for ln in s.splitlines():
                t = ln.strip()
                if t and t not in ("*", "Second level", "Third level", "Fourth level", "Fifth level", "第二级", "第三级", "第四级", "第五级"):
                    out.append(t)
            return out

        def walk(buf: bytes, start: int, end: int, in_slide: bool = False) -> None:
            nonlocal current_slide
            pos = start
            while pos + 8 <= end:
                ver_inst, rec_type, rec_len = struct.unpack_from("<HHI", buf, pos)
                rec_ver = ver_inst & 0x000F
                body_start = pos + 8
                body_end = min(end, body_start + rec_len)
                if rec_type == 0x03EE:  # Slide container
                    saved = current_slide
                    current_slide = []
                    walk(buf, body_start, body_end, in_slide=True)
                    if current_slide:
                        slides_lines.append(current_slide)
                    current_slide = saved
                elif rec_type == 0x0FA0:  # TextCharsAtom (UTF-16-LE)
                    lines = _clean_ppt_chunk(buf[body_start:body_end].decode("utf-16-le", errors="ignore"))
                    if in_slide:
                        current_slide.extend(lines)
                    elif lines:
                        slides_lines.append(lines)
                elif rec_type == 0x0FA8:  # TextBytesAtom (Latin-1)
                    lines = _clean_ppt_chunk(buf[body_start:body_end].decode("latin-1", errors="ignore"))
                    if in_slide:
                        current_slide.extend(lines)
                    elif lines:
                        slides_lines.append(lines)
                elif rec_ver == 0x0F:
                    walk(buf, body_start, body_end, in_slide=in_slide)
                pos = body_end

        walk(data, 0, len(data))

        text_parts: list[str] = []
        slides_out: list[dict[str, Any]] = []
        for idx, lines in enumerate(slides_lines, start=1):
            dedup = list(dict.fromkeys(lines))
            if not dedup:
                continue
            text_parts.append(f"[Slide {idx}]\n" + "\n".join(dedup))
            if include_structured:
                slides_out.append({"page": idx, "lines": dedup})

        text = _clean_text("\n\n".join(text_parts), limit)
        title = path.stem
        if slides_lines and slides_lines[0]:
            first = slides_lines[0][0]
            if 2 <= len(first) <= 80:
                title = first
        return ExtractResult(
            title=title,
            text=text,
            summary=_make_summary(text),
            page_count=len(slides_lines),
            extract_status="ok" if text else "metadata_only",
            extract_note="" if text else "No text extracted from legacy .ppt (may contain images only)",
            structured={"slides": slides_out} if include_structured else {},
        )
    except Exception as exc:
        return ExtractResult(
            title=path.stem,
            extract_status="metadata_only",
            extract_note=f"Legacy .ppt fallback: {str(exc)[:80]}",
        )


def extract_document(
    path: Path | str,
    *,
    for_preview: bool = False,
    ocr: PageOCR | None = None,
) -> ExtractResult:
    """Safely extract title, text, summary, and optional structured preview by file extension."""
    p = Path(path)
    limit = MAX_PREVIEW_CHARS if for_preview else MAX_INDEX_CHARS
    if not p.is_file():
        return ExtractResult(title=p.stem, extract_status="error", extract_note="File not found")
    try:
        size = p.stat().st_size
    except OSError as exc:
        return ExtractResult(title=p.stem, extract_status="error", extract_note=str(exc))

    ext = p.suffix.lower()
    if size > MAX_EXTRACT_FILE_BYTES:
        return ExtractResult(
            title=p.stem,
            extract_status="metadata_only",
            extract_note=f"Large file ({size // (1024 * 1024)} MB); indexed by filename and path only",
        )

    try:
        if ext in (".md", ".markdown", ".txt", ".log", ".rtf"):
            return _extract_text_file(p, limit, preserve_raw=for_preview)
        if ext in (".html", ".htm"):
            return _extract_html_file(p, limit)
        if ext == ".csv":
            return _extract_csv(p, limit, include_structured=for_preview)
        if ext == ".docx":
            return _extract_docx(p, limit)
        if ext == ".xlsx":
            return _extract_xlsx(p, limit, include_structured=for_preview)
        if ext == ".pptx":
            return _extract_pptx(p, limit, include_structured=for_preview)
        if ext == ".pdf":
            return _extract_pdf(p, limit, file_size=size, ocr=ocr)
        if ext == ".epub":
            return _extract_epub(p, limit)
        if ext == ".doc":
            return _extract_doc_legacy(p, limit)
        if ext == ".xls":
            return _extract_xls_legacy(p, limit, include_structured=for_preview)
        if ext == ".ppt":
            return _extract_ppt_legacy(p, limit, include_structured=for_preview)
    except (zipfile.BadZipFile, OSError, ValueError, csv.Error) as exc:
        return ExtractResult(
            title=p.stem,
            extract_status="error",
            extract_note=f"Extraction failed (file may be corrupted or encrypted): {str(exc)[:100]}",
        )

    return ExtractResult(title=p.stem, extract_status="metadata_only")
