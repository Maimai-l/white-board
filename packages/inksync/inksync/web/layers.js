// 图片层（meta.layers）：题图、文档页这类画在笔迹下方（或上方）的图片。
//
// 地址里带 ``{w}`` 的层按分辨率分档加载：换成不小于「显示宽度 × 设备像素比」的最小
// 档位，跨档才重新取一张。档位固定，服务端可以长期缓存每个档位的图片。不带 ``{w}`` 的层
// 按原图加载一次。
//
// 取哪些、留哪些（backlog 031，量过的数字写在那里）：
// - 眼前的页、翻的方向上后面两页、刚看过的一页取清楚的图，每页一次；
// - 附近几页再各取一张小图垫底，翻得比图快时先看到小图，停下再变清楚；
// - 解码好了才交给渲染器画，解码后的内存有总量上限。

export const BUCKETS = [640, 1024, 1600, 2400];
// 垫底的小图：A4 一页解码后 2.2 MB、Mac 画一张不到 20 ms，是清楚的图的十四分之一和六分之一
const PREVIEW = BUCKETS[0];
const PREVIEW_AHEAD = 4;
const PREVIEW_BEHIND = 2;
// 清楚的图：后面第一页解码好等着，第二页只下载（压缩着的一张 1 MB 上下），轮到它是下一页时再解码
const SHARP_AHEAD = 2;
const SHARP_BEHIND = 1;
// 解码后一共最多占多少。A4 铺满横屏 iPad 用 2400 这一档，一页 31 MB：眼前一页、后一页、刚看过的一页
// 共 93 MB，再加附近几页的小图十几 MB，正好装下。不再往上加：照 WebKit 的源码（7613 分支的
// CacheModel.cpp、MemoryCache.cpp，没在 iPad 上量过），它给解码后的图留的内存一共 128 MB，正在用的
// 超过 96 MB 上下就从最久没画的扔起，下次画又得当场解码，多留的页等于白留。
const BUDGET = 112 * 1024 * 1024;
// 同时下载几张。Mac 那头一次只画一页，发多了也是在那边排队，停下的那一页就插不到前面去
const MAX_LOADING = 4;
const MAX_PREFETCHING = 2;
// 没取到的图隔这么久才再试，免得每一帧都去要
const RETRY_MS = 1000;
// 一秒翻过这么多屏算飞快：看不清字，路过的页只取小图
const FAST_SCREENS = 1.5;
const SPEED_WINDOW_MS = 200;
// 慢下来之后再过这么久才不算飞快：连着翻时手指一按住惯性就停，两下之间总要顿一下，这时去要清楚的图，
// 路过的页就排到停下的那一页前面去了
const FAST_HOLD_MS = 200;
// 解码一直没有结果时最多等这么久：一次只解一张，卡住一张后面的就都出不来
const DECODE_MAX_MS = 4000;

export function bucketFor(pixels) {
  for (const width of BUCKETS) {
    if (pixels <= width) return width;
  }
  return BUCKETS[BUCKETS.length - 1];
}

/** 一层在世界坐标里的范围；没给高度时按已加载图片的比例，还没加载时先按宽度算。 */
export function layerBox(layer, img) {
  let height = layer.height;
  if (!(height > 0)) {
    height = img && img.naturalWidth ? (layer.width * img.naturalHeight) / img.naturalWidth : layer.width;
  }
  return { x: layer.x || 0, y: layer.y || 0, w: layer.width, h: height };
}

/**
 * 刚掐掉的请求马上用同一个地址再取，Chromium 会接到那个作废的请求上，永远没有结果：换一个地址。
 * 只加在本站的地址上：别处的可能带签名，多一个参数就取不到了。
 */
function freshUrl(src, round) {
  const url = new URL(src, location.href);
  if (url.origin !== location.origin) return src;
  url.searchParams.set("again", String(round));
  return url.href;
}

/** 视野怎么动的：往上翻还是往下翻、是不是翻得飞快、是不是在缩放。 */
export class Motion {
  constructor() {
    this.reset();
  }

  reset() {
    this.samples = []; // [时刻, 视野上沿在屏幕像素里的位置, 缩放]
    this.down = true; // 先当作往下读
    this.fast = false;
    this.fastAt = -Infinity;
    this.moving = false;
  }

  follow(view, scale, now, moving) {
    const top = view.y0 * scale;
    const screen = Math.max(1, (view.y1 - view.y0) * scale);
    this.moving = moving;
    const last = this.samples[this.samples.length - 1];
    if (last && last[2] === scale && Math.abs(top - last[1]) > screen * 2) {
      // 一下跳了好几屏（点滑条、跳到别的设备那里）：不是翻过去的，重新开始算
      this.samples = [];
      this.down = true;
      this.fastAt = -Infinity;
    }
    this.samples.push([now, top, scale]);
    while (this.samples.length > 2 && now - this.samples[0][0] > SPEED_WINDOW_MS) this.samples.shift();
    const [since, from, was] = this.samples[0];
    const zooming = was !== scale;
    const moved = top - from;
    if (!zooming && Math.abs(moved) > 2) this.down = moved > 0;
    const speed = now > since ? Math.abs(moved) / screen / ((now - since) / 1000) : 0;
    if (moving && (zooming || speed > FAST_SCREENS)) this.fastAt = now;
    this.fast = now - this.fastAt < FAST_HOLD_MS;
  }
}

/** 一张图解码后占多少字节（每像素 4 字节）。 */
function decodedBytes(width, height) {
  return width * height * 4;
}

/** 放掉一张图：清掉地址，浏览器才还内存；还在下载的也就停了。 */
function release(slot) {
  slot.img.onload = slot.img.onerror = null;
  slot.img.src = "";
  slot.state = "gone";
}

export class ImageLayers {
  /** ``onChange()``：有新的图能画了，或者该重新算取哪些图了（渲染器下一帧来调 update）。 */
  constructor(onChange) {
    this.onChange = onChange || (() => {});
    // 拖页码滑条时一路经过几十页：先不取图，停下来再取（hold(false)）
    this.held = false;
    this.key = null;
    this.layers = [];
    // 层的序号 -> Map(宽度 -> {width, state, img, bytes})。同一页可以同时有小图和清楚的图。
    // state：loading 正在下载，loaded 下载完还没解码，decoding，ready 能画，failed，gone 不要了
    this.entries = new Map();
    this.plan = []; // 现在想要的图，按先后：{index, width, visible, sharp, near, later}
    this.motion = new Motion();
    this.decoding = null; // 正在解码的那一张
    this.hung = new Set(); // 掐掉过的地址，见 freshUrl
    this.round = 0;
    // 取了几张、解码最长的一次花了多久：诊断面板看
    this.stats = { loads: 0, decodeMs: 0 };
  }

  /** 换了白板或图片层：``key`` 不同就全部释放。 */
  setLayers(key, layers) {
    const list = layers || [];
    const signature = `${key}|${list.map((l) => l.src || "").join("\n")}`;
    if (this.key === signature) {
      this.layers = list;
      return;
    }
    this.clear();
    this.key = signature;
    this.layers = list;
  }

  clear() {
    for (const slot of this.allSlots()) release(slot);
    this.entries.clear();
    this.decoding = null; // 地址清掉之后 WebKit 可能不再给解码的结果，别等它
    this.plan = [];
    this.motion.reset();
    this.key = null;
    this.layers = [];
  }

  allSlots() {
    return [...this.entries.values()].flatMap((byWidth) => [...byWidth.values()]);
  }

  box(index) {
    return layerBox(this.layers[index], this.get(index));
  }

  /** 与视野（世界坐标）相交的层的序号区间。 */
  visibleRange(view) {
    let first = -1;
    let last = -1;
    for (let i = 0; i < this.layers.length; i++) {
      const box = this.box(i);
      if (box.y + box.h < view.y0 || box.y > view.y1 || box.x + box.w < view.x0 || box.x > view.x1) continue;
      if (first < 0) first = i;
      last = i;
    }
    return first < 0 ? null : [first, last];
  }

  /**
   * 按现在的视野重新算该取哪些图、先后怎么排，取回来，并把超出内存上限的释放。
   * ``moving``：视野还在动（手指拖着或松手后在滑）。
   */
  update(view, scale, dpr, moving = false, now = performance.now()) {
    if (!this.layers.length) return;
    this.motion.follow(view, scale, now, moving);
    if (this.held) return;
    this.plan = this.makePlan(view, scale * dpr);
    this.evict();
    this.pump();
  }

  /**
   * 想要的图，按先后。顺着往下读是最常见的，所以：眼前的页 > 翻的方向上后面几页 > 刚看过的 > 垫底的小图；
   * 内存也按这个顺序分（``later`` 的只下载不解码，不占）。飞快翻过去的页只取小图：清楚的图一张要
   * Mac 画 0.1 秒，排上队会让停下的那一页等。
   */
  makePlan(view, density) {
    const range = this.visibleRange(view);
    if (!range) return [];
    const [first, last] = range;
    const plan = [];
    let bytes = 0;
    const want = (index, sharp, visible, { near = visible, later = false } = {}) => {
      const layer = this.layers[index];
      if (!layer || !layer.src) return; // 只有纸张、没有图片的层（文档板上的空白页）
      const sized = layer.src.includes("{w}");
      if (!sized && !sharp) return; // 原图只有一种
      const full = sized ? bucketFor(Math.ceil(layer.width * density)) : 0;
      let width = sharp ? full : Math.min(PREVIEW, full);
      const slots = [...(this.entries.get(index)?.values() || [])].filter((slot) => slot.state !== "failed");
      if (sharp) {
        // 缩小之后已经有更大的：就用它，不另取一张
        const enough = slots.filter((slot) => slot.width >= width).map((slot) => slot.width);
        if (enough.length) width = Math.min(...enough);
      } else if (slots.some((slot) => slot.width > width && slot.state === "ready")) {
        return; // 已经有更清楚的，不用垫底
      }
      if (plan.some((item) => item.index === index && item.width === width)) return;
      const cost = later ? 0 : this.costOf(index, width);
      if (!visible && bytes + cost > BUDGET) return;
      bytes += cost;
      plan.push({ index, width, visible, sharp, near, later });
    };
    const around = (ahead, behind, sharp) => {
      const down = this.motion.down;
      for (let step = 1; step <= ahead; step++) {
        want(down ? last + step : first - step, sharp, false, { near: step === 1, later: sharp && step > 1 });
      }
      for (let step = 1; step <= behind; step++) want(down ? first - step : last + step, sharp, false);
    };
    const fast = this.motion.fast;
    for (let index = first; index <= last; index++) want(index, false, true);
    for (let index = first; index <= last; index++) {
      // 飞快翻着、或者双指缩放着的时候不取清楚的：路过的页白取，缩放中途的档位也白取
      if (!fast || !this.layers[index].src?.includes("{w}")) want(index, true, true);
    }
    around(PREVIEW_AHEAD, PREVIEW_BEHIND, false);
    if (!fast) around(SHARP_AHEAD, SHARP_BEHIND, true);
    return plan;
  }

  /** 这一层解码后要多少内存：已经取到的按真实大小，还没取到的按层的高宽比算。 */
  costOf(index, width) {
    const slot = this.entries.get(index)?.get(width);
    if (slot && slot.bytes) return slot.bytes;
    const layer = this.layers[index];
    return decodedBytes(width, (width * (layer.height || layer.width)) / layer.width);
  }

  /** 有没有（或正在取）不小于 ``width`` 的图。 */
  has(index, width) {
    for (const slot of this.entries.get(index)?.values() || []) {
      if (slot.width >= width && slot.state !== "failed") return true;
    }
    return false;
  }

  /**
   * 超出内存上限的释放。先留计划里的，剩下的内存留给别的：最近看过的先留。眼前的页总是留着，
   * 哪怕光它们就超了（例如一页很长的图）。
   */
  evict() {
    const rank = new Map(this.plan.map((item, order) => [`${item.index}:${item.width}`, [item, order]]));
    const all = [];
    for (const [index, byWidth] of this.entries) {
      for (const slot of byWidth.values()) {
        const [item, order] = rank.get(`${index}:${slot.width}`) || [null, Infinity];
        if (item) slot.seen = performance.now();
        all.push({ index, slot, order, visible: item ? item.visible : this.isVisible(index) });
      }
    }
    all.sort((a, b) => b.visible - a.visible || (a.order === b.order ? b.slot.seen - a.slot.seen : a.order - b.order));
    // 计划里还在路上的先把内存占住，不然它们一到就超了
    let bytes = 0;
    for (const { index, width, later } of this.plan) {
      const slot = this.entries.get(index)?.get(width);
      if (!later && !(slot && slot.bytes)) bytes += this.costOf(index, width);
    }
    for (const { index, slot, order, visible } of all) {
      if (slot.state === "loading" || slot.state === "failed") continue;
      if (slot.state === "loaded" && order < Infinity) {
        if (!this.plan[order].later) bytes += slot.bytes;
        continue;
      }
      // 正在解码的不打断
      if (slot.state === "decoding" || visible || (slot.state === "ready" && bytes + slot.bytes <= BUDGET)) {
        bytes += slot.bytes;
        continue;
      }
      release(slot);
      this.entries.get(index).delete(slot.width);
      if (!this.entries.get(index).size) this.entries.delete(index);
    }
  }

  isVisible(index) {
    return this.plan.some((item) => item.visible && item.index === index);
  }

  /** 解码好的图一共占多少字节。 */
  bytes() {
    return this.allSlots().reduce((sum, slot) => sum + (slot.state === "ready" ? slot.bytes : 0), 0);
  }

  /** 按计划的先后取图、解码。每次有一张取完、解码完，再从头看一遍计划。 */
  pump() {
    const loading = this.allSlots().filter((slot) => slot.state === "loading").length;
    let free = MAX_LOADING - loading;
    for (const { index, width, visible } of this.plan) {
      if (free <= (visible ? 0 : MAX_LOADING - MAX_PREFETCHING)) break;
      const slot = this.entries.get(index)?.get(width);
      if (slot && slot.state === "failed" && performance.now() - slot.failedAt < RETRY_MS) continue;
      if (this.has(index, width)) continue;
      this.load(index, width);
      free -= 1;
    }
    if (this.decoding) return;
    for (const { index, width, sharp, near, later } of this.plan) {
      const slot = this.entries.get(index)?.get(width);
      if (!slot || slot.state !== "loaded" || later) continue;
      // 解码清楚的图有的浏览器会占住主线程几十毫秒：飞快翻着时不做，停下或慢下来再做
      if (sharp && width && this.motion.fast) continue;
      if (sharp && !near && this.motion.moving) continue; // 还早着的页也等停下
      this.decode(slot);
      return;
    }
  }

  load(index, width) {
    const layer = this.layers[index];
    const img = new Image();
    const src = width ? layer.src.split("{w}").join(String(width)) : layer.src;
    const slot = { width, state: "loading", img, bytes: 0, src, seen: performance.now() };
    if (!this.entries.has(index)) this.entries.set(index, new Map());
    this.entries.get(index).set(width, slot);
    this.stats.loads += 1;
    img.decoding = "async";
    img.onload = () => {
      slot.state = "loaded";
      slot.bytes = decodedBytes(img.naturalWidth, img.naturalHeight);
      this.pump();
    };
    img.onerror = () => {
      slot.state = "failed";
      slot.failedAt = performance.now();
      this.pump();
    };
    img.src = this.hung.has(src) ? freshUrl(src, this.round) : src;
  }

  /**
   * 解码好了才算能画。``onload`` 只说明下载完了，这时画到画布上会当场解码、占住主线程；``img.decode()``
   * （Safari 11.1 起）在别的线程解码。没有这个接口、或者解码没做成，就退回原来的做法：画的时候再解码。
   *
   * 不用 createImageBitmap：iPadOS 15.6 的 WebKit 里它在主线程上当场解码（7613 分支的 ImageBitmap.cpp），
   * 先 decode() 再转一次，在 WebKit 里翻页反而更卡（数字在 backlog 031）。
   *
   * 一次只解一张：几张一起解，内存和主线程都会顶上去。
   */
  async decode(slot) {
    this.decoding = slot;
    slot.state = "decoding";
    const started = performance.now();
    let timer = 0;
    try {
      if (slot.img.decode) {
        const late = new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error("等太久了")), DECODE_MAX_MS);
        });
        await Promise.race([slot.img.decode(), late]);
      }
    } catch (err) {
      // 解码时不要这张了（换白板），地址一清 decode() 就会失败，不算错
      if (slot.state !== "gone") console.warn(`layers.decode：${slot.src} 解码没做成，画的时候再解码`, err);
    }
    clearTimeout(timer);
    if (this.decoding === slot) this.decoding = null;
    if (slot.state !== "gone") {
      this.stats.decodeMs = Math.max(this.stats.decodeMs, performance.now() - started);
      slot.state = "ready";
      this.onChange();
    }
    this.pump();
  }

  /**
   * 重新连上了：断线那段时间没取到的图再取一次。取图的请求可能还卡着没有结果（Mac 睡着时不报错），
   * 占着的连接不放，新的请求也排不上，所以先掐掉，翻过去的页留下的也一样。已经取到的留着。
   */
  retry() {
    this.round += 1;
    let again = false;
    for (const [index, byWidth] of [...this.entries]) {
      for (const slot of [...byWidth.values()]) {
        if (slot.state !== "loading" && slot.state !== "failed") continue;
        if (slot.state === "loading") this.hung.add(slot.src);
        again = true;
        release(slot);
        byWidth.delete(slot.width);
      }
      if (!byWidth.size) this.entries.delete(index);
    }
    if (again) this.onChange();
  }

  /** 暂停取图（``on``）或恢复：恢复之后下一帧按那时的视野去取。松手就是停在这一页了，清楚的图马上要。 */
  hold(on) {
    this.held = !!on;
    if (this.held) return;
    this.motion.reset();
    this.onChange();
  }

  /** 能画的图里最清楚的一张。 */
  get(index) {
    let best = null;
    for (const slot of this.entries.get(index)?.values() || []) {
      if (slot.state === "ready" && (!best || slot.width > best.width)) best = slot;
    }
    return best && best.img;
  }

  /** ``get`` 给的那张图的宽度（像素），没有是 0。渲染器靠它知道画布上的是不是最清楚的。 */
  sharpness(index) {
    const img = this.get(index);
    return img ? img.naturalWidth : 0;
  }
}

/** 导出用：把全部图片层按原图（``{w}`` 取最大档）加载好，返回与层一一对应的图片（失败为 null）。 */
export function loadAll(layers) {
  return Promise.all(
    (layers || []).map(
      (layer) =>
        new Promise((resolve) => {
          if (!layer.src) {
            resolve(null); // 只有纸张的层没有图
            return;
          }
          const img = new Image();
          img.crossOrigin = "anonymous";
          img.onload = () => resolve(img);
          img.onerror = () => resolve(null);
          img.src = layer.src.split("{w}").join(String(BUCKETS[BUCKETS.length - 1]));
        })
    )
  );
}
