// SHA-256。浏览器自带的 crypto.subtle 只在 https 和本机地址上有，iPad 是用局域网地址开的，没有，这时自己算。
// 几 MB 的照片在 iPad 上几十毫秒，分段算，中间让出主线程。

const K = new Uint32Array(64);
const START = new Uint32Array(8);
{
  // 前 64 个素数的立方根、前 8 个素数的平方根，小数部分的前 32 位
  let found = 0;
  for (let n = 2; found < 64; n++) {
    let prime = true;
    for (let d = 2; d * d <= n && prime; d++) prime = n % d !== 0;
    if (!prime) continue;
    if (found < 8) START[found] = Math.floor((Math.sqrt(n) % 1) * 2 ** 32);
    K[found] = Math.floor((Math.cbrt(n) % 1) * 2 ** 32);
    found += 1;
  }
}

const CHUNK = 1 << 20; // 必须是 64 的倍数
const pause = () => new Promise((resolve) => setTimeout(resolve, 0));

function blocks(state, bytes, from, to, w) {
  let [a0, b0, c0, d0, e0, f0, g0, h0] = state;
  for (let at = from; at < to; at += 64) {
    for (let i = 0; i < 16; i++) {
      const j = at + i * 4;
      w[i] = (bytes[j] << 24) | (bytes[j + 1] << 16) | (bytes[j + 2] << 8) | bytes[j + 3];
    }
    for (let i = 16; i < 64; i++) {
      const x = w[i - 15];
      const y = w[i - 2];
      const s0 = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3);
      const s1 = ((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
    }
    let [a, b, c, d, e, f, g, h] = [a0, b0, c0, d0, e0, f0, g0, h0];
    for (let i = 0; i < 64; i++) {
      const s1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const t1 = (h + s1 + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
      const s0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const t2 = (s0 + ((a & b) ^ (a & c) ^ (b & c))) | 0;
      h = g;
      g = f;
      f = e;
      e = (d + t1) | 0;
      d = c;
      c = b;
      b = a;
      a = (t1 + t2) | 0;
    }
    a0 = (a0 + a) | 0;
    b0 = (b0 + b) | 0;
    c0 = (c0 + c) | 0;
    d0 = (d0 + d) | 0;
    e0 = (e0 + e) | 0;
    f0 = (f0 + f) | 0;
    g0 = (g0 + g) | 0;
    h0 = (h0 + h) | 0;
  }
  state.set([a0, b0, c0, d0, e0, f0, g0, h0]);
}

const hex = (view) => [...view].map((byte) => byte.toString(16).padStart(2, "0")).join("");

/** ``bytes``（Uint8Array）的摘要，十六进制小写。 */
export async function sha256(bytes, subtle = globalThis.crypto && globalThis.crypto.subtle) {
  if (subtle) return hex(new Uint8Array(await subtle.digest("SHA-256", bytes)));
  const state = START.slice();
  const w = new Int32Array(64);
  const whole = bytes.length - (bytes.length % 64);
  for (let from = 0; from < whole; from += CHUNK) {
    if (from) await pause();
    blocks(state, bytes, from, Math.min(whole, from + CHUNK), w);
  }
  // 末尾：剩下的字节、一个 0x80、补零、总位数（64 位）
  const left = bytes.length - whole;
  const tail = new Uint8Array(left < 56 ? 64 : 128);
  tail.set(bytes.subarray(whole));
  tail[left] = 0x80;
  const view = new DataView(tail.buffer);
  view.setUint32(tail.length - 8, Math.floor(bytes.length / 2 ** 29));
  view.setUint32(tail.length - 4, (bytes.length << 3) >>> 0);
  blocks(state, tail, 0, tail.length, w);
  return [...state].map((word) => word.toString(16).padStart(8, "0")).join("");
}
