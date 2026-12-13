import json
import pathlib
import unittest

from gasreef import events
from gasreef.decide import classify

ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


class WebParity(unittest.TestCase):
    def test_fixtures_match_classify(self):
        for case in json.loads((WEB / "fixtures" / "classify.json").read_text()):
            rc = case["receipt"]
            logs = events.approval_events(rc) if rc else []
            got = classify({"receipt": rc, "approval_events": logs,
                            "sender_delta_wei": case["delta"]})
            self.assertEqual(
                (got.outcome.value, got.quota_charge),
                (case["outcome"], case["charge"]), case["name"])

    def test_topics_match(self):
        js = (WEB / "core.js").read_text()
        for topic in (events.SPONSORED_TOPIC, events.QUOTA_RESERVED_TOPIC,
                      events.TARGETED_SPONSORED_TOPIC):
            self.assertIn(topic, js)
