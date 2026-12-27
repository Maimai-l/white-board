// 配对在 Mac 界面上的部分：连接面板里的二维码和配对码、设置里的已配对设备（docs/backlog/032 的「配对」）。
//
// 码由服务端发（whiteboard/pairing.py），只在面板显示着它时有效：显示时要一个，不显示了就作废。

import { icon } from "./icons.js";
import { macIcon } from "./mac-chrome.js";
import { syncedText } from "./library-days.js";
import { overlayOpen } from "./overlays.js";
import { showMenu } from "./ui-menu.js";
import { el } from "/inksync/util.js";
import { reportError } from "/inksync/report.js";

const DONE_MS = 10000; // 「已与 iPad 配对」留多久：上面有「移除」，要来得及点
const FRESH_MS = 5000; // 上次同步的时间不另外通知，设置页重画时隔这么久再问一次

async function call(path, method = "GET", body = null) {
  const response = await fetch(`/api/pair/${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) throw new Error(`${method} /api/pair/${path} ${response.status}`);
  return response.json();
}

export class MacPairing {
  constructor(ui) {
    this.ui = ui;
    this.paired = [];
    this.code = null; // 正显示着的码 { id, secret, code }
    this.adding = false; // 面板上是二维码，不是设备名单
    this.asked = ""; // 请求配对的那台叫什么
    this.fresh = null; // 刚配好、还没连上来的那台
    this.renaming = null;
    this.turn = 0;
    this.loadedAt = 0;
  }

  // ---------------------------------------------------------- 码

  /** 面板上要不要显示码。要就向服务端要一个，不要了就让它作废。 */
  want(shown) {
    if (shown === !!this.turn) return;
    if (shown) this.issue();
    else this.withdraw();
  }

  async issue() {
    const turn = (this.turn = (this.last = (this.last || 0) + 1));
    try {
      const code = await call("code", "POST");
      if (this.turn !== turn) {
        await call(`code/${code.id}`, "DELETE"); // 面板已经关上了
        return;
      }
      this.code = code;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.renew(), code.life * 1000);
      this.ui.refreshPanel();
    } catch (err) {
      reportError("ui-pairing.issue 没有拿到配对码", { message: String(err) });
    }
  }

  withdraw() {
    this.turn = 0;
    clearTimeout(this.timer);
    const { code } = this;
    this.code = null;
    if (code) call(`code/${code.id}`, "DELETE").catch((err) => reportError("ui-pairing.withdraw 配对码没有作废", { message: String(err) }));
  }

  /** 过期了、输错太多次：面板还开着就换一个新的。 */
  renew() {
    if (!this.turn) return;
    this.code = null;
    this.issue();
  }

  /** 面板关上了。 */
  closed() {
    this.adding = false;
    this.asked = "";
    this.fresh = null;
    this.want(false);
  }

  // ---------------------------------------------------------- 服务端的消息

  onMessage({ paired, asked, over, done }) {
    this.setPaired(paired);
    if (asked) this.onAsked(asked);
    if (over) this.renew();
    if (done) {
      this.adding = false;
      this.asked = "";
      this.fresh = done;
      if (this.turn) this.withdraw();
      this.ui.message(`已与 ${done.name} 配对`, "check", DONE_MS, { action: { label: "移除", run: () => this.remove(done.id) } });
      this.refresh("connect");
    }
  }

  /** 有 iPad 请求配对：把面板打开，码就在上面。全屏、开着对话框时不打断，只让图标亮起来。 */
  onAsked(name) {
    const { ui } = this;
    if (!ui.native || !ui.status) return;
    this.asked = name;
    this.adding = true;
    if (document.documentElement.dataset.window === "full" || overlayOpen("dialog")) {
      ui.status.dataset.asked = "1";
      return;
    }
    if (ui.panel && ui.panel.kind === "connect") ui.refreshPanel();
    else ui.openPanel("connect", ui.status);
  }

  setPaired(paired) {
    if (!Array.isArray(paired)) return;
    this.loadedAt = Date.now();
    const same = JSON.stringify(paired) === JSON.stringify(this.paired);
    this.paired = paired;
    if (!same && !this.renaming) this.ui.refreshSettings();
  }

  refresh(kind) {
    if (this.ui.panel && this.ui.panel.kind === kind) this.ui.refreshPanel();
  }

  // ---------------------------------------------------------- 连接面板

  /** 码那一块：二维码、怎么扫、配对码。``base`` 是这台 Mac 的地址。 */
  codeBlock(base) {
    const { code } = this;
    const url = base && code ? `${base}#pair=${code.secret}` : "";
    const digits = code ? `${code.code.slice(0, 3)} ${code.code.slice(3)}` : "";
    return el("div", { class: "connect-code" }, [
      url
        ? el("img", { class: "connect-qr", src: `/api/qr?text=${encodeURIComponent(url)}`, alt: "配对二维码", width: "104", height: "104" })
        : el("div", { class: "connect-qr empty" }),
      el("div", { class: "pair-how" }, [
        el("p", { class: "pair-lead", text: "使用白板 App 扫码" }),
        el("p", { class: "pair-label", text: "配对码" }),
        el("p", { class: "pair-digits", text: digits }),
      ]),
    ]);
  }

  // ---------------------------------------------------------- 设置里的名单

  /** 已配对设备那张卡。最后一行是三个动作。 */
  card(links) {
    if (Date.now() - this.loadedAt > FRESH_MS) {
      this.loadedAt = Date.now();
      call("devices")
        .then(({ paired }) => this.setPaired(paired))
        .catch((err) => reportError("ui-pairing.card 读不到已配对设备", { message: String(err) }));
    }
    return el("div", { class: "settings-card pair-list" }, [...this.paired.map((device) => this.row(device)), el("div", { class: "pair-links" }, links)]);
  }

  row(device) {
    const { ui } = this;
    const name = this.renaming === device.id ? this.nameField(device) : el("span", { class: "device-name", text: device.name });
    return el("div", { class: "device-row", "data-device": device.id }, [
      el("span", { class: "device-icon", html: ui.touchDevice ? icon("ipad", 20) : macIcon("ipad") }),
      el("span", { class: "device-text" }, [name, el("span", { class: "device-place", text: syncedText(device.synced) })]),
      el("button", {
        class: "pair-more",
        type: "button",
        "aria-label": `${device.name} 的更多操作`,
        "aria-haspopup": "menu",
        html: icon("more", 18),
        onclick: (event) => this.menu(device, event.currentTarget),
      }),
    ]);
  }

  menu(device, anchor) {
    const { ui } = this;
    showMenu(
      [
        {
          label: "重命名",
          onSelect: () => {
            this.renaming = device.id;
            ui.renderMain();
            const field = ui.gallery && ui.gallery.querySelector(".pair-name");
            if (field) {
              field.focus();
              field.select();
            }
          },
        },
        { label: "移除…", onSelect: () => this.askToRemove(device) },
      ],
      anchor,
      { root: ui.root, label: device.name, align: "right", toggle: true }
    );
  }

  nameField(device) {
    let settled = false;
    const settle = (keep) => {
      if (settled) return;
      settled = true;
      this.renaming = null;
      const name = field.value.trim();
      if (keep && name && name !== device.name) {
        device.name = name; // 等服务端回来之前就是新名字，不闪一下旧的
        call(`devices/${device.id}`, "POST", { name }).catch((err) => {
          reportError("ui-pairing.nameField 没有改成", { message: String(err) });
          this.ui.message("无法重命名", "close");
          this.loadedAt = 0;
          this.ui.refreshSettings();
        });
      }
      this.ui.refreshSettings();
    };
    const field = el("input", { class: "pair-name", type: "text", value: device.name, maxlength: "40", "aria-label": "设备名称" });
    field.addEventListener("keydown", (event) => {
      if (event.isComposing) return;
      if (event.key === "Enter" || event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        settle(event.key === "Enter");
      }
    });
    field.addEventListener("blur", () => settle(true));
    return field;
  }

  askToRemove(device) {
    this.ui.confirm("ipad", `移除 ${device.name}`, () => this.remove(device.id), {
      verb: "移除",
      note: ["移除后不再同步", "两端的白板均会保留"],
    });
  }

  remove(id) {
    if (this.fresh && this.fresh.id === id) this.fresh = null;
    call(`devices/${id}`, "DELETE").catch((err) => {
      reportError("ui-pairing.remove 没有移除", { message: String(err) });
      this.ui.message("无法移除", "close");
    });
  }
}
