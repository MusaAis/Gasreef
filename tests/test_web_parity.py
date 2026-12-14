"""The web fixtures for the three-way result and the vault rule match the Python modules."""

import json
import pathlib
import unittest

from gasreef.abi import Call
from gasreef.networks import APP_RUN_SELECTOR, CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.preflight import build_context, preflight
from gasreef.rpc import Rpc
from gasreef.simclass import classify_sim_error
from gasreef.vault import judge_vault

FIXTURES = pathlib.Path(__file__).resolve().parents[1] / "web" / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text())


def _node(answers):
    """A transport that answers from a fixture, keyed the way web/test/guard.js keys it."""

    def transport(url, body, timeout):
        req = json.loads(body)
        method, params = req["method"], req.get("params", [])
        key = method
        if method == "eth_call":
            paid = "payer" in params[0]
            key = "eth_call:" + ("sponsored" if paid else params[0]["data"][:10])
        reply = answers.get(key, {"error": {"code": -32000, "message": "not in the fixture"}})
        return 200, json.dumps(reply)

    return transport


class SharedRules(unittest.TestCase):
    def test_sim_vectors(self):
        for case in load("sim.json"):
            got = classify_sim_error(case["code"], case["message"])
            self.assertEqual(got.value, case["status"], case)

    def test_vault_vectors(self):
        for case in load("vault.json"):
            minimum = case["min_vault_wei"]
            got = judge_vault(
                int(case["locked_wei"]),
                int(case["cap_wei"]),
                int(case["exit_wei"]),
                case["paused"],
                min_vault_wei=None if minimum is None else int(minimum),
            )
            self.assertEqual((got.status, got.reason), (case["status"], case["reason"]), case)

    def test_checklist_cases_give_the_same_verdict_as_the_web_page(self):
        fixtures = load("predict_new.json")
        for case in fixtures["cases"]:
            answers = dict(fixtures["base"], **case["answers"])
            nonce = int(answers["eth_getTransactionCount"].get("result", "0x0"), 16)
            data = bytes.fromhex(APP_RUN_SELECTOR[2:]) + int(fixtures["n"]).to_bytes(32, "big")
            ctx = build_context(
                fixtures["sender"], nonce, 150000, 10**9, [Call(REFERENCE_APP, 0, data)]
            )
            rpc = Rpc("fake", max_rps=10**9, transport=_node(answers), sleep=lambda s: None)
            res = preflight(rpc, ctx, CHALLENGE_SPONSOR)
            got = {c["id"]: c["status"] for c in res["checks"]}
            self.assertEqual(
                (res["verdict"].outcome.value, got),
                (case["outcome"], case["checks"]),
                case["name"],
            )

    def test_checklist_cases_keep_check_ids(self):
        order = [
            "chain",
            "activated",
            "nonce",
            "fee-cap",
            "vault",
            "exit",
            "sponsor-decision",
            "quota",
            "target-sim",
            "sponsored-sim",
            "gas-size",
        ]
        for case in load("predict_new.json")["cases"]:
            ids = list(case["checks"])
            self.assertEqual(ids, [i for i in order if i in ids], case["name"])


if __name__ == "__main__":
    unittest.main()
