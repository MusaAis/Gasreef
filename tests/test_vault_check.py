"""preflight reads the sponsor vault and judges it with the shared vault rule."""

import hashlib  # noqa: F401  (kept out of the keccak check below on purpose)

import pytest
from Crypto.Hash import keccak

from gasreef import Call, guarded_send
from gasreef import challenge
from gasreef.decide import Outcome
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP, WARMUP_SPONSOR
from gasreef.preflight import build_context, collect_facts, preflight
from gasreef.probe import run_data

from fakes_guard import GWEI, make_world

PROS = 10**18
RUN1 = Call(REFERENCE_APP, 0, run_data(1))


def pf(rpc, addr, **kw):
    return preflight(
        rpc, build_context(addr["A"], 1, 45_000, GWEI, [RUN1]), CHALLENGE_SPONSOR, **kw
    )


def check(res, id_):
    return next(c for c in res["checks"] if c["id"] == id_)


def test_empty_vault_is_refused():
    chain, rpc, keys, addr = make_world()
    chain.vault = 0
    chain.vhist = {1000: 0}
    res = pf(rpc, addr)
    assert res["verdict"].outcome == Outcome.REJECTED_PRE_INCLUSION
    c = check(res, "vault")
    assert c["status"] == "FAIL" and "locked balance is 0" in c["detail"] and c["fix"]
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=45_000, max_fee=GWEI)
    assert r.state == "refused" and not chain.sent()


def test_below_water_level_is_refused_and_says_estimate():
    chain, rpc, _, addr = make_world()
    chain.vault = chain.vhist[1000] = 399 * PROS  # cap 20 gwei gives 400 PROS
    res = pf(rpc, addr)
    assert res["verdict"].outcome == Outcome.REJECTED_PRE_INCLUSION
    d = check(res, "vault")["detail"]
    assert "below the estimated water level" in d and "estimate" in d and "20,000,000,000 gas" in d


def test_thin_margin_warns_and_does_not_block():
    chain, rpc, _, addr = make_world()  # default vault 410 PROS, cap 20 gwei: under 5% above 400
    res = pf(rpc, addr)
    assert res["verdict"].outcome == Outcome.SPONSORED_OK
    assert check(res, "vault")["status"] == "WARN"
    assert any("5% above" in r for r in res["verdict"].reasons)


def test_healthy_vault_passes():
    chain, rpc, _, addr = make_world()
    chain.vault = chain.vhist[1000] = 1000 * PROS
    assert check(pf(rpc, addr), "vault")["status"] == "PASS"


def test_pending_exit_is_refused_by_the_exit_check():
    chain, rpc, _, addr = make_world()
    chain.vault = chain.vhist[1000] = 1000 * PROS
    chain.pending_exit = 1 * PROS
    res = pf(rpc, addr)
    assert res["verdict"].outcome == Outcome.REJECTED_PRE_INCLUSION
    assert check(res, "exit")["status"] == "FAIL" and check(res, "vault")["status"] == "PASS"
    assert "1 PROS" in check(res, "exit")["detail"]


def test_a_paused_sponsor_is_declined_by_its_own_decision():
    chain, rpc, _, addr = make_world()
    chain.vault = chain.vhist[1000] = 1000 * PROS
    chain.paused = True
    res = pf(rpc, addr)
    assert res["verdict"].outcome == Outcome.REJECTED_BY_SPONSOR
    assert check(res, "vault")["status"] == "PASS"
    assert "Paused" in check(res, "sponsor-decision")["detail"]


def test_zero_gas_price_cap_is_refused():
    chain, rpc, _, addr = make_world()
    chain.vault_cap = 0
    res = pf(rpc, addr)
    assert res["verdict"].outcome == Outcome.REJECTED_PRE_INCLUSION


def test_failed_vault_read_is_unknown():
    chain, rpc, keys, addr = make_world()
    chain.fail_rpc(
        "eth_call", selector=challenge.VAULT_STATUS, code=-32603, message="internal error"
    )
    res = pf(rpc, addr)
    assert res["verdict"].outcome == Outcome.UNKNOWN
    assert [check(res, i)["status"] for i in ("fee-cap", "vault", "exit")] == ["UNKNOWN"] * 3
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=45_000, max_fee=GWEI)
    assert r.state == "refused" and not chain.sent()


def test_failed_paused_read_is_unknown():
    chain, rpc, _, addr = make_world()
    chain.fail_rpc("eth_call", selector=challenge.PAUSED, empty=True)
    assert pf(rpc, addr)["verdict"].outcome == Outcome.UNKNOWN


def test_gas_units_is_configurable():
    chain, rpc, _, addr = make_world()
    chain.vault = chain.vhist[1000] = 399 * PROS
    assert pf(rpc, addr)["verdict"].outcome == Outcome.REJECTED_PRE_INCLUSION
    res = pf(rpc, addr, gas_units=10_000_000_000)  # water level 200 PROS
    assert (
        res["verdict"].outcome == Outcome.SPONSORED_OK
        and "10,000,000,000 gas" in check(res, "vault")["detail"]
    )


def test_min_vault_warns():
    chain, rpc, _, addr = make_world()
    chain.vault = chain.vhist[1000] = 1000 * PROS
    res = pf(rpc, addr, min_vault_wei=2000 * PROS)
    assert (
        check(res, "vault")["status"] == "WARN" and res["verdict"].outcome == Outcome.SPONSORED_OK
    )


# ---- sponsors without their own vault view read the SponsorRegistry


def warmup_ctx(addr):
    return build_context(addr["A"], 1, 100_000, GWEI, [Call(addr["A"], 0, b"")])


def test_registry_reads_serve_the_warmup_sponsor():
    chain, rpc, _, addr = make_world()
    chain.vault = chain.vhist[1000] = 1000 * PROS
    facts = collect_facts(rpc, warmup_ctx(addr), WARMUP_SPONSOR)
    assert facts.vault_source == "registry" and facts.vault_locked_wei == 1000 * PROS
    assert facts.vault_cap == 20 * GWEI and facts.vault_exit_wei == 0 and facts.vault_status == "OK"
    res = preflight(rpc, warmup_ctx(addr), WARMUP_SPONSOR)
    assert res["verdict"].outcome == Outcome.SPONSORED_OK
    assert "pause state is not read" in check(res, "vault")["detail"]


def test_registry_empty_vault_blocks_the_warmup_sponsor():
    chain, rpc, _, addr = make_world()
    chain.vault = chain.vhist[1000] = 0
    assert (
        preflight(rpc, warmup_ctx(addr), WARMUP_SPONSOR)["verdict"].outcome
        == Outcome.REJECTED_PRE_INCLUSION
    )


@pytest.mark.parametrize(
    "selector", [challenge.LOCKED_BALANCE_OF, challenge.MAX_GAS_PRICE_OF, challenge.WITHDRAWAL_OF]
)
def test_each_registry_read_failing_is_unknown(selector):
    chain, rpc, _, addr = make_world()
    chain.vault = chain.vhist[1000] = 1000 * PROS
    chain.fail_rpc("eth_call", selector=selector, code=-32603, message="internal error")
    res = preflight(rpc, warmup_ctx(addr), WARMUP_SPONSOR)
    assert res["verdict"].outcome == Outcome.UNKNOWN and check(res, "vault")["status"] == "UNKNOWN"


def test_registry_selectors_are_the_keccak_of_their_signatures():
    def sel(sig):
        return "0x" + keccak.new(digest_bits=256, data=sig.encode()).hexdigest()[:8]

    assert challenge.LOCKED_BALANCE_OF == sel("lockedBalanceOf(address)")
    assert challenge.MAX_GAS_PRICE_OF == sel("maxGasPriceOf(address)")
    assert challenge.WITHDRAWAL_OF == sel("withdrawalOf(address)")
    assert challenge.VAULT_STATUS == sel("vaultStatus()")
