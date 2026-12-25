// 在 node 里跑页面的 pad.js、net.js、boardstate.js：假的只有画布、浏览器和网线（device.py 的 PageDevice）。
//
// 标准输入每行一个 [哪台, 动作, 参数]，做完在标准输出回一行 {value, outbox, joined, sent, shown}。

import { createInterface } from "node:readline";

const nothing = () => {};
globalThis.document = { hidden: false, addEventListener: nothing, removeEventListener: nothing };
globalThis.addEventListener = globalThis.removeEventListener = nothing;
globalThis.WebSocket = { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 };
// 标准输出只用来回话
console.log = console.warn = console.info = console.error;

const { InkPad } = await import("./web/pad.js");
const { BoardState } = await import("./web/boardstate.js");
const { Net } = await import("./web/net.js");

/** 什么都答应、什么都不做的对象：画布、输入、本地缓存。 */
const blank = () => new Proxy(nothing, { get: (_t, key) => (key === Symbol.toPrimitive ? () => 0 : blank()), apply: () => blank() });

class Device {
  constructor(name, board) {
    this.sent = [];
    const pad = Object.create(InkPad.prototype);
    Object.assign(pad, {
      state: new BoardState(),
      listeners: new Map(),
      remoteLive: new Map(),
      served: new Map(),
      undoStack: [],
      redoStack: [],
      undoLimit: 200,
      pendingRestored: true,
      transient: false,
      opening: null,
      locked: null,
      role: "ipad",
      target: { space: "", follow: false, board },
      caps: { write: true, clear: true, meta: true },
      granted: {},
      saveCache: nothing,
      restoreView: nothing,
    });
    for (const part of ["renderer", "input", "cache", "views", "viewport"]) pad[part] = blank();
    pad.pictures = { sizes: new Map() }; // 没有放过图片
    pad.net = new Net({
      clientId: name,
      device: "ipad",
      target: pad.target,
      onMessage: (msg) => {
        try {
          pad.onMessage(msg);
        } catch (err) {
          this.wrong = this.wrong || err; // net 会接住，照常往下走；测试要知道
          throw err;
        }
      },
    });
    this.pad = pad;
    this.net = pad.net;
  }

  /** 真的页面在连上时做的事（net.js 的 connect），网线换成记下来。 */
  hello() {
    this.net.ws = { readyState: 1, send: (text) => this.sent.push(JSON.parse(text)), close: nothing };
    return this.net._hello();
  }

  dropped() {
    this.net._drop();
  }

  receive(msg) {
    this.net._receive(msg);
  }

  add(strokes) {
    this.pad.insertStrokes(strokes);
  }

  update(strokes) {
    this.pad.updateStrokes(strokes);
  }

  remove(ids) {
    this.pad.deleteStrokes(ids);
  }

  /** 像素橡皮：先改本地，再发全量的遮罩（eraser.js）。 */
  mask(id, chains) {
    this.pad.state.byId.get(id).m = chains;
    this.pad.sendOp({ op: "mask", masks: [{ id, m: chains }] });
  }

  tag(tags) {
    this.pad.tagStrokes(tags);
  }

  clear() {
    this.pad.clearBoard();
  }

  rename(name) {
    this.pad.setMeta({ name });
  }

  undo() {
    this.pad.undo();
  }

  /** 只用 net.js 的宿主：不说写在哪块、照着哪一版写的，由 net 自己填。 */
  sendPlain(op) {
    this.net.sendOp(op);
  }

  /** 正要重新取整块：pad.js 的 resync 就是这样忘掉 epoch 的。 */
  forgetEpoch() {
    this.net.epoch = null;
  }

  look() {
    if (this.wrong) throw this.wrong;
    const { meta, strokes } = this.pad.snapshot();
    const sent = this.sent.filter((msg) => msg.t === "op");
    this.sent = [];
    return {
      outbox: this.net.outbox,
      joined: this.net.joined,
      sent,
      shown: { name: meta ? meta.name : null, strokes },
    };
  }
}

const devices = new Map();
for await (const line of createInterface({ input: process.stdin })) {
  const [key, call, args] = JSON.parse(line);
  let answer;
  try {
    if (call === "create") devices.set(key, new Device(...args));
    const device = devices.get(key);
    const value = call === "create" ? null : device[call](...args);
    answer = { value: value === undefined ? null : value, ...device.look() };
  } catch (err) {
    answer = { error: String((err && err.stack) || err) };
  }
  process.stdout.write(`${JSON.stringify(answer)}\n`);
}
