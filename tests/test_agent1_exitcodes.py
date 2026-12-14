"""BUG-06: exit codes of preflight, send and size (contract C6)."""

import pytest

from gasreef import cli
from gasreef.rpc import Rpc, RpcError

from test_agent1_support import make_world

APP = ["--sponsor", "challenge", "--app-run", "1", "--gas", "45000"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    chain, rpc, keys, addr = make_world()
    lines = "".join(f"GASREEF_KEY_{label}={k}\n" for label, k in keys.items())
    (tmp_path / ".env").write_text(lines)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli,
        "make_rpc",
        lambda args, env: Rpc("http://fake", transport=chain.transport, sleep=lambda s: None),
    )
    monkeypatch.setattr("gasreef.runner.time.sleep", lambda s: None)
    return chain, addr


def run(capsys, *argv):
    code = cli.main(list(argv))
    return code, capsys.readouterr().out


# ---- preflight


def test_preflight_0_for_a_predicted_success(world, capsys):
    assert run(capsys, "preflight", "--key", "A", *APP)[0] == 0


def test_preflight_2_for_a_predicted_failure(world, capsys):
    assert run(capsys, "preflight", "--key", "C", *APP)[0] == 2
    assert (
        run(
            capsys,
            "preflight",
            "--key",
            "A",
            "--sponsor",
            "challenge",
            "--app-run",
            "0",
            "--gas",
            "150000",
        )[0]
        == 2
    )


def test_preflight_4_when_it_cannot_determine(world, capsys):
    chain, _ = world
    chain.fail_rpc("eth_chainId", code=-32603, message="internal error")
    assert run(capsys, "preflight", "--key", "A", *APP)[0] == 4


def test_preflight_json_returns_the_same_codes(world, capsys):
    chain, _ = world
    assert run(capsys, "preflight", "--key", "A", *APP, "--json")[0] == 0
    assert run(capsys, "preflight", "--key", "C", *APP, "--json")[0] == 2


def test_an_rpc_error_exits_4_for_the_send_commands_and_1_elsewhere(world, capsys, monkeypatch):
    def boom(*a, **k):
        raise RpcError(-1, "network error")

    monkeypatch.setattr(cli, "preflight", boom)
    assert run(capsys, "preflight", "--key", "A", *APP)[0] == 4
    monkeypatch.setattr(cli, "policy_config", boom)
    assert run(capsys, "budget")[0] == 1


def test_exit_1_is_not_used_by_the_three_commands(world, capsys):
    codes = {run(capsys, "preflight", "--key", k, *APP)[0] for k in "ABC"}
    codes |= {run(capsys, "send", "--key", k, *APP)[0] for k in "ABC"}
    assert 1 not in codes


# ---- send


def test_send_dry_run_follows_the_preflight_code(world, capsys):
    chain, _ = world
    assert run(capsys, "send", "--key", "A", *APP)[0] == 0
    assert run(capsys, "send", "--key", "C", *APP)[0] == 2
    assert not chain.sent()


def test_send_0_only_for_an_observed_sponsored_success(world, capsys):
    chain, _ = world
    code, out = run(capsys, "send", "--key", "A", *APP, "--yes")
    assert code == 0 and "observed outcome:" in out and len(chain.sent()) == 1


def test_send_2_when_the_prediction_is_a_failure_and_nothing_is_sent(world, capsys):
    chain, _ = world
    code, out = run(capsys, "send", "--key", "C", *APP, "--yes")
    assert code == 2 and "not sent" in out and not chain.sent()


def test_send_4_when_unknown_and_force_does_not_override_it(world, capsys):
    chain, _ = world
    chain.fail_rpc(
        "eth_call",
        to="0x8c8bd92385a2945b1c9dc3e6e33b4b24e09c0983",
        code=-32603,
        message="internal error",
    )
    code, out = run(capsys, "send", "--key", "A", *APP, "--yes", "--force")
    assert code == 4 and "never overrides an unknown" in out and not chain.sent()


def test_send_2_when_the_node_refuses(world, capsys):
    chain, _ = world
    chain.refuse_send = "errcode: 80004 errmsg: INVALID_ACCOUNT_ADDRESS"
    code, out = run(capsys, "send", "--key", "A", *APP, "--yes")
    assert code == 2 and "node refused" in out


def test_send_2_when_mined_but_failed(world, capsys):
    chain, _ = world
    code, out = run(
        capsys,
        "send",
        "--key",
        "A",
        "--sponsor",
        "challenge",
        "--app-run",
        "0",
        "--gas",
        "150000",
        "--yes",
        "--force",
    )
    assert code == 2 and "APP_REVERT_QUOTA_BURNED" in out and len(chain.sent()) == 1


def test_send_2_when_mined_but_not_sponsored(world, capsys):
    chain, _ = world
    code, out = run(capsys, "send", "--key", "C", *APP, "--yes", "--force")
    assert code == 2 and "REJECTED_INCLUDED" in out


def test_send_3_when_sent_but_not_confirmed(world, capsys, monkeypatch):
    chain, _ = world
    monkeypatch.setattr(cli, "wait_for_receipt", lambda *a, **k: None)
    code, out = run(capsys, "send", "--key", "A", *APP, "--yes")
    assert code == 3 and "Do not resend" in out and len(chain.sent()) == 1


def test_send_4_when_the_key_is_missing(world, capsys):
    (cli.pathlib.Path(".env")).write_text("")
    assert run(capsys, "send", "--key", "A", *APP)[0] == 4


# ---- size


def test_size_codes(world, capsys):
    _, addr = world
    assert run(capsys, "size", "--from", addr["A"], "--app-run", "1")[0] == 0
    assert run(capsys, "size", "--from", addr["C"], "--app-run", "1")[0] == 2


def test_size_4_when_unknown(world, capsys):
    chain, addr = world
    chain.fail_rpc("eth_getProof", code=-32603, message="internal error")
    assert run(capsys, "size", "--from", addr["A"], "--app-run", "1")[0] == 4


# ---- flags


def test_payer_data_and_gas_units_flags(world, capsys):
    chain, addr = world
    code, out = run(
        capsys, "send", "--key", "A", *APP, "--payer-data", "0x0102", "--gas-units", "1000", "--yes"
    )
    assert code == 0 and list(chain.txs.values())[0]["payerData"] == "0x0102"


@pytest.mark.parametrize("bad", ["0x1", "zz", "0xgg"])
def test_a_bad_payer_data_flag_exits_2(world, capsys, bad):
    with pytest.raises(SystemExit) as e:
        cli.main(["preflight", "--key", "A", *APP, "--payer-data", bad])
    assert e.value.code == 2
