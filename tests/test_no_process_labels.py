"""Tracked files carry no working labels from the build process."""
import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SELF = pathlib.Path(__file__).resolve().relative_to(ROOT).as_posix()
LABELS = [
    re.compile(r"\bagent[ _-]?[0-9]", re.I),
    re.compile(r"\bcontract C[0-9]", re.I),
    re.compile(r"\b(?:BUG|FEAT)-[0-9]+"),
    re.compile(r"CONTRACT\.md"),
]
SKIP_DIRS = ("proof/", "tests/fixtures/")
TEXT = (".py", ".js", ".md", ".yml", ".toml", ".json", ".html", ".css", ".svg", ".txt", "Makefile")


def tracked_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        pytest.skip("not a git checkout")
    return [f for f in out.stdout.split() if f.endswith(TEXT) and not f.startswith(SKIP_DIRS)]


def find_labels(path, text):
    return [
        f"{path}:{n}: {line.strip()[:80]}"
        for n, line in enumerate(text.splitlines(), 1)
        for label in LABELS
        if label.search(line)
    ]


def test_tracked_files_have_no_process_labels():
    found = []
    for f in tracked_files():
        if f != SELF:
            found += find_labels(f, (ROOT / f).read_text(errors="replace"))
    assert not found, "\n".join(found)


def test_every_label_pattern_catches_its_bad_shape():
    bad = ["agent2_support", "contract C4", "BUG-03", "FEAT-10", "see CONTRACT.md"]
    assert all(find_labels("x", s) for s in bad)
    assert not find_labels("x", "agent skill and a contract address")
