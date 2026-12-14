"""Immutable build metadata for the exporter process."""
from pathlib import Path
import platform
import re

VERSION = "0.6.0"


def _revision() -> str:
    # Source checkouts and ad-hoc builds need neither a git executable nor .git.
    try:
        value = (Path(__file__).resolve().parents[1] / "REVISION").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return "unknown"
    return value if re.fullmatch(r"[a-f0-9]{40}", value) else "unknown"


REVISION = _revision()


def build_metric() -> str:
    return (
        "# HELP ecoflow_exporter_build_info Exporter version, source revision and Python runtime.\n"
        "# TYPE ecoflow_exporter_build_info gauge\n"
        f'ecoflow_exporter_build_info{{version="{VERSION}",revision="{REVISION}",'
        f'python_version="{platform.python_version()}"}} 1\n'
    )
