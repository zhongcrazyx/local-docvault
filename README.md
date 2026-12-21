# Local DocVault

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](pyproject.toml)
[![Zero-Build UI](https://img.shields.io/badge/Web%20UI-Zero--Build%20Vanilla%20JS-b83b28.svg)](docvault/web/index.html)
[![CI](https://github.com/zhongcrazyx/local-docvault/actions/workflows/ci.yml/badge.svg)](https://github.com/zhongcrazyx/local-docvault/actions/workflows/ci.yml)

**Privacy-first, zero-copy local full-text document vault & reader powered by SQLite FTS5.**

[English](README.md) · [简体中文](README.zh-CN.md)

<p align="center">
  <img src="docs/screenshots/light-mode.png" alt="Local DocVault — Light Paper Theme" width="49%" />
  <img src="docs/screenshots/dark-mode.png" alt="Local DocVault — Dark Ink Theme with FTS5 Search" width="49%" />
</p>
<p align="center">
  <em>Zero-build three-pane reader: Warm Paper (light) &amp; Ink Stone (dark) themes with live SQLite FTS5 highlighting and EN/中文 UI switching.</em>
</p>

---

## Why Local DocVault?

Most knowledge tools ask you to import, duplicate, or upload your PDFs, Word docs, spreadsheets, slide decks, and Markdown notes into a proprietary folder or cloud server.

**Local DocVault takes the opposite approach:**

- **Read-Only In-Place Indexing**: Point DocVault at your existing folders. Original files are never moved, renamed, or modified.
- **Zero External Services**: No Elasticsearch, no Docker, no cloud sync, no Node.js build chain — just Python + SQLite WAL + FTS5.
- **Fast Multilingual Search (English + CJK)**: Combines SQLite FTS5 `trigram` indexing with escaped `LIKE` fallback for 1–2 character terms and BM25 ranking.
- **Calm, Zero-Build Three-Pane Reader**: Warm paper (light) & dark ink-stone themes, instant EN/中文 UI switching, embedded PDF viewer, multi-sheet Excel tables, PPT slide cards, and rendered Markdown.

---

## Key Features

- **Multi-Format Extraction Engine (`docvault/extractor.py`)**:
  - Stdlib-only parsers for **Markdown, TXT, LOG, RTF, CSV, DOCX, XLSX, PPTX, EPUB**, and **HTML** (optional BeautifulSoup).
  - Optional **PDF** extraction (`pypdf`) with size caps (15 MB) and per-file timeout protection, plus native inline browser PDF viewing.
  - Pure-Python **Legacy Office** support for OLE2 `.doc` (MS-DOC Piece Table), `.xls` (`xlrd`), and `.ppt` (PowerPoint TLV stream) with ZIP/HTML header sniffing.
  - Built-in **32 MB per-entry zip-bomb guard**, bounded byte reads, and resilient UTF-8 / GB18030 / GBK / UTF-16 decoding.
- **Production-Hardened SQLite WAL Engine (`docvault/db.py`)**:
  - Incremental scanning reads document bodies **only** for new or modified files.
  - **Offline Mount Protection**: Temporarily unplugged drives or unreadable mounts preserve existing FTS5 records and manual tags instead of wiping them.
  - **Concurrent Write Isolation**: CPU-heavy extraction runs outside the write lock; database commits happen in small `BEGIN IMMEDIATE` batches.
  - **Online WAL Snapshots**: Uses SQLite's native `.backup()` API to capture uncheckpointed WAL transactions before bulk AI imports.
- **Configurable Rule Classifier**: 8 general-purpose default categories (`work`, `research`, `notes`, `finance`, `guides`, `reference`, `personal`, `uncategorized`) customizable via `DATA_DIR/categories.json`.
- **Cross-Platform Native Open**: Open documents in their default desktop app or reveal them in Explorer (Windows), Finder (macOS), or `xdg-open` (Linux).
- **Optional AI Semantic Tagging**: Offline batch export/import (`PROMPT.md` + `batch_XXX.json`) or direct OpenAI-compatible API calls, with per-mount `ai_exclude: true` privacy locks.

---

## Architecture

```mermaid
flowchart LR
    Folders["Local Folders (Read-Only Mounts)"] --> Scanner["Incremental Scanner & Background Indexer"]
    Scanner --> Extractor["Multi-Format Extractor (Office / PDF / MD / CSV / HTML / EPUB)"]
    Scanner --> Classifier["Configurable Rule Classifier"]
    Extractor --> DB[("SQLite WAL + FTS5 Trigram")]
    Classifier --> DB
    DB --> CLI["CLI (search / scan / doctor / mount)"]
    DB --> API["FastAPI Local Server (127.0.0.1)"]
    API --> UI["Zero-Build Web Reader (EN / 中文 · Light / Dark)"]
    DB -. "Optional (skips ai_exclude mounts)" .-> AI["AI Batch Export / OpenAI-Compatible API"]
    AI -. "Online WAL Backup + Atomic Import" .-> DB
```

---

## 10-Second Quickstart

```bash
# 1. Clone and install (includes PDF, legacy Office, and HTML extractors)
git clone https://github.com/zhongcrazyx/local-docvault.git
cd local-docvault
pip install -e ".[all]"

# 2. Mount the bundled multilingual sample docs and build the index
docvault init-demo

# 3. Try instant CLI search (English or Chinese)
docvault search "trigram"
docvault search "全文检索"

# 4. Launch the local web reader at http://127.0.0.1:8190
docvault serve
```

You can also run `docvault init-demo --serve` to index the sample docs and start the web UI in a single command.

Prefer a packaged install? Download the wheel from [GitHub Releases](https://github.com/zhongcrazyx/local-docvault/releases/latest) and run `python -m pip install "local_docvault-0.4.0-py3-none-any.whl[all]"` in the download directory. The wheel includes all five sample files and the web reader.

### Find a document again

1. Press `/` to focus search. Try `trigram` in the demo library. Use the calendar button to filter by the file's modification date. Both endpoints include the full day in the server's local time zone. Leave either field blank for an open range.
2. Click the bookmark button and name the search. The sidebar entry restores the query, filters and sort order on page one using the current index. Names and filters are stored in the library's local SQLite database. The × button removes the preset and keeps your documents.
3. Click a result, then press `j` for the next document or `k` for the previous one, even across pages. Shortcuts pause when you type or open a dialog. Hover over the relative path in the reader to see the full path.

The CLI accepts the same date range. Pages start at 1 and `--limit` accepts 1–100 results. Each query can contain up to 1,024 characters and 64 distinct whitespace-separated terms.

```bash
docvault search "report" --modified-from 2026-01-01 --modified-to 2026-03-31 --limit 20 --page 2 --json
```

---

## Find a passage in a PDF

Install `.[pdf]` or `.[all]` from the checkout. For a library indexed before 0.3, run `docvault scan --force` once to add page boundaries. Original PDFs stay untouched. `docvault search "budget" --fmt pdf --json` returns one result per document. `matchPages` contains the one-based pages matching any query term in the indexed body. A match only in the filename or other metadata has no page number.

Open a result to jump to its first matching page. Pick another hit or **All pages** in the reader. If the browser ignores `#page=`, switch to **Extracted Text** to read the selected page.

### Optional local OCR

For image-only pages, install Poppler (`pdftoppm`) and Tesseract with your language files on the local machine. Put both executables on a trusted `PATH`. Check languages with `tesseract --list-langs`.

```bash
docvault scan --ocr                       # English
docvault scan --ocr --ocr-lang chi_sim+eng
```

Only these explicit scans run OCR. They revisit all eligible PDFs, keeping selectable text and sending blank pages to Tesseract through a local pipe. No downloads, image files or external API calls are needed during scanning. Missing tools or languages stop the command before indexing. Check `ocr_pages`, `failed_pages` and the extraction note for partial results. Limits per PDF are 15 MB, 80 pages and 40,000 indexed characters. OCR mode checks a 60-second budget between pages and caps each subprocess at 10 seconds.

OCR text is searchable like other indexed content. Incremental scans keep it until the PDF changes. A regular forced scan replaces it with selectable text only. Rerun `scan --ocr` after changes.

### Optional read-only MCP search

Install `python -m pip install ".[mcp]"` from the checkout and run `docvault scan` first. Give a trusted MCP client a stdio server entry like this, using the **same absolute data directory** as your CLI. Use the full executable path if needed.

```json
{
  "mcpServers": {
    "docvault": {
      "command": "docvault",
      "args": ["mcp"],
      "env": {"DOCVAULT_DATA_DIR": "/path/to/vault-data"}
    }
  }
}
```

The client starts and stops the process. It opens no port. Three read-only tools are exposed:

- `search(query, limit=5)`: Keyword search returning 1–20 results with `id`, `title`, `filename`, `fmtGroup`, `snippet`, `matchPages`, and a local reader `webHash` (`#doc=<id>&page=<p>&q=...`).
- `read_excerpt(doc_id, page=None, offset=0, max_chars=4000)`: Bounded read of indexed text (full document or a 1-based PDF page, up to 16,000 chars) with `webHash`.
- `list_facets(query="", category="", fmt="", modified_from="", modified_to="")`: Read-only counts by category, format, and local month for aggregation without dumping document bodies.

Each call checks current mount IDs and resolved paths, skipping missing files, disabled mounts and folders marked `--ai-exclude`. Returned text may reveal private content and the client may forward it to a model. Treat document text as untrusted. Opening `#doc=<id>&page=<p>&q=...` in the local web reader jumps directly to the matching document and page. To disconnect, remove the entry and close its session.

## CLI Reference

Pure CLI commands (`scan`, `search`, `doctor`, `mount`, `init-demo`, `ai-export`, `ai-import`) lazy-load `uvicorn`/`fastapi` so they remain fast and lightweight even without starting the web server.

| Command | Description |
| :--- | :--- |
| `docvault init-demo [--serve]` | Mount bundled `examples/sample-docs/` and run initial scan |
| `docvault serve [--host 127.0.0.1] [--port 8190] [--no-bg]` | Start the local FastAPI web reader & background indexer |
| `docvault mount list [--json]` | List all configured read-only folder mounts |
| `docvault mount add <path> [--name NAME] [--ai-exclude] [--scan]` | Mount a local folder (strictly read-only) |
| `docvault mount remove <mount_id>` | Remove a mount from config (never touches files on disk) |
| `docvault scan [--force] [--ocr] [--ocr-lang eng]` | Incrementally scan enabled mounts (`--force` re-extracts all) |
| `docvault mcp` | Offer read-only search over stdio with the optional `mcp` extra |
| `docvault search [query] [--category ID] [--fmt FMT] [--tag TAG] [--starred] [--json]` | Instant full-text CLI search |
| `docvault doctor [--json]` | Run SQLite `PRAGMA quick_check`, FTS5 sync check, and mount audit |
| `docvault backfill-legacy [--force]` | Re-extract text for legacy `.doc` / `.xls` / `.ppt` files |
| `docvault ai-export [--scope all\|unsorted] [--batch-size 40]` | Export prioritized JSON batches + `PROMPT.md` |
| `docvault ai-import [--results-dir DIR] [--dry-run] [--min-confidence 0.4]` | Validate, backup DB, and import AI classification results |
| `docvault ai-classify [--check-config] [--model MODEL] [--limit-batches N]` | Run batch classification against an OpenAI-compatible API |

---

## Configuration

### Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `DOCVAULT_DATA_DIR` | `./data` | Directory for `docvault.db`, `mounts.json`, `categories.json`, backups, and logs |
| `DOCVAULT_HOST` | `127.0.0.1` | Bind host for `docvault serve` |
| `DOCVAULT_PORT` | `8190` | Bind port for `docvault serve` |
| `OPENAI_API_KEY` | *(unset)* | Optional API key for `docvault ai-classify` (or configure `api_key_file`) |

### Custom Categories (`DATA_DIR/categories.json`)

Override or extend the 8 default categories by creating `categories.json` inside your `DOCVAULT_DATA_DIR`:

```json
[
  {
    "id": "architecture",
    "name": "Architecture & RFCs",
    "desc": "Design documents, ADRs, and RFC specs",
    "keywords": ["adr", "rfc", "architecture", "system-design"]
  },
  {
    "id": "work",
    "name": "Engineering Work",
    "keywords": ["work", "roadmap", "sprint", "jira"]
  }
]
```

Custom entries are merged with defaults, and `uncategorized` is automatically preserved as the fallback.

---

## Security Model

Local DocVault is built to safely index untrusted local archives without exposing your filesystem or browser session:

1. **Loopback Binding by Default**: Binds to `127.0.0.1` only.
2. **Strict Mount Boundary Enforcement**: Every file preview, raw download, and OS open request validates `os.path.realpath()` + `os.path.commonpath()` against currently **enabled** mounts — blocking directory traversal (`..`), symlinks escaping mounts, disabled mounts, and sibling-prefix bypasses (`/docs` vs `/docs2`).
3. **CSRF Protection on Mutating Endpoints**: All `POST` / `PATCH` / `DELETE` endpoints verify localhost `Host` / `Origin` headers plus the custom `X-DocVault-Request: 1` header.
4. **XSS-Safe Raw & Markdown Rendering**:
   - Raw downloads force `Content-Disposition: attachment`, `application/octet-stream`, `X-Content-Type-Options: nosniff`, and `Content-Security-Policy: default-src 'none'; sandbox` for all non-PDF files (including HTML/SVG).
   - Embedded PDFs are served with a strict CSP (`default-src 'none'; object-src 'self'; frame-ancestors 'self'`).
   - Rendered Markdown passes through a strict frontend DOM sanitizer (`Element.setHTML()` when supported, or whitelist `DOMParser` node reconstruction).

See [SECURITY.md](SECURITY.md) for reporting vulnerabilities.

---

## Optional AI Classification

AI features are **100% opt-in**. DocVault never sends any data to external APIs unless you explicitly run `ai-classify` or manually share exported batches.

- **Per-Mount Privacy Lock**: Mark sensitive folders with `--ai-exclude` (or toggle **AI Excluded** in the Mount Manager UI). Those documents are automatically omitted from `ai-export` and `ai-classify`.
- **Offline Batch Workflow**: Run `docvault ai-export`, process `batches/batch_XXX.json` with any local LLM or chat assistant using the generated `PROMPT.md`, save outputs to `results/`, and run `docvault ai-import`.
- **Direct OpenAI-Compatible API**: Configure `DATA_DIR/ai_config.json` (works with OpenAI, Ollama, vLLM, OpenRouter, LiteLLM, or any `/v1/chat/completions` provider):

```json
{
  "provider": "openai-compatible",
  "base_url": "https://api.openai.com/v1",
  "model": "gpt-4o-mini",
  "api_key_env": "OPENAI_API_KEY",
  "api_key_file": "",
  "batch_size": 30,
  "concurrency": 2
}
```

---

## Tech Stack & Zero-Build UI

- **Backend**: Python 3.10+, FastAPI, Uvicorn, Pydantic v2, Python-Markdown, SQLite3 (WAL + FTS5 trigram)
- **Optional Extractors**: `pypdf`, `olefile`, `xlrd`, `beautifulsoup4`
- **Frontend**: Pure HTML5 + CSS3 (`light-dark()`, responsive 3-pane grid) + Vanilla ES6 JS (~0 KB framework overhead, no webpack/npm required)

---

## Roadmap

- [x] Saved search presets and date-range filters
- [x] Local OCR for scanned PDFs and navigation to matching pages
- [x] Optional read-only MCP search over stdio
- [x] Keyboard navigation (`j`/`k`) across document list and reader

---

## License

MIT License © 2026 [zhongcrazyx](https://github.com/zhongcrazyx). See [LICENSE](LICENSE).
