import json

from gasreef import cli

from test_verify_flow import world  # noqa: F401


def _verified(world, capsys):
    chain, addr, tmp = world
    assert cli.main(["verify", "--broadcast", "--out", str(tmp / "proof"), "--proof-md", str(tmp / "P.md")]) == 0
    capsys.readouterr()
    return chain, addr


def test_watch_reports_burn_and_budgets(world, capsys):
    chain, addr = _verified(world, capsys)
    assert cli.main(["watch", "--window", "40", "--json", "--allow-empty", "C"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["reservations_in_window"] == 2 and rep["reserved_wei_in_window"] == 2 * 150000 * 10**9
    assert rep["vault"]["burn_wei"] == (30000 + 36575) * 10**9  # the vault fell by the gas the sponsor paid
    assert rep["seconds_per_block"] == 2.0 and rep["vault"]["hours_to_empty"] > 0
    a = next(x for x in rep["accounts"] if x["label"] == "A")
    assert a["recent_reservations"] == 1 and a["calls_left"] == 482 and a["hours_to_empty"] > 0
    c = next(x for x in rep["accounts"] if x["label"] == "C")
    assert c["budget_wei"] == 0 and c["recent_reservations"] == 0


def test_watch_text_and_exit_codes(world, capsys):
    _verified(world, capsys)
    assert cli.main(["watch", "--window", "40", "--allow-empty", "C"]) == 0
    out = capsys.readouterr().out
    assert "vault change over the window" in out and "C 0x" in out and "no budget" in out
    assert cli.main(["watch", "--window", "40", "--min-calls", "1000"]) == 1
    assert "ALERT: A: 482 calls left" in capsys.readouterr().out
    assert cli.main(["watch", "--window", "40", "--alert-empty"]) == 1
    assert "C: no budget left" in capsys.readouterr().out
    assert cli.main(["watch", "--window", "40", "--min-vault", "1000"]) == 1
    assert "vault locked" in capsys.readouterr().out


def test_watch_idle_pool_has_no_runway_estimate(world, capsys):
    assert cli.main(["watch", "--window", "40", "--json", "--allow-empty", "C"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["reservations_in_window"] == 0 and rep["vault"]["hours_to_empty"] is None
    assert all(a["hours_to_empty"] is None for a in rep["accounts"])


def test_duration_formatting():
    from gasreef.watch import _dur

    assert _dur(None) == "no recent use" and _dur(10) == "10.0 h" and _dur(100) == "4.2 days" and _dur(24 * 400) == "more than a year"
