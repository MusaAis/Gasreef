"""C2: the six recorded predictions, and the preflight/explain pair, do not change."""

import json
import pathlib

import pytest

from gasreef import cli
from gasreef.decide import Outcome, matches
from gasreef.rpc import Rpc

from test_agent1_support import make_world

ROOT = pathlib.Path(__file__).parent.parent
RECORDED = json.loads((ROOT / "proof" / "run-20261211T174630Z.json").read_text())


def test_recorded_run_has_the_six_scenarios():
    assert [s["id"] for s in RECORDED["scenarios"]] == [
        "c-spoof",
        "a-value",
        "a-gascap",
        "a-selector",
        "a-revert",
        "b-control",
    ]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr("gasreef.runner.time.sleep", lambda s: None)


def test_the_six_predictions_equal_the_recorded_ones(tmp_path, monkeypatch):
    chain, _, keys, addr = make_world()
    lines = "".join(f"GASREEF_KEY_{label}={k}\n" for label, k in keys.items())
    (tmp_path / ".env").write_text(lines)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli,
        "make_rpc",
        lambda args, env: Rpc("http://fake", transport=chain.transport, sleep=lambda s: None),
    )
    assert (
        cli.main(
            [
                "verify",
                "--broadcast",
                "--out",
                str(tmp_path / "proof"),
                "--proof-md",
                str(tmp_path / "P.md"),
            ]
        )
        == 0
    )
    now = json.loads(next((tmp_path / "proof").glob("run-*.json")).read_text())
    got = {s["id"]: (s["predicted"], s["observed"]) for s in now["scenarios"]}
    want = {s["id"]: (s["predicted"], s["observed"]) for s in RECORDED["scenarios"]}
    assert got == want
    assert all(matches(Outcome(p), Outcome(o)) for p, o in got.values())
