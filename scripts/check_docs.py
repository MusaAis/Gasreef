#!/usr/bin/env python3
"""Docs check for README.md and docs/.

Checks: banned words, process and private terms, sentence length, command length, README length and
section links, relative links, transaction hashes, version and test-count facts, and release tags.
Coverage notes for each check are in docs/build.md. The checks read text and names; they do not
judge whether a claim is true. `make check-proof` and `make gas` compare recorded numbers
with the chain.
"""

import datetime
import pathlib
import re
import shutil
import subprocess
import sys
from typing import Dict, List, Optional

BANNED_WORDS = [
    "reported",
    "inferred",
    "untested",
    "not yet verified",
    "to be measured",
    "pending",
    "TODO",
    "placeholder",
]
PRIVATE_TERMS = [
    r"\bwe\b",
    r"\bour\b",
    r"\bours\b",
    r"\bowner\b",
    r"\bphones?\b",
    r"\blaptops?\b",
    r"\bdeadlines?\b",
    r"\busage limits?\b",
    r"\bMusa\b",
    r"musa-ais",
    r"HANDOFF",
    r"PRIVATE_PLAN",
    r"RULES\.md",
    r"builder-log",
    r"passphrase",
    r"ubuntu@",
]
MAX_WORDS = 25
README_MAX_WORDS = 1500
MAX_COMMAND_CHARS = 64
HASH = re.compile(r"0x[0-9a-fA-F]{64}")
FENCE = re.compile(r"```(\w*)\n(.*?)```", re.S)


def doc_files(root: pathlib.Path) -> List[pathlib.Path]:
    files = [root / "README.md"] if (root / "README.md").exists() else []
    if (root / "docs").is_dir():
        files += sorted((root / "docs").rglob("*.md"))
    return files


def _rel(root: pathlib.Path, p: pathlib.Path) -> str:
    return str(p.relative_to(root))


def prose_sentences(text: str) -> List[str]:
    text = FENCE.sub(" ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"^\s*\|.*$", " ", text, flags=re.M)
    text = re.sub(r"^\s*#+\s.*$", " ", text, flags=re.M)
    text = re.sub(r"`[^`]*`", "X", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", text, flags=re.M)
    parts = re.split(r"(?<=[.!?:])\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def check_text(root: pathlib.Path) -> List[str]:
    problems = []
    for f in doc_files(root):
        text, rel = f.read_text(), _rel(root, f)
        scan = text.replace("`INFERRED`", "")
        for w in BANNED_WORDS:
            if re.search(rf"\b{re.escape(w)}\b", scan, re.I):
                problems.append(f"{rel}: banned word '{w}'")
        for pat in PRIVATE_TERMS:
            m = re.search(pat, text, re.I)
            if m:
                problems.append(f"{rel}: process or private term '{m.group(0)}'")
        for s in prose_sentences(text):
            if len(s.split()) > MAX_WORDS:
                problems.append(f"{rel}: sentence over {MAX_WORDS} words: '{s[:60]}...'")
        for lang, body in FENCE.findall(text):
            if lang in ("sh", "bash", "console"):
                for line in body.splitlines():
                    if len(line) > MAX_COMMAND_CHARS:
                        problems.append(
                            f"{rel}: command over {MAX_COMMAND_CHARS} characters: '{line[:40]}...'"
                        )
    readme = root / "README.md"
    if readme.exists():
        text = readme.read_text()
        n = len(re.findall(r"\S+", text))
        if n > README_MAX_WORDS:
            problems.append(f"README.md: {n} words, limit {README_MAX_WORDS}")
        for sec in re.split(r"^## ", text, flags=re.M)[1:]:
            if "](docs/" not in sec:
                problems.append(
                    f"README.md: section '{sec.splitlines()[0]}' has no link into docs/"
                )
    return problems


def check_links(root: pathlib.Path) -> List[str]:
    problems = []
    for f in doc_files(root):
        text = FENCE.sub(" ", f.read_text())
        for m in re.finditer(r"!?\[[^\]]*\]\(([^)\s]+)\)", text):
            target = m.group(1)
            if re.match(r"(https?:|mailto:|#)", target):
                continue
            if not (f.parent / target.split("#")[0]).exists():
                problems.append(f"{_rel(root, f)}: broken link '{target}'")
    return problems


def check_hashes(root: pathlib.Path) -> List[str]:
    allowed = set()
    sources = list((root / "proof").glob("*.json")) + [root / "gasreef" / "gas.py"]
    for p in sources:
        if p.exists():
            allowed |= {h.lower() for h in HASH.findall(p.read_text())}
    problems = []
    for f in doc_files(root):
        for h in sorted(set(HASH.findall(f.read_text()))):
            if h.lower() not in allowed:
                problems.append(
                    f"{_rel(root, f)}: hash {h[:12]}... is not in proof/ or gasreef/gas.py"
                )
    return problems


def _first(pattern: str, text: str) -> Optional[re.Match]:
    return re.search(pattern, text, re.M)


def changelog_entries(text: str) -> List[tuple]:
    return re.findall(r"^## \[(\d+\.\d+\.\d+)\] - (\d{4}-\d{2}-\d{2})", text, re.M)


def collect_test_count(root: pathlib.Path) -> Optional[int]:
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=root,
        capture_output=True,
        text=True,
    ).stdout
    m = re.search(r"(\d+) tests? collected", out)
    return int(m.group(1)) if m else None


def collect_web_count(root: pathlib.Path) -> Optional[int]:
    """Count the web tests. None when Node is missing, so the row is then left unchecked."""
    if not (root / "web" / "test").is_dir() or not shutil.which("node"):
        return None
    out = subprocess.run(
        ["node", "--test", "--test-reporter=tap", "web/test/index.js"],
        cwd=root,
        capture_output=True,
        text=True,
    ).stdout
    m = re.search(r"^# tests (\d+)", out, re.M)
    return int(m.group(1)) if m else 0


def check_web_count(facts: Dict[str, str], count: Optional[int]) -> List[str]:
    if count is None or facts.get("Web tests") == str(count):
        return []
    return [f"README facts table: Web tests is {facts.get('Web tests')}, collected {count}"]


def check_facts(root: pathlib.Path, test_count: Optional[int] = None) -> List[str]:
    problems = []
    py = root / "pyproject.toml"
    if not py.exists():
        return ["pyproject.toml is missing"]
    pyt = py.read_text()
    version = (_first(r'^version\s*=\s*"([^"]+)"', pyt) or [None, None])[1]
    requires = (_first(r'^requires-python\s*=\s*"([^"]+)"', pyt) or [None, None])[1]
    deps = dict(
        re.findall(
            r'"([A-Za-z0-9_.-]+)\s*([<>=!~][^"]*)"',
            (re.search(r"dependencies\s*=\s*\[(.*?)\]", pyt, re.S) or [None, ""])[1],
        )
    )
    init = root / "gasreef" / "__init__.py"
    if init.exists():
        iv = (_first(r'__version__\s*=\s*"([^"]+)"', init.read_text()) or [None, None])[1]
        if iv != version:
            problems.append(
                f"gasreef/__init__.py version {iv} differs from pyproject version {version}"
            )
    cl = root / "docs" / "CHANGELOG.md"
    entries = changelog_entries(cl.read_text()) if cl.exists() else []
    if not entries or entries[0][0] != version:
        problems.append(
            f"CHANGELOG top version {entries[0][0] if entries else None} "
            f"differs from pyproject version {version}"
        )
    st = root / "docs" / "STATE.md"
    sv = (_first(r"^Version:\s*(\S+)", st.read_text()) or [None, None])[1] if st.exists() else None
    if sv != version:
        problems.append(f"docs/STATE.md version {sv} differs from pyproject version {version}")
    readme = (root / "README.md").read_text() if (root / "README.md").exists() else ""
    facts: Dict[str, str] = {
        k.strip(): v.strip()
        for k, v in re.findall(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*$", readme, re.M)
    }
    expected = {"Version": version, "Python": requires, **deps}
    for k, v in expected.items():
        if facts.get(k) != v:
            problems.append(f"README facts table: {k} is {facts.get(k)}, code says {v}")
    problems += check_web_count(facts, collect_web_count(root))
    count = test_count if test_count is not None else collect_test_count(root)
    if str(count) != facts.get("Tests"):
        problems.append(f"README facts table: Tests is {facts.get('Tests')}, collected {count}")
    badge = re.search(r"tests-(\d+)%20passing", readme)
    if not badge or badge.group(1) != str(count):
        problems.append(f"README tests badge differs from collected count {count}")
    return problems


def check_tags(root: pathlib.Path) -> List[str]:
    r = subprocess.run(
        ["git", "for-each-ref", "refs/tags", "--format=%(refname:short) %(creatordate:unix)"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return []
    tags = {}
    for line in r.stdout.splitlines():
        name, ts = line.split()
        if re.fullmatch(r"v\d+\.\d+\.\d+", name):
            tags[name[1:]] = datetime.datetime.fromtimestamp(
                int(ts), datetime.timezone.utc
            ).strftime("%Y-%m-%d")
    if not tags:
        return []
    problems = []
    cl = root / "docs" / "CHANGELOG.md"
    entries = dict(changelog_entries(cl.read_text())) if cl.exists() else {}
    for ver, date in tags.items():
        if entries.get(ver) != date:
            problems.append(
                f"CHANGELOG date for {ver} is {entries.get(ver)}, tag v{ver} is dated {date} (UTC)"
            )
    latest = max(tags, key=lambda v: tuple(int(x) for x in v.split(".")))
    top = changelog_entries(cl.read_text())[0][0] if entries else None
    st = root / "docs" / "STATE.md"
    sv = (_first(r"^Version:\s*(\S+)", st.read_text()) or [None, None])[1] if st.exists() else None
    if top != latest or sv != latest:
        problems.append(f"latest tag is v{latest}, CHANGELOG top is {top}, STATE is {sv}")
    return problems


def run_all(root: pathlib.Path, test_count: Optional[int] = None) -> List[str]:
    return (
        check_text(root)
        + check_links(root)
        + check_hashes(root)
        + check_facts(root, test_count)
        + check_tags(root)
    )


def main(argv: List[str]) -> int:
    root = (
        pathlib.Path(argv[1]).resolve()
        if len(argv) > 1
        else pathlib.Path(__file__).resolve().parent.parent
    )
    problems = run_all(root)
    for p in problems:
        print(f"FAIL  {p}")
    if problems:
        print(f"docs check: {len(problems)} problems")
        return 1
    print(f"docs check passed: {len(doc_files(root))} files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
