"""Minimal local .env loader shared by the MCP server and the demo runner."""

import os
from pathlib import Path
import re
from typing import Dict, Optional

# Project-root .env file. It is git-ignored and holds local settings only (never committed).
PROJECT_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def load_env_file(
    path: Path,
    environ: Optional[Dict[str, str]] = None,
) -> None:
    """Load local settings while keeping non-empty values already set by the process."""
    target = os.environ if environ is None else environ
    # A missing .env is normal (settings may come from the real environment), so do nothing.
    if not path.is_file():
        return
    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8-sig").splitlines(), start=1
    ):
        # Skip blank lines and comments; accept an optional leading "export ".
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue
        name, raw_value = line.split("=", 1)
        name = name.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError(f"Invalid environment variable name on .env line {line_number}.")
        # Quoted values keep their text as-is; unquoted values drop a trailing " # comment".
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        # Variables already set to a non-empty value win over the file.
        if not target.get(name):
            target[name] = value
