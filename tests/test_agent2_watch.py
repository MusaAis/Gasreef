"""BUG-04: `watch` reports a blocked sponsor (contract C3, C6)."""
import argparse
import json

import pytest

from agent2_support import GWEI, PROS, make_monitor, run_watch

from gasreef import watch, watch_cli
from gasreef.vault import BLOCKED, OK, WARN
from gasreef.watch import UNKNOWN, WatchResult, alerts, evaluate


def report(locked=1000 * PROS, cap=20 * GWEI, exit_wei=0, paused=False, accounts=(), failed=0,
           burn=True):
    vault = {"locked_wei": locked, "max_gas_price_wei": cap, "pending_exit_wei": exit_wei,
             "paused": paused}
    if burn:
        vault["burn_wei"] = 0
    return {"vault": vault, "accounts": list(accounts), "log_windows_failed": failed}


def acct(label, budget, calls):
    return {"label": label, "budget_wei": budget, "calls_left": calls}


# ---- the vault rule, with the shared test vectors ----------------------------------------------

VECTORS = [  # cap gwei, locked PROS, exit PROS, paused, min PROS, status
    (20, 100, 0, False, None, BLOCKED),
    (20, 0, 0, False, None, BLOCKED),
    (20, 410, 0, False, None, WARN),
    (20, 420, 0, False, None, OK),
    (20, 1000, 1, False, None, BLOCKED),
    (20, 1000, 0, True, None, BLOCKED),
    (0, 1000, 0, False, None, BLOCKED),
    (10, 1000, 0, False, None, OK),
    (10, 1000, 0, False, 2000, WARN),
    (10, 200, 0, False, None, WARN),
    (10, 210, 0, False, None, OK),
]


@pytest.mark.parametrize("cap,locked,exit_pros,paused,floor,status", VECTORS)
def test_evaluate_follows_the_vault_vectors(cap, locked, exit_pros, paused, floor, status):
    rep = report(int(locked * PROS), cap * GWEI, int(exit_pros * PROS), paused)
    result = evaluate(rep, min_vault_wei=None if floor is None else floor * PROS)
    assert result.status == status
    assert result.exit_code == {OK: 0, WARN: 2, BLOCKED: 3}[status]
    assert (result.alerts == []) == (status == OK)


def test_just_below_the_water_level_is_blocked():
    rep = report(int(199.99 * PROS), 10 * GWEI)
    assert evaluate(rep).status == BLOCKED


def test_a_vault_with_100_pros_at_a_20_gwei_cap_is_blocked():
    result = evaluate(report(100 * PROS, 20 * GWEI))
    assert result.status == BLOCKED and result.exit_code == 3
    assert result.vault is not None and result.vault.water_level_wei == 400 * PROS
    assert "below the estimated water level" in result.alerts[0]
    assert "400.000000000 PROS" in result.alerts[0]


def test_the_old_default_floor_no_longer_hides_a_blocked_vault():
    rep = report(100 * PROS, 20 * GWEI)  # 100 PROS is above the old 10 PROS floor
    assert alerts(rep, 10, 10 * PROS) and evaluate(rep, min_vault_wei=10 * PROS).status == BLOCKED


def test_gas_units_changes_the_water_level():
    rep = report(410 * PROS, 10 * GWEI)
    assert evaluate(rep).status == OK
    assert evaluate(rep, gas_units=40_000_000_000).status == WARN  # 400 PROS, 2.5% margin
    assert evaluate(rep, gas_units=50_000_000_000).status == BLOCKED
    assert evaluate(rep, gas_units=10_000_000_000).vault.water_level_wei == 100 * PROS


# ---- unknown is never healthy ----------------------------------------------------------------

@pytest.mark.parametrize("field", ["locked_wei", "max_gas_price_wei", "pending_exit_wei", "paused"])
def test_an_unreadable_vault_value_is_unknown(field):
    rep = report()
    rep["vault"][field] = None
    result = evaluate(rep)
    assert result.status == UNKNOWN and result.exit_code == 4 and result.alerts
    assert result.unreadable


def test_a_failed_vault_read_has_no_verdict():
    rep = report(locked=None, cap=None, exit_wei=None, paused=None, burn=False)
    result = evaluate(rep)
    assert result.vault is None and result.status == UNKNOWN
    assert "the vault could not be read" in result.alerts
    assert result.to_dict()["water_level_wei"] is None


def test_blocked_stays_blocked_when_another_value_is_unreadable():
    rep = report(100 * PROS)
    rep["vault"]["paused"] = None
    assert evaluate(rep).status == BLOCKED


def test_a_healthy_vault_with_unreadable_paused_state_is_not_ok():
    rep = report()
    rep["vault"]["paused"] = None
    result = evaluate(rep)
    assert result.status == UNKNOWN and "the paused state could not be read" in result.alerts


# ---- account budgets, burn and logs make a WARN, and never hide a BLOCKED --------------------

def test_a_low_account_budget_is_a_warn():
    result = evaluate(report(accounts=[acct("A", 5, 3)]), min_calls=10)
    assert result.status == WARN and result.alerts == ["A: 3 calls left, below 10"]


def test_an_account_at_the_call_floor_is_not_low():
    assert evaluate(report(accounts=[acct("A", 5, 10)]), min_calls=10).status == OK
    assert evaluate(report(accounts=[acct("A", 5, 9)]), min_calls=10).status == WARN


def test_an_empty_budget_warns_unless_allowed():
    rep = report(accounts=[acct("C", 0, 0)])
    assert evaluate(rep).alerts == ["C: no budget left"] and evaluate(rep).status == WARN
    assert evaluate(rep, allow_empty=("C",)).status == OK
    assert evaluate(rep, alert_empty=False).status == OK


def test_an_unreadable_account_budget_is_a_warn():
    result = evaluate(report(accounts=[acct("A", None, None)]))
    assert result.status == WARN and result.alerts == ["A: budget could not be read"]


def test_failed_log_windows_and_unknown_burn_warn():
    assert evaluate(report(failed=2)).alerts == ["2 log windows failed, so usage is undercounted"]
    result = evaluate(report(burn=False))
    assert result.status == WARN and "burn is unknown" in result.alerts[0]


def test_account_alerts_do_not_downgrade_a_blocked_vault():
    result = evaluate(report(100 * PROS, accounts=[acct("A", 5, 3)]))
    assert result.status == BLOCKED and len(result.alerts) == 2


def test_alerts_keeps_its_signature_and_the_account_lines():
    rep = report(accounts=[acct("A", 5, 3), acct("C", 0, 0)])
    assert alerts(rep, 10, 10 * PROS, True, ("C",)) == ["A: 3 calls left, below 10"]
    assert alerts(rep, 10, 10 * PROS) == ["A: 3 calls left, below 10", "C: no budget left"]
    assert alerts(rep, 10) == alerts(rep, 10, None)


def test_the_floor_is_an_extra_warn_and_not_the_main_rule():
    rep = report(1000 * PROS, 10 * GWEI)
    assert evaluate(rep).status == OK
    result = evaluate(rep, min_vault_wei=2000 * PROS)
    assert result.status == WARN and "below the configured minimum" in result.alerts[0]


def test_the_result_serialises():
    d = evaluate(report(100 * PROS)).to_dict()
    assert d["status"] == BLOCKED and d["exit_code"] == 3 and d["water_level_is_estimate"] is True
    assert d["water_level_wei"] == 400 * PROS and json.dumps(d)
    assert isinstance(evaluate(report()), WatchResult)


# ---- the command: statuses and exit codes against a fake chain -----------------------------------

def test_cli_healthy_vault_exits_0(capsys):
    chain, addr, env = make_monitor(1000)
    assert run_watch(chain, env, "--allow-empty", "C") == 0
    out = capsys.readouterr().out
    assert "status: OK" in out and "estimated water level: 400.000000000 PROS" in out
    assert "ALERT" not in out


def test_cli_blocked_vault_exits_3(capsys):
    chain, addr, env = make_monitor(100)
    assert run_watch(chain, env, "--allow-empty", "C") == 3
    out = capsys.readouterr().out
    assert "status: BLOCKED" in out and "ALERT: vault BLOCKED: locked balance is below" in out


def test_cli_thin_margin_exits_2(capsys):
    chain, addr, env = make_monitor(410)
    assert run_watch(chain, env, "--allow-empty", "C") == 2
    assert "status: WARN" in capsys.readouterr().out


def test_cli_paused_registry_exits_3(capsys):
    chain, addr, env = make_monitor(1000)
    chain.paused = True
    assert run_watch(chain, env, "--allow-empty", "C") == 3
    assert "registry is paused" in capsys.readouterr().out


def test_cli_empty_vault_exits_3(capsys):
    chain, addr, env = make_monitor(0)
    assert run_watch(chain, env, "--allow-empty", "C") == 3
    assert "locked balance is 0" in capsys.readouterr().out


def test_cli_pending_exit_exits_3(capsys):
    chain, addr, env = make_monitor(1000)
    chain.exit_wei = 5 * PROS
    assert run_watch(chain, env, "--allow-empty", "C") == 3
    assert "a sponsor exit is pending" in capsys.readouterr().out


def test_cli_failed_vault_read_exits_4_not_0(capsys):
    from gasreef.challenge import VAULT_STATUS

    chain, addr, env = make_monitor(1000)
    chain.fail_selectors = {VAULT_STATUS}
    assert run_watch(chain, env, "--allow-empty", "C") == 4
    out = capsys.readouterr().out
    assert "status: UNKNOWN" in out and "the vault could not be read" in out


def test_cli_failed_paused_read_exits_4(capsys):
    from gasreef.challenge import PAUSED

    chain, addr, env = make_monitor(1000)
    chain.fail_selectors = {PAUSED}
    assert run_watch(chain, env, "--allow-empty", "C") == 4
    assert "the paused state could not be read" in capsys.readouterr().out


def test_cli_unreachable_node_exits_4(capsys):
    chain, addr, env = make_monitor(1000)
    chain.fail_methods = {"eth_blockNumber"}
    assert run_watch(chain, env) == 4
    captured = capsys.readouterr()
    assert "could not be read" in captured.err and captured.out == ""


def test_cli_exit_code_1_is_never_used(capsys):
    seen = set()
    for pros, paused in [(1000, False), (410, False), (100, False), (1000, True)]:
        chain, addr, env = make_monitor(pros)
        chain.paused = paused
        seen.add(run_watch(chain, env, "--allow-empty", "C"))
    assert seen == {0, 2, 3}


def test_cli_alerts_by_default_for_an_empty_account(capsys):
    chain, addr, env = make_monitor(1000)
    assert run_watch(chain, env) == 2
    assert "ALERT: C: no budget left" in capsys.readouterr().out
    assert run_watch(chain, env, "--allow-empty", "C") == 0


def test_cli_min_calls_and_the_extra_floor(capsys):
    chain, addr, env = make_monitor(1000)
    assert run_watch(chain, env, "--allow-empty", "C", "--min-calls", "1000") == 2
    assert "ALERT: A: " in capsys.readouterr().out
    assert run_watch(chain, env, "--allow-empty", "C", "--min-vault", "5000") == 2
    assert "below the configured minimum" in capsys.readouterr().out


def test_cli_gas_units_flag_sets_the_estimate(capsys):
    chain, addr, env = make_monitor(410)
    assert run_watch(chain, env, "--allow-empty", "C", "--gas-units", "10000000000") == 0
    assert "200.000000000 PROS" in capsys.readouterr().out
    assert run_watch(chain, env, "--allow-empty", "C", "--gas-units", "30000000000") == 3


def test_cli_json_carries_status_and_the_estimate_flag(capsys):
    chain, addr, env = make_monitor(100)
    assert run_watch(chain, env, "--allow-empty", "C", "--json") == 3
    rep = json.loads(capsys.readouterr().out)
    assert rep["status"] == "BLOCKED" and rep["watch"]["exit_code"] == 3
    assert rep["watch"]["water_level_wei"] == 400 * PROS
    assert rep["watch"]["water_level_is_estimate"] is True
    assert rep["watch"]["gas_units"] == 20_000_000_000 and rep["alerts"]


def test_cli_extra_accounts_and_custom_sponsor(capsys):
    chain, addr, env = make_monitor(1000)
    custom = "0x" + "33" * 20
    assert run_watch(chain, env, "--sponsor", custom, "--account", addr["A"], "--allow-empty",
                     "C", "--json") == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["sponsor"] == custom and "X1" in {a["label"] for a in rep["accounts"]}


def test_cli_reads_only_and_never_sends():
    chain, addr, env = make_monitor(1000)
    run_watch(chain, env)
    assert "eth_sendRawTransaction" not in chain.methods()


def test_a_bad_key_in_the_environment_exits_4_without_echoing_it(capsys):
    chain, addr, env = make_monitor(1000)
    env["GASREEF_KEY_A"] = "0x" + "zz" * 32
    assert run_watch(chain, env) == 4
    captured = capsys.readouterr()
    assert "GASREEF_KEY_A is not a valid private key" in captured.err
    assert "zz" * 32 not in captured.err + captured.out


def test_the_parser_keeps_every_flag_and_the_new_defaults():
    p = argparse.ArgumentParser()
    watch_cli.add_arguments(p)
    args = p.parse_args(["--window", "10", "--gas", "5", "--max-fee", "7", "--account",
                         "0x" + "1" * 40, "--min-calls", "2", "--allow-empty", "C", "--json",
                         "--alert-empty", "--min-vault", "3"])
    assert (args.window, args.gas, args.max_fee, args.min_calls) == (10, 5, 7, 2)
    assert args.allow_empty == ["C"] and args.json and args.min_vault == 3.0
    defaults = p.parse_args([])
    assert defaults.min_vault is None and defaults.gas_units == watch.DEFAULT_GAS_UNITS
    assert defaults.window == 5000 and defaults.min_calls == 10
    with pytest.raises(SystemExit):
        p.parse_args(["--gas-units", "0"])


def test_register_adds_the_watch_subcommand():
    p = argparse.ArgumentParser()
    watch_cli.register(p.add_subparsers(dest="cmd"))
    assert p.parse_args(["watch", "--gas-units", "5"]).gas_units == 5
