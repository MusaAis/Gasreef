import glob
import json
import pathlib

from gasreef import cli
from gasreef.decide import Facts, Outcome, predict
from gasreef.gas import MEASURED, advise, measured_max, recommend_gas, verify_samples
from gasreef.networks import CHALLENGE_SPONSOR, CORE_SPONSOR, WARMUP_SPONSOR
from gasreef.rpc import Rpc

ROOT = pathlib.Path(__file__).parent.parent


def test_recommend_and_advise():
    assert recommend_gas(34266) == 41120
    assert recommend_gas(34266, cap=40000) == 40000
    a = advise(CHALLENGE_SPONSOR, 29022)  # the node estimate under-reports: the measurement wins
    assert a["baseline"] == 34266 and a["gas_limit"] == 41120
    assert advise(CHALLENGE_SPONSOR, 50000)["baseline"] == 50000
    assert advise("0x" + "99" * 20, None)["baseline"] == 60000


def test_measured_challenge_gas_equals_recorded_proof():
    ev = json.loads(open(sorted(glob.glob(str(ROOT / "proof" / "run-*.json")))[0]).read())
    used = {s["tx"]["hash"]: s["explain"]["gas_used"] for s in ev["scenarios"]}
    for h, g in MEASURED[CHALLENGE_SPONSOR.lower()][1]:
        assert used[h] == g
    assert measured_max(CHALLENGE_SPONSOR) == 34266


def test_measured_faucet_gas_equals_fixtures():
    for h, g in MEASURED[WARMUP_SPONSOR.lower()][1]:
        f = ROOT / "tests" / "fixtures" / f"sponsored_{h[:10]}.json"
        if f.exists():
            assert int(json.loads(f.read_text())["receipt"]["gasUsed"], 16) == g
    assert measured_max(WARMUP_SPONSOR) == 58730 and measured_max(CORE_SPONSOR) == 36575


def test_predict_uses_measured_gas():
    f = Facts(
        True,
        1,
        1.5e14,
        decision="Approved",
        gas_limit=150000,
        estimated_gas=29022,
        measured_gas=34266,
        max_gas_limit=300000,
    )
    v = predict(f)
    assert v.outcome == Outcome.SPONSORED_OK and any("41120" in r for r in v.reasons)
    near = predict(
        Facts(
            True,
            1,
            1,
            decision="Approved",
            gas_limit=41120,
            estimated_gas=29022,
            measured_gas=34266,
        )
    )
    assert not any("likely unused" in r or "may run out" in r for r in near.reasons)
    low = predict(
        Facts(
            True,
            1,
            1,
            decision="Approved",
            gas_limit=30000,
            estimated_gas=25000,
            measured_gas=34266,
        )
    )
    assert low.outcome == Outcome.APP_REVERT_QUOTA_BURNED and any(
        "running out of gas" in r for r in low.reasons
    )
    only = predict(
        Facts(
            True,
            1,
            1,
            decision="Approved",
            gas_limit=150000,
            estimated_gas=None,
            measured_gas=34266,
        )
    )
    assert any("41120" in r for r in only.reasons)


def test_verify_samples_pass_fail_skip():
    def transport(url, body, timeout):
        h = json.loads(body)["params"][0]
        rc = {
            "0x1": {"gasUsed": hex(100), "type": "0x53"},
            "0x2": {"gasUsed": hex(99), "type": "0x53"},
        }.get(h)
        return 200, json.dumps({"result": rc})

    rpc = Rpc("http://x", transport=transport, sleep=lambda s: None)
    assert [r[3] for r in verify_samples(rpc, [("0x1", 100), ("0x2", 100), ("0x3", 100)])] == [
        "PASS",
        "FAIL",
        "SKIP",
    ]


def test_gas_command_offline(capsys):
    assert cli.main(["gas", "--no-verify"]) == 0
    out = capsys.readouterr().out
    assert "41120" in out and "70476" in out


def test_auto_gas_preflight_and_send(world, capsys):
    assert (
        cli.main(
            [
                "preflight",
                "--key",
                "A",
                "--sponsor",
                "challenge",
                "--app-run",
                "1",
                "--auto-gas",
                "--json",
            ]
        )
        == 0
    )
    cap = capsys.readouterr()
    assert (
        json.loads(cap.out)["facts"]["gas_limit"] == 43890 and "auto gas" in cap.err
    )  # fake node estimate 36575 x 1.2
    assert (
        cli.main(["send", "--key", "A", "--sponsor", "challenge", "--app-run", "1", "--auto-gas"])
        == 0
    )
    assert "dry run only" in capsys.readouterr().out
