import json

from gasreef.checkproof import run_for_record
from gasreef.checks import pros, pros9
from gasreef.decide import Outcome, classify
from gasreef.rpc import Rpc, RpcError
from gasreef.scan import scan


def test_rate_limit_retry_sends_the_same_request_again():
    bodies = []

    def transport(url, body, timeout):
        bodies.append(body)
        if len(bodies) == 1:
            return 200, json.dumps({"error": {"code": -32011, "message": "Request too fast"}})
        return 200, json.dumps({"result": "0x1"})

    assert Rpc("http://x", transport=transport, sleep=lambda s: None).call("eth_chainId") == "0x1"
    assert isinstance(bodies[1], bytes) and bodies[0] == bodies[1]


def test_reply_without_a_result_is_an_error():
    for reply in ('{"jsonrpc":"2.0","id":1}', "[]"):
        rpc = Rpc("http://x", transport=lambda *a, r=reply: (200, r), sleep=lambda s: None)
        try:
            rpc.call("eth_chainId")
        except RpcError as error:
            assert error.maybe_delivered
        else:
            raise AssertionError(reply)


def test_receipt_without_a_type_is_unknown():
    assert classify({"receipt": {"status": "0x1"}}).outcome == Outcome.UNKNOWN


def test_amounts_are_exact_and_keep_their_sign():
    assert pros(-34233000000000) == "-0.000034233"
    assert pros9(-34233000000000) == "-0.000034233"
    assert pros9(9_007_199_254_740_993 * 10**9) == "9007199.254740993"


def test_record_selects_the_run_it_covers():
    runs = ["proof/run-20261211T174630Z.json", "proof/run-20261214T214457Z.json"]
    assert run_for_record(runs, "proof/replay") == runs[0]
    assert run_for_record(runs, "proof/missing") is None


def test_scan_flags_short_key_names_phrases_and_url_credentials(tmp_path):
    value = "ab" * 32
    words = " ".join(["abandon"] * 11 + ["about"])
    bad = {
        "a.js": f"const pk = '{value}';",
        "b.json": f'{{"key": "{value}"}}',
        "c.txt": f"mnemonic = {words}",
        "d.txt": "https://user:" + "token@rpc.example/v1",
    }
    good = {"e.json": f'{{"tx_hash": "0x{value}"}}', "f.txt": "https://rpc.example/v1"}
    for name, text in {**bad, **good}.items():
        (tmp_path / name).write_text(text)
    assert sorted(path for path, _ in scan(str(tmp_path), [])[1]) == sorted(bad)
