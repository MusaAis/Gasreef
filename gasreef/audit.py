"""Reconcile a sponsor's vault with the receipts, one block at a time.

For block N the vault change is locked(N-1) - locked(N). The amount owed is gasUsed x
effectiveGasPrice over the type 0x53 transactions in N that name the sponsor as payer and carry its
approval log. A block is MATCHED only when every read succeeded, nothing else could have written to
the vault, and the two are equal. Everything here is read-only.
"""

from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .abi import WILLPAY_SELECTOR
from .challenge import QUOTA_RESERVED_TOPIC, vault_status
from .events import SPONSORED_TOPIC, TARGETED_SPONSORED_TOPIC, approval_events
from .networks import CHAIN_ID, REGISTRY
from .rpc import Rpc, RpcError
from .watch import LOG_SPAN

MATCHED = "MATCHED"
NOT_RECONCILABLE = "NOT_RECONCILABLE"
UNEXPLAINED = "UNEXPLAINED"
UNKNOWN = "UNKNOWN"

APPROVAL_TOPICS = {SPONSORED_TOPIC, QUOTA_RESERVED_TOPIC, TARGETED_SPONSORED_TOPIC}


class AuditError(Exception):
    """The request cannot be audited, for example the RPC serves another chain."""


def _hx(v) -> Optional[int]:
    if not isinstance(v, str) or not v.startswith("0x"):
        return None
    try:
        return int(v, 16)
    except ValueError:
        return None


def _low(v) -> Optional[str]:
    return v.lower() if isinstance(v, str) else None


def _read(rpc: Rpc, method: str, params: list):
    """The RPC result, or None when the read failed."""
    try:
        return rpc.call(method, params)
    except RpcError:
        return None


def _logs(
    rpc: Rpc, address: str, lo: int, hi: int, topics: Optional[list] = None
) -> Optional[list]:
    flt: Dict[str, Any] = {"address": address, "fromBlock": hex(lo), "toBlock": hex(hi)}
    if topics:
        flt["topics"] = topics
    return _read(rpc, "eth_getLogs", [flt])


def find_activity(
    rpc: Rpc, sponsor: str, start: int, end: int
) -> Tuple[Dict[int, Set[str]], List[List[int]], List[str]]:
    """Blocks with an approval log of the sponsor, the spans not read, and why they failed."""
    found: Dict[int, Set[str]] = {}
    failed: List[List[int]] = []
    reasons: List[str] = []
    for lo in range(start, end + 1, LOG_SPAN):
        hi = min(lo + LOG_SPAN - 1, end)
        flt = {
            "address": sponsor,
            "fromBlock": hex(lo),
            "toBlock": hex(hi),
            "topics": [sorted(APPROVAL_TOPICS)],
        }
        try:
            logs = rpc.call("eth_getLogs", [flt])
        except RpcError as e:
            logs = None
            reason = f"log read failed: {str(e)[:140]}"
            if reason not in reasons:
                reasons.append(reason)
        if logs is None:
            failed.append([lo, hi])
            continue
        for lg in logs:
            block, tx = _hx(lg.get("blockNumber")), _low(lg.get("transactionHash"))
            if block is None:
                failed.append([lo, hi])
                continue
            found.setdefault(block, set())
            if tx:
                found[block].add(tx)
    return found, failed, reasons


def locate(rpc: Rpc, hashes: Iterable[str]) -> Tuple[Dict[int, Set[str]], List[str]]:
    """The block of each transaction, and the hashes with no readable receipt."""
    found: Dict[int, Set[str]] = {}
    missing: List[str] = []
    for h in hashes:
        rc = _read(rpc, "eth_getTransactionReceipt", [h])
        block = _hx(rc.get("blockNumber")) if rc else None
        if block is None:
            missing.append(h)
        else:
            found.setdefault(block, set()).add(h.lower())
    return found, missing


def _is_direct_will_pay(tx: dict, sponsor: str) -> bool:
    return _low(tx.get("to")) == sponsor and (tx.get("input") or "").lower().startswith(
        WILLPAY_SELECTOR
    )


class _Block:
    """Collects what one block shows about the vault."""

    def __init__(self, sponsor: str, number: int):
        self.sponsor, self.number = sponsor, number
        self.sponsored: List[dict] = []
        self.declined: List[dict] = []
        self.direct: List[dict] = []
        self.missing: List[str] = []  # inputs that could not be established
        self.writes: List[str] = []  # other possible writes to the vault or registry

    def add_transaction(self, tx: dict, rc: dict):
        h, to = _low(tx.get("hash")), _low(tx.get("to"))
        status = rc.get("status")
        try:
            events = approval_events(rc, self.sponsor)
        except (KeyError, IndexError, ValueError, TypeError):
            self.missing.append(f"an approval log of {h} could not be decoded")
            return
        if status not in ("0x0", "0x1"):
            self.missing.append(f"the status of {h} could not be read")
            return
        sponsored_type = tx.get("type") == "0x53"
        payer = _low(rc.get("payer")) or _low(tx.get("payer"))
        direct = _is_direct_will_pay(tx, self.sponsor)
        reserved = sum(e.get("charged", 0) for e in events)
        if sponsored_type and payer is None:
            self.missing.append(f"the payer of {h} could not be read")
        elif sponsored_type and payer == self.sponsor:
            self._add_sponsored(tx, rc, events, reserved)
        elif events:
            self.direct.append({"hash": h, "reserved_wei": reserved, "direct_will_pay": direct})
            if not direct:
                self.writes.append(f"{h} logged an approval but is not a direct willPay call")
        if status == "0x1":
            if to == REGISTRY.lower():
                self.writes.append(f"{h} is a call to the SponsorRegistry")
            elif to == self.sponsor and not direct:
                self.writes.append(f"{h} is a call to the sponsor contract")

    def _add_sponsored(self, tx: dict, rc: dict, events: list, reserved: int):
        h = _low(tx.get("hash"))
        used, price = _hx(rc.get("gasUsed")), _hx(rc.get("effectiveGasPrice"))
        if used is None or price is None:
            self.missing.append(f"the fee of {h} could not be read")
            return
        row = {"hash": h, "from": _low(tx.get("from")), "fee_wei": used * price}
        if events:
            self.sponsored.append(dict(row, status=rc["status"], reserved_wei=reserved))
        elif rc["status"] == "0x0":
            self.declined.append(dict(row, sender_delta_wei=None, sender_paid=None))
        else:
            self.missing.append(
                f"{h} succeeded with no approval log, so its payer is not established"
            )

    def check_declines(self, rpc: Rpc):
        """A sender paid only when its balance fell by exactly the fees of its declines here."""
        for sender in sorted({d["from"] for d in self.declined}):
            rows = [d for d in self.declined if d["from"] == sender]
            before = _hx(_read(rpc, "eth_getBalance", [sender, hex(self.number - 1)]))
            after = _hx(_read(rpc, "eth_getBalance", [sender, hex(self.number)]))
            if before is None or after is None:
                self.missing.append(f"the balance of {sender} could not be read")
                continue
            paid = after - before == -sum(d["fee_wei"] for d in rows)
            for d in rows:
                d["sender_delta_wei"], d["sender_paid"] = after - before, paid


def audit_block(rpc: Rpc, sponsor: str, number: int, expected: Iterable[str] = ()) -> dict:
    """Audit one block. `expected` holds transaction hashes that must be part of it."""
    sponsor = sponsor.lower()
    b = _Block(sponsor, number)
    before = vault_status(rpc, sponsor, hex(number - 1))
    after = vault_status(rpc, sponsor, hex(number))
    if before is None:
        b.missing.append(f"the vault at block {number - 1} could not be read")
    if after is None:
        b.missing.append(f"the vault at block {number} could not be read")

    block = _read(rpc, "eth_getBlockByNumber", [hex(number), True])
    txs = block.get("transactions") if isinstance(block, dict) else None
    if txs is None or not all(isinstance(t, dict) and t.get("type") and t.get("hash") for t in txs):
        b.missing.append(f"the transactions of block {number} could not be read")
        txs = []
    in_block = {t["hash"].lower() for t in txs}

    logged: Set[str] = set()
    for name, address in (("sponsor", sponsor), ("SponsorRegistry", REGISTRY)):
        logs = _logs(rpc, address, number, number)
        if logs is None:
            b.missing.append(f"the {name} logs of block {number} could not be read")
            continue
        for lg in logs:
            h = _low(lg.get("transactionHash"))
            topic = _low((lg.get("topics") or [""])[0])
            if h is None or h not in in_block:
                b.missing.append(
                    f"a {name} log names a transaction that block {number} does not list"
                )
                continue
            logged.add(h)
            if name == "SponsorRegistry":
                b.writes.append(f"the SponsorRegistry emitted a log in {h}")
            elif topic not in APPROVAL_TOPICS:
                b.writes.append(f"the sponsor emitted a log that is not an approval in {h}")

    wanted = {h.lower() for h in expected}
    for h in sorted(wanted - in_block):
        b.missing.append(f"{h} is not listed in block {number}")

    watched = (sponsor, REGISTRY.lower())
    for tx in txs:
        h = tx["hash"].lower()
        candidate = tx["type"] == "0x53" and _low(tx.get("payer")) in (None, sponsor)
        if not (candidate or _low(tx.get("to")) in watched or h in logged or h in wanted):
            continue
        rc = _read(rpc, "eth_getTransactionReceipt", [h])
        if not rc or _hx(rc.get("blockNumber")) != number:
            b.missing.append(f"the receipt of {h} could not be read")
            continue
        b.add_transaction(tx, rc)
    b.check_declines(rpc)

    if before and after:
        for key, label in (
            ("pending_exit_wei", "exit amount"),
            ("max_gas_price_wei", "gas-price cap"),
        ):
            if before[key] != after[key]:
                b.writes.append(f"the vault {label} changed in this block")
    change = before["locked_wei"] - after["locked_wei"] if before and after else None
    owed = sum(t["fee_wei"] for t in b.sponsored)

    if b.missing:
        verdict, reasons = UNKNOWN, b.missing + b.writes
    elif b.writes:
        verdict, reasons = NOT_RECONCILABLE, b.writes
    elif change == owed:
        verdict, reasons = MATCHED, []
    else:
        verdict, reasons = (
            UNEXPLAINED,
            [f"the vault changed by {change} wei and the receipts owe {owed} wei"],
        )
    return {
        "block": number,
        "verdict": verdict,
        "reasons": reasons,
        "vault_change_wei": change,
        "owed_wei": owed,
        "reserved_wei": sum(t["reserved_wei"] for t in b.sponsored),
        "sponsored": b.sponsored,
        "declined": b.declined,
        "direct_reservations": b.direct,
    }


def totals(blocks: List[dict]) -> dict:
    """Sums over the blocks that were read in full."""
    read = [b for b in blocks if b["verdict"] != UNKNOWN]
    owed = sum(b["owed_wei"] for b in read)
    reserved = sum(b["reserved_wei"] for b in read)
    return {
        "blocks": len(blocks),
        "blocks_summed": len(read),
        "verdicts": {
            v: sum(b["verdict"] == v for b in blocks)
            for v in (MATCHED, NOT_RECONCILABLE, UNEXPLAINED, UNKNOWN)
        },
        "owed_wei": owed,
        "vault_change_wei": sum(b["vault_change_wei"] for b in read),
        "reserved_wei": reserved,
        "direct_reserved_wei": sum(
            d["reserved_wei"] for b in read for d in b["direct_reservations"]
        ),
        "reserved_to_owed": round(reserved / owed, 4) if owed else None,
    }


def _outside_change(
    rpc: Rpc, sponsor: str, start: int, end: int, blocks: List[dict]
) -> Optional[int]:
    """Vault change over the range that happened outside the audited blocks."""
    first = vault_status(rpc, sponsor, hex(start - 1))
    last = vault_status(rpc, sponsor, hex(end))
    inside = [b["vault_change_wei"] for b in blocks if start <= b["block"] <= end]
    if not first or not last or any(c is None for c in inside):
        return None
    return first["locked_wei"] - last["locked_wei"] - sum(inside)


def audit(
    rpc: Rpc,
    sponsor: str,
    from_block: Optional[int] = None,
    to_block: Optional[int] = None,
    txs: Iterable[str] = (),
    blocks: Iterable[int] = (),
) -> dict:
    sponsor = sponsor.lower()
    problems: List[str] = []
    chain_id = _hx(_read(rpc, "eth_chainId", []))
    if chain_id is None:
        problems.append("the chain ID could not be read")
    elif chain_id != CHAIN_ID:
        raise AuditError(f"the RPC serves chain {chain_id}, expected {CHAIN_ID}")

    targets: Dict[int, Set[str]] = {int(n): set() for n in blocks}
    failed_spans: List[List[int]] = []
    ranged = from_block is not None and to_block is not None
    if from_block is not None and to_block is not None:
        found, failed_spans, reasons = find_activity(rpc, sponsor, from_block, to_block)
        problems.extend(reasons)
        for n, hashes in found.items():
            targets.setdefault(n, set()).update(hashes)
    located, unresolved = locate(rpc, txs)
    for n, hashes in located.items():
        targets.setdefault(n, set()).update(hashes)

    rows = [audit_block(rpc, sponsor, n, targets[n]) for n in sorted(targets)]
    outside = None
    if from_block is not None and to_block is not None:
        outside = _outside_change(rpc, sponsor, from_block, to_block, rows)
    clean = bool(rows) and all(r["verdict"] == MATCHED for r in rows)
    clean = clean and not (problems or failed_spans or unresolved) and (not ranged or outside == 0)
    return {
        "sponsor": sponsor,
        "chain_id": CHAIN_ID,
        "range": {"from_block": from_block, "to_block": to_block} if ranged else None,
        "blocks": rows,
        "totals": totals(rows),
        "outside_audited_blocks_wei": outside,
        "failed_log_spans": failed_spans,
        "unresolved_transactions": unresolved,
        "problems": problems,
        "all_matched": clean,
    }


def _pros(wei: Optional[int]) -> str:
    return "n/a" if wei is None else f"{wei / 1e18:.9f} PROS"


def format_report(rep: dict) -> str:
    L = [f"audit of sponsor {rep['sponsor']}  chain {rep['chain_id']}"]
    if rep["range"]:
        L.append(f"range {rep['range']['from_block']} to {rep['range']['to_block']}")
    for b in rep["blocks"]:
        L.append(
            f"block {b['block']}  {b['verdict']}  vault change {_pros(b['vault_change_wei'])}, "
            f"owed {_pros(b['owed_wei'])}"
        )
        for t in b["sponsored"]:
            L.append(
                f"  sponsored {t['hash']}  fee {_pros(t['fee_wei'])}, "
                f"reserved {_pros(t['reserved_wei'])}"
            )
        for t in b["declined"]:
            who = "sender paid" if t["sender_paid"] else "payer not shown by the sender balance"
            L.append(f"  declined  {t['hash']}  fee {_pros(t['fee_wei'])}, {who}")
        for t in b["direct_reservations"]:
            L.append(f"  reserved, nothing settled  {t['hash']}  {_pros(t['reserved_wei'])}")
        L.extend(f"  - {r}" for r in b["reasons"])
    for lo, hi in rep["failed_log_spans"]:
        L.append(f"log read failed for blocks {lo} to {hi}")
    L.extend(f"transaction not resolved: {h}" for h in rep["unresolved_transactions"])
    L.extend(f"problem: {p}" for p in rep["problems"])
    if rep["range"]:
        L.append(
            f"vault change outside the audited blocks: {_pros(rep['outside_audited_blocks_wei'])}"
        )
    t = rep["totals"]
    ratio = "n/a" if t["reserved_to_owed"] is None else f"{t['reserved_to_owed']:.2f}"
    L.append(
        f"totals over {t['blocks_summed']} of {t['blocks']} blocks: owed {_pros(t['owed_wei'])}, "
        f"vault change {_pros(t['vault_change_wei'])}"
    )
    L.append(
        f"quota reserved {_pros(t['reserved_wei'])}, reserved to owed {ratio}; "
        f"reserved by direct calls {_pros(t['direct_reserved_wei'])}"
    )
    L.append("verdicts: " + ", ".join(f"{k} {v}" for k, v in t["verdicts"].items()))
    L.append("result: " + ("all matched" if rep["all_matched"] else "not all matched"))
    return "\n".join(L)
