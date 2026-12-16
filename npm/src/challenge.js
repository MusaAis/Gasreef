import {addrWord, encodeWillPay, parseWords} from "./abi.js";
import {ADDRESSES, DECISIONS, SELECTORS} from "./networks.js";
import {RpcError} from "./rpc.js";

export async function remainingBudget(rpc, sponsor, account, block = "latest") {
  try {
    const data = SELECTORS.remaining_budget + addrWord(account);
    return parseWords(await rpc.call("eth_call", [{to: sponsor, data}, block]))[0] ?? null;
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

export async function allowanceOf(rpc, sponsor, account, block = "latest") {
  try {
    const data = SELECTORS.allowance_of + addrWord(account);
    return parseWords(await rpc.call("eth_call", [{to: sponsor, data}, block]))[0] ?? null;
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

export async function policyConfig(rpc, sponsor, block = "latest") {
  async function call(data) {
    try {
      return await rpc.call("eth_call", [{to: sponsor, data}, block]);
    } catch (error) {
      if (error instanceof RpcError) return null;
      throw error;
    }
  }
  async function word(selector) {
    const values = parseWords(await call(selector));
    return values[0] ?? null;
  }
  const vault = await call(SELECTORS.vault_status);
  const target = await word(SELECTORS.allowed_target);
  const allowedSelector = await call(SELECTORS.allowed_selector);
  const paused = await word(SELECTORS.paused);
  const maxGasLimit = await word(SELECTORS.max_gas_limit);
  const vaultWords = parseWords(vault);
  return {
    paused: paused === null ? null : paused !== 0n,
    allowed_target: target === null ? null : "0x" + target.toString(16).padStart(40, "0"),
    allowed_selector: allowedSelector ? "0x" + allowedSelector.slice(2, 10) : null,
    max_gas_limit: maxGasLimit,
    vault_locked_wei: vaultWords.length >= 3 ? vaultWords[0] : null,
    vault_max_gas_price_wei: vaultWords.length >= 3 ? vaultWords[1] : null,
    vault_pending_exit_wei: vaultWords.length >= 3 ? vaultWords[2] : null,
  };
}

export async function checkPayment(rpc, sponsor, ctx) {
  try {
    const data = SELECTORS.check_payment + encodeWillPay(ctx).slice(10);
    const result = await rpc.call(
      "eth_call",
      [{from: ctx.sender, to: sponsor, data}, "latest"],
    );
    const values = parseWords(result);
    if (values.length < 3) return null;
    const decisionIndex = Number(values[0]);
    return [
      DECISIONS[decisionIndex] || `Unknown(${decisionIndex})`,
      values[1],
      values[2],
    ];
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

export async function readVault(rpc, sponsor, config = null, block = "latest") {
  if (config) {
      if (config.vault_locked_wei == null || config.vault_max_gas_price_wei == null ||
          config.vault_pending_exit_wei == null || config.paused == null) {
      return {vault: null, reason: "vaultStatus() and paused() on the sponsor returned no value"};
    }
    return {
      vault: {
        locked_wei: BigInt(config.vault_locked_wei),
        max_gas_price_wei: BigInt(config.vault_max_gas_price_wei),
        pending_exit_wei: BigInt(config.vault_pending_exit_wei),
        paused: Boolean(config.paused),
        source: "sponsor",
      },
      reason: "",
    };
  }
  const selectors = [
    SELECTORS.locked_balance_of,
    SELECTORS.max_gas_price_of,
    SELECTORS.withdrawal_of,
  ];
  const values = [];
  for (const selector of selectors) {
    try {
      const result = await rpc.call("eth_call", [
        {to: ADDRESSES.registry, data: selector + addrWord(sponsor)},
        block,
      ]);
      const first = parseWords(result)[0];
      if (first === undefined) return {vault: null, reason: "registry returned no value"};
      values.push(first);
    } catch (error) {
      if (error instanceof RpcError) return {vault: null, reason: "registry read failed"};
      throw error;
    }
  }
  return {
    vault: {
      locked_wei: values[0],
      max_gas_price_wei: values[1],
      pending_exit_wei: values[2],
      paused: null,
      source: "registry",
    },
    reason: "",
  };
}
