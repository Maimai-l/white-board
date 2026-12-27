// iPad App 自己带着页面时（docs/ipad-shell.md 第 13 节），页面和 App 之间的几样东西。
//
// 页面不是从 Mac 载入的，是 App 用自己的协议给的：地址里没有 Mac，网页也不能直接连它的 WebSocket。所以
// - HTTP 请求照常用相对地址，App 转给 Mac；
// - WebSocket 由 App 代连（AppSocket），接口和浏览器的 WebSocket 一样，交给 net.js 用；
// - 没送到 Mac 的操作另外交给 App 记一份文件（Keeper）：网页自己的库系统会清。
//
// App 在页面最前面放好 ``window.whiteboardApp = {mac: {host, port, name}}``。普通浏览器、旧外壳里没有它，
// 这里的东西就都用不上，行为和以前一样。

import { retried, uid, whole } from "./util.js";

/** 页面是 App 自己带的时候是那个对象，否则是 null。 */
export function appHost() {
  return (typeof window !== "undefined" && window.whiteboardApp) || null;
}

function post(message) {
  window.webkit.messageHandlers.whiteboard.postMessage(message);
}

/** Mac 的地址，例如 ``http://studio.local:8848``：要交给别的程序的链接用，页面自己的请求写相对地址。 */
export function macOrigin() {
  const { mac } = appHost() || {};
  return mac ? `http://${mac.host}:${mac.port}` : location.origin;
}

// ------------------------------------------------------------ 发文件

/**
 * POST 一个文件（Blob、File）。App 的协议收不到 Blob，只收得到 ArrayBuffer；普通浏览器里照旧直接发，
 * 几百 MB 的 PDF 不用先整个读进内存。
 */
export async function postFile(url, file, options = {}) {
  if (!appHost()) return fetch(url, { ...options, method: "POST", body: file });
  const headers = file.type ? { "Content-Type": file.type } : {};
  return fetch(url, { ...options, method: "POST", headers, body: await file.arrayBuffer() });
}

/** POST 一张表单。App 的协议也收不到 FormData，自己拼成同样的 multipart。 */
export async function postForm(url, form, options = {}) {
  if (!appHost()) return fetch(url, { ...options, method: "POST", body: form });
  const boundary = `----whiteboard${uid(24)}`;
  const clean = (text) => String(text).replace(/\r?\n/g, "%0D%0A").replace(/"/g, "%22");
  const parts = [];
  for (const [name, value] of form) {
    const file = typeof value === "string" ? "" : `; filename="${clean(value.name)}"\r\nContent-Type: ${value.type || "application/octet-stream"}`;
    parts.push(`--${boundary}\r\nContent-Disposition: form-data; name="${clean(name)}"${file}\r\n\r\n`, value, "\r\n");
  }
  parts.push(`--${boundary}--\r\n`);
  const headers = { "Content-Type": `multipart/form-data; boundary=${boundary}` };
  return fetch(url, { ...options, method: "POST", headers, body: await new Blob(parts).arrayBuffer() });
}

// ------------------------------------------------------------ WebSocket

const sockets = new Map();

/** App 报来的：``open``、``message``（带内容）、``close``。编号不认识的是已经关掉的，不理。 */
function fromApp(id, event, data) {
  const socket = sockets.get(id);
  if (!socket) return;
  if (event === "message") {
    if (socket.onmessage) socket.onmessage({ data });
    return;
  }
  if (event === "open") {
    socket.readyState = 1;
    if (socket.onopen) socket.onopen({});
    return;
  }
  socket.readyState = 3;
  sockets.delete(id);
  if (socket.onclose) socket.onclose({});
}

/** App 代连的 WebSocket，连的是 Mac 的 /ws。只有 net.js 用到的那几样。 */
export class AppSocket {
  constructor() {
    this.readyState = 0;
    this.onopen = this.onmessage = this.onclose = this.onerror = null;
    this.id = uid(8);
    sockets.set(this.id, this);
    appHost().socket = fromApp;
    post({ type: "socket", id: this.id, act: "open" });
  }

  send(text) {
    if (this.readyState !== 1) throw new Error("AppSocket 未连接");
    post({ type: "socket", id: this.id, act: "send", text });
  }

  close() {
    this._end("close");
  }

  /** 等不到 Mac 的回音，不等了。App 自己不知道：Mac 睡着的时候，连接既不报错也不关。 */
  lost() {
    this._end("lost");
  }

  _end(act) {
    if (this.readyState === 3) return;
    this.readyState = 3;
    sockets.delete(this.id);
    post({ type: "socket", id: this.id, act });
  }
}

// ------------------------------------------------------------ 没送到的操作的第二份

// 文件里作废的超过这么多项，就把还要的整个重写一遍
const REWRITE_AFTER = 300;

/**
 * 没送到 Mac 的操作在 App 的文件里的那一份（``Application Support``，系统不会清）。网页的库（cache.js）
 * 是第一份，这是第二份，两份各存各的，哪一份没了都补得回来。
 *
 * 文件一行一次改动：``{"put": [操作…], "drop": [编号…]}``，只往后加；App 收到一行就接在文件末尾并落盘，
 * 不在画面的线程上做。读的时候从头算一遍。一行写到一半断电，读的时候跳过它，前面的都在。
 * 都送到了、或者作废的攒多了，把还要的整个重写成一份新文件，换掉旧的（App 先写好新的再改名）。
 *
 * 不变量：
 * - 操作进了待发队列就写（``put``），不等空闲；
 * - 只有它离开了待发队列才删（``drop``），也就是 Mac 回执说收下了、或者明确不收也不留（net.js 的 _ack）；
 *   并进别的一步里的，和那一步在同一行里换，不会两头都没有；
 * - 每条消息都写明不要了哪几项（``drop``）：App 搬家时只认这个，文件里没有、又没说过不要的，是丢了，要再接一次
 *   （ipad/Whiteboard/OldPages.swift）；
 * - 文件没读出来之前不重写整个文件，只往后加：不会拿不全的盖掉全的；
 * - 有读不出来的行时，App 说另存好了之前，每次重写都要它另存（``aside``）。
 */
export class Keeper {
  constructor(onFail = () => {}) {
    this.onFail = onFail;
    this.items = new Map(); // 编号 → 文件里那一份
    this.loaded = false;
    this.stale = 0;
    this.aside = false; // 文件里有读不出来的行，App 还没说已经另存
    this.missed = false; // 有一次没写进文件：文件里缺的不知道是哪几项，下次整份重写
    appHost().keepFailed = (message) => {
      console.error("app-host.Keeper App 写不进文件", message);
      this.missed = true;
      onFail(message);
    };
    appHost().keptAside = () => {
      this.aside = false;
    };
  }

  /** 文件里没送到的。读几次都不成时是空的，之后只往后加，留着下次再读。 */
  async load() {
    let text = "";
    try {
      text = await retried(async () => {
        const response = await fetch("/_app/unsent", { cache: "no-store" });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.text();
      });
    } catch (err) {
      console.error("app-host.Keeper.load 读不出 App 存的没送到的操作", err);
      this.onFail(String(err));
      return [];
    }
    const found = new Map();
    let broken = 0;
    for (const line of text.split("\n")) {
      if (!line.trim()) continue;
      try {
        const { put = [], drop = [] } = JSON.parse(line);
        for (const item of put) if (item && item.cid && item.op) found.set(item.cid, item);
        for (const cid of drop) found.delete(cid);
      } catch (err) {
        broken += 1;
        console.warn("app-host.Keeper.load 有一行无法读取，跳过", err);
      }
    }
    // 读的时候页面可能已经又写了几笔：那几笔以页面上的为准
    for (const [cid, item] of found) if (!this.items.has(cid)) this.items.set(cid, item);
    this.loaded = true;
    if (broken) {
      this.aside = true;
      this.onFail(`有 ${broken} 行无法读取`);
    }
    this._rewrite([]);
    return [...found.values()];
  }

  /** 记下 ``put``，去掉 ``drop``，在同一行里。 */
  write(put, drop) {
    const gone = drop.filter((cid) => this.items.has(cid));
    if (!put.length && !gone.length) return;
    for (const item of put) {
      if (this.items.has(item.cid)) this.stale += 1;
      this.items.set(item.cid, item);
    }
    for (const cid of gone) this.items.delete(cid);
    this.stale += gone.length;
    if (this.loaded && (!this.items.size || this.missed || this.stale > REWRITE_AFTER)) this._rewrite(gone);
    else this._post(JSON.stringify({ put, drop: gone }), { drop: gone });
  }

  _rewrite(drop) {
    this.stale = 0;
    this.missed = false;
    const put = [...this.items.values()];
    this._post(put.length ? JSON.stringify({ put }) : "", { whole: true, aside: this.aside, drop });
  }

  _post(text, more) {
    try {
      post({ type: "keep", text: whole(text), ...more }); // 有半个表情的话，App 搬家时整行都读不出来
    } catch (err) {
      console.error("app-host.Keeper 交不给 App", err);
      this.onFail(String(err));
    }
  }
}
