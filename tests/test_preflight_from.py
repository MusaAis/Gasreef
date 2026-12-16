"""preflight --from: a public address instead of a key."""

import json

import pytest

from gasreef import cli
from gasreef.rpc import Rpc

from fakes_guard import make_world

APP = ["--sponsor", "challenge", "--app-run", "1", "--gas", "150000", "--json"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    chain, rpc, keys, addr = make_world()
    (tmp_path / ".env").write_text("".join(f"GASREEF_KEY_{x}={k}\n" for x, k in keys.items()))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli,
        "make_rpc",
        lambda args, env: Rpc("http://fake", transport=chain.transport, sleep=lambda s: None),
    )
    return chain, addr, tmp_path


def run(capsys, *argv):
    code = cli.main(list(argv))
    return code, capsys.readouterr()


def test_keyless_verdict_equals_keyed_verdict_with_an_empty_environment(world, capsys, monkeypatch):
    chain, addr, tmp = world
    code, keyed = run(capsys, "preflight", "--key", "A", *APP)
    assert code == 0
    (tmp / ".env").unlink()  # nothing on disk and no key variables: the keyless path needs neither
    monkeypatch.delenv("GASREEF_KEY_A", raising=False)
    code, keyless = run(capsys, "preflight", "--from", addr["A"], *APP)
    assert code == 0
    assert json.loads(keyless.out) == json.loads(keyed.out)
    assert json.loads(keyless.out)["outcome"] == "SPONSORED_OK"


def test_from_never_looks_up_a_key(world, capsys, monkeypatch):
    chain, addr, _ = world
    monkeypatch.setattr(cli, "wallet", lambda *a: pytest.fail("a key was looked up"))
    code, out = run(capsys, "preflight", "--from", addr["B"], *APP)
    assert code == 0 and json.loads(out.out)["sender"] == addr["B"]


def test_from_reads_the_nonce_from_the_chain(world, capsys):
    chain, addr, _ = world
    chain.nonce[addr["A"].lower()] = 7
    run(capsys, "preflight", "--from", addr["A"], *APP)
    assert ("eth_getTransactionCount", [addr["A"], "pending"]) in chain.calls  # block tag "pending"
    assert not chain.sent()


def test_from_keeps_the_other_flags(world, capsys):
    chain, addr, _ = world
    # a decline: C has no budget
    code, out = run(capsys, "preflight", "--from", addr["C"], *APP)
    rep = json.loads(out.out)
    assert (
        code == 2
        and rep["outcome"] == "REJECTED_BY_SPONSOR"
        and rep["facts"]["decision"] == "InsufficientBudget"
    )  # exit code 2: predicted failure
    # a gas limit below the node estimate
    code, out = run(
        capsys,
        "preflight",
        "--from",
        addr["A"],
        "--sponsor",
        "challenge",
        "--app-run",
        "1",
        "--gas",
        "20000",
        "--json",
    )
    assert json.loads(out.out)["outcome"] == "APP_REVERT_QUOTA_BURNED"


def test_from_with_auto_gas_matches_the_keyed_path(world, capsys):
    chain, addr, _ = world
    _, keyed = run(
        capsys,
        "preflight",
        "--key",
        "A",
        "--sponsor",
        "challenge",
        "--app-run",
        "1",
        "--auto-gas",
        "--json",
    )
    _, keyless = run(
        capsys,
        "preflight",
        "--from",
        addr["A"],
        "--sponsor",
        "challenge",
        "--app-run",
        "1",
        "--auto-gas",
        "--json",
    )
    assert json.loads(keyless.out) == json.loads(keyed.out)
    assert (
        "auto gas:" in keyless.err and "auto gas:" not in keyless.out
    )  # json mode keeps stdout clean


def test_from_text_output(world, capsys):
    chain, addr, _ = world
    code, out = run(
        capsys,
        "preflight",
        "--from",
        addr["A"],
        "--sponsor",
        "challenge",
        "--app-run",
        "1",
        "--gas",
        "150000",
    )
    assert code == 0 and f"sender: {addr['A']}" in out.out and "outcome: SPONSORED_OK" in out.out


@pytest.mark.parametrize(
    "bad", ["0x123", "abc", "A" * 40, "0x" + "a" * 41, "0x" + "g" * 40, "", "0x" + "a" * 39]
)
def test_malformed_address_exits_2_with_a_clear_message(world, capsys, bad):
    with pytest.raises(SystemExit) as e:
        cli.main(["preflight", "--from", bad])
    assert e.value.code == 2
    assert "is not an address" in capsys.readouterr().err


def test_from_and_key_are_mutually_exclusive(world, capsys):
    chain, addr, _ = world
    with pytest.raises(SystemExit) as e:
        cli.main(["preflight", "--from", addr["A"], "--key", "A"])
    assert e.value.code == 2 and "not allowed with" in capsys.readouterr().err


def test_send_does_not_accept_from(world, capsys):
    chain, addr, _ = world
    with pytest.raises(SystemExit) as e:
        cli.main(["send", "--from", addr["A"]])
    assert e.value.code == 2 and not chain.sent()


def test_keyed_preflight_still_reports_a_missing_key(world, capsys):
    (world[2] / ".env").write_text("")
    code, out = run(capsys, "preflight")
    assert (
        code == 4 and "GASREEF_KEY_DEV is not set in .env" in out.out
    )  # exit code 4: could not determine
