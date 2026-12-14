"""FEAT-03: the smallest safe gas limit comes from a pinned-block binary search."""

import pytest

from gasreef import Call
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.preflight import build_context
from gasreef.probe import run_data
from gasreef.sizer import (
    FOUND,
    SEARCH_UNKNOWN,
    UNCONSTRAINED,
    FAILS_AT_CEILING,
    search_min_gas,
    size,
)

from test_agent1_support import GWEI, make_world

RUN1 = Call(REFERENCE_APP, 0, run_data(1))


def ctx_for(addr):
    return build_context(addr["A"], 1, 100_000, GWEI, [RUN1])


@pytest.mark.parametrize("floor", [21_001, 34_000, 36_575, 150_000, 299_999, 300_000])
def test_search_finds_the_exact_minimum(floor):
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = floor
    r = search_min_gas(rpc, ctx_for(addr), CHALLENGE_SPONSOR, 300_000)
    assert (r.status, r.min_gas) == (FOUND, floor)


def test_all_simulations_use_one_block_number():
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = 36_000
    r = search_min_gas(rpc, ctx_for(addr), CHALLENGE_SPONSOR, 300_000)
    tags = {tag for tag, has_gas in chain.eth_call_blocks if has_gas}
    assert tags == {hex(r.block)} and r.block == 1000 and r.simulations >= 3


def test_the_search_follows_the_state_at_the_pinned_block():
    """A first call in a period costs more than later ones. The pinned block decides which."""
    chain, rpc, _, addr = make_world()
    chain.sim_floor_by_block = {1000: 58_730, 1003: 41_995}
    assert search_min_gas(rpc, ctx_for(addr), CHALLENGE_SPONSOR, 300_000).min_gas == 58_730
    chain.block = 1003
    assert search_min_gas(rpc, ctx_for(addr), CHALLENGE_SPONSOR, 300_000).min_gas == 41_995


def test_an_unknown_error_stops_the_search():
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = 36_000
    chain.fail_rpc("eth_call", field="gas", skip=4, code=-32603, message="internal error")
    r = search_min_gas(rpc, ctx_for(addr), CHALLENGE_SPONSOR, 300_000)
    assert r.status == SEARCH_UNKNOWN and r.min_gas is None and "internal error" in r.reason
    assert r.simulations == 5  # the failing simulation is the last one


@pytest.mark.parametrize("skip", [0, 1])
def test_an_unknown_error_at_the_ends_stops_the_search(skip):
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = 36_000
    chain.fail_rpc("eth_call", field="gas", skip=skip, timeout=True)
    assert search_min_gas(rpc, ctx_for(addr), CHALLENGE_SPONSOR, 300_000).status == SEARCH_UNKNOWN


def test_an_unreadable_block_number_is_unknown():
    chain, rpc, _, addr = make_world()
    chain.fail_rpc("eth_blockNumber", code=-32603, message="internal error")
    assert search_min_gas(rpc, ctx_for(addr), CHALLENGE_SPONSOR, 300_000).status == SEARCH_UNKNOWN


def test_a_node_that_ignores_gas_is_reported_not_trusted():
    chain, rpc, _, addr = make_world()  # no floor: the call succeeds at 21,000 gas
    r = search_min_gas(rpc, ctx_for(addr), CHALLENGE_SPONSOR, 300_000)
    assert r.status == UNCONSTRAINED and r.min_gas is None


def test_a_call_that_fails_at_every_gas_limit():
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = 400_000  # above the ceiling
    assert search_min_gas(rpc, ctx_for(addr), CHALLENGE_SPONSOR, 300_000).status == FAILS_AT_CEILING


def test_size_uses_the_simulation_with_a_ten_percent_margin():
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = 36_000
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert s.ok and s.gas_source == "simulation" and s.min_gas == 36_000
    assert s.gas_limit == 39_600 and s.reservation_wei == 39_600 * s.max_fee_per_gas
    assert any(
        "smallest limit that simulated successfully" in n and "block 1000" in n for n in s.notes
    )
    assert s.to_dict()["gas_source"] == "simulation" and s.to_dict()["min_gas"] == 36_000


def test_size_is_capped_at_the_sponsor_gas_limit_cap():
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = 295_000  # 1.1x is above the 300,000 cap
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert s.gas_limit == 300_000 and s.gas_source == "simulation"


def test_size_falls_back_to_the_table_and_says_so():
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = 36_000
    chain.fail_rpc("eth_call", field="gas", skip=0, times=1, code=-32603, message="internal error")
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert s.gas_source == "table" and s.min_gas is None
    assert any("table of measured gas" in n and "internal error" in n for n in s.notes)


def test_default_world_labels_the_table_source():
    _, rpc, _, addr = make_world()
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert s.ok and s.gas_source == "table" and s.gas_limit == 43_890
    assert any("table of measured gas" in n for n in s.notes)


def test_sized_gas_is_never_below_what_the_sponsored_simulation_needs():
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = 50_000
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert s.ok and s.gas_limit >= 50_000 and s.expected_gas == 50_000
