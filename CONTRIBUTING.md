# Contributing to Local DocVault

Thank you for your interest in contributing to **Local DocVault**!

## Development Setup

```bash
git clone https://github.com/zhongcrazyx/local-docvault.git
cd local-docvault
python -m venv .venv
# Activate your virtualenv, then install editable with dev dependencies:
pip install -e ".[dev]"
```

## Running Tests

Run the full unit and desensitization test suite before opening a pull request:

```bash
python -X utf8 -m unittest discover -s tests -v
```

All tests must pass on both Linux and Windows with zero skipped security checks (other than OS-specific path tests).

## Design Principles

1. **Read-Only First**: Local DocVault must never modify, move, or delete user files in mounted folders.
2. **Zero-Build Web UI**: Keep `docvault/web/` free of bundlers, transpilers, and external CDN dependencies so it runs offline out of the box.
3. **Security & Privacy Guardrails**:
   - Keep default server binding on `127.0.0.1`.
   - Maintain `realpath` + `commonpath` mount containment checks on every file-access endpoint.
   - Maintain `X-DocVault-Request` and `Host`/`Origin` CSRF checks on every mutating endpoint.
   - Sanitize all untrusted HTML before DOM injection.
4. **Cross-Platform Hygiene**: Avoid OS-specific assumptions in paths, file openers, and tests.

## Submitting Pull Requests

- Keep PRs focused on a single feature or bug fix.
- Add or update unit tests in `tests/test_docvault.py` covering new behavior.
- Ensure `tests/test_desensitize.py` passes cleanly (no personal paths, private tokens, or secrets).
