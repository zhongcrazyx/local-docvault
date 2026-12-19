"""Optional local OCR. Page pixels travel over pipes only."""
from __future__ import annotations

import re
import shutil
import subprocess
import time
from pathlib import Path

from .extractor import pypdf


class OcrUnavailable(ValueError):
    pass


class LocalOCR:
    def __init__(self, language: str):
        if not re.fullmatch(r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*", language):
            raise OcrUnavailable("Use Tesseract language codes, e.g. eng or chi_sim+eng")
        self.language = language
        self.renderer = shutil.which("pdftoppm")
        self.engine = shutil.which("tesseract")
        if not (pypdf and self.renderer and self.engine):
            raise OcrUnavailable("OCR requires pypdf, Poppler (pdftoppm) and Tesseract on PATH")
        try:
            languages = self._run([self.engine, "--list-langs"], 5).decode("utf-8", "replace")
            self._run([self.renderer, "-v"], 5)
        except (OSError, subprocess.SubprocessError) as exc:
            raise OcrUnavailable("Cannot start local OCR tools") from exc
        if not set(language.split("+")).issubset(languages.splitlines()):
            raise OcrUnavailable(f"Install the requested Tesseract language data: {language}")

    @staticmethod
    def _run(args: list[str], timeout: float, data: bytes = b"") -> bytes:
        return subprocess.run(
            args, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout, check=True,
        ).stdout

    def __call__(self, path: Path, page: int, deadline: float) -> str:
        def budget() -> float:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            return min(10, left)

        n = str(page)
        try:
            image = self._run([
                self.renderer, "-f", n, "-l", n, "-singlefile", "-scale-to", "2200",
                "-gray", str(path.absolute()),
            ], budget())
            text = self._run([
                self.engine, "stdin", "stdout", "-l", self.language,
            ], budget(), image)
        except (OSError, subprocess.SubprocessError) as exc:
            raise OSError("Local OCR failed or timed out") from exc
        return text.decode("utf-8", "replace")
