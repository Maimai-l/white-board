// 图片文件：按名字取来、解码、记住，画布要画哪张就来这里拿。
//
// 名字是文件内容的摘要（picture-upload.js 算，服务端核对），内容不会变，所以整个页面共用一份，几块手写板都用它。
// 服务端按尺码（picture-shrink.js 的 spanOf，一般就是长边）分几档给缩小版（GET <地址><名字>?w=<尺码>），屏幕上
// 多大就取哪一档；几千万像素的原图 iPad 解不起。
//
// 还没有的（文件还在路上、断线、读不出来）先画灰框，这里隔一会儿再取；取到了告诉听着的画布重画那一块。

import { shrunk, spanOf } from "./picture-shrink.js";

// 一档一档的尺码。最大一档和服务端 picturefiles.py 的 MAX_VIEW 一样
export const LEVELS = [640, 1280, 2560, 4096];
// 解码后一共最多占多少，超了从最久没画的扔起。页图另有 112 MB（layers.js），两样加起来不能把 iPad 撑爆
const BUDGET = 96 * 1024 * 1024;
// 刚画过的不扔：眼前的图加起来就超了时，扔掉马上又要取，来回换个不停
const FRESH_MS = 3000;
const MAX_LOADING = 3;
// 没取到的隔这么久再试，每次加倍，到上限为止；别的设备传到时服务端会说一声，不靠它
const RETRY_MS = 2000;
const RETRY_MAX_MS = 60000;
const MAX_TRIES = 8; // 之后不再自己试：文件真的没了的，不能一直去要
const DECODE_MAX_MS = 4000;
// 这台刚选的图，传上去之前就地画；太大的解码要几百 MB，等服务端的缩小版
const LOCAL_MAX_PIXELS = 24_000_000;
// 就地画的那一份尺码最多多少
const LOCAL_SPAN = 1600;

export function levelFor(pixels) {
  return LEVELS.find((level) => pixels <= level * 1.05) || LEVELS[LEVELS.length - 1];
}

/** 解码好了再用，画的时候不卡；解不成、等太久就算了，画的时候浏览器自己解。 */
export async function decoded(img) {
  if (!img.decode) return;
  let timer = 0;
  const late = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("等太久了")), DECODE_MAX_MS);
  });
  try {
    await Promise.race([img.decode(), late]);
  } catch (err) {
    console.warn("picture-files.decoded 解码没做成，画的时候再解码", err);
  } finally {
    clearTimeout(timer);
  }
}

/** 这一份够不够画尺码 ``level`` 那么大：原图就这么小的，再要大的一档也是同一张。 */
const covers = (slot, level) => slot.level >= level || slot.whole;

function close({ img, url }) {
  img.onload = img.onerror = null;
  img.src = ""; // 清掉地址，浏览器才还内存
  URL.revokeObjectURL(url);
}

export class PictureFiles {
  constructor({ base = "", image = () => new Image(), shrink = shrunk } = {}) {
    this.base = base; // 图片的地址，以 / 结尾，由使用者给（InkPad 的 pictures 选项）；空的是没有，只画灰框，不去取
    this.image = image;
    this.shrink = shrink;
    // 名字 → 尺码 → {level, state, img, bytes, seen, tries, timer}。state：queued、loading、ready、failed。
    // 这台刚选的原图也在里面，尺码是 Infinity，不扔
    this.entries = new Map();
    this.listeners = new Set();
    this.waiters = new Set(); // 等图片到齐的（ready），有一张取不到时也要问一遍
    this.round = 0; // 重新连上几次了：卡住的请求要换个地址才取得到，见 retry
    this.decoding = Promise.resolve(); // 一次只解一张，几张一起解内存会顶上去
  }

  /** ``listener(名字)``：这张图能画了，或者换成更清楚的了。返回取消的函数。 */
  listen(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  /** 要画这张图，在屏幕上的尺码是 ``pixels``：返回手上最合适的，没有就返回 null，同时去取。 */
  get(src, pixels) {
    const level = levelFor(pixels);
    const slots = [...(this.entries.get(src)?.values() || [])];
    const ready = slots.filter((slot) => slot.state === "ready").sort((a, b) => a.level - b.level);
    const enough = ready.find((slot) => covers(slot, level));
    const best = enough || ready[ready.length - 1] || null;
    if (best) best.seen = performance.now();
    if (!enough) this._want(src, level);
    return best && best.img;
  }

  _want(src, level) {
    if (!this.base) return;
    if (!this.entries.has(src)) this.entries.set(src, new Map());
    const slots = this.entries.get(src);
    const slot = slots.get(level);
    if (slot) {
      slot.seen = performance.now();
      if (slot.state !== "failed" || slot.timer || slot.seen - slot.failedAt < RETRY_MAX_MS) return;
      slot.state = "queued"; // 试了几次就没再试的，又要画了：再试一次
      this._pump();
      return;
    }
    slots.set(level, { src, level, state: "queued", img: null, bytes: 0, seen: performance.now(), tries: 0, timer: 0 });
    this._pump();
  }

  _all() {
    return [...this.entries.values()].flatMap((slots) => [...slots.values()]);
  }

  /** 排着队的取回来，最近要画的先取。 */
  _pump() {
    const all = this._all();
    let free = MAX_LOADING - all.filter((slot) => slot.state === "loading").length;
    const queued = all.filter((slot) => slot.state === "queued").sort((a, b) => b.seen - a.seen);
    for (const slot of queued) {
      if (free <= 0) return;
      free -= 1;
      this._load(slot);
    }
  }

  _load(slot) {
    const img = this.image();
    slot.state = "loading";
    slot.img = img;
    img.decoding = "async";
    img.onload = () => {
      this.decoding = this.decoding.then(async () => {
        if (slot.img !== img) return;
        await decoded(img);
        if (slot.img !== img) return; // 等的时候不要了
        this._ready(slot);
      });
    };
    img.onerror = () => this._failed(slot);
    // 上次没取到的换个地址：同一个地址，浏览器可能直接拿出没取到的那一次
    slot.asked = (slot.asked || 0) + 1;
    const again = this.round || slot.asked > 1 ? `&again=${this.round}.${slot.asked}` : "";
    img.src = `${this.base}${slot.src}?w=${slot.level}${again}`;
  }

  _ready(slot) {
    slot.state = "ready";
    slot.bytes = slot.img.naturalWidth * slot.img.naturalHeight * 4;
    // 边长取整过，很长的图折算出来会差一点点；宁可多取一次，不能把没给够的当成给够了
    slot.whole = spanOf(slot.img.naturalWidth, slot.img.naturalHeight) < slot.level * 0.98;
    slot.tries = 0;
    slot.seen = performance.now();
    this._evict();
    this._tell(slot.src);
    this._pump();
  }

  _failed(slot) {
    slot.state = "failed";
    slot.img = null;
    slot.timer = 0;
    slot.failedAt = performance.now();
    slot.tries += 1;
    if (slot.tries <= MAX_TRIES) {
      const wait = Math.min(RETRY_MAX_MS, RETRY_MS * 2 ** (slot.tries - 1));
      slot.timer = setTimeout(() => {
        slot.timer = 0;
        slot.state = "queued";
        this._pump();
      }, wait);
    }
    for (const waiter of [...this.waiters]) waiter();
    this._pump();
  }

  _tell(src) {
    for (const listener of [...this.listeners]) listener(src);
  }

  /** 超出内存上限的扔掉，最久没画的先扔。扔了的再要画时重新取，浏览器自己还留着下载好的。 */
  _evict() {
    const now = performance.now();
    const ready = this._all().filter((slot) => slot.state === "ready" && slot.level < Infinity);
    let bytes = ready.reduce((sum, slot) => sum + slot.bytes, 0);
    ready.sort((a, b) => a.seen - b.seen);
    for (const slot of ready) {
      if (bytes <= BUDGET || now - slot.seen < FRESH_MS) return;
      bytes -= slot.bytes;
      this._drop(slot);
    }
  }

  _drop(slot) {
    clearTimeout(slot.timer);
    const { img } = slot;
    slot.img = null;
    slot.state = "gone";
    if (img) {
      img.onload = img.onerror = null;
      img.src = ""; // 清掉地址，浏览器才还内存；还在下载的也停了
    }
    const slots = this.entries.get(slot.src);
    if (slots && slots.get(slot.level) === slot) slots.delete(slot.level);
    if (slots && !slots.size) this.entries.delete(slot.src);
  }

  /** 服务端说这张图到了：没取到的马上再取。 */
  arrived(src) {
    for (const slot of [...(this.entries.get(src)?.values() || [])]) {
      if (slot.state !== "failed") continue;
      clearTimeout(slot.timer);
      slot.timer = 0;
      slot.state = "queued";
      slot.tries = 0;
    }
    this._pump();
  }

  /** 重新连上了：没取到的再取一次。断线时发出去的请求可能一直没有结果，占着位子，也重新来。 */
  retry() {
    this.round += 1;
    for (const slot of this._all()) {
      if (slot.state !== "failed" && slot.state !== "loading") continue;
      clearTimeout(slot.timer);
      slot.timer = 0;
      if (slot.img) {
        slot.img.onload = slot.img.onerror = null;
        slot.img.src = "";
        slot.img = null;
      }
      slot.state = "queued";
      slot.tries = 0;
    }
    this._pump();
  }

  /**
   * 这台刚选的、还没传上去的原图：不等服务端，就地画。返回 {width, height}；这个浏览器解不开时返回 null。
   * 太大的先缩小再留着，服务端的到了就换；``whole``：没有服务端可等，留原图。
   */
  keepLocal(src, blob, { whole = false } = {}) {
    const work = this.decoding.then(() => this._keepLocal(src, blob, whole));
    this.decoding = work.catch(() => {}); // 忽略：调用的人在 work 上收到，这里只排队
    return work;
  }

  async _keepLocal(src, blob, whole) {
    let kept = await this._open(blob);
    if (!kept) return null;
    const size = { width: kept.img.naturalWidth, height: kept.img.naturalHeight };
    if (size.width * size.height > LOCAL_MAX_PIXELS || this.entries.get(src)?.has(Infinity)) {
      close(kept);
      return size;
    }
    await decoded(kept.img);
    const small = whole ? null : await this.shrink(kept.img, LOCAL_SPAN, blob.type);
    const lighter = small && (await this._open(small));
    if (lighter) {
      close(kept);
      kept = lighter;
      await decoded(kept.img);
    }
    if (!this.entries.has(src)) this.entries.set(src, new Map());
    const slot = { src, level: Infinity, state: "ready", bytes: 0, seen: performance.now(), tries: 0, timer: 0, ...kept };
    this.entries.get(src).set(Infinity, slot);
    this._tell(src);
    return size;
  }

  /** 打开一个本机的文件，返回 {img, url}；解不开时返回 null。 */
  async _open(blob) {
    const kept = { img: this.image(), url: URL.createObjectURL(blob) };
    const good = await new Promise((resolve) => {
      kept.img.onload = () => resolve(kept.img.naturalWidth > 0 && kept.img.naturalHeight > 0);
      kept.img.onerror = () => resolve(false);
      kept.img.src = kept.url;
    });
    if (good) return kept;
    close(kept);
    return null;
  }

  /** 已经传上去了：换成服务端的缩小版，换好之后放掉原图。 */
  async releaseLocal(src, pixels = LEVELS[1]) {
    const slot = this.entries.get(src)?.get(Infinity);
    if (!slot) return;
    this._want(src, levelFor(pixels));
    await this.ready([src], pixels, Infinity, (one) => one.level < Infinity);
    if (slot.state === "gone") return;
    this._drop(slot);
    URL.revokeObjectURL(slot.url);
    this._tell(src);
  }

  /**
   * 等这几张都能画，最多等 ``timeout`` 毫秒；到时候还没有的照样是灰框。离屏画（缩略图、导出 PNG）之前用。
   * 有时限的不等已经取过、没取到的：文件不在的那种，每次都会白等到最后。都能画了返回 true。
   */
  ready(srcs, pixels, timeout, fits = () => true) {
    if (!this.base) return Promise.resolve(false);
    const level = levelFor(pixels);
    const wanted = [...new Set(srcs)];
    const slotsOf = (src) => [...(this.entries.get(src)?.values() || [])];
    const missing = () =>
      wanted.filter((src) => {
        if (slotsOf(src).some((slot) => slot.state === "ready" && covers(slot, level) && fits(slot))) return false;
        this._want(src, level);
        return true;
      });
    const hopeless = (src) => timeout < Infinity && slotsOf(src).some((slot) => slot.tries > 0);
    const settled = () => {
      const left = missing();
      return left.every(hopeless) ? { whole: !left.length } : null;
    };
    const now = settled();
    if (now) return Promise.resolve(now.whole);
    return new Promise((resolve) => {
      let timer = 0;
      const done = (whole) => {
        clearTimeout(timer);
        stop();
        this.waiters.delete(ask);
        resolve(whole);
      };
      const ask = () => {
        const then = settled();
        if (then) done(then.whole);
      };
      const stop = this.listen(ask);
      this.waiters.add(ask);
      if (timeout < Infinity) timer = setTimeout(() => done(false), timeout);
    });
  }
}

export const pictureFiles = new PictureFiles();
