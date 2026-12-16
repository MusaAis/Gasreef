import importlib.util
import json
import pathlib

SPEC = importlib.util.spec_from_file_location(
    "survey", pathlib.Path(__file__).resolve().parent.parent / "scripts" / "survey.py"
)
survey = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(survey)


_BLOCK = iter(range(1, 10_000))


def row(verdict, sponsored=(), declined=(), owed=10, change=10, block=None):
    return {
        "block": next(_BLOCK) if block is None else block,
        "verdict": verdict,
        "sponsored": list(sponsored),
        "declined": list(declined),
        "owed_wei": owed,
        "reserved_wei": owed * 2,
        "vault_change_wei": change,
    }


def report(rows, outside=0, clean=True):
    return {"blocks": rows, "outside_audited_blocks_wei": outside, "all_matched": clean}


def tx(sender, status="0x1"):
    return {"from": sender, "status": status}


def test_chunks_cover_the_range_without_overlap():
    assert survey.chunks(1, 10, 4) == [(1, 4), (5, 8), (9, 10)]
    assert survey.chunks(5, 5, 100) == [(5, 5)]


def test_summary_adds_up_senders_declines_and_wei():
    a = report([row("MATCHED", [tx("0xa"), tx("0xb", "0x0")]), row("UNKNOWN", [tx("0xc")])])
    b = report(
        [row("MATCHED", [tx("0xa")], [{"from": "0xd", "sender_paid": True}])],
        outside=3,
        clean=False,
    )
    s = survey.summarize([a, b])
    assert s["blocks"] == 3 and s["verdicts"] == {"MATCHED": 2, "UNKNOWN": 1}
    assert s["sponsored"] == 4 and s["reverted_after_approval"] == 1
    assert s["declined"] == 1 and s["declined_sender_paid"] == 1
    assert s["senders"] == 4
    assert s["owed_wei"] == 20 and s["vault_change_wei"] == 20  # the unknown block is not summed
    assert s["outside_wei"] == 3 and s["chunks_not_clean"] == 1


def test_overlapping_chunks_count_each_block_once():
    a = report([row("MATCHED", [tx("0xa")], block=5), row("MATCHED", [tx("0xb")], block=6)])
    b = report([row("MATCHED", [tx("0xb")], block=6), row("MATCHED", [tx("0xc")], block=7)])
    s = survey.summarize([a, b])
    assert s["blocks"] == 3 and s["sponsored"] == 3 and s["senders"] == 3


def _args(tmp_path, **kw):
    base = dict(
        sponsor="challenge", out=str(tmp_path), summary=True, from_block=None, to_block=None
    )
    return survey.argparse.Namespace(**{**base, **kw})


def test_summary_reads_only_the_chunks_inside_the_range(tmp_path, capsys):
    inside = report([row("MATCHED", [tx("0xa")])])
    other = report([row("MATCHED", [tx("0xb")]), row("MATCHED", [tx("0xc")])])
    (tmp_path / "challenge-11-20.json").write_text(json.dumps(inside))
    (tmp_path / "challenge-5-14.json").write_text(json.dumps(other))
    args = _args(tmp_path, from_block=11, to_block=20)
    assert survey.run(args) == 0
    assert "1 sponsored transactions" in capsys.readouterr().out


def test_summary_without_a_range_or_a_saved_run_asks_for_one(tmp_path):
    assert survey.run(_args(tmp_path)) == 2


def test_summary_defaults_to_the_newest_run(tmp_path, capsys):
    (tmp_path / "last-run.json").write_text(json.dumps({"first": 1, "last": 10}))
    (tmp_path / "challenge-1-10.json").write_text(json.dumps(report([row("MATCHED", [tx("0xa")])])))
    assert survey.run(_args(tmp_path)) == 0
    assert "range 1 to 10" in capsys.readouterr().out


def test_an_unreadable_head_ends_with_exit_2(tmp_path):
    def broken(*a, **k):
        raise survey.RpcError(-1, "down")

    args = survey.argparse.Namespace(
        sponsor="core", out=str(tmp_path), summary=False, blocks=10, to_block=None, chunk=5
    )
    assert survey.run(args, transport=broken) == 2
