"""The sponsored gas estimate carries a gas ceiling and never hides a revert."""
from gasreef.abi import Call
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.preflight import build_context, estimate_gas, estimate_gas_checked
from gasreef.rpc import RpcError
from gasreef.simclass import SimStatus

SENDER = "0xa948284A74a00613aa3cF1F33FEE3b359047f61C"
RUN1 = Call(REFERENCE_APP, 0, bytes.fromhex("a444f5e9") + (1).to_bytes(32, "big"))
SPONSORED, PLAIN = 44_564, 29_022


class Node:
    """Answers like the node: a sponsored estimate needs `gas` at or below the sponsor cap."""

    def __init__(self, take_payer=True):
        self.take_payer = take_payer
        self.seen = []

    def call(self, method, params=None):
        assert method == "eth_estimateGas"
        tx = params[0]
        self.seen.append(tx)
        if "payer" in tx:
            if not self.take_payer:
                raise RpcError(-32602, "unknown field payer")
            if "gas" not in tx:
                raise RpcError(3, "execution reverted:")
            return hex(SPONSORED)
        return hex(PLAIN)


def ctx(gas=150_000):
    return build_context(SENDER, 1, gas, 10**9, [RUN1])


def test_the_sponsored_estimate_carries_the_gas_limit_of_the_request():
    node = Node()
    assert estimate_gas(node, ctx(), CHALLENGE_SPONSOR) == SPONSORED
    assert node.seen[0]["gas"] == hex(150_000)
    assert len(node.seen) == 1


def test_the_ceiling_argument_wins_over_the_request_gas():
    node = Node()
    estimate_gas(node, ctx(), CHALLENGE_SPONSOR, 300_000)
    assert node.seen[0]["gas"] == hex(300_000)


def test_a_revert_is_not_replaced_by_the_plain_estimate():
    class Reverts(Node):
        def call(self, method, params=None):
            if "payer" in params[0]:
                raise RpcError(3, "execution reverted:")
            return hex(PLAIN)

    node = Reverts()
    value, status, _ = estimate_gas_checked(node, ctx(), CHALLENGE_SPONSOR)
    assert value is None and status is SimStatus.EXEC_FAILED


def test_the_plain_estimate_is_used_only_when_the_node_cannot_take_a_payer():
    node = Node(take_payer=False)
    value, status, _ = estimate_gas_checked(node, ctx(), CHALLENGE_SPONSOR)
    assert (value, status) == (PLAIN, SimStatus.SUCCEEDED)
    assert "payer" in node.seen[0] and "payer" not in node.seen[1]
