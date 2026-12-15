import importlib.util
import json
import pathlib

SPEC = importlib.util.spec_from_file_location(
    "run_summary",
    pathlib.Path(__file__).resolve().parent.parent / "scripts" / "run_summary.py",
)
run_summary = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run_summary)


def step(n, observed, expect, delta, passed=True, matched=True):
    return {
        "tx": {"hash": f"0x{n:064x}"}, "observed": observed, "expect": expect,
        "sender": "0xAa" if n % 2 else "0xbB", "sender_delta_wei": delta,
        "reservation_wei": 150, "passed": passed, "prediction_matched": matched,
    }


def record(stamp, base=0, **kw):
    return {
        "generated_at": stamp, "chain_id": 688689,
        "scenarios": [
            step(base + 1, "REJECTED_INCLUDED", "decline", -7, **kw),
            step(base + 2, "SPONSORED_OK", "approve", 0),
        ],
    }


def test_totals_over_two_runs():
    s = run_summary.summarize([record("a", 0), record("b", 10)])
    assert (s["runs"], s["transactions"], s["distinct_hashes"]) == (2, 4, 4)
    assert s["outcomes"] == {"REJECTED_INCLUDED": 2, "SPONSORED_OK": 2}
    assert s["decline_fee_wei"] == 14 and s["reserved_wei"] == 300
    assert s["senders"] == 2 and (s["first"], s["last"]) == ("a", "b")


def test_exit_code_is_2_when_a_step_failed(tmp_path, capsys):
    good = tmp_path / "run-1.json"
    bad = tmp_path / "run-2.json"
    good.write_text(json.dumps(record("a", 0)))
    bad.write_text(json.dumps(record("b", 10, passed=False)))
    assert run_summary.main([str(good)]) == 0
    assert run_summary.main([str(good), str(bad)]) == 2
    assert "3 passed" in capsys.readouterr().out
