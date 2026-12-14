"""The web fixtures for the three-way result and the vault rule match the Python modules."""

import json
import pathlib
import unittest

from gasreef.simclass import classify_sim_error
from gasreef.vault import judge_vault

FIXTURES = pathlib.Path(__file__).resolve().parents[1] / "web" / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text())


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

    def test_checklist_cases_keep_contract_ids(self):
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
