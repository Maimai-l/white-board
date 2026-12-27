// 把一张图片放进来：算名字、量大小、记在这台设备上，然后传给服务端。
//
// 先记在本机（IndexedDB 的 pic:<名字>）再让调用方把图片放到白板上：放的操作会进待发队列、断线也留得住，图片
// 文件也得一样，不然连上以后别的设备看到的是一个永远不来的灰框。服务端说收下了才删掉本机这份。刷新、关掉页面、
// 换一块白板都不影响，下次打开接着传。同一张再传一次没有影响。
//
// 事件（经 pad 发出，名字是 picture）：
//   {src, state: "refused", reason}   服务端不收（格式不支持、坏的、太大），reason 是能给用户看的话；不再传了
//   {src, state: "unsaved"}           这台设备存不下，又一时传不上去：传到之前关掉页面，图片就没了

import { appHost } from "./app-host.js";
import { LEVELS, pictureFiles } from "./picture-files.js";
import { unsureOfTurn } from "./picture-turn.js";
import { reportError } from "./report.js";
import { sha256 } from "./sha256.js";

const KEY = "pic:";
// 和服务端 picturefiles.py 的 MAX_BYTES、pictureworker.py 的 MAX_SIDE、MAX_PIXELS 一样
const MAX_BYTES = 64 * 1024 * 1024;
const MAX_SIDE = 50_000;
const MAX_PIXELS = 120_000_000;
const TOO_BIG = `图片超过 ${MAX_BYTES >> 20} MB`;
const RETRY_MS = 2000;
const RETRY_MAX_MS = 60000;
// 这么久没有动静就不等了：Mac 睡着时请求不报错，也没有回音。限的是没有动静，不是总共多久：网慢时大图要传好几分钟
const STALLED_MS = 120000;

/** 发出去，``moved()`` 在每传出一段时叫一次。fetch 不报上传到哪里了，所以用 XMLHttpRequest。 */
async function sendWatched(url, { body, signal, moved }) {
  // iPad App 的协议收不到 Blob，送到的是空的（app-host.js 的 postFile 也是这样）
  const data = appHost() ? await body.arrayBuffer() : body;
  return new Promise((ok, fail) => {
    const request = new XMLHttpRequest();
    request.open("POST", url);
    if (body.type) request.setRequestHeader("Content-Type", body.type);
    request.responseType = "text";
    request.upload.onprogress = moved;
    request.onload = () => {
      const { status, responseText } = request;
      ok({ ok: status >= 200 && status < 300, status, text: async () => responseText, json: async () => JSON.parse(responseText) });
    };
    request.onerror = () => fail(new TypeError("upload failed"));
    request.onabort = () => fail(new DOMException("upload gave no progress", "AbortError"));
    signal.addEventListener("abort", () => request.abort());
    request.send(data);
  });
}

/** 服务端也认识的格式：量得出大小就能先放上去。HEIC、AVIF、SVG 这些要等服务端看过才知道收不收。 */
function sureOf(bytes) {
  const text = String.fromCharCode(...bytes.subarray(0, 12));
  return (
    text.startsWith("\xff\xd8\xff") ||
    text.startsWith("\x89PNG\r\n\x1a\n") ||
    /^GIF8[79]a/.test(text) ||
    /^RIFF[^]{4}WEBP/.test(text) ||
    text.startsWith("BM")
  );
}

/** 放不进来的原因，``message`` 是能给用户看的话。 */
export class PictureError extends Error {}

export class PictureUploads {
  /**
   * @param {object} options
   * @param {Cache} options.cache       记在这台设备上的库
   * @param {string} options.clientId   服务端按它认出这条连接
   * @param {() => boolean} options.online  现在连着没有
   * @param {boolean} [options.local]   不同步的手写板：只在这个页面里用，不传
   * @param {(detail: object) => void} options.tell   发事件
   * @param {(src: string) => void} [options.resized]  服务端量的大小和这台的不一样，记在 sizes 里了
   * @param {number} [options.stalled]  传的时候这么多毫秒没有动静就放下，之后再试
   */
  constructor({ cache, clientId, online, local = false, tell = () => {}, resized = () => {}, files = pictureFiles, send = sendWatched, stalled = STALLED_MS }) {
    Object.assign(this, { cache, clientId, online, local, tell, resized, files, send, stalled });
    this.waiting = new Map(); // 名字 → {src, blob, size, tries, sent}：还没传上去的，按放的先后。sent 是服务端的答复
    this.sizes = new Map(); // 名字 → [宽, 高]：这台量错了的，服务端说的
    this.busy = false;
    this.timer = 0;
    this.linked = false;
  }

  /**
   * 收下用户选的一张（Blob、File），返回 ``{src, width, height}``，交给 pictures.js 的 newPicture。
   * 不能用的抛 PictureError。认识的格式断线时也能放；别的（HEIC、方向写在浏览器不一定认的地方的）要连着，
   * 等服务端看过。
   */
  async add(blob) {
    if (!this.local && !this.files.base) throw new PictureError("无法在这里添加图片");
    if (!blob.size) throw new PictureError("图片文件为空");
    if (blob.size > MAX_BYTES) throw new PictureError(TOO_BIG);
    const data = await blob.arrayBuffer();
    const bytes = new Uint8Array(data);
    if (!sureOf(bytes) || (!this.local && unsureOfTurn(bytes))) return this._addThroughServer(blob);
    const src = (await sha256(bytes)).slice(0, 40);
    const size = await this.files.keepLocal(src, blob, { whole: this.local });
    if (!size) throw new PictureError("无法打开这张图片");
    if (Math.max(size.width, size.height) > MAX_SIDE || size.width * size.height > MAX_PIXELS) {
      throw new PictureError(`图片超过 ${MAX_PIXELS / 10000} 万像素`);
    }
    if (!this.local) {
      const kept = await this.cache.keep(KEY + src, { type: blob.type, data, at: Date.now() });
      if (!kept) reportError("picture-upload.add 图片记不进这台设备，传上去之前关掉页面就没了", { src, bytes: blob.size });
      // 传的是读进来的这一份，不是用户选的那个文件：断线时放的要过很久才传，那时文件可能删了、改了
      const item = { src, blob: new Blob([data], { type: blob.type }), size, tries: 0, unsaved: !kept };
      this.waiting.set(src, item);
      if (!this.online()) this._warn(item); // 连着的一会儿就传到了，传不上去再说
      this.pump();
    }
    const [width, height] = this.sizes.get(src) || [size.width, size.height];
    return { src, width, height };
  }

  /** 只在这个页面的内存里、又传不上去：告诉用户一次。 */
  _warn(item) {
    if (!item.unsaved) return;
    item.unsaved = false;
    this.tell({ src: item.src, state: "unsaved" });
  }

  async _addThroughServer(blob) {
    if (this.local) throw new PictureError("不支持这种图片");
    if (!this.online()) throw new PictureError("连接电脑后才能添加这种图片");
    let answer = null;
    try {
      answer = await this._post(blob, "");
    } catch (err) {
      console.warn("picture-upload._addThroughServer 没传上去", err);
      throw new PictureError("图片上传失败");
    }
    if (!answer.ok) throw new PictureError((await answer.text()) || "图片上传失败");
    return answer.json();
  }

  /** 页面打开时：上次没传完的接着传，图也先就地画出来。 */
  async restore() {
    if (this.local || !this.files.base) return; // 没有地方传：留着，下次能传的页面打开时接着传
    for (const key of await this.cache.keys(KEY)) {
      const src = key.slice(KEY.length);
      if (this.waiting.has(src)) continue;
      const kept = await this.cache.get(key);
      if (!kept || !kept.data) continue;
      const blob = new Blob([kept.data], { type: kept.type });
      const item = { src, blob, size: null, tries: 0 };
      this.waiting.set(src, item);
      item.size = await this.files.keepLocal(src, blob);
      if (!item.sent) continue;
      // 还没打开就已经传到了：现在才量出大小，手上这份也不用留
      this._compare(item);
      this.files.releaseLocal(src, LEVELS[1]);
    }
    this.pump();
  }

  /** 连上、断开时告诉这里：刚连上就马上再试，不等上次定的时间。 */
  link(on) {
    if (on === this.linked) return;
    this.linked = on;
    if (!on) return;
    for (const item of this.waiting.values()) item.tries = 0;
    this.pump();
  }

  /** 一张一张传：局域网上一张几 MB 不到一秒，同时传会和笔迹抢。 */
  async pump() {
    clearTimeout(this.timer);
    if (this.busy || !this.waiting.size || !this.online()) return;
    this.busy = true;
    const [item] = this.waiting.values();
    const settled = await this._upload(item);
    this.busy = false;
    if (settled) {
      this.waiting.delete(item.src);
      this.pump();
      return;
    }
    // 排到最后：一张传不上去，不挡住后面的
    item.tries += 1;
    this._warn(item);
    this.waiting.delete(item.src);
    this.waiting.set(item.src, item);
    this.timer = setTimeout(() => this.pump(), Math.min(RETRY_MAX_MS, RETRY_MS * 2 ** (item.tries - 1)));
  }

  /** 传一张。返回 true 表示有了结果（收下了，或者说了不收），本机那份删掉。 */
  async _upload(item) {
    const { src, blob, tries } = item;
    let answer = null;
    let reason = "";
    try {
      answer = await this._post(blob, src);
      if (answer.status === 422) reason = await answer.text();
    } catch (err) {
      console.warn(`picture-upload 图片 ${src} 没传上去，之后再试`, err);
      return false;
    }
    if (answer.ok) {
      item.sent = await this._measured(answer);
      this._compare(item);
      await this.cache.remove(KEY + src);
      this.files.releaseLocal(src, LEVELS[1]);
      return true;
    }
    // 422 是服务端看过内容、说这张用不了；413 是太大。别的（还没认出这条连接、磁盘满、没传完整）再试
    if (answer.status !== 422 && answer.status !== 413) {
      if (tries === 2) reportError("picture-upload 图片一直传不上去", { src, status: answer.status, bytes: blob.size });
      return false;
    }
    reportError("picture-upload 服务端不收这张图片", { src, status: answer.status, reason, bytes: blob.size });
    await this.cache.remove(KEY + src);
    this.tell({ src, state: "refused", reason: reason || TOO_BIG });
    return true;
  }

  async _measured(answer) {
    try {
      return await answer.json();
    } catch (err) {
      console.warn("picture-upload._measured 答复读不出来，大小没有核对", err);
      return {};
    }
  }

  /** 服务端量的大小和放上去时用的一样吗；不一样以服务端的为准，它给的图、导出的都是那样。 */
  _compare({ src, size, sent }) {
    const { width, height } = sent;
    if (!size || !width || !height || (width === size.width && height === size.height)) return;
    reportError("picture-upload 这台量的图片大小不对，改用服务端的", { src, here: size, there: [width, height] });
    this.sizes.set(src, [width, height]);
    this.resized(src);
  }

  async _post(blob, src) {
    const abort = new AbortController();
    let timer = 0;
    const moved = () => {
      clearTimeout(timer);
      timer = setTimeout(() => abort.abort(), this.stalled);
    };
    moved();
    const query = `client=${encodeURIComponent(this.clientId)}${src ? `&src=${src}` : ""}`;
    try {
      return await this.send(`${this.files.base.replace(/\/$/, "")}?${query}`, { body: blob, signal: abort.signal, moved });
    } finally {
      clearTimeout(timer);
    }
  }

  close() {
    clearTimeout(this.timer);
    this.waiting.clear();
  }
}
