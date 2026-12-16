"""gasreef-mcp: protocol handling and the five read-only tools, against a fake RPC."""

import io
import json
import pathlib
import subprocess
import sys

import pytest

from gasreef import Call, guarded_send, mcp_server
from gasreef.gas import recommend_gas
from gasreef.mcp_server import TOOLS, handle_line, serve
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.probe import run_data

from fakes_guard import GWEI, make_world

NEED = recommend_gas(36575)
ROOT = pathlib.Path(__file__).parent.parent


def req(method, params=None, id=1):
    m = {"jsonrpc": "2.0", "id": id, "method": method}
    if params is not None:
        m["params"] = params
    return json.dumps(m)


def ask(rpc, *lines):
    out = io.StringIO()
    serve(list(lines), out, rpc)
    return [json.loads(x) for x in out.getvalue().splitlines()]


def call(rpc, name, args=None, id=1):
    (reply,) = ask(
        rpc, req("tools/call", {"name": name, "arguments": args if args is not None else {}}, id)
    )
    return reply


def payload(reply):
    assert reply["result"]["isError"] is False, reply
    return json.loads(reply["result"]["content"][0]["text"])


def error_text(reply):
    assert reply["result"]["isError"] is True, reply
    return reply["result"]["content"][0]["text"]


@pytest.fixture
def world():
    return make_world()


# ---- protocol -----------------------------------------------------------------------------------


def test_initialize_echoes_the_client_protocol_version(world):
    chain, rpc, _, _ = world
    (r,) = ask(
        rpc,
        req(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        ),
    )
    assert r["jsonrpc"] == "2.0" and r["id"] == 1
    res = r["result"]
    assert res["protocolVersion"] == "2025-03-26" and res["capabilities"] == {"tools": {}}
    assert res["serverInfo"]["name"] == "gasreef" and res["serverInfo"]["version"]


def test_initialize_without_a_version_falls_back(world):
    (r,) = ask(world[1], req("initialize", {}))
    assert r["result"]["protocolVersion"] == "2024-11-05"


def test_notifications_get_no_reply_and_ping_works(world):
    chain, rpc, _, _ = world
    replies = ask(
        rpc,
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        req("ping", id="p1"),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/unknown", "params": {}}),
        "",
        "   ",
    )
    assert replies == [{"jsonrpc": "2.0", "id": "p1", "result": {}}]  # a string id is echoed as is


def test_tools_list_has_five_read_only_tools_and_no_send(world):
    (r,) = ask(world[1], req("tools/list"))
    tools = r["result"]["tools"]
    assert [t["name"] for t in tools] == ["preflight", "explain", "size", "budget", "watch"]
    for t in tools:
        assert (
            t["description"]
            and t["inputSchema"]["type"] == "object"
            and t["inputSchema"]["additionalProperties"] is False
        )
        assert t["annotations"]["readOnlyHint"] is True and "send" not in t["name"]
        assert set(t["inputSchema"].get("required", [])) <= set(t["inputSchema"]["properties"])
    assert (
        TOOLS[0]["inputSchema"]["required"] == ["from"]
        and "key" not in TOOLS[0]["inputSchema"]["properties"]
    )
    assert not any(
        "key" in json.dumps(t["inputSchema"]["properties"]).lower().replace("keyless", "")
        for t in tools
    )


def test_protocol_errors(world):
    chain, rpc, _, _ = world
    parse = json.loads(handle_line("{not json", rpc))
    assert parse["error"]["code"] == -32700 and parse["id"] is None
    assert json.loads(handle_line("[]", rpc))["error"]["code"] == -32600
    assert json.loads(handle_line("42", rpc))["error"]["code"] == -32600
    assert json.loads(handle_line('{"jsonrpc":"2.0","id":3}', rpc))["error"]["code"] == -32600
    (r,) = ask(rpc, req("resources/list", id=9))
    assert r["error"]["code"] == -32601 and r["id"] == 9
    (r,) = ask(rpc, req("tools/list", [1, 2]))
    assert r["error"]["code"] == -32602


def test_unknown_tool_is_a_protocol_error_and_bad_arguments_are_tool_errors(world):
    chain, rpc, _, _ = world
    (r,) = ask(rpc, req("tools/call", {"name": "send", "arguments": {}}))
    assert r["error"]["code"] == -32602 and "unknown tool" in r["error"]["message"]
    (r,) = ask(rpc, req("tools/call", {"arguments": {}}))
    assert r["error"]["code"] == -32602
    (r,) = ask(rpc, req("tools/call", {"name": "budget", "arguments": [1]}))
    assert "arguments must be an object" in error_text(r)


def test_batches(world):
    chain, rpc, _, _ = world
    out = json.loads(
        handle_line(
            "["
            + req("ping", id=1)
            + ","
            + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
            + ","
            + req("ping", id=2)
            + "]",
            rpc,
        )
    )
    assert [x["id"] for x in out] == [1, 2]
    assert (
        handle_line(
            "[" + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "]", rpc
        )
        is None
    )


def test_every_output_line_is_one_json_rpc_message(world):
    chain, rpc, _, addr = world
    out = io.StringIO()
    serve(
        [
            req("initialize", {"protocolVersion": "x"}),
            req("tools/list", id=2),
            req("tools/call", {"name": "size", "arguments": {"from": addr["A"], "app_run": 1}}, 3),
            "garbage",
        ],
        out,
        rpc,
    )
    lines = out.getvalue().split("\n")
    assert lines[-1] == "" and len(lines) == 5
    for line in lines[:-1]:
        assert json.loads(line)["jsonrpc"] == "2.0" and "\n" not in line


# ---- tools --------------------------------------------------------------------------------------


def test_preflight_tool_approves_and_declines(world):
    chain, rpc, _, addr = world
    ok = payload(
        call(
            rpc,
            "preflight",
            {"from": addr["A"], "sponsor": "challenge", "app_run": 1, "gas": 150000},
        )
    )
    assert (
        ok["outcome"] == "SPONSORED_OK"
        and ok["sender"] == addr["A"]
        and ok["quota_charge"] == 150000 * GWEI
    )
    assert ok["facts"]["decision"] == "Approved" and ok["nonce"] == 1
    no = payload(
        call(rpc, "preflight", {"from": addr["C"], "app_run": "1", "gas": "150000"})
    )  # challenge is the default sponsor
    assert (
        no["outcome"] == "REJECTED_BY_SPONSOR" and no["facts"]["decision"] == "InsufficientBudget"
    )
    assert not chain.sent()


def test_preflight_tool_auto_gas_and_revert(world):
    chain, rpc, _, addr = world
    auto = payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 1, "auto_gas": True}))
    assert auto["gas_limit"] == NEED and auto["outcome"] == "SPONSORED_OK"
    rev = payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 0, "gas": 150000}))
    assert rev["outcome"] == "APP_REVERT_QUOTA_BURNED"


def test_preflight_tool_matches_the_library(world):
    from gasreef import build_context, preflight

    chain, rpc, _, addr = world
    ctx = build_context(addr["A"], 1, 150000, GWEI, [Call(REFERENCE_APP, 0, run_data(1))])
    lib = preflight(rpc, ctx, CHALLENGE_SPONSOR)
    tool = payload(call(rpc, "preflight", {"from": addr["A"], "app_run": 1, "gas": 150000}))
    assert (
        tool["outcome"] == lib["verdict"].outcome.value
        and tool["reasons"] == lib["verdict"].reasons
    )


def test_explain_tool(world):
    chain, rpc, keys, addr = world
    sent = guarded_send(
        rpc,
        keys["A"],
        CHALLENGE_SPONSOR,
        Call(REFERENCE_APP, 0, run_data(1)),
        gas=NEED,
        max_fee=GWEI,
    )
    rep = payload(call(rpc, "explain", {"hash": sent.hash, "sponsor": "challenge"}))
    assert rep["verdict"]["outcome"] == "SPONSORED_OK" and rep["quota"]["charged"] == NEED * GWEI
    assert (
        rep["charge_equals_gas_limit_x_max_fee"] is True
        and rep["from"].lower() == addr["A"].lower()
    )
    assert (
        payload(call(rpc, "explain", {"hash": sent.hash}))["verdict"]["outcome"] == "SPONSORED_OK"
    )


def test_explain_tool_errors(world):
    chain, rpc, _, _ = world
    assert "transaction not found" in error_text(call(rpc, "explain", {"hash": "0x" + "ab" * 32}))
    assert "64 hex digits" in error_text(call(rpc, "explain", {"hash": "0x12"}))
    assert "64 hex digits" in error_text(call(rpc, "explain", {}))
    assert "'sponsor'" in error_text(
        call(rpc, "explain", {"hash": "0x" + "ab" * 32, "sponsor": "nobody"})
    )


def test_size_tool(world):
    chain, rpc, _, addr = world
    rep = payload(call(rpc, "size", {"from": addr["A"], "app_run": 1}))
    assert (
        rep["recommended"] is True and rep["gas_limit"] == NEED and rep["max_fee_per_gas"] == GWEI
    )
    assert rep["current"]["reservation_wei"] == 100000 * GWEI and any(
        "base fee rises" in n for n in rep["notes"]
    )
    no = payload(call(rpc, "size", {"from": addr["C"], "app_run": 1}))
    assert (
        no["recommended"] is False
        and no["gas_limit"] is None
        and no["decision"] == "InsufficientBudget"
    )
    assert not chain.sent()


def test_budget_tool(world):
    chain, rpc, _, addr = world
    rep = payload(call(rpc, "budget", {"accounts": [addr["A"], addr["C"]], "gas": 150000}))
    assert rep["policy"]["max_gas_limit"] == 300000 and rep["policy"]["paused"] is False
    rows = {r["address"]: r for r in rep["accounts"]}
    assert rows[addr["A"]]["budget_wei"] == 2 * 10**16 and rows[addr["A"]][
        "calls_left"
    ] == 2 * 10**16 // (150000 * GWEI)
    assert rows[addr["C"]]["budget_wei"] == 0 and rows[addr["C"]]["calls_left"] == 0
    assert payload(call(rpc, "budget"))["accounts"] == []


def test_watch_tool(world):
    chain, rpc, keys, addr = world
    guarded_send(
        rpc,
        keys["A"],
        CHALLENGE_SPONSOR,
        Call(REFERENCE_APP, 0, run_data(1)),
        gas=NEED,
        max_fee=GWEI,
    )
    rep = payload(call(rpc, "watch", {"window": 40, "accounts": [addr["A"], addr["C"]]}))
    assert rep["reservations_in_window"] == 1 and rep["vault"]["locked_wei"] is not None
    assert [a["label"] for a in rep["accounts"]] == ["X1", "X2"] and isinstance(rep["alerts"], list)
    assert any(
        "X2: no budget left" in a for a in rep["alerts"]
    )  # unknown is never healthy, and an empty budget alerts


def test_watch_tool_limits_the_window_and_accounts(world):
    chain, rpc, _, addr = world
    assert "'window'" in error_text(call(rpc, "watch", {"window": mcp_server.MAX_WINDOW + 1}))
    assert "'accounts'" in error_text(
        call(rpc, "watch", {"accounts": [addr["A"]] * (mcp_server.MAX_ACCOUNTS + 1)})
    )
    assert "'accounts'" in error_text(call(rpc, "watch", {"accounts": ["0x12"]}))
    assert "eth_getLogs" not in chain.methods()


@pytest.mark.parametrize(
    "tool,args,needle",
    [
        ("preflight", {}, "'from' is required"),
        ("preflight", {"from": "0x12"}, "'from' must be an address"),
        ("preflight", {"from": "0x" + "a" * 40, "sponsor": "nobody"}, "'sponsor'"),
        ("preflight", {"from": "0x" + "a" * 40, "gas": -1}, "'gas'"),
        ("preflight", {"from": "0x" + "a" * 40, "gas": True}, "'gas'"),
        ("preflight", {"from": "0x" + "a" * 40, "gas": 1.5}, "'gas'"),
        ("preflight", {"from": "0x" + "a" * 40, "data": "0xabc"}, "'data'"),
        ("preflight", {"from": "0x" + "a" * 40, "to": "nope"}, "'to'"),
        (
            "preflight",
            {"from": "0x" + "a" * 40, "app_run": 1, "to": "0x" + "b" * 40},
            "cannot be combined",
        ),
        ("preflight", {"from": "0x" + "a" * 40, "auto_gas": "yes"}, "'auto_gas'"),
        ("size", {"from": "0x" + "a" * 40, "margin": 0.5}, "'margin'"),
        ("size", {"from": "0x" + "a" * 40, "app_run": -1}, "'app_run'"),
    ],
)
def test_bad_arguments_return_a_short_tool_error(world, tool, args, needle):
    chain, rpc, _, _ = world
    text = error_text(call(rpc, tool, args))
    assert needle in text and len(text) < 200 and not chain.sent()


def test_rpc_failure_is_a_short_tool_error(world):
    chain, rpc, _, addr = world
    chain.fail["eth_getTransactionCount"] = "x" * 2000
    text = error_text(call(rpc, "preflight", {"from": addr["A"], "app_run": 1}))
    assert text.startswith("RPC error:") and len(text) <= mcp_server.MAX_ERROR_CHARS


def test_an_unexpected_exception_does_not_leak_details(world, monkeypatch):
    chain, rpc, _, addr = world

    def boom(rpc, args):
        raise KeyError("secret-value")

    monkeypatch.setitem(mcp_server.HANDLERS, "size", boom)
    text = error_text(call(rpc, "size", {"from": addr["A"]}))
    assert text == "internal error: KeyError" and "secret" not in text


def test_tools_never_send(world):
    chain, rpc, _, addr = world
    for name, args in [
        ("preflight", {"from": addr["A"], "app_run": 1}),
        ("size", {"from": addr["A"], "app_run": 1}),
        ("budget", {"accounts": [addr["A"]]}),
        ("watch", {"window": 40}),
    ]:
        call(rpc, name, args)
    assert not chain.sent() and "eth_sendRawTransaction" not in chain.methods()


# ---- isolation ----------------------------------------------------------------------------------


def test_the_server_module_has_no_path_to_a_key_or_a_send():
    src = pathlib.Path(mcp_server.__file__).read_text()
    for banned in (
        "load_env",
        "GASREEF_KEY",
        "eth_sendRawTransaction",
        "from .tx",
        "from .runner",
        "from .guard",
        "sign(",
        "private_key",
    ):
        assert banned not in src, banned


def test_real_stdio_session_keeps_stdout_clean_and_ignores_keys(tmp_path):
    secret = "0x" + "11" * 32
    (tmp_path / ".env").write_text(f"GASREEF_KEY_A={secret}\n")
    lines = (
        "\n".join(
            [
                req("initialize", {"protocolVersion": "2025-06-18"}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                req("tools/list", id=2),
                req("ping", id=3),
                "not json",
            ]
        )
        + "\n"
    )
    env = {"PATH": "", "GASREEF_KEY_A": secret, "GASREEF_RPC_URL": "http://127.0.0.1:9"}
    done = subprocess.run(
        [sys.executable, "-m", "gasreef.mcp_server"],
        input=lines,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        timeout=60,
    )
    assert done.returncode == 0 and done.stderr == ""
    out = done.stdout.splitlines()
    assert len(out) == 4 and all(json.loads(x)["jsonrpc"] == "2.0" for x in out)
    assert secret[2:] not in done.stdout and "127.0.0.1" not in done.stdout
    assert json.loads(out[0])["result"]["protocolVersion"] == "2025-06-18"


def test_a_stray_print_cannot_reach_the_protocol_stream(tmp_path):
    code = (
        "import sys, gasreef.mcp_server as m\n"
        "orig = m.handle_message\n"
        "def noisy(msg, rpc):\n"
        "    print('stray text')\n"
        "    return orig(msg, rpc)\n"
        "m.handle_message = noisy\n"
        "sys.exit(m.main([]))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        input=req("ping") + "\n",
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=60,
    )
    assert (
        json.loads(done.stdout) == {"jsonrpc": "2.0", "id": 1, "result": {}}
        and "stray text" in done.stderr
    )
