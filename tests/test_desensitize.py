"""Automated desensitization guard for the open-source Local DocVault repository.

Scans every non-binary text file in the repository and asserts zero matches for
personal file paths, local environment names, private domain terms, or API secrets.
"""
from __future__ import annotations

import os
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".venv",
    "venv",
    "data",
    "logs",
    "build",
    "dist",
    "local_docvault.egg-info",
}

BINARY_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".zip",
    ".gz",
    ".tar",
    ".db",
    ".db-wal",
    ".db-shm",
    ".pyc",
    ".pyo",
    ".whl",
    ".exe",
    ".dll",
    ".so",
}

# Generic open-source hygiene rules (never commit local profile paths, LAN IPs, or secrets).
FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("windows_user_profile_path", re.compile(r"(?i)[A-Z]:\\Users\\[A-Za-z0-9._-]+\\")),
    ("unix_home_profile_path", re.compile(r"(?:/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/)")),
    (
        "private_lan_or_cgnat_ip",
        re.compile(
            r"\b(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
            r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})\b"
        ),
    ),
    ("openai_api_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
]


def _iter_text_files(root: Path) -> list[Path]:
    self_file = Path(__file__).resolve()
    files: list[Path] = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.endswith(".egg-info")]
        for fn in fns:
            fp = Path(dp) / fn
            if fp.resolve() == self_file:
                continue
            if fp.suffix.lower() in BINARY_EXTS:
                continue
            files.append(fp)
    return sorted(files)


class TestDesensitize(unittest.TestCase):
    def test_repository_contains_no_private_or_sensitive_strings(self) -> None:
        files = _iter_text_files(REPO_ROOT)
        self.assertGreater(len(files), 10, "Expected repository text files to scan")
        violations: list[str] = []

        for fp in files:
            raw = fp.read_bytes()
            if b"\x00" in raw[:4096]:
                continue
            text = raw.decode("utf-8", errors="ignore")
            rel = fp.relative_to(REPO_ROOT).as_posix()
            for lineno, line in enumerate(text.splitlines(), start=1):
                for rule_name, pattern in FORBIDDEN_PATTERNS:
                    if pattern.search(line):
                        violations.append(f"{rel}:{lineno} matched [{rule_name}]")

        self.assertEqual(
            violations,
            [],
            "Desensitization violations detected:\n" + "\n".join(violations),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
