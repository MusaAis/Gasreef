"""gasreef-mcp: the pending nonce tag, watch status, payer_data and failed reads (BUG-03, 6.2)."""
import io
import json

import pytest

from agent2_support import PROS, make_monitor

from gasreef import mcp_server
from gasreef.decide import Facts, predict
from gasreef.challenge import VAULT_STATUS
from gasreef.mcp_server import TOOLS, serve


def req(method, params=None, id=1):
    m = {"jsonrpc": "2.0", "id": id, "method": method}
    if params is not None:
        m["params"] = params
    return json.dumps(m)


def call(rpc, name, args=None):
    out = io.StringIO()
    serve([req("tools/call", {"name": name, "arguments": args or {}})], out, rpc)
    return json.loads(out.getvalue())


def payload(reply):
    assert reply["result"]["isError"] is False, reply
    return json.loads(reply["result"]["content"][0]["text"])


def error_text(reply):
    assert reply["result"]["isError"] is True, reply
    return reply["result"]["content"][0]["text"]


@pytest.fixture
def world():
    chain, addr, env = make_monitor(1000)
    return chain, chain.rpc(), addr


def nonce_tags(chain):
    return [p[1] for m, p in chain.calls if m == "eth_getTransactionCount"]


# ---- BUG-03: the nonce is read with the block tag "pending" ----------------------------------

def test_preflight_reads_the_nonce_with_the_pending_tag(world):
    chain, rpc, addr = world
    out = payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 1, "gas": 150000}))
    assert set(nonce_tags(chain)) == {"pending"} and out["nonce"] == 1


def test_size_reads_the_nonce_with_the_pending_tag(world):
    chain, rpc, addr = world
    payload(call(rpc, "size", {"from": addr["A"], "app_run": 1}))
    tags = nonce_tags(chain)
    assert tags and set(tags) == {"pending"}


def test_a_supplied_nonce_wins_only_when_it_is_larger(world):
    chain, rpc, addr = world  # the node's pending nonce for A is 1
    assert payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 1, "nonce": 5}))["nonce"] == 5
    assert payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 1, "nonce": 0}))["nonce"] == 1
    assert "'nonce'" in error_text(call(rpc, "preflight", {"from": addr["A"], "nonce": -1}))


def test_no_nonce_read_uses_the_latest_tag(world):
    chain, rpc, addr = world
    for name in ("preflight", "size"):
        call(rpc, name, {"from": addr["A"], "app_run": 1})
    assert "latest" not in nonce_tags(chain)


# ---- payer_data and the checklist fields ------------------------------------------------------

def test_payer_data_reaches_the_sponsor_check(world):
    chain, rpc, addr = world
    payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 1, "payer_data": "0xabcd"}))
    sponsor_calls = [p[0]["data"] for m, p in chain.calls if m == "eth_call"
                     and p[0]["to"].lower() == mcp_server.SPONSORS["challenge"].lower()]
    assert any("abcd" in d for d in sponsor_calls)


@pytest.mark.parametrize("bad", ["abcd", "0xabc", "0xzz", 12])
def test_payer_data_must_be_hex(world, bad):
    chain, rpc, addr = world
    text = error_text(call(rpc, "preflight", {"from": addr["A"], "payer_data": bad}))
    assert "'payer_data'" in text and len(text) < 200


def test_library_arguments_are_passed_only_when_supplied(world, monkeypatch):
    chain, rpc, addr = world
    seen = []

    def new_preflight(rpc, ctx, sponsor, *, payer_data=None, nonce=None):
        seen.append({"payer_data": payer_data, "nonce": nonce, "ctx_data": ctx.payer_data})
        return {"verdict": predict(_facts()), "facts": _facts(), "headline": "Sponsored: ok",
                "checks": [{"id": "chain"}]}

    monkeypatch.setattr(mcp_server, "preflight", new_preflight)
    out = payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 1}))
    assert seen[-1] == {"payer_data": None, "nonce": None, "ctx_data": b""}
    assert out["headline"] == "Sponsored: ok" and out["checks"] == [{"id": "chain"}]
    payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 1, "payer_data": "0x01",
                                    "nonce": 3}))
    assert seen[-1] == {"payer_data": b"\x01", "nonce": 3, "ctx_data": b"\x01"}


def _facts():
    return Facts(True, 1, 10**14, decision="Approved")


def test_the_old_library_signature_still_works(world, monkeypatch):
    chain, rpc, addr = world
    real = mcp_server.preflight

    def old_preflight(rpc, ctx, sponsor):  # no payer_data, no nonce
        res = real(rpc, ctx, sponsor)
        return {k: v for k, v in res.items() if k not in ("headline", "checks")}

    monkeypatch.setattr(mcp_server, "preflight", old_preflight)
    out = payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 1, "payer_data": "0x01",
                                          "nonce": 3}))
    assert out["outcome"] == "SPONSORED_OK" and out["nonce"] == 3
    assert "headline" not in out and "checks" not in out


# ---- watch ---------------------------------------------------------------------------------------

def test_watch_reports_a_blocked_vault():
    chain, addr, env = make_monitor(100)
    out = payload(call(chain.rpc(), "watch", {"window": 40, "accounts": [addr["A"]]}))
    assert out["status"] == "BLOCKED" and out["water_level_wei"] == 400 * PROS
    assert "estimate" in out["water_level_note"] and out["gas_units"] == 20_000_000_000
    assert out["vault_reason"] == "locked balance is below the estimated water level"
    assert any("vault BLOCKED" in a for a in out["alerts"])


def test_watch_reports_ok_and_warn():
    chain, addr, env = make_monitor(1000)
    assert payload(call(chain.rpc(), "watch", {"window": 40}))["status"] == "OK"
    chain, addr, env = make_monitor(410)
    out = payload(call(chain.rpc(), "watch", {"window": 40}))
    assert out["status"] == "WARN" and out["alerts"]


def test_watch_blocks_on_a_paused_registry_and_a_pending_exit():
    chain, addr, env = make_monitor(1000)
    chain.paused = True
    assert payload(call(chain.rpc(), "watch", {"window": 40}))["status"] == "BLOCKED"
    chain, addr, env = make_monitor(1000)
    chain.exit_wei = PROS
    out = payload(call(chain.rpc(), "watch", {"window": 40}))
    assert out["status"] == "BLOCKED" and out["vault_reason"] == "a sponsor exit is pending"


def test_watch_gas_units_and_the_optional_floor():
    chain, addr, env = make_monitor(410)
    out = payload(call(chain.rpc(), "watch", {"window": 40, "gas_units": 10_000_000_000}))
    assert out["status"] == "OK" and out["water_level_wei"] == 200 * PROS
    out = payload(call(chain.rpc(), "watch", {"window": 40, "gas_units": 10_000_000_000,
                                              "min_vault": 5000}))
    assert out["status"] == "WARN" and "configured minimum" in out["alerts"][0]


def test_watch_failed_vault_read_is_an_error_result():
    chain, addr, env = make_monitor(1000)
    chain.fail_selectors = {VAULT_STATUS}
    reply = call(chain.rpc(), "watch", {"window": 40})
    body = json.loads(error_text(reply))
    assert body["status"] == "UNKNOWN" and "the vault could not be read" in body["alerts"]
    assert body["water_level_wei"] is None


def test_watch_rpc_failure_is_a_short_error_result():
    chain, addr, env = make_monitor(1000)
    chain.fail_methods = {"eth_blockNumber"}
    text = error_text(call(chain.rpc(), "watch", {"window": 40}))
    assert text.startswith("RPC error:") and len(text) <= mcp_server.MAX_ERROR_CHARS


def test_watch_argument_errors_are_short():
    chain, addr, env = make_monitor(1000)
    for args, needle in [({"gas_units": 0}, "'gas_units'"), ({"min_vault": -1}, "'min_vault'"),
                         ({"min_vault": "x"}, "'min_vault'")]:
        text = error_text(call(chain.rpc(), "watch", args))
        assert needle in text and len(text) < 200


# ---- the schema ----------------------------------------------------------------------------------

def schema(name):
    return next(t for t in TOOLS if t["name"] == name)["inputSchema"]


def test_the_schema_offers_payer_data_nonce_and_gas_units():
    pre = schema("preflight")["properties"]
    assert pre["payer_data"]["type"] == "string" and "nonce" in pre
    assert "gas_units" in schema("watch")["properties"] and "min_vault" in schema("watch")["properties"]
    assert "default" not in schema("watch")["properties"]["min_vault"]


def test_every_schema_is_closed_and_every_tool_is_read_only():
    assert [t["name"] for t in TOOLS] == ["preflight", "explain", "size", "budget", "watch"]
    for t in TOOLS:
        assert t["inputSchema"]["additionalProperties"] is False
        assert t["annotations"]["readOnlyHint"] is True


def test_the_server_sends_nothing(world):
    chain, rpc, addr = world
    for name, args in [("preflight", {"from": addr["A"], "app_run": 1}),
                       ("size", {"from": addr["A"], "app_run": 1}),
                       ("watch", {"window": 40})]:
        call(rpc, name, args)
    assert "eth_sendRawTransaction" not in chain.methods()
