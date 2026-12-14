import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_docs as cd  # noqa: E402

HASH = "0x" + "ab" * 32
README = """# P

tagline.

[![tests](https://img.shields.io/badge/tests-3%20passing-green)](docs/a.md)

## Facts

| Fact | Value |
|---|---|
| Version | 0.1.0 |
| Tests | 3 |
| Python | >=3.10 |
| rlp | >=4.0 |

See [docs](docs/a.md).
"""
FILES = {
    "README.md": README,
    "docs/a.md": "A short fact.\n",
    "docs/CHANGELOG.md": "# Changelog\n\n## [0.1.0] - 2026-12-12\n- Added x.\n",
    "docs/STATE.md": "# State\n\nVersion: 0.1.0\n",
    "pyproject.toml": '[project]\nname = "p"\nversion = "0.1.0"\n'
    'requires-python = ">=3.10"\ndependencies = ["rlp>=4.0"]\n',
    "gasreef/__init__.py": '__version__ = "0.1.0"\n',
    "proof/p.json": '{"h": "%s"}' % HASH,
}


def tree(tmp_path, **changes):
    files = dict(FILES)
    for k, v in changes.items():
        files[
            k.replace("__", "/")
            .replace("_md", ".md")
            .replace("_json", ".json")
            .replace("_toml", ".toml")
            .replace("_py", ".py")
        ] = v
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


def problems(tmp_path, **changes):
    return cd.run_all(tree(tmp_path, **changes), test_count=3)


def test_passing_fixture(tmp_path):
    assert problems(tmp_path) == []


@pytest.mark.parametrize(
    "word",
    [
        "reported",
        "inferred",
        "untested",
        "not yet verified",
        "to be measured",
        "pending",
        "TODO",
        "placeholder",
    ],
)
def test_banned_words_fail(tmp_path, word):
    out = problems(tmp_path, docs__a_md=f"This is {word} here.\n")
    assert any(f"banned word '{word}'" in p for p in out)


@pytest.mark.parametrize(
    "text",
    [
        "We decided this.\n",
        "Our plan is short.\n",
        "The owner said so.\n",
        "Run it on the phone.\n",
        "The deadline is near.\n",
        "Written by Musa.\n",
        "See builder-log for details.\n",
        "A usage limit applies.\n",
    ],
)
def test_private_and_process_terms_fail(tmp_path, text):
    assert any("process or private term" in p for p in problems(tmp_path, docs__a_md=text))


def test_long_sentence_fails_and_table_is_skipped(tmp_path):
    long = " ".join(["word"] * 26) + ".\n"
    assert any("sentence over 25 words" in p for p in problems(tmp_path, docs__a_md=long))
    assert problems(tmp_path / "t", docs__a_md="| " + " ".join(["word"] * 40) + " |\n") == []


def test_long_command_fails_only_in_sh_blocks(tmp_path):
    cmd = "x" * 70
    assert any(
        "command over 64" in p for p in problems(tmp_path, docs__a_md=f"```sh\n{cmd}\n```\n")
    )
    assert problems(tmp_path / "u", docs__a_md=f"```text\n{cmd}\n```\n") == []


def test_readme_too_long_and_section_without_docs_link(tmp_path):
    assert any(
        "words, limit" in p
        for p in problems(tmp_path, README_md=README + " ".join(["w"] * 1500) + "\n")
    )
    assert any(
        "has no link into docs/" in p
        for p in problems(tmp_path / "v", README_md=README + "\n## Extra\n\nNo link here.\n")
    )


def test_broken_link_fails(tmp_path):
    assert any("broken link" in p for p in problems(tmp_path, docs__a_md="See [x](missing.md).\n"))


def test_hash_must_be_in_proof(tmp_path):
    assert problems(tmp_path, docs__a_md=f"Hash `{HASH}`.\n") == []
    assert any(
        "not in proof/" in p
        for p in problems(tmp_path / "w", docs__a_md="Hash `0x" + "cd" * 32 + "`.\n")
    )


def test_fact_mismatches_fail(tmp_path):
    assert any(
        "pyproject version" in p
        for p in problems(
            tmp_path, pyproject_toml=FILES["pyproject.toml"].replace("0.1.0", "0.2.0")
        )
    )
    assert any(
        "STATE.md version" in p for p in problems(tmp_path / "a", docs__STATE_md="Version: 0.0.9\n")
    )
    assert any(
        "CHANGELOG top version" in p
        for p in problems(tmp_path / "b", docs__CHANGELOG_md="## [0.0.9] - 2026-12-12\n")
    )
    assert any(
        "Tests is 9" in p
        for p in problems(
            tmp_path / "c", README_md=README.replace("| Tests | 3 |", "| Tests | 9 |")
        )
    )
    assert any(
        "badge" in p
        for p in problems(tmp_path / "d", README_md=README.replace("tests-3%20", "tests-9%20"))
    )
    assert any(
        "rlp is >=5.0" in p
        for p in problems(tmp_path / "e", README_md=README.replace("rlp | >=4.0", "rlp | >=5.0"))
    )
    root = tree(tmp_path / "f")
    (root / "gasreef" / "__init__.py").write_text('__version__ = "0.3.0"\n')
    assert any("__init__" in p for p in cd.run_all(root, test_count=3))


def _git(root, *args, date=None):
    env = dict(os.environ, GIT_COMMITTER_DATE=date) if date else os.environ
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=a@b.c",
            "-c",
            "user.name=n",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
        env=env,
    )


def test_tag_dates_and_versions(tmp_path):
    root = tree(tmp_path)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "x")
    _git(root, "tag", "-a", "v0.1.0", "-m", "r", date="2026-12-12T10:00:00Z")
    assert cd.check_tags(root) == []
    (root / "docs/CHANGELOG.md").write_text("# Changelog\n\n## [0.1.0] - 2026-12-13\n")
    assert any("tag v0.1.0 is dated 2026-12-12" in p for p in cd.check_tags(root))
    (root / "docs/CHANGELOG.md").write_text(FILES["docs/CHANGELOG.md"])
    (root / "docs/STATE.md").write_text("Version: 0.0.1\n")
    assert any("latest tag is v0.1.0" in p for p in cd.check_tags(root))


def test_main_exit_codes(tmp_path, capsys):
    root = tree(tmp_path)
    assert cd.run_all(root, 3) == [] and cd.check_text(root) == []
    (root / "docs/a.md").write_text("This is TODO.\n")
    assert cd.main(["check_docs.py", str(root)]) == 1
    assert "banned word" in capsys.readouterr().out


def test_repository_docs_pass_text_link_and_hash_checks():
    assert cd.check_text(ROOT) + cd.check_links(ROOT) + cd.check_hashes(ROOT) == []
