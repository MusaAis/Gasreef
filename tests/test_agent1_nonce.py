"""BUG-03: anything signed or predicted reads the nonce with block tag "pending" (contract C5)."""

import pytest

from gasreef import Call, guarded_send
from gasreef.decide import Outcome
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.preflight import build_context, preflight, resolve_nonce
from gasreef.probe import run_data
from gasreef.runner import send_sponsored

from test_agent1_support import GWEI, make_world

RUN1 = Call(REFERENCE_APP, 0, run_data(1))
GAS = 45_000


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr("gasreef.runner.time.sleep", lambda s: None)


def nonce_tags(chain):
    return [p[1] for m, p in chain.calls if m == "eth_getTransactionCount"]


def test_next_send_uses_the_next_nonce_after_an_unmined_transaction():
    chain, rpc, keys, addr = make_world()
    base = chain.nonce[addr["A"].lower()]
    chain.unmined[addr["A"].lower()] = 1  # one transaction is known to the node and not mined
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=GAS, max_fee=GWEI)
    assert (
        r.state == "confirmed"
        and int(chain.txs[r.hash]["nonce"], 16) == base + 1
        and r.nonce == base + 1
    )


def test_without_an_unmined_transaction_the_nonce_is_the_confirmed_one():
    chain, rpc, keys, addr = make_world()
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=GAS, max_fee=GWEI)
    assert int(chain.txs[r.hash]["nonce"], 16) == chain.nonce[addr["A"].lower()] - 1


def test_no_nonce_read_uses_the_latest_tag():
    chain, rpc, keys, addr = make_world()
    guarded_send(
        rpc, keys["A"], CHALLENGE_SPONSOR, RUN1
    )  # sizing and preflight both read the nonce
    assert nonce_tags(chain) and set(nonce_tags(chain)) == {"pending"}


def test_a_caller_nonce_below_the_nodes_is_raised():
    chain, rpc, keys, addr = make_world()
    chain.unmined[addr["A"].lower()] = 2
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=GAS, max_fee=GWEI, nonce=0)
    assert r.nonce == 3 and int(chain.txs[r.hash]["nonce"], 16) == 3
    assert next(c for c in r.checks if c["id"] == "nonce")["status"] == "WARN"


def test_a_caller_nonce_above_the_nodes_is_kept_and_warned():
    chain, rpc, keys, addr = make_world()
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=GAS, max_fee=GWEI, nonce=9)
    assert r.nonce == 9 and next(c for c in r.checks if c["id"] == "nonce")["status"] == "WARN"


def test_preflight_returns_the_context_that_was_checked():
    chain, rpc, _, addr = make_world()
    chain.unmined[addr["A"].lower()] = 1
    res = preflight(rpc, build_context(addr["A"], 1, GAS, GWEI, [RUN1]), CHALLENGE_SPONSOR)
    assert (
        res["ctx"].nonce == 2 and res["facts"].nonce_pending == 2 and res["facts"].nonce_given == 1
    )
    assert res["verdict"].outcome == Outcome.SPONSORED_OK


def test_resolve_nonce_never_goes_below_the_node():
    chain, rpc, _, addr = make_world()
    assert resolve_nonce(rpc, addr["A"], 0)[0] == 1 and resolve_nonce(rpc, addr["A"], 5)[0] == 5


def test_the_runner_reads_the_pending_nonce_too():
    chain, rpc, keys, addr = make_world()
    chain.unmined[addr["A"].lower()] = 3
    out = send_sponsored(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, GAS, GWEI, wait_seconds=0)
    assert out["nonce"] == 4 and "latest" not in nonce_tags(chain)
