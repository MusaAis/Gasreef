// Wei-safe JSON.
const MARK = "__big__";
const SAFE = BigInt(Number.MAX_SAFE_INTEGER);

export function toJson(value, indent = 2) {
  return JSON.stringify(value, (k, v) => {
    if (typeof v !== "bigint") return v;
    return v <= SAFE && v >= -SAFE ? Number(v) : v.toString();
  }, indent);
}

export function parseJson(text) {
  const marked = text.replace(
    /("(?:[^"\\]|\\.)*")|(?<![\d.eE])(-?\d{16,})(?![\d.eE])/g,
    (m, str, num) => (str ? str : `"${MARK}${num}"`),
  );
  return JSON.parse(marked, (k, v) => {
    if (typeof v !== "string" || !v.startsWith(MARK)) return v;
    const b = BigInt(v.slice(MARK.length));
    return b <= SAFE && b >= -SAFE ? Number(b) : b;
  });
}

export function normalize(value) {
  if (typeof value === "bigint") {
    return value <= SAFE && value >= -SAFE ? Number(value) : value.toString();
  }
  if (Array.isArray(value)) return value.map(normalize);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, normalize(v)]));
  }
  return value;
}

export function orderKeys(value, order) {
  if (Array.isArray(value)) return value.map(item => orderKeys(item, order));
  if (!value || typeof value !== "object") return value;
  const keys = Array.isArray(order) ? order : order[value.__type] || [];
  const ordered = {};
  for (const key of keys) if (Object.hasOwn(value, key)) ordered[key] = orderKeys(value[key], order);
  for (const [key, item] of Object.entries(value)) {
    if (!Object.hasOwn(ordered, key)) ordered[key] = orderKeys(item, order);
  }
  return ordered;
}
