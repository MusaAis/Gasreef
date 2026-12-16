"""Write fixtures/shared/*.json from the Python code, which is the source of truth.

Run `make fixtures` to rewrite the files. `tests/test_shared_fixtures.py` rebuilds them in
memory and fails when a file on disk differs. Every command case holds the RPC answers the
command read, in the record format of gasreef/replay.py, plus the exit code and the JSON the
real command printed.

Integers above 9007199254740991 are written as decimal strings, so any JSON reader keeps them exact.
"""

import contextlib
import io
import json
import os
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from fakes_guard import GWEI, Chain  # noqa: E402

from gasreef import (  # noqa: E402
    challenge,
    checks,
    cli,
    decide,
    events,
    gas,
    mcp_server,
    networks,
    replay,
    watch,
)
from gasreef.abi import ALLOWANCE_OF_SELECTOR, WILLPAY_SELECTOR  # noqa: E402
from gasreef.rpc import Rpc  # noqa: E402
from gasreef.runner import address_of  # noqa: E402

OUT = ROOT / "fixtures" / "shared"
SAFE = 2**53 - 1
PROS = 10**18
KEYS = {"A": "0x" + "11" * 32, "B": "0x" + "22" * 32, "C": "0x" + "33" * 32}
ADDR = {k: address_of(v) for k, v in KEYS.items()}
NOTE = "Integers above 9007199254740991 are decimal strings."


def canon(value):
    """Plain JSON data with large integers as decimal strings."""
    if isinstance(value, bool) or value is None or isinstance(value, (str, float)):
        return value
    if isinstance(value, int):
        return str(value) if abs(value) > SAFE else value
    if isinstance(value, dict):
        return {str(k): canon(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [canon(v) for v in value]
    if hasattr(value, "value"):  # an Enum
        return canon(value.value)
    raise TypeError(f"not plain data: {type(value).__name__}")


def doc(cases):
    return {"version": 1, "note": NOTE, "cases": cases}


# ---- a captured run of the real command -------------------------------------------------------


class Capture:
    """Wraps a transport and keeps every answer, in the record format of gasreef/replay.py."""

    def __init__(self, inner):
        self.inner, self.entries = inner, {}

    def __call__(self, url, body, timeout):
        req = json.loads(body)
        method, params = req["method"], req.get("params", [])
        status, text = self.inner(url, body, timeout)
        entry = self.entries.setdefault(
            replay._key(method, params), {"method": method, "params": params, "answers": []}
        )
        entry["answers"].append(replay.Recorder._clean(url, status, text))
        return status, text

    def record(self):
        entries = [self.entries[k] for k in sorted(self.entries)]
        return {"format": replay.FORMAT, "request": {}, "entries": entries}


class BlockChain(Chain):
    """A Chain that also lists the transactions of a block, as a node does for (number, true)."""

    def __init__(self, accounts, budgets):
        super().__init__(accounts, budgets)
        self.extra = {}  # block number -> transactions that other senders put in the block

    def handle(self, method, params):
        if method == "eth_getBlockByNumber" and params and params[0] != "latest" and params[1]:
            number = int(params[0], 16)
            txs = [
                {"hash": h, "from": t["from"], "to": self.receipts[h]["to"]}
                for h, t in self.txs.items()
                if int(self.receipts[h]["blockNumber"], 16) == number
            ]
            return {"number": params[0], "transactions": txs + self.extra.get(number, [])}
        return super().handle(method, params)


def world(cls=Chain, **tweaks):
    chain = cls(list(ADDR.values()), {ADDR["A"]: 2 * 10**16, ADDR["B"]: 10**16})
    for k, v in tweaks.items():
        setattr(chain, k, v)
    return chain


def run_cli(transport, argv):
    """Run one command in an empty folder that holds only the dummy test keys.

    The folder keeps the command from reading a real `.env`, and no GASREEF_* variable of the
    caller reaches it, so the output is the same on every machine.
    """
    rpc = Rpc("http://fake", transport=transport, sleep=lambda s: None)
    saved = cli.make_rpc
    cli.make_rpc = lambda args, env: rpc
    held = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith("GASREEF_")}
    home = os.getcwd()
    out = io.StringIO()
    try:
        with tempfile.TemporaryDirectory() as folder:
            lines = "".join(f"GASREEF_KEY_{k}={v}\n" for k, v in KEYS.items())
            (pathlib.Path(folder) / ".env").write_text(lines)
            os.chdir(folder)
            with contextlib.redirect_stdout(out):
                code = cli.main(argv)
    finally:
        os.chdir(home)
        os.environ.update(held)
        cli.make_rpc = saved
    return code, out.getvalue()


def replayed(record, argv):
    with tempfile.TemporaryDirectory() as d:
        (pathlib.Path(d) / replay.RECORD_FILE).write_text(json.dumps(record))
        return run_cli(replay.Replayer(d), argv)


def command_case(name, chain, argv, what):
    cap = Capture(chain.transport)
    code, out = run_cli(cap, argv)
    record = cap.record()
    again = replayed(record, argv)
    assert again == (code, out), f"{name}: the record does not reproduce the command"
    return {
        "name": name,
        "input": {"argv": argv, "what": what},
        "rpc": canon(record),
        "expect": {"exit": code, "json": canon(json.loads(out))},
    }


# ---- sections ---------------------------------------------------------------------------------


def preflight_cases():
    a, b, c = ADDR["A"], ADDR["B"], ADDR["C"]
    app = networks.REFERENCE_APP
    base = ["preflight", "--sponsor", "challenge", "--json"]

    def pf(sender, *extra):
        return [*base, "--from", sender, *extra]

    run1 = ["--app-run", "1", "--gas", "150000"]
    cases = [
        ("sponsored-ok", world(), pf(a, *run1), "a call the sponsor approves"),
        ("app-reverts", world(), pf(a, "--app-run", "0", "--gas", "150000"), "run(0) reverts"),
        (
            "value-declined",
            world(),
            pf(
                a,
                "--to",
                app,
                "--data",
                "0xa444f5e9" + "00" * 31 + "01",
                "--value",
                "1",
                "--gas",
                "150000",
            ),
            "a value the sponsor declines",
        ),
        ("gas-above-cap", world(), pf(a, "--app-run", "1", "--gas", "350000"), "gas above the cap"),
        ("no-budget", world(), pf(c, *run1), "an account with no budget"),
        ("fee-cap-above-vault-cap", world(), pf(b, *run1, "--max-fee", str(30 * GWEI)), "fee cap"),
        (
            "vault-below-water-level",
            world(vault=100 * PROS, vhist={1000: 100 * PROS}),
            pf(a, *run1),
            "a vault below the estimated water level",
        ),
        (
            "read-fails-activation",
            world(fail={"eth_getProof": "node error"}),
            pf(a, *run1),
            "a failed account read gives UNKNOWN",
        ),
        (
            "estimate-fails",
            world(fail={"eth_estimateGas": "node error"}),
            pf(a, *run1),
            "a failed gas estimate is recorded in gas-size; the verdict follows the other checks",
        ),
    ]
    return doc([command_case(n, ch, argv, w) for n, ch, argv, w in cases])


def size_cases():
    a, c = ADDR["A"], ADDR["C"]
    base = ["size", "--sponsor", "challenge", "--app-run", "1", "--json", "--from"]
    cases = [
        (
            "sized-for-a",
            world(),
            [*base, a],
            "the smallest safe request for an account with budget",
        ),
        ("no-budget", world(), [*base, c], "no size when the sponsor does not approve"),
        (
            "estimate-fails",
            world(fail={"eth_estimateGas": "node error"}),
            [*base, a],
            "a failed gas estimate",
        ),
        (
            "vault-below-water-level",
            world(vault=100 * PROS, vhist={1000: 100 * PROS}),
            [*base, a],
            "a blocked vault",
        ),
    ]
    return doc([command_case(n, ch, argv, w) for n, ch, argv, w in cases])


def explain_cases():
    chain = world(BlockChain)
    tmp = pathlib.Path(tempfile.mkdtemp())
    (tmp / ".env").write_text("".join(f"GASREEF_KEY_{k}={v}\n" for k, v in KEYS.items()))
    cwd = os.getcwd()
    os.chdir(tmp)
    try:
        code, _ = run_cli(
            chain.transport,
            ["verify", "--broadcast", "--out", str(tmp / "p"), "--proof-md", str(tmp / "P.md")],
        )
        assert code == 0, "the verify run on the fake chain must pass"
    finally:
        os.chdir(cwd)
    hashes = list(chain.txs)
    labels = ["c-spoof", "a-value", "a-gascap", "a-selector", "a-revert", "b-control"]
    assert len(hashes) == 6
    cases = []
    for lab, h in zip(labels, hashes, strict=True):
        for sponsor in ("challenge", None):
            argv = ["explain", h, "--json"] + (["--sponsor", sponsor] if sponsor else [])
            cases.append(
                command_case(
                    f"{lab}-{sponsor or 'no-sponsor'}",
                    chain,
                    argv,
                    f"scenario {lab} read with sponsor {sponsor}",
                )
            )
    for sponsor in ("warmup", "core"):
        argv = ["explain", hashes[5], "--json", "--sponsor", sponsor]
        cases.append(
            command_case(
                f"b-control-as-{sponsor}",
                chain,
                argv,
                f"the control read as another sponsor kind ({sponsor})",
            )
        )

    def edited(listing=None):
        other = world(BlockChain)
        other.txs, other.hist, other.block = dict(chain.txs), dict(chain.hist), chain.block
        other.receipts = json.loads(json.dumps(chain.receipts))
        rc = other.receipts[hashes[5]]
        rc["logs"], rc["payer"] = [], networks.WARMUP_SPONSOR.lower()
        if listing:
            other.extra[int(rc["blockNumber"], 16)] = listing
        return other

    argv = ["explain", hashes[5], "--json", "--sponsor", "warmup"]
    cases.append(
        command_case(
            "sponsor-without-event-balance-unchanged",
            edited(),
            argv,
            "no known event; the payer and the sender balance show who paid",
        )
    )
    sender = chain.txs[hashes[5]]["from"]
    busy = [{"hash": "0x" + "cd" * 32, "from": sender, "to": "0x" + "99" * 20}]
    cases.append(
        command_case(
            "same-block-traffic-stays-unknown",
            edited(busy),
            argv,
            "another transaction from the sender in the same block",
        )
    )
    cases.append(
        command_case("not-found", chain, ["explain", "0x" + "ab" * 32, "--json"], "no such tx")
    )
    return doc(cases)


FACT_CASES = {
    "account-missing": dict(account_exists=False, willpay=1, charge=10**14),
    "willpay-reject": dict(account_exists=True, willpay=0, charge=10**14),
    "willpay-unread": dict(account_exists=True, willpay=None, charge=10**14),
    "allowance-low": dict(
        account_exists=True, willpay=1, charge=10**14, allowance_remaining=10**13
    ),
    "app-reverts": dict(account_exists=True, willpay=1, charge=10**14, app_call_reverts=True),
    "ok": dict(account_exists=True, willpay=1, charge=10**14, app_call_reverts=False),
    "decision-wrong-selector": dict(
        account_exists=True, willpay=0, charge=10**14, decision="WrongSelector"
    ),
    "fee-above-cap": dict(
        account_exists=True,
        willpay=1,
        charge=10**14,
        decision="Approved",
        max_fee=30 * GWEI,
        vault_cap=20 * GWEI,
    ),
    "gas-below-estimate": dict(
        account_exists=True,
        willpay=1,
        charge=10**14,
        decision="Approved",
        gas_limit=20000,
        estimated_gas=36575,
    ),
    "gas-far-above-need": dict(
        account_exists=True,
        willpay=1,
        charge=10**14,
        decision="Approved",
        gas_limit=300000,
        estimated_gas=36575,
    ),
}
RC = {"type": "0x53", "from": "0x" + "11" * 20}
EV = {"kind": "QuotaReserved", "charged": 10, "remaining": 5}
OBS_CASES = {
    "send-error": ({"send_error": {"errname": "INVALID_ACCOUNT_ADDRESS", "message": ""}}, None),
    "no-receipt": ({}, None),
    "ordinary-tx": ({"receipt": {"type": "0x2", "status": "0x1"}}, None),
    "event-ok": (
        {"receipt": dict(RC, status="0x1"), "approval_events": [EV], "event_based": True},
        None,
    ),
    "event-revert": (
        {"receipt": dict(RC, status="0x0"), "approval_events": [EV], "event_based": True},
        None,
    ),
    "event-declined": (
        {"receipt": dict(RC, status="0x0"), "approval_events": [], "event_based": True},
        None,
    ),
    "payer-sponsor-ok": (
        {
            "receipt": dict(RC, status="0x1", payer=networks.WARMUP_SPONSOR.lower()),
            "quota_charged": 7,
        },
        networks.WARMUP_SPONSOR,
    ),
    "payer-sponsor-revert": (
        {"receipt": dict(RC, status="0x0", payer=networks.WARMUP_SPONSOR.lower())},
        networks.WARMUP_SPONSOR,
    ),
    "payer-is-sender": (
        {"receipt": dict(RC, status="0x1", payer=RC["from"])},
        networks.WARMUP_SPONSOR,
    ),
    "payer-other": (
        {"receipt": dict(RC, status="0x1", payer="0x" + "22" * 20)},
        networks.WARMUP_SPONSOR,
    ),
}


def classify_cases():
    cases = []
    for name, facts in FACT_CASES.items():
        v = decide.predict(decide.Facts(**facts))
        cases.append(
            {
                "name": f"predict-{name}",
                "input": {"kind": "predict", "facts": canon(facts)},
                "expect": canon(
                    {"outcome": v.outcome, "reasons": v.reasons, "quota_charge": v.quota_charge}
                ),
            }
        )
    for name, (obs, sponsor) in OBS_CASES.items():
        v = decide.classify(obs, sponsor)
        cases.append(
            {
                "name": f"classify-{name}",
                "input": {"kind": "classify", "obs": obs, "sponsor": sponsor},
                "expect": canon(
                    {"outcome": v.outcome, "reasons": v.reasons, "quota_charge": v.quota_charge}
                ),
            }
        )
    return doc(cases)


def gas_cases():
    cases = []
    for sponsor in (networks.WARMUP_SPONSOR, networks.CORE_SPONSOR, networks.CHALLENGE_SPONSOR):
        for estimate in (None, 20000, 36575, 90000):
            for margin, cap in ((1.2, None), (1.5, None), (1.2, 40000)):
                got = gas.advise(sponsor, estimate, margin, cap)
                cases.append(
                    {
                        "name": f"advise-{sponsor[:8]}-{estimate}-{margin}-{cap}",
                        "input": {
                            "sponsor": sponsor,
                            "estimate": estimate,
                            "margin": margin,
                            "cap": cap,
                        },
                        "expect": canon(got),
                    }
                )
    for baseline in (21000, 34266, 60000, 150000):
        for margin, cap in ((1.2, None), (1.1, 35000)):
            cases.append(
                {
                    "name": f"recommend-{baseline}-{margin}-{cap}",
                    "input": {"baseline": baseline, "margin": margin, "cap": cap},
                    "expect": gas.recommend_gas(baseline, margin, cap),
                }
            )
    return doc(cases)


def wrapped(path, kind):
    rows = json.loads((ROOT / "web" / "fixtures" / path).read_text())
    return doc(
        [
            {
                "name": f"{kind}-{i}",
                "input": {k: v for k, v in r.items() if k not in ("status", "reason")},
                "expect": {k: v for k, v in r.items() if k in ("status", "reason")},
            }
            for i, r in enumerate(rows)
        ]
    )


def constants():
    def sel(name):
        return getattr(challenge, name)

    return doc(
        [
            {
                "name": "constants",
                "input": {},
                "expect": {
                    "chain_id": networks.CHAIN_ID,
                    "addresses": {
                        "warmup": networks.WARMUP_SPONSOR,
                        "core": networks.CORE_SPONSOR,
                        "challenge": networks.CHALLENGE_SPONSOR,
                        "registry": networks.REGISTRY,
                        "reference_app": networks.REFERENCE_APP,
                    },
                    "selectors": {
                        "app_run": networks.APP_RUN_SELECTOR,
                        "will_pay": WILLPAY_SELECTOR,
                        "allowance_of": ALLOWANCE_OF_SELECTOR,
                        **{
                            n.lower(): sel(n)
                            for n in (
                                "CHECK_PAYMENT",
                                "REMAINING_BUDGET",
                                "GRANTED",
                                "PAUSED",
                                "ALLOWED_TARGET",
                                "ALLOWED_SELECTOR",
                                "MAX_GAS_LIMIT",
                                "VAULT_STATUS",
                                "LOCKED_BALANCE_OF",
                                "MAX_GAS_PRICE_OF",
                                "WITHDRAWAL_OF",
                            )
                        },
                    },
                    "topics": {
                        "sponsored": events.SPONSORED_TOPIC,
                        "quota_reserved": events.QUOTA_RESERVED_TOPIC,
                        "targeted_sponsored": events.TARGETED_SPONSORED_TOPIC,
                    },
                    "decisions": challenge.DECISIONS,
                    "check_ids": list(checks.IDS),
                    "check_statuses": ["PASS", "WARN", "FAIL", "UNKNOWN"],
                    "outcomes": [o.value for o in decide.Outcome],
                },
            }
        ]
    )


def commands():
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
        cli.main(["--help"])
    groups = re.findall(r"\{([a-z0-9,-]+)\}", out.getvalue())
    names = next(g for g in groups if "doctor" in g.split(",")).split(",")
    return doc(
        [
            {
                "name": "commands",
                "input": {},
                "expect": {
                    "commands": names,
                    "exit_codes": {
                        "ok": cli.OK_EXIT,
                        "failed": cli.FAILED_EXIT,
                        "undetermined": cli.UNDETERMINED_EXIT,
                    },
                },
            }
        ]
    )


def pointers():
    audit = {
        "name": "audit-record",
        "input": {"record": "proof/audit", "argv": ["audit", "--replay", "proof/audit"]},
        "expect": {"report": "proof/audit/report.json"},
    }
    proof = {
        "name": "check-proof-record",
        "input": {"record": "proof/replay", "proof": "proof/run-20261211T174630Z.json"},
        "expect": {"report": "proof/replay/report.json"},
    }
    return doc([audit]), doc([proof])


def watch_cases():
    """The monitor's verdict on report dicts, plus one recorded `watch` run on the fake chain."""
    vault = {
        "locked_wei": 10**21,
        "max_gas_price_wei": 20 * GWEI,
        "pending_exit_wei": 0,
        "paused": False,
        "burn_wei": 0,
    }
    good = {"label": "A", "budget_wei": 10**16, "calls_left": 60}
    empty = {"label": "C", "budget_wei": 0, "calls_left": 0}
    unread = {
        "locked_wei": None,
        "max_gas_price_wei": None,
        "pending_exit_wei": None,
        "paused": None,
    }
    rows = [
        ("ok", {"vault": vault, "accounts": [good]}, {}),
        ("warn-account-empty", {"vault": vault, "accounts": [empty]}, {}),
        ("ok-empty-account-allowed", {"vault": vault, "accounts": [empty]}, {"allow_empty": ["C"]}),
        ("warn-few-calls", {"vault": vault, "accounts": [dict(good, calls_left=3)]}, {}),
        ("warn-log-windows-failed", {"vault": vault, "accounts": [], "log_windows_failed": 2}, {}),
        ("warn-below-minimum", {"vault": vault, "accounts": []}, {"min_vault_wei": 10**22}),
        ("warn-thin-vault", {"vault": dict(vault, locked_wei=410 * PROS), "accounts": []}, {}),
        ("blocked-below-water", {"vault": dict(vault, locked_wei=100 * PROS), "accounts": []}, {}),
        ("blocked-paused", {"vault": dict(vault, paused=True), "accounts": []}, {}),
        ("blocked-exit-pending", {"vault": dict(vault, pending_exit_wei=PROS), "accounts": []}, {}),
        (
            "blocked-beats-unreadable",
            {"vault": dict(vault, locked_wei=100 * PROS, pending_exit_wei=None), "accounts": []},
            {},
        ),
        ("unknown-vault-unread", {"vault": unread, "accounts": []}, {}),
        ("unknown-paused-unread", {"vault": dict(vault, paused=None), "accounts": []}, {}),
        (
            "warn-account-budget-unread",
            {"vault": vault, "accounts": [dict(good, budget_wei=None)]},
            {},
        ),
    ]
    cases = []
    for name, report, options in rows:
        kwargs = {k: tuple(v) if k == "allow_empty" else v for k, v in options.items()}
        result = watch.evaluate(report, **kwargs)
        cases.append(
            {
                "name": "evaluate-" + name,
                "input": {"kind": "evaluate", "report": canon(report), "options": canon(options)},
                "expect": canon(result.to_dict()),
            }
        )
    chain = world()
    cases.append(
        command_case(
            "watch-challenge-recorded",
            chain,
            ["watch", "--json", "--sponsor", "challenge", "--window", "40", "--allow-empty", "C"],
            "the pool report of the challenge sponsor on the fake chain",
        )
    )
    return cases


def build():
    audit, proof = pointers()
    return {
        "constants.json": constants(),
        "classify.json": classify_cases(),
        "checks.json": preflight_cases(),
        "sizer.json": size_cases(),
        "explain.json": explain_cases(),
        "gas.json": gas_cases(),
        "sim.json": wrapped("sim.json", "sim"),
        "vault.json": wrapped("vault.json", "vault"),
        "audit.json": audit,
        "replay.json": proof,
        "mcp_tools.json": doc([{"name": "tools", "input": {}, "expect": canon(mcp_server.TOOLS)}]),
        "cli.json": commands(),
        "watch.json": doc(watch_cases()),
    }


def render(obj):
    return json.dumps(obj, indent=1, sort_keys=True) + "\n"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, obj in build().items():
        (OUT / name).write_text(render(obj))
        print(f"wrote fixtures/shared/{name}")


if __name__ == "__main__":
    main()
