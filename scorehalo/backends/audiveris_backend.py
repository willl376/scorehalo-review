"""Adapter that drives the Audiveris CLI as a subprocess.

Audiveris is a Java (AGPL-3.0) OMR engine with a very different, classic,
step-based pipeline: binarize -> grid (staff lines/barlines) -> headers -> beams
-> heads -> stems -> measures -> chords -> curves -> symbols -> rhythms -> page.
It is strong on clean printed scans and fragile on pages with graphics/photos.

Invoked strictly as an external tool -- we never link or embed its code.

CLI shape: ``Audiveris -batch -export -output <dir> <image-or-pdf>`` writes a
compressed MusicXML ``<stem>.mxl`` (a zip) plus a ``<stem>.omr`` book file into
``<dir>``.  When Audiveris splits a page into movements it writes
``<stem>.mvt1.mxl``, ``<stem>.mvt2.mxl`` ... instead; this adapter reads them
all and joins them in order.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from ._exec import run
from .base import (
    BackendError,
    BackendUnavailable,
    Capabilities,
    RecognitionBackend,
    RecognizeRequest,
    RecognizeResult,
)
from .registry import register


def _read_mxl(path: Path) -> str:
    """Extract the MusicXML document from a compressed MusicXML (``.mxl``) file."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        root_name: str | None = None
        if "META-INF/container.xml" in names:
            container = ET.fromstring(archive.read("META-INF/container.xml"))
            for element in container.iter():
                if element.tag.rsplit("}", 1)[-1] == "rootfile" and element.get("full-path"):
                    root_name = element.get("full-path")
                    break
        if root_name is None or root_name not in names:
            candidates = [
                n for n in names if n.endswith(".xml") and not n.startswith("META-INF")
            ]
            if not candidates:
                raise BackendError("no MusicXML document found inside .mxl")
            root_name = candidates[0]
        return archive.read(root_name).decode("utf-8")


def _movement_key(path: Path) -> tuple[int, str]:
    match = re.search(r"\.mvt(\d+)$", path.stem)
    return (int(match.group(1)) if match else 0, path.name)


def _find_outputs(outdir: Path, stem: str) -> list[Path]:
    """All .mxl files Audiveris wrote for ``stem`` (one per movement), in order."""
    pattern = re.compile(re.escape(stem) + r"(\.mvt\d+)?")
    found = (p for p in Path(outdir).rglob("*.mxl") if pattern.fullmatch(p.stem))
    return sorted(found, key=_movement_key)


def _load(path: Path) -> str:
    try:
        return _read_mxl(path)
    except (zipfile.BadZipFile, ET.ParseError, UnicodeDecodeError) as exc:
        raise BackendError(f"unreadable Audiveris output {path.name}: {exc}") from exc


def _combine(paths: list[Path]) -> tuple[str, list[str]]:
    documents = [_load(p) for p in paths]
    if len(documents) == 1:
        return documents[0], []
    from ..join import join_musicxml

    try:
        joined = join_musicxml(documents, new_page=False)
    except ValueError as exc:
        raise BackendError(f"could not join {len(documents)} Audiveris movements: {exc}") from exc
    warnings = [f"Audiveris split the page into {len(documents)} movements; joined in reading order"]
    counts = [len(ET.fromstring(d).findall("part")) for d in documents]
    if len(set(counts)) > 1:
        warnings.append(
            f"movements have differing part counts {counts}; missing parts padded with empty bars"
        )
    return joined, warnings


def _version_key(path: str) -> tuple[int, ...]:
    """Order install dirs numerically, so app-5.9 sorts before app-5.10."""
    return tuple(int(n) for n in re.findall(r"\d+", Path(path).parents[1].name))


def _java_env(base) -> dict[str, str]:
    """Copy ``base`` and force headless Java without clobbering an existing JAVA_OPTS."""
    env = dict(base)
    opts = env.get("JAVA_OPTS", "")
    if "-Djava.awt.headless" not in opts:
        env["JAVA_OPTS"] = f"{opts} -Djava.awt.headless=true".strip()
    return env


@register
class AudiverisBackend(RecognitionBackend):
    capabilities = Capabilities(
        name="audiveris",
        license="AGPL-3.0",
        accepts=("pdf", "png", "jpg", "jpeg", "tif", "tiff"),
        multipage=True,
        camera_tolerant=False,
        requires=("audiveris",),
        notes="Classic Java step pipeline; strong on clean scans, weak on graphics/photos.",
    )

    @classmethod
    def _binary(cls) -> str | None:
        explicit = os.environ.get("AUDIVERIS_BIN")
        if explicit:
            return explicit if Path(explicit).exists() else shutil.which(explicit)
        found = shutil.which("audiveris") or shutil.which("Audiveris")
        if found:
            return found
        patterns = (
            str(Path.home() / "local/audiveris/app-*/bin/Audiveris"),
            str(Path.home() / "src/audiveris/app/build/install/app/bin/Audiveris"),
        )
        for pattern in patterns:
            matches = sorted(glob.glob(pattern), key=_version_key)
            if matches:
                return matches[-1]
        return None

    @classmethod
    def is_available(cls) -> bool:
        return cls._binary() is not None

    def recognize(self, request: RecognizeRequest) -> RecognizeResult:
        binary = self._binary()
        if binary is None:
            raise BackendUnavailable(
                "Audiveris launcher not found; install it or set AUDIVERIS_BIN"
            )
        source = Path(request.source)
        if not source.is_file():
            raise BackendError(f"source not found: {source}")

        env = dict(os.environ)
        # NOTE (Big Pickle, 2026-11-03): JAVA_TOOL_OPTIONS makes the Gradle
        # start script's Java-version probe read "Picked up JAVA_TOOL_OPTIONS:"
        # as the version string and abort ("[: Picked: unexpected operator").
        # The launcher documents JAVA_OPTS for extra JVM options, so use that.
        env = _java_env(env)

        with tempfile.TemporaryDirectory(prefix="scorehalo-audiveris-") as tmp:
            outdir = Path(tmp)
            work = outdir / source.name
            shutil.copy2(source, work)

            cmd = [binary, "-batch", "-export", "-output", str(outdir), str(work)]
            proc = run(cmd, engine=self.name, env=env)

            mxls = _find_outputs(outdir, work.stem)
            if proc.returncode != 0 or not mxls:
                tail = (proc.stderr or proc.stdout or "").strip()[-2000:]
                raise BackendError(f"Audiveris failed (rc={proc.returncode}): {tail}")
            musicxml, warnings = _combine(mxls)

        return RecognizeResult(
            musicxml=musicxml,
            backend=self.name,
            source=str(source),
            warnings=warnings,
            meta={"page": request.page, "dpi": request.dpi, "format": "mxl->musicxml"},
        )
