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


def test_watch_cases_reach_every_status_and_include_a_recorded_run():
    cases = json.loads((export_fixtures.OUT / "watch.json").read_text())["cases"]
    evaluated = [c for c in cases if c["input"].get("kind") == "evaluate"]
    assert {c["expect"]["status"] for c in evaluated} == {"OK", "WARN", "BLOCKED", "UNKNOWN"}
    codes = {c["expect"]["status"]: c["expect"]["exit_code"] for c in evaluated}
    assert codes == {"OK": 0, "WARN": 2, "BLOCKED": 3, "UNKNOWN": 4}
    recorded = [c for c in cases if "rpc" in c]
    assert recorded and recorded[0]["rpc"]["entries"]


def test_a_blocked_vault_is_not_hidden_by_an_unreadable_value():
    cases = json.loads((export_fixtures.OUT / "watch.json").read_text())["cases"]
    row = next(c for c in cases if c["name"] == "evaluate-blocked-beats-unreadable")
    assert row["expect"]["status"] == "BLOCKED"


def test_fixtures_do_not_depend_on_a_local_env_file_or_variables(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "GASREEF_KEY_A=0x" + "99" * 32 + "\nGASREEF_KEY_Z=0x" + "98" * 32 + "\n"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GASREEF_KEY_Q", "0x" + "97" * 32)
    monkeypatch.setenv("GASREEF_RPC_URL", "http://127.0.0.1:9")
    built = export_fixtures.render(export_fixtures.build()["watch.json"])
    assert built == (export_fixtures.OUT / "watch.json").read_text()
    assert "99" * 32 not in built and "98" * 32 not in built and "97" * 32 not in built
