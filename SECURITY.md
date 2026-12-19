# Security Policy

## Supported Versions

Local DocVault is currently in pre-1.0 development. Security fixes are applied to the `main` branch and released in the next patch version.

## Security Design Overview

Local DocVault indexes local user documents (which may originate from untrusted downloads) and exposes a local-only HTTP UI. Key defenses include:

- **Loopback-only default**: `127.0.0.1` binding prevents accidental LAN exposure unless explicitly overridden.
- **Mount Containment**: File preview, raw download, and desktop open endpoints resolve symlinks with `os.path.realpath()` and enforce `os.path.commonpath()` against enabled mounts.
- **CSRF Mitigation**: Mutating API routes validate `Host` and `Origin` against localhost and require the custom `X-DocVault-Request: 1` header.
- **XSS Mitigation**:
  - Non-PDF raw downloads force `Content-Disposition: attachment`, `application/octet-stream`, `X-Content-Type-Options: nosniff`, and `Content-Security-Policy: default-src 'none'; sandbox`.
  - Markdown HTML rendering is sanitized client-side via `safeSetHTML()`.
- **Extractor Resource Bounds**: 50 MB max file extraction, 15 MB max PDF text extraction with timeout, 32 MB max ZIP entry decompression limit to mitigate zip bombs.
- **AI Privacy Controls**: Optional AI features are strictly opt-in and respect per-mount `ai_exclude: true` settings.

The optional stdio MCP search exposes filenames, titles and snippets to the launching client. Use trusted clients and mark sensitive mounts with `--ai-exclude`. The optional `scan --ocr` runs local Poppler and Tesseract executables from `PATH`. Use trusted, updated binaries and protect the data directory like the source documents.

## Reporting a Vulnerability

If you discover a security vulnerability (such as path traversal, CSRF bypass, XSS, or denial-of-service in an extractor):

1. **Do not** open a public GitHub issue with exploit details.
2. Report it privately via GitHub Security Advisories on the repository (`Security` tab -> `Report a vulnerability`).
3. Include a minimal reproduction script or sample file and the affected version/OS.

We aim to acknowledge reports within 72 hours and provide a fix promptly.
