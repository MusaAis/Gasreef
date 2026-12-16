"""The files in fixtures/shared match what the code produces now."""

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import export_fixtures  # noqa: E402

BUILT = export_fixtures.build()


@pytest.mark.parametrize("name", sorted(BUILT))
def test_file_matches_the_code(name):
    path = export_fixtures.OUT / name
    assert path.exists(), f"{name} is missing: run make fixtures"
    assert path.read_text() == export_fixtures.render(BUILT[name]), (
        f"{name} is stale: run make fixtures"
    )


def test_no_other_files_in_the_folder():
    assert {p.name for p in export_fixtures.OUT.glob("*.json")} == set(BUILT)


def test_every_case_has_the_three_parts():
    for name, body in BUILT.items():
        assert body["version"] == 1
        for case in body["cases"]:
            assert {"name", "input", "expect"} <= set(case), (name, case.get("name"))


def test_command_cases_carry_a_complete_record():
    for name in ("checks.json", "sizer.json", "explain.json"):
        for case in BUILT[name]["cases"]:
            assert case["rpc"]["format"] == 1 and case["rpc"]["entries"]
            assert case["expect"]["exit"] in (0, 1, 2, 4)


def test_large_integers_are_decimal_strings():
    def walk(v):
        if isinstance(v, bool):
            return
        if isinstance(v, int):
            assert abs(v) <= 2**53 - 1
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    for body in BUILT.values():
        walk(json.loads(json.dumps(body)))


def test_the_records_hold_no_url():
    text = json.dumps([BUILT[n] for n in ("checks.json", "sizer.json", "explain.json")])
    assert "http://" not in text and "https://" not in text
