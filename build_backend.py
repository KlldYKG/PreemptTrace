"""Tiny local PEP 517/660 backend using only the Python standard library.

It exists so PreemptTrace can be installed in an offline Python environment
without first downloading setuptools or another build backend.
"""

from __future__ import annotations

import base64
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
NAME = "preempttrace"
VERSION = "1.0.0"
DIST_INFO = f"{NAME}-{VERSION}.dist-info"
WHEEL_NAME = f"{NAME}-{VERSION}-py3-none-any.whl"


def _metadata() -> bytes:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    text = (
        "Metadata-Version: 2.1\n"
        "Name: preempttrace\n"
        f"Version: {VERSION}\n"
        "Summary: Deterministic temporal contract checks and schedule-only replay for streaming agents\n"
        "Requires-Python: >=3.11\n"
        "License: MIT\n"
        "Project-URL: Homepage, https://github.com/KlldYKG/PreemptTrace\n"
        "Project-URL: Repository, https://github.com/KlldYKG/PreemptTrace\n"
        "Project-URL: Changelog, https://github.com/KlldYKG/PreemptTrace/blob/main/CHANGELOG.md\n"
        "Description-Content-Type: text/markdown\n"
        "\n"
        + readme
    )
    return text.encode("utf-8")


def _dist_info_files() -> dict[str, bytes]:
    return {
        f"{DIST_INFO}/METADATA": _metadata(),
        f"{DIST_INFO}/WHEEL": (
            b"Wheel-Version: 1.0\n"
            b"Generator: preempttrace-local-backend\n"
            b"Root-Is-Purelib: true\n"
            b"Tag: py3-none-any\n"
        ),
        f"{DIST_INFO}/entry_points.txt": (
            b"[console_scripts]\n"
            b"preempttrace = preempttrace.cli:entrypoint\n"
        ),
        f"{DIST_INFO}/top_level.txt": b"preempttrace\n",
        f"{DIST_INFO}/LICENSE": (ROOT / "LICENSE").read_bytes(),
    }


def _record(files: dict[str, bytes]) -> bytes:
    lines: list[str] = []
    for name in sorted(files):
        digest = hashlib.sha256(files[name]).digest()
        encoded = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        lines.append(f"{name},sha256={encoded},{len(files[name])}")
    lines.append(f"{DIST_INFO}/RECORD,,")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _build(wheel_directory: str, editable: bool) -> str:
    files = _dist_info_files()
    if editable:
        files[f"_{NAME}_editable.pth"] = (str(SRC) + "\n").encode("utf-8")
    else:
        for path in sorted((SRC / NAME).glob("*.py")):
            files[f"{NAME}/{path.name}"] = path.read_bytes()
    files[f"{DIST_INFO}/RECORD"] = _record(files)

    destination = Path(wheel_directory)
    destination.mkdir(parents=True, exist_ok=True)
    wheel_path = destination / WHEEL_NAME
    with zipfile.ZipFile(wheel_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, content)
    return WHEEL_NAME


def _prepare_metadata(metadata_directory: str) -> str:
    target = Path(metadata_directory) / DIST_INFO
    target.mkdir(parents=True, exist_ok=True)
    for name, content in _dist_info_files().items():
        (target / Path(name).name).write_bytes(content)
    return DIST_INFO


def get_requires_for_build_wheel(config_settings=None):
    return []


def get_requires_for_build_editable(config_settings=None):
    return []


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    return _prepare_metadata(metadata_directory)


def prepare_metadata_for_build_editable(metadata_directory, config_settings=None):
    return _prepare_metadata(metadata_directory)


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    return _build(wheel_directory, editable=False)


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    return _build(wheel_directory, editable=True)
