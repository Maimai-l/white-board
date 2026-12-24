// 提交反馈和拷贝日志（docs/backlog/030-feedback-and-logs.md，设计稿的链接在那里）。
//
// - 入口：Mac 系统菜单栏的「帮助」（whiteboard/appmenu.py）、白板库设置的「反馈」一组（settingsRows），
//   触摸设备的「更多」（ui-touch.js）。都经过 app.js 的 openFeedback、copyLog：这个模块没载入时那里给提示。
// - 交给 Mac、交不到时存着，在 feedback-outbox.js；存在这台设备的哪里，在 feedback-store.js。
// - 设计稿补画的几处（登录、没有存下）还没有定稿，现在用现成的对话框和提示：都在「等设计稿」那一段里，换的时候只动那里。

import { reportError } from "/inksync/report.js";
import { inShell } from "/inksync/shell.js";
import { el, uid } from "/inksync/util.js";
import { Outbox } from "./feedback-outbox.js";
import { FeedbackStore } from "./feedback-store.js";
import { icon } from "./icons.js";
import { present } from "./ui-dialogs.js";

const MOST_TEXT = 20000; // 和服务端的 feedback.MAX_TEXT 一样
const MOST_SCREEN = 20 << 20; // 和服务端的 feedback.MAX_SCREEN 一样
const SCREEN_WAIT_MS = 6000; // 等 Mac 窗口的截图；服务端自己 5 秒就放弃
const POST_WAIT_MS = 60000;
const LOG_FRESH_MS = 60000; // 按钮一直显示着时，隔这么久重新取一次日志
const DRAFT_SAVE_MS = 400;

const SCREEN = "屏幕截图";
const LOG = "最近 30 分钟的日志";

// 每种状态显示哪句、哪个图标、多久。正在提交的一直留着，等有了结果换成别的
const SAYS = {
  sending: ["正在提交反馈", "tabler-loader-2", 10 * 60 * 1000],
  sent: ["已提交反馈", "tabler-check", 4000],
  mac: ["连上 Mac 后自动提交", "tabler-device-laptop", 6000],
  network: ["联网后自动提交", "tabler-cloud-off", 6000],
  login: ["登录 GitHub 后自动提交", "tabler-user-circle", 15000],
};
const LOST_SCREEN = "因存储空间不足未保留截图";

// 没有存下、登录不了的时候说什么：Mac 报来的原因 → 两句
const NOT_SAVED = {
  full: ["Mac 的存储空间不足", "清理后重新提交反馈"],
  unwritable: ["Mac 无法存储反馈", "稍后重新提交"],
  "too-many": ["等待提交的反馈过多", "联网或登录 GitHub 后重新提交"],
  device: ["无法在这台设备上存储反馈", "连接 Mac 后重新提交"],
  other: ["Mac 无法存储反馈", "稍后重新提交"],
};
const NO_LOGIN = {
  "no-gh": ["无法登录 GitHub", "在 Mac 上安装 GitHub CLI 后重试"],
  network: ["无法登录 GitHub", "联网后重试"],
  ended: ["无法登录 GitHub", "重新登录后自动提交反馈"],
  other: ["无法登录 GitHub", "稍后重试"],
};

/** 这台设备的型号和系统，随反馈一起记。Mac 窗口不用报，由服务端填。 */
function thisDevice(app) {
  const shell = inShell() ? (app.shell && app.shell.version) || "" : "";
  if (app.native()) return { shell };
  const ua = navigator.userAgent;
  const version = /(?:CPU (?:iPhone )?OS|Mac OS X|Android|Windows NT) ([\d._]+)/.exec(ua);
  // iPad 的 Safari 报的是桌面版，系统版本写的是 Mac 的，不能信；浏览器的版本是真的
  const browser = /(Version|Chrome|CriOS|Firefox|Edg)\/([\d.]+)/.exec(ua);
  const os = version && !/Macintosh/.test(ua) ? version[0].replace(/_/g, ".") : "";
  return {
    model: `${screen.width} × ${screen.height} @${window.devicePixelRatio}x`, // 网页问不到型号，靠屏幕认
    os: [os, browser ? browser[0].replace("/", " ") : ""].filter(Boolean).join(" "),
    shell,
  };
}

/** 白板现在的画面：两层画布叠成一张。画不出来是 null。 */
function drawBoard() {
  const layers = ["base", "live"].map((id) => document.getElementById(id));
  const canvas = document.createElement("canvas");
  canvas.width = layers[0].width;
  canvas.height = layers[0].height;
  const ctx = canvas.width && canvas.height ? canvas.getContext("2d") : null;
  if (!ctx) return null;
  for (const layer of layers) ctx.drawImage(layer, 0, 0);
  return canvas;
}

const toPng = (canvas) => new Promise((resolve) => canvas.toBlob(resolve, "image/png"));

/** 把文字放进剪贴板。要在点按的那一下里调用；返回放进去了没有。 */
async function writeClipboard(text) {
  // iPad 上的白板是 http 地址，没有 navigator.clipboard，只有这个办法。同步的，别在前面等任何东西
  const field = el("textarea", { class: "feedback-copying", readonly: "", tabindex: "-1", "aria-hidden": "true" });
  field.value = text;
  const before = document.activeElement;
  document.body.append(field);
  field.focus({ preventScroll: true });
  field.setSelectionRange(0, text.length); // iPadOS 上 select() 选不中只读的
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } catch (err) {
    console.warn("ui-feedback writeClipboard execCommand 不能用，改用 navigator.clipboard", err);
  }
  field.remove();
  if (before && before.isConnected) before.focus({ preventScroll: true });
  if (copied) return true;
  if (!navigator.clipboard) return false;
  await navigator.clipboard.writeText(text);
  return true;
}

/** 列表里的一行：勾选框、缩略图、名称。 */
function tickRow(name, thumb, on) {
  const box = el("input", { type: "checkbox", "aria-label": name });
  box.checked = on;
  const label = el("label", { class: "feedback-name" }, [el("span", { text: name })]);
  label.addEventListener("click", (event) => {
    event.preventDefault();
    box.click();
  });
  return { box, row: el("div", { class: "feedback-row" }, [el("label", { class: "feedback-tick" }, [box]), thumb, label]) };
}

export class Feedback {
  constructor(app) {
    this.app = app;
    this.ui = app.ui;
    this.store = new FeedbackStore(reportError);
    this.outbox = new Outbox({
      store: this.store,
      post: (item, signal) => this.post(item, signal),
      ask: (id) => this.ask(id),
      say: (id, state, detail) => this.say(id, state, detail),
    });
    this.draft = { id: uid(20), text: "", off: [] };
    this.notes = new Map(); // 编号 → 这一份的提示
    this.waited = new Set(); // 说过「…后自动提交」的：发出去时不再说
    this.items = []; // Mac 上还没发出去的（只有 Mac 自己的页面知道）
    this.local = null; // 是不是这台 Mac 自己的页面（能登录），听服务端的
    this.list = null; // 设置页里的列表
    this.log = null; // 取来的日志
    this.copyButton = null;
    this.dialog = null;
    this.restore();
  }

  async restore() {
    const draft = await this.store.draft();
    if (draft && !this.draft.text) {
      this.draft = draft;
      if (this.dialog && !this.dialog.words.value) this.dialog.fill();
    }
    for (const id of await this.outbox.load()) this.waited.add(id);
  }

  url(path, params = {}) {
    return `/api/feedback${path}?${new URLSearchParams({ client: this.app.net.clientId, ...params })}`;
  }

  // ------------------------------------------------------------ 和 Mac 说话

  setOnline(online) {
    this.outbox.setOnline(online);
    this.log = null;
    this.refreshCopy();
    if (!online) return;
    if (this.copyButton && this.copyButton.isConnected) this.fetchLog();
    if (this.list && this.list.isConnected) this.fetchItems();
  }

  async post(item, signal) {
    const timeout = new AbortController();
    const timer = setTimeout(() => timeout.abort(), POST_WAIT_MS);
    signal.addEventListener("abort", () => timeout.abort());
    const form = new FormData();
    const { id, text, log, submitted_at } = item;
    form.append("meta", JSON.stringify({ id, text, log, submitted_at, sent_at: Date.now(), device: item.device }));
    if (item.screen) form.append("screen", item.screen, "screen.png");
    try {
      const response = await fetch(this.url(""), { method: "POST", body: form, signal: timeout.signal });
      if (response.ok) return { state: (await response.json()).state };
      const type = response.headers.get("Content-Type") || "";
      const reason = type.includes("json") ? (await response.json()).error : "";
      reportError("ui-feedback.post Mac 没有收下", { status: response.status, reason });
      // 403：这个页面的连接刚断或者刚连上，Mac 还不认得它
      return response.status === 403 ? { lost: true } : { refused: NOT_SAVED[reason] ? reason : "other" };
    } catch (err) {
      console.warn("ui-feedback.post 没有交到 Mac，留着再交", err);
      return { lost: true };
    } finally {
      clearTimeout(timer);
    }
  }

  async ask(id) {
    try {
      const response = await fetch(this.url(`/${id}`), { cache: "no-store" });
      return response.ok ? (await response.json()).state : null;
    } catch (err) {
      console.warn("ui-feedback.ask 问不到状态，下次连接再问", err);
      return null;
    }
  }

  /** WebSocket 来的 feedback、feedback-login（docs/protocol.md「Feedback」）。 */
  onMessage(msg) {
    if (msg.t === "feedback-login") {
      this.loginEnded(msg.ok);
      return;
    }
    this.local = msg.title !== undefined; // 写了什么只告诉这台 Mac 自己的页面
    const mine = this.outbox.hear(msg.id, msg.state);
    if (!this.local) return;
    const { id, state, title, source, submitted_at } = msg;
    this.items = this.items.filter((item) => item.id !== id);
    if (state !== "sent") {
      this.items.push({ id, state, title, source, submitted_at });
      this.items.sort((a, b) => a.submitted_at - b.submitted_at);
    }
    this.fillList();
    // 从别的设备交的：要登录时 Mac 上也说，按钮在这里
    if (!mine && state === "login" && !this.waited.has(id)) this.say(id, "login");
    else if (!mine && state === "sent") this.say(id, "sent", { others: true });
    if (this.login && !this.items.some((item) => item.state === "login")) this.login.close();
  }

  // ------------------------------------------------------------ 提示

  /** 一份反馈的状态变了：同一份只有一条提示，原地换。 */
  say(id, state, detail = {}) {
    const note = this.notes.get(id);
    if (state === "refused") {
      this.notes.delete(id);
      if (note) note.close();
      this.waited.add(id);
      this.notSaved(detail);
      return;
    }
    if (state === "sent" && (this.waited.has(id) || detail.others)) {
      // 说过会自动提交：发出去不再说，那句还在屏幕上的话收起来
      if (note) note.close();
      this.notes.delete(id);
      return;
    }
    if (state === "sending" && this.waited.has(id)) return;
    let [text, iconName, ms] = SAYS[state];
    if (state !== "sending" && state !== "sent") this.waited.add(id);
    if (detail.dropped) text = [text, LOST_SCREEN];
    const more = { keep: true };
    if (state === "login" && (this.local ?? !!this.app.native())) {
      // 几份都在等登录时只说一次
      const other = [...this.notes].find(([key, one]) => key !== id && one.state === "login" && one.close.open());
      if (other) {
        if (note) note.close();
        this.notes.delete(id);
        return;
      }
      more.action = { label: "登录…", run: () => this.startLogin() };
    }
    if (note) note.close = note.close.update(text, iconName, ms, more);
    else this.notes.set(id, { close: this.ui.message(text, iconName, ms, more) });
    if (state === "sent") this.notes.delete(id);
    else this.notes.get(id).state = state;
  }

  // ------------------------------------------------------------ 提交窗口

  /** 打开之前先截图，不把窗口自己截进去。 */
  async open() {
    if (this.dialog) {
      this.dialog.words.focus();
      return;
    }
    if (this.opening) return;
    this.opening = true;
    try {
      let shot = null;
      if (this.app.native()) {
        const blob = await this.captureWindow();
        shot = blob && Promise.resolve(blob);
      } else {
        const canvas = drawBoard();
        shot = canvas && toPng(canvas); // 编码不等：iPad 上要在点的那一下里打开、让键盘出来
      }
      this.dialog = new SubmitDialog(this, shot);
    } catch (err) {
      reportError("ui-feedback.open 打不开提交窗口", { message: String(err) });
      this.ui.message("无法提交反馈", "close");
    } finally {
      this.opening = false;
    }
  }

  async captureWindow() {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), SCREEN_WAIT_MS);
    try {
      const response = await fetch(this.url("/screen"), { method: "POST", signal: abort.signal });
      return response.status === 200 ? await response.blob() : null;
    } catch (err) {
      reportError("ui-feedback.captureWindow 截不到窗口，不附截图", { message: String(err) });
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  saveDraft() {
    clearTimeout(this.draftTimer);
    this.draftTimer = setTimeout(() => this.store.saveDraft(this.draft.text || this.draft.off.length ? this.draft : null), DRAFT_SAVE_MS);
  }

  newDraft() {
    clearTimeout(this.draftTimer);
    this.draft = { id: uid(20), text: "", off: [] };
    this.store.saveDraft(null);
  }

  /** 交出去。返回能不能关窗口。 */
  async submit(screen) {
    const { id, text, off } = this.draft;
    const item = {
      id,
      text: text.trim(),
      log: !off.includes("log"),
      screen: off.includes("screen") ? null : screen,
      submitted_at: Date.now(),
      device: thisDevice(this.app),
    };
    const { refused } = await this.outbox.submit(item);
    if (refused) {
      this.notSaved(refused);
      return false;
    }
    this.newDraft();
    return true;
  }

  // ------------------------------------------------------------ 等设计稿
  //
  // 补画的设计稿：没有存下时原因写在提交窗口里；登录是一个小窗口，验证码、等着、没有成在里面换内容。

  /** 没有存下。提交窗口开着时不关，字还在。 */
  notSaved(reason) {
    this.ui.message(NOT_SAVED[reason], "close", 8000);
  }

  async startLogin() {
    if (this.login || this.loggingIn) return;
    this.loggingIn = true;
    try {
      const response = await fetch(this.url("/login"), { method: "POST" });
      const answer = await response.json();
      if (response.ok) this.showCode(answer);
      else this.notLoggedIn(answer.error);
    } catch (err) {
      reportError("ui-feedback.startLogin 登录没有开始", { message: String(err) });
      this.notLoggedIn("other");
    } finally {
      this.loggingIn = false;
    }
  }

  notLoggedIn(reason) {
    this.ui.message(NO_LOGIN[reason] || NO_LOGIN.other, "close", 8000);
  }

  showCode({ code, url }) {
    let dismiss = null;
    const close = () => {
      dismiss();
      this.login = null;
    };
    const go = async () => {
      const copied = writeClipboard(code); // 先拷贝：打开网页之后这一页就不在前面了
      this.app.actionsOpenUrl(url);
      await copied.catch((err) => reportError("ui-feedback.showCode 验证码没有拷贝", { message: String(err) }));
    };
    const button = (text, run, kind) => el("button", { class: `lib-btn ${kind}`, type: "button", text, onclick: run });
    const scrim = el("div", { class: "scrim" }, [
      el("div", { class: "dialog ask feedback-code", role: "alertdialog", "aria-label": "登录 GitHub" }, [
        el("p", { class: "ask-text", text: "在 GitHub 上输入验证码" }),
        el("p", { class: "feedback-digits", text: code }),
        el("p", { class: "ask-note", text: "登录后自动提交反馈" }),
        el("div", { class: "ask-actions" }, [button("取消", close, ""), button("拷贝并打开 GitHub", go, "primary")]),
      ]),
    ]);
    dismiss = present(this.ui.root, scrim, close);
    this.login = { close };
  }

  loginEnded(ok) {
    if (!this.login) return; // 不是从这个页面登录的，或者已经关了
    this.login.close();
    if (!ok) this.notLoggedIn("ended");
  }

  // ------------------------------------------------------------ 白板库设置里的一组

  /** 「反馈」一组的内容：两件事，和还没发出去的。 */
  settingsRows() {
    const row = (text, action) => el("div", { class: "feedback-line" }, [el("span", { class: "feedback-title", text }), action]);
    const button = (text, run) => el("button", { class: "lib-btn small", type: "button", text, onclick: run });
    const copy = button("拷贝", () => this.copyLog());
    this.followCopy(copy);
    this.list = el("div", { class: "feedback-list" });
    this.fillList();
    this.fetchItems();
    return el("div", { class: "settings-card feedback-card" }, [
      row("需求和问题", button("提交反馈…", () => this.app.openFeedback())),
      row(LOG, copy),
      this.list,
    ]);
  }

  async fetchItems() {
    try {
      const response = await fetch(this.url(""), { cache: "no-store" });
      if (!response.ok) return; // 不是这台 Mac 上的页面：没有这个列表
      this.local = true;
      this.items = (await response.json()).items;
      this.fillList();
    } catch (err) {
      console.warn("ui-feedback.fetchItems 取不到还没发出去的，连接以后再取", err);
    }
  }

  fillList() {
    if (this.list) this.list.replaceChildren(...this.items.map((item) => this.waitingRow(item)));
  }

  waitingRow({ state, title }) {
    const right =
      state === "login"
        ? el("button", { class: "lib-btn small", type: "button", text: "登录…", onclick: () => this.startLogin() })
        : el("span", { class: "feedback-state", text: state === "network" ? "等待网络" : "正在提交" });
    return el("div", { class: "feedback-line feedback-waiting" }, [el("span", { class: "feedback-title", text: title }), right]);
  }

  // ------------------------------------------------------------ 拷贝日志

  /**
   * 拷贝日志的按钮：没连着 Mac 时是灰的。浏览器只让在点按的那一下里拷贝，来不及现取，
   * 所以按钮一出现就先取好，取到了才能点。Mac 窗口里由应用自己拷贝，不用先取。
   */
  followCopy(button) {
    this.copyButton = button;
    this.log = null; // 上次打开时取的已经旧了
    this.fetchLog();
    this.refreshCopy();
  }

  copiesItself() {
    const api = this.app.native();
    return !!(api && api.copy_log);
  }

  refreshCopy() {
    const button = this.copyButton;
    if (!button) return;
    const { online } = this.outbox;
    button.disabled = !online || !(this.log || this.copiesItself());
    button.toggleAttribute("data-soon", online && button.disabled); // 正在取：很快就好，先不变灰
  }

  async fetchLog() {
    clearTimeout(this.logTimer);
    if (!this.outbox.online || this.copiesItself()) return;
    const fetching = (this.fetching = {});
    try {
      const response = await fetch(this.url("/log", thisDevice(this.app)), { cache: "no-store" });
      if (!response.ok) throw new Error(`状态 ${response.status}`);
      const text = await response.text();
      if (this.fetching !== fetching) return; // 又取了一次，等那一次的
      this.log = text;
    } catch (err) {
      reportError("ui-feedback.fetchLog 取不到日志", { message: String(err) });
    }
    this.refreshCopy();
    this.logTimer = setTimeout(() => {
      if (this.copyButton.isConnected) this.fetchLog();
    }, LOG_FRESH_MS);
  }

  async copyLog() {
    let copied = false;
    try {
      copied = this.copiesItself() ? await this.app.native().copy_log() : !!this.log && (await writeClipboard(this.log));
    } catch (err) {
      reportError("ui-feedback.copyLog 没有拷贝成", { message: String(err) });
    }
    this.app.sayCopied(copied);
  }
}

/** 提交窗口。``shot``：截图（Promise，PNG），没有是 null。 */
class SubmitDialog {
  constructor(feedback, shot) {
    this.feedback = feedback;
    this.touch = feedback.ui.touchDevice;
    this.shot = shot;
    this.blob = null;
    this.busy = false;
    this.build();
    this.dismiss = present(feedback.ui.root, this.scrim, () => this.close());
    this.place = () => {
      // 屏幕键盘出来时窗口往上挪、在里面滚
      const { height } = window.visualViewport || { height: innerHeight };
      this.scrim.style.setProperty("--room", `${height}px`);
    };
    this.place();
    if (window.visualViewport) visualViewport.addEventListener("resize", this.place);
    addEventListener("resize", this.place);
    this.words.focus({ preventScroll: true });
    this.words.setSelectionRange(this.words.value.length, this.words.value.length);
  }

  build() {
    const { draft } = this.feedback;
    this.words = el("textarea", { class: "feedback-words", "aria-label": "反馈内容", maxlength: String(MOST_TEXT) });
    this.words.addEventListener("input", () => {
      this.feedback.draft.text = this.words.value;
      this.changed();
    });
    const rows = [];
    if (this.shot) rows.push(this.screenRow());
    const log = tickRow(LOG, el("span", { class: "feedback-thumb file", html: icon("tabler-file-text", this.touch ? 24 : 20) }), !draft.off.includes("log"));
    this.follow(log.box, "log");
    this.logBox = log.box;
    rows.push(log.row);
    this.list = el("div", { class: "feedback-ticks" }, rows);

    this.cancel = el("button", { class: this.touch ? "feedback-bar-btn" : "lib-btn", type: "button", text: "取消", onclick: () => this.close() });
    this.send = el("button", {
      class: this.touch ? "feedback-bar-btn strong" : "lib-btn primary",
      type: "button",
      text: "提交",
      onclick: () => this.submit(),
    });
    const title = el("h2", { class: "feedback-heading", text: "提交反馈" });
    const body = [this.words, this.list];
    const dialog = el(
      "div",
      { class: "dialog feedback-dialog", role: "dialog", "aria-modal": "true", "aria-label": "提交反馈" },
      this.touch
        ? [el("header", { class: "feedback-bar" }, [this.cancel, title, this.send]), el("div", { class: "feedback-body" }, body)]
        : [title, ...body, el("footer", { class: "feedback-footer" }, [this.cancel, this.send])]
    );
    this.scrim = el("div", { class: "scrim" }, [dialog]);
    this.fill();
  }

  fill() {
    const { text, off } = this.feedback.draft;
    this.words.value = text;
    this.logBox.checked = !off.includes("log");
    if (this.screenBox) this.screenBox.checked = !off.includes("screen");
    this.changed(false);
  }

  follow(box, name) {
    box.addEventListener("change", () => {
      const draft = this.feedback.draft;
      draft.off = draft.off.filter((one) => one !== name);
      if (!box.checked) draft.off.push(name);
      this.changed();
    });
  }

  screenRow() {
    const image = el("img", { alt: "", draggable: "false" });
    const thumb = el("button", { class: "feedback-thumb", type: "button", "aria-label": "放大屏幕截图", onclick: () => this.enlarge() }, [image]);
    const { box, row } = tickRow(SCREEN, thumb, true);
    this.screenBox = box;
    this.follow(box, "screen");
    this.shot.then((blob) => {
      if (!blob || blob.size > MOST_SCREEN) {
        if (blob) reportError("ui-feedback.screenRow 截图太大，不附", { size: blob.size });
        row.remove();
        return;
      }
      this.blob = blob;
      this.link = URL.createObjectURL(blob);
      image.src = this.link;
    });
    return row;
  }

  /** 看看要发的是什么：铺满窗口，点一下或者按 Esc 回来。 */
  enlarge() {
    if (!this.link) return;
    const viewer = el("div", { class: "scrim feedback-viewer" }, [
      el("div", { class: "dialog feedback-large", role: "dialog", "aria-label": SCREEN }, [el("img", { src: this.link, alt: SCREEN, draggable: "false" })]),
    ]);
    const close = present(this.feedback.ui.root, viewer);
    viewer.addEventListener("click", () => close());
  }

  changed(save = true) {
    this.send.disabled = this.busy || !this.words.value.trim();
    if (save) this.feedback.saveDraft();
  }

  async submit() {
    if (this.busy || !this.words.value.trim()) return;
    this.lock(true);
    const blob = this.shot ? this.blob || (await this.shot) : null;
    const ok = await this.feedback.submit(blob && blob.size <= MOST_SCREEN ? blob : null);
    this.lock(false);
    if (ok) this.close();
  }

  lock(busy) {
    this.busy = busy;
    this.words.readOnly = busy;
    for (const node of [this.cancel, this.logBox, this.screenBox]) if (node) node.disabled = busy;
    this.changed(false);
  }

  close() {
    if (this.busy) return; // 正在交，最多等一会儿
    this.dismiss();
    if (window.visualViewport) visualViewport.removeEventListener("resize", this.place);
    removeEventListener("resize", this.place);
    if (this.link) setTimeout(() => URL.revokeObjectURL(this.link), 1000); // 淡出的那一下还看得见
    this.feedback.dialog = null;
  }
}
