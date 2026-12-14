"""Secret scan: no configured private key and no key-like assignment in tracked files."""

import pathlib
import re
import subprocess
from typing import List, Tuple

ASSIGN = re.compile(
    r"(?i)(private[_-]?key|secret|mnemonic|seed|gasreef_key)[\w-]*\s*[=:]\s*['\"]?(0x)?[0-9a-f]{64}\b"
)
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache"}


def _files(root: pathlib.Path) -> List[pathlib.Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return [root / p for p in out.splitlines() if p]
    except (OSError, subprocess.CalledProcessError):
        return [p for p in root.rglob("*") if p.is_file() and not (set(p.parts) & SKIP_DIRS)]


def scan(root: str, secrets: List[str]) -> Tuple[int, List[Tuple[str, str]]]:
    base = pathlib.Path(root)
    keys = [s.lower().removeprefix("0x") for s in secrets if s]
    hits, n = [], 0
    for p in _files(base):
        if p.name == ".env" or not p.is_file() or p.stat().st_size > 2_000_000:
            continue
        try:
            text = p.read_text(errors="ignore")
        except OSError:
            continue
        n += 1
        low = text.lower()
        if any(k in low for k in keys):
            hits.append((str(p.relative_to(base)), "contains a configured private key"))
        elif ASSIGN.search(text):
            hits.append((str(p.relative_to(base)), "looks like a private-key assignment"))
    return n, hits
