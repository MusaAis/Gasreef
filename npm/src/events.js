import {TOPICS} from "./networks.js";

export const SPONSORED_TOPIC = TOPICS.sponsored;
export const QUOTA_RESERVED_TOPIC = TOPICS.quota_reserved;
export const TARGETED_SPONSORED_TOPIC = TOPICS.targeted_sponsored;

function words(hex) {
  const body = (hex || "0x").slice(2);
  if (body.length % 64) throw new TypeError("event data is not word-aligned");
  const out = [];
  for (let i = 0; i < body.length; i += 64) out.push(BigInt(`0x${body.slice(i, i + 64)}`));
  return out;
}

const topicAddress = topic => "0x" + topic.slice(-40);

export function decodeSponsored(log) {
  const [nonce, charged, remaining] = words(log.data);
  return {
    sponsor: log.address,
    account: topicAddress(log.topics[1]),
    period: Number(BigInt(log.topics[2])),
    nonce,
    charged,
    remaining,
    kind: "Sponsored",
  };
}

export function decodeQuotaReserved(log) {
  const [charged, remaining] = words(log.data);
  return {
    sponsor: log.address,
    account: topicAddress(log.topics[1]),
    nonce: BigInt(log.topics[2]),
    charged,
    remaining,
    kind: "QuotaReserved",
  };
}

export function decodeTargetedSponsored(log) {
  return {
    sponsor: log.address,
    account: topicAddress(log.topics[1]),
    charged: null,
    remaining: null,
    kind: "TargetedSponsored",
  };
}

export function approvalEvents(receipt, sponsor) {
  if (!receipt) return [];
  const want = (sponsor || receipt.payer || "").toLowerCase();
  const out = [];
  for (const log of receipt.logs || []) {
    if (want && (log.address || "").toLowerCase() !== want) continue;
    const topic = (log.topics?.[0] || "").toLowerCase();
    if (topic === SPONSORED_TOPIC.toLowerCase()) out.push(decodeSponsored(log));
    else if (topic === QUOTA_RESERVED_TOPIC.toLowerCase()) out.push(decodeQuotaReserved(log));
    else if (topic === TARGETED_SPONSORED_TOPIC.toLowerCase()) out.push(decodeTargetedSponsored(log));
  }
  return out;
}
