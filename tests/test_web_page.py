import json
import pathlib
import unittest

from gasreef import challenge, events
from gasreef.abi import WILLPAY_SELECTOR, Call, PaymentContext, encode_will_pay
from gasreef.decide import Facts, classify, predict
from gasreef.gas import measured_max
from gasreef.networks import APP_RUN_SELECTOR, CHAIN_ID, CHALLENGE_SPONSOR, REFERENCE_APP

ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


class WebParity(unittest.TestCase):
    def test_fixtures_match_classify(self):
        for case in json.loads((WEB / "fixtures" / "classify.json").read_text()):
            rc = case["receipt"]
            logs = events.approval_events(rc) if rc else []
            got = classify(
                {"receipt": rc, "approval_events": logs, "sender_delta_wei": case["delta"]}
            )
            self.assertEqual(
                (got.outcome.value, got.quota_charge),
                (case["outcome"], case["charge"]),
                case["name"],
            )

    def test_topics_match(self):
        js = (WEB / "core.js").read_text()
        for topic in (
            events.SPONSORED_TOPIC,
            events.QUOTA_RESERVED_TOPIC,
            events.TARGETED_SPONSORED_TOPIC,
        ):
            self.assertIn(topic, js)

    def test_proof_copy_matches(self):
        original = ROOT / "proof" / "run-20261211T174630Z.json"
        self.assertEqual((WEB / "proof.json").read_bytes(), original.read_bytes())


class CheckParity(unittest.TestCase):
    def test_encoding_matches(self):
        fx = json.loads((WEB / "fixtures" / "predict.json").read_text())
        ctx = PaymentContext(
            CHAIN_ID,
            fx["sender"],
            3,
            150000,
            10**9,
            0,
            [Call(REFERENCE_APP, 0, bytes.fromhex(fx["data"]))],
        )
        self.assertEqual(encode_will_pay(ctx), fx["encoded"])

    def test_fixtures_match_predict(self):
        fx = json.loads((WEB / "fixtures" / "predict.json").read_text())
        for case in fx["cases"]:
            got = predict(Facts(**case["facts"]))
            self.assertEqual(got.outcome.value, case["outcome"], case["name"])

    def test_constants_match(self):
        js = (WEB / "check.js").read_text()
        for value in (
            challenge.CHECK_PAYMENT,
            challenge.REMAINING_BUDGET,
            challenge.VAULT_STATUS,
            challenge.PAUSED,
            WILLPAY_SELECTOR,
            APP_RUN_SELECTOR,
            CHALLENGE_SPONSOR,
            REFERENCE_APP,
        ):
            self.assertIn(value, js)
        self.assertIn(json.dumps(challenge.DECISIONS), js)
        self.assertIn(f"MEASURED = {measured_max(CHALLENGE_SPONSOR)}n", js)
