"""Adapter that drives the ``homr`` CLI as a subprocess.

homr is AGPL-3.0 (its code *and* its weights), so it is only ever invoked as an
external tool -- never imported or linked.  See FIELD_MANUAL.md section 6.

CLI shape (from homr/homr/main.py): ``homer <image>`` writes ``<stem>.musicxml``
next to the input.  We copy the source into a temp dir so the caller's tree is
never touched.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from ._exec import locate_tool, run
from .base import (
    BackendError,
    BackendUnavailable,
    Capabilities,
    RecognitionBackend,
    RecognizeRequest,
    RecognizeResult,
)
from .registry import register
from ..storage import atomic_text


def _failure_tail(proc) -> str:
    """Tails of both streams, so a traceback is not hidden behind stderr noise."""
    err = (proc.stderr or "").strip()[-1200:]
    out = (proc.stdout or "").strip()[-400:]
    return "\n".join(part for part in (err, out) if part)


@register
class HomrBackend(RecognitionBackend):
    capabilities = Capabilities(
        name="homr",
        license="AGPL-3.0",
        accepts=("pdf", "png", "jpg", "jpeg"),
        multipage=True,
        camera_tolerant=True,
        requires=("homr",),
        notes="ViT/TrOMR transformer OMR; camera tolerant; MusicXML 4.0 out.",
    )

    @classmethod
    def _binary(cls) -> str | None:
        explicit = os.environ.get("HOMR_BIN")
        if explicit:
            return explicit if Path(explicit).exists() else shutil.which(explicit)
        return locate_tool("homr", "homer")

    @classmethod
    def is_available(cls) -> bool:
        return cls._binary() is not None

    def recognize(self, request: RecognizeRequest) -> RecognizeResult:
        binary = self._binary()
        if binary is None:
            raise BackendUnavailable("homr CLI not found; install homr (AGPL) or set HOMR_BIN")
        source = Path(request.source)
        if not source.is_file():
            raise BackendError(f"source not found: {source}")

        warnings: list[str] = []
        with tempfile.TemporaryDirectory(prefix="scorehalo-homr-") as tmp:
            work = Path(tmp) / source.name
            shutil.copy2(source, work)

            cmd = [binary, str(work)]
            if request.options.get("cache"):
                cmd.append("--cache")
            log_dir = request.options.get("log_dir")

            def save_logs(captured):
                if log_dir is None:
                    return
                prefix = f"page-{request.page:03d}" if request.page is not None else "recognition"
                for stream in ("stdout", "stderr"):
                    text = getattr(captured, stream, None) or ""
                    if isinstance(text, bytes):
                        text = text.decode("utf-8", errors="replace")
                    try:
                        atomic_text(
                            Path(log_dir) / f"{prefix}.homr.{stream}.log", text
                        )
                    except OSError as exc:
                        warnings.append(f"could not save homr {stream} log: {exc}")

            try:
                proc = run(cmd, engine=self.name)
            except BackendError as exc:
                if isinstance(exc.__cause__, subprocess.TimeoutExpired):
                    save_logs(exc.__cause__)
                raise

            save_logs(proc)

            output = work.with_suffix(".musicxml")
            if proc.returncode != 0 or not output.is_file():
                tail = _failure_tail(proc)
                raise BackendError(f"homr failed (rc={proc.returncode}): {tail}")
            if proc.stderr and proc.stderr.strip():
                warnings.append(proc.stderr.strip()[-500:])
            try:
                musicxml = output.read_text(encoding="utf-8")
            except UnicodeDecodeError as exc:
                raise BackendError(f"unreadable homr output {output.name}: {exc}") from exc

        return RecognizeResult(
            musicxml=musicxml,
            backend=self.name,
            source=str(source),
            warnings=warnings,
            meta={"page": request.page, "dpi": request.dpi},
        )
