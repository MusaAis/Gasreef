"""Every sponsor kind reports OK, WARN, BLOCKED and UNKNOWN with its exit code."""
import json

import pytest
from fakes_monitor import make_monitor, run_watch

KINDS = ("warmup", "core", "challenge")


def report(capsys, kind, vault_pros=1000, fail=()):
    chain, _, env = make_monitor(vault_pros)
    chain.fail_methods.update(fail)
    code = run_watch(chain, env, "--sponsor", kind, "--allow-empty", "C", "--json")
    out = capsys.readouterr().out
    return code, json.loads(out) if out.startswith("{") else None


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "vault_pros,status,code", [(1000, "OK", 0), (410, "WARN", 2), (1, "BLOCKED", 3)]
)
def test_vault_level_decides_the_status(capsys, kind, vault_pros, status, code):
    got, rep = report(capsys, kind, vault_pros)
    assert (got, rep["status"]) == (code, status)


@pytest.mark.parametrize("kind", KINDS)
def test_a_vault_that_cannot_be_read_is_unknown(capsys, kind):
    got, rep = report(capsys, kind, fail=("eth_call",))
    assert got == 4
    assert rep is None or rep["status"] == "UNKNOWN"


@pytest.mark.parametrize("kind", KINDS)
def test_a_failed_log_read_is_never_ok(capsys, kind):
    got, rep = report(capsys, kind, fail=("eth_getLogs",))
    assert got != 0 and rep["status"] != "OK"


def test_core_reports_an_unknown_amount_and_never_zero(capsys):
    chain, _, env = make_monitor(1000)
    _, rep = report(capsys, "core")
    assert rep["reserved_wei_in_window"] is None
    run_watch(chain, env, "--sponsor", "core", "--allow-empty", "C")
    out = capsys.readouterr().out
    assert "amounts are not in the log" in out
    assert "0.000000000 PROS reserved" not in out
