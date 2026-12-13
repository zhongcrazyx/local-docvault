# Q1 Engineering Roadmap

> Status: Active · Owner: Platform Team · Target Release: v0.2

## Objectives

1. **Zero-Copy Local Indexing**: Scan 10,000+ local documents incrementally without modifying or duplicating source files.
2. **Sub-50ms Full-Text Search**: Combine SQLite FTS5 trigram indexing with escaped `LIKE` fallback for short CJK and ASCII terms.
3. **Cross-Platform Desktop Integration**: One-click open and folder reveal on Windows, macOS, and Linux.

## Milestones

| Milestone | Scope | Status |
| :--- | :--- | :--- |
| M1 | Core extractors (Markdown, Office, PDF, HTML, CSV) | Complete |
| M2 | SQLite WAL + FTS5 incremental scanner | Complete |
| M3 | Zero-build three-pane reader UI with EN/ZH i18n | Complete |
| M4 | Optional OpenAI-compatible semantic tagging | Complete |

## Sample CLI Usage

```bash
docvault init-demo
docvault search "trigram"
docvault serve
```
