export function encodeLength(len, offset) {
  if (len < 56) return new Uint8Array([offset + len]);
  const hex = len.toString(16);
  const even = hex.length % 2 ? `0${hex}` : hex;
  const bytes = new Uint8Array(even.length / 2);
  for (let i = 0; i < bytes.length; i++) bytes[i] = parseInt(even.slice(i * 2, i * 2 + 2), 16);
  return new Uint8Array([offset + 55 + bytes.length, ...bytes]);
}

export function encodeBytes(value) {
  const bytes = value instanceof Uint8Array ? value : Uint8Array.from(value || []);
  if (bytes.length === 1 && bytes[0] < 0x80) return bytes;
  return new Uint8Array([...encodeLength(bytes.length, 0x80), ...bytes]);
}

export function encode(items) {
  if (!Array.isArray(items)) return encodeBytes(items);
  const parts = items.map(item => Array.isArray(item) ? encode(item) : encodeBytes(item));
  const content = parts.reduce((out, part) => new Uint8Array([...out, ...part]), new Uint8Array());
  return new Uint8Array([...encodeLength(content.length, 0xc0), ...content]);
}

export function decodeBytes(bytes, offset = 0) {
  if (offset >= bytes.length) throw new Error("RLP offset past end");
  const first = bytes[offset];
  if (first < 0x80) return { value: bytes.slice(offset, offset + 1), next: offset + 1 };
  if (first <= 0xb7) {
    const len = first - 0x80;
    if (offset + 1 + len > bytes.length) throw new Error("RLP string is truncated");
    return { value: bytes.slice(offset + 1, offset + 1 + len), next: offset + 1 + len };
  }
  if (first <= 0xbf) {
    const lenSize = first - 0xb7;
    const len = readLength(bytes, offset + 1, lenSize);
    const start = offset + 1 + lenSize;
    if (start + len > bytes.length) throw new Error("RLP string is truncated");
    return { value: bytes.slice(start, start + len), next: start + len };
  }
  throw new Error("RLP item is not a byte string");
}

function readLength(bytes, offset, size) {
  if (size === 0 || offset + size > bytes.length) throw new Error("RLP length is truncated");
  let len = 0;
  for (let i = 0; i < size; i++) len = len * 256 + bytes[offset + i];
  return len;
}

export function decodeList(bytes, offset = 0) {
  if (offset >= bytes.length) throw new Error("RLP offset past end");
  const first = bytes[offset];
  let contentStart;
  let contentEnd;
  if (first >= 0xc0 && first <= 0xf7) {
    const len = first - 0xc0;
    contentStart = offset + 1;
    contentEnd = contentStart + len;
  } else if (first >= 0xf8 && first <= 0xff) {
    const lenSize = first - 0xf7;
    const len = readLength(bytes, offset + 1, lenSize);
    contentStart = offset + 1 + lenSize;
    contentEnd = contentStart + len;
  } else {
    throw new Error("RLP item is not a list");
  }
  if (contentEnd > bytes.length) throw new Error("RLP list is truncated");
  const items = [];
  let pos = contentStart;
  while (pos < contentEnd) {
    if (bytes[pos] <= 0xb7 || (bytes[pos] >= 0xc0 && bytes[pos] <= 0xf7) ||
        (bytes[pos] >= 0xf8)) {
      if (bytes[pos] < 0xc0) {
        const part = decodeBytes(bytes, pos);
        items.push(part.value);
        pos = part.next;
      } else {
        const part = decodeList(bytes, pos);
        items.push(part.value);
        pos = part.next;
      }
    } else {
      const part = decodeBytes(bytes, pos);
      items.push(part.value);
      pos = part.next;
    }
  }
  return { value: items, next: contentEnd };
}
