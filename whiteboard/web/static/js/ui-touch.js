// 触摸设备上的外框（docs/backlog/036-ipad-corners.md）：左上角一条、连接面板，以及「更多」。
//
// - 左上角一条：返回白板库、白板名、连接图标。左右对称，名字再短也不缩，放不下就截断。
//   它永远在同一个地方；笔具盘浮在它上面，盖住就盖住，这一条不挪也不变。
// - 「更多」是关于这块白板的都在一处：iPad 上开在笔具盘的「…」里（pkpicker.js 的 moreContent），
//   没有笔具盘的设备开在普通工具栏的「更多」上，内容是同一份。
//
// 这些方法装到 UI.prototype 上（见 ui.js 末尾），里面的 this 就是那个 UI。

import { icon } from "./icons.js";
import { boardLabel } from "./ui-common.js";
import { dropChromeFocus } from "./ui-menu.js";
import { macOrigin } from "/inksync/app-host.js";
import { inShell, shellCommand } from "/inksync/shell.js";
import { syncedText } from "./library-days.js";
import { firstSync, pairLabel, pairState, startPairing } from "./paired.js";
import { showMenu } from "./ui-menu.js";
import { el, isComposing } from "/inksync/util.js";
import { reportError } from "/inksync/report.js";

function sizeText(bytes) {
  const mb = bytes / 1e6;
  if (!mb) return "0 MB";
  return mb < 1000 ? `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB` : `${(mb / 1000).toFixed(1)} GB`;
}

export function installTouch(proto) {
  Object.assign(proto, methods);
}

/** 配对的 Mac 下面那行小字：上次同步的时间；有 Mac 没收下的白板时说几块。 */
function pairedNote(paired) {
  return paired.held ? `${paired.held} 块白板未能同步` : syncedText(paired.synced);
}

// 这一条离屏幕边 20，最长 319（窗口窄时两边各留 20）。名字以外的宽度：两个 44 的按钮加图标前面的 9；
// 没有返回按钮时左边是 16 的空当（frame.css 的 #topleft）
const EDGE = 20;
const CORNER_MAX = 319;
const CORNER_SIDES = 97;
const CORNER_SIDES_NO_BACK = 69;

// 返回和连接：只取图形占的那一块，离两端才能正好都是 15，一样高、一样粗
const BACK = icon("back", 8, { height: 16, weight: 2.24, view: "6.8 3.04 8.96 17.92" });
const LINK = icon("connect", 17, { height: 16, weight: 2, view: "2.5 3 20.4 18" });
const rowIcon = (name) => icon(name, 20, { weight: 1.7 });
const RENAME = rowIcon("pen");
const SHARE = rowIcon("share");
const ADD_PAGE = rowIcon("addPage");
const FIT = rowIcon("fit");

const FEEDBACK = icon("tabler-message", 20);
const COPY_LOG = icon("tabler-copy", 20);

const methods = {
  // ------------------------------------------------------------ 左上角一条

  buildCorner() {
    this.cornerBack = this.may("manage");
    const bar = el("div", { id: "topleft", class: this.cornerBack ? "" : "no-back", role: "group", "aria-label": "白板" });
    if (this.cornerBack) {
      bar.append(
        el("button", {
          class: "corner-btn corner-back",
          type: "button",
          title: "白板库",
          "aria-label": "白板库",
          html: BACK,
          onclick: () => this.openBoards(),
        })
      );
    }
    this.cornerName = el("span", { class: "corner-text" });
    bar.append(el("span", { class: "corner-name" }, [this.cornerName]));
    // 蓝的连着，灰的没连，图形不变、不写字（setStatus）。连点三下打开诊断面板
    this.status = el("button", {
      id: "status",
      class: "corner-btn corner-link",
      type: "button",
      html: LINK,
      onclick: (event) => {
        this.countStatusTaps();
        this.togglePanel("status", event.currentTarget);
      },
    });
    bar.append(this.status);
    this.root.append(bar);
    if (!this.cornerResize) {
      this.cornerResize = () => {
        this.fitCornerName();
        this.panelResized();
      };
      addEventListener("resize", this.cornerResize);
    }
  },

  /**
   * 白板名写进左上角。放不下时自己截断、自己加省略号，这一条跟着截断后的字缩短：交给
   * text-overflow 的话，省略号后面会空出最多一个字，名字到两个图标的空当就不一样了。
   */
  fitCornerName() {
    const node = this.cornerName;
    if (!node) return;
    const name = this.meta ? boardLabel(this.meta) : "";
    const sides = this.cornerBack ? CORNER_SIDES : CORNER_SIDES_NO_BACK;
    const room = Math.min(CORNER_MAX, innerWidth - 2 * EDGE) - sides;
    const fits = (text) => {
      node.textContent = text;
      return node.getBoundingClientRect().width <= room;
    };
    node.parentNode.title = name;
    if (fits(name)) return;
    const letters = Array.from(name);
    const cut = (count) => `${letters.slice(0, count).join("").trimEnd()}…`;
    let low = 0;
    let high = letters.length - 1;
    while (low < high) {
      const middle = Math.ceil((low + high) / 2);
      if (fits(cut(middle))) low = middle;
      else high = middle - 1;
    }
    node.textContent = cut(low);
  },

  // ------------------------------------------------------------ 面板的位置

  /**
   * 连接面板开在左上角一条的下面，左边对齐；名字长、图标离左边远时跟着图标走，右边对齐这一条的右边。
   * 「更多」开在普通工具栏的上面，正对着按钮。
   */
  placeTouchPanel({ kind, anchor, node }) {
    const button = anchor.getBoundingClientRect();
    const width = node.offsetWidth;
    const middle = button.left + button.width / 2;
    if (kind === "more") {
      const bar = this.toolbar.getBoundingClientRect();
      const left = Math.max(12, Math.min(middle - width / 2, innerWidth - width - 12));
      node.style.left = `${left}px`;
      node.style.bottom = `${innerHeight - bar.top + 8}px`;
      node.style.maxHeight = `${bar.top - 8 - 12}px`;
      node.style.transformOrigin = `${middle - left}px bottom`;
      return;
    }
    const bar = this.root.querySelector("#topleft").getBoundingClientRect();
    const left = Math.min(Math.max(bar.left, bar.right - width), innerWidth - width - 12);
    // 设备很多时在面板里滚：下面留到窗口底边，底下有笔具盘或普通工具栏时留到它上面，不盖住它。
    // 笔具盘停在左边、上面时面板盖住它（docs/backlog/036-ipad-corners.md）
    const top = bar.bottom + 8;
    const tools = (this.pk ? this.pk.picker : this.toolbar).getBoundingClientRect();
    const below = tools.height && tools.height <= tools.width && tools.top > innerHeight / 2;
    const bottom = below && tools.left < left + width && tools.right > left ? tools.top - 8 : innerHeight - 12;
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
    node.style.maxHeight = `${bottom - top}px`;
    node.style.transformOrigin = `${middle - left}px top`;
  },

  /** 转屏、分屏改了大小：面板关掉。正在改名时不关，那多半是屏幕键盘弹出来挤小了窗口。 */
  panelResized() {
    if (!this.panel || !this.touchDevice) return;
    if (this.nameEdit) this.placePanel(this.panel);
    else this.closePanel();
  },

  // ------------------------------------------------------------ 连接

  /**
   * 点连接图标：Mac 和别的设备在第几页、前往；没连上时 Mac 那一行是重试；外壳里再加换一台 Mac 和外壳更新。
   * 连没连上由图标的颜色说，这里不写。
   */
  connectionContent() {
    const pair = pairState();
    if (pair && (pair.paired || pair.own)) return { label: "连接", children: this.pairedRows(pair) };
    const online = this.netStatus === "online";
    const host = ((this.info && this.info.hostname) || "Mac").replace(/\.local$/, "");
    const mac = online ? this.devices.find((device) => device.role === "mac") : null;
    const others = online ? this.devices.filter((device) => device !== mac) : [];
    const rows = [
      mac
        ? this.linkRow(mac, host)
        : this.pairRow(host, "", online ? null : el("button", { class: "pair-go", type: "button", text: "重试", onclick: () => this.actions.onReconnect() }), { class: "device-row mac-row" }),
      ...others.map((device) => this.linkRow(device, device.label)),
      online ? this.togetherRow("set-row") : null,
    ].filter(Boolean);
    if (inShell()) {
      rows.push(el("div", { class: "more-rule" }));
      if (pair) rows.push(this.pairButton(pair));
      rows.push(
        el("button", {
          class: "more-row",
          type: "button",
          text: "换一台 Mac…",
          onclick: () => {
            if (shellCommand("rediscover")) this.closePanel();
          },
        })
      );
      if (online) rows.push(this.shellRow());
    }
    return { label: "连接", children: rows };
  },

  /** iPad 有自己的白板库：没配对只有配对那一行；配对了是那台 Mac，它不在时写着上次同步的时间。 */
  pairedRows(pair) {
    const { paired, mac: name } = pair;
    if (!paired) return [this.pairButton(pair)];
    const here = paired.here && this.netStatus === "online";
    const mac = here ? this.devices.find((device) => device.role === "mac") : null;
    const again = el("button", { class: "pair-go", type: "button", text: "重试", onclick: () => shellCommand("pairSync") });
    const going = firstSync();
    const sub = going ? `正在同步 ${going.seen} / ${going.total}` : here ? "" : pairedNote(paired);
    return [
      mac ? this.linkRow(mac, name) : this.pairRow(name, sub, here || going ? null : again, { class: "device-row mac-row" }),
      ...(here ? this.devices.filter((device) => device !== mac) : []).map((device) => this.linkRow(device, device.label)),
      here ? this.togetherRow("set-row") : null,
    ].filter(Boolean);
  },

  pairButton(pair) {
    return el("button", {
      class: "more-row pair-start",
      type: "button",
      text: pairLabel(pair),
      onclick: () => {
        if (startPairing()) this.closePanel();
      },
    });
  },

  // ------------------------------------------------------------ 设置里关于配对的几段

  /** 白板库的设置页：已配对设备、PDF、iPad App。``section(标题, 内容)``、``card(行)`` 见 librarySettings。 */
  pairedSettings(pair, section, card) {
    const { paired, mac: name } = pair;
    const device = paired
      ? el("div", { class: "device-row" }, [
          el("span", { class: "device-icon", html: icon("mac", 24) }),
          el("span", { class: "device-text" }, [
            el("span", { class: "device-name", text: name }),
            el("span", { class: "device-place", text: pairedNote(paired) }),
          ]),
          el("button", {
            class: "pair-more",
            type: "button",
            "aria-label": `${name} 的更多操作`,
            "aria-haspopup": "menu",
            html: icon("more", 20),
            onclick: (event) => this.pairedMenu(name, event.currentTarget),
          }),
        ])
      : el("button", { class: "set-row link", type: "button", text: pairLabel(pair), onclick: startPairing });
    const sections = [section("已配对设备", [card([device], "pad-list")])];
    if (paired) sections.push(section("PDF", [card([this.downloadRow(paired), this.spaceRow()], "pad-list")]));
    if (paired || pair.own) sections.push(section("iPad App", [card([this.versionRow()], "pad-list")]));
    return sections;
  },

  pairedMenu(name, anchor) {
    const remove = () =>
      this.confirm("mac", `移除 ${name}`, () => shellCommand("pairRemove"), {
        verb: "移除",
        note: ["移除后不再同步", "两端的白板均会保留"],
      });
    showMenu([{ label: "移除…", onSelect: remove }], anchor, { root: this.root, label: name, align: "right", toggle: true });
  },

  downloadRow(paired) {
    const title = "自动下载 PDF";
    const input = el("input", { type: "checkbox", role: "switch", "aria-label": title });
    input.checked = !!paired.downloads;
    input.addEventListener("change", () => shellCommand("pairDownloads", { on: input.checked }));
    const note = paired.full && paired.left ? el("span", { class: "device-place", text: "iPad 储存空间不足" }) : null;
    return el("label", { class: "set-row" }, [el("span", { class: "device-text" }, [el("span", { text: title }), note]), input]);
  },

  spaceRow() {
    const size = el("span", { class: "set-value", text: this.documentSpace || "" });
    fetch("/_app/space", { cache: "no-store" })
      .then((response) => response.json())
      .then(({ documents }) => {
        this.documentSpace = size.textContent = sizeText(documents); // 设置一重画就有，不闪
      })
      .catch((err) => reportError("ui-touch.spaceRow 读不到 PDF 占用的空间", { message: String(err) }));
    return el("div", { class: "set-row" }, [el("span", { text: "PDF 占用空间" }), size]);
  },

  /** 这台 iPad 上的 App；连着的 Mac 带着另一版时有「更新」。 */
  versionRow() {
    const row = el("div", { class: "set-row" }, [el("span", { text: `版本 ${this.actions.shellVersion()}` })]);
    const { paired } = pairState() || {};
    if (paired && paired.here) {
      const holder = el("span");
      row.append(holder);
      this.showShell((release) => {
        holder.replaceChildren(...(release ? [el("a", { class: "link", href: release.href, text: "更新" })] : []));
      });
    }
    return row;
  },

  /** 一行：名字，下面一行小字，右边一个蓝字的动作。 */
  pairRow(name, sub, action, attrs = {}) {
    return el("div", { ...attrs, class: `pair-row ${attrs.class || ""}`.trim() }, [
      el("span", { class: "pair-text" }, [
        el("span", { class: "device-name", text: name }),
        sub ? el("span", { class: "device-place", text: sub }) : null,
      ]),
      action,
    ]);
  },

  /** 连着的一台设备：在第几页，能去就有前往。 */
  linkRow(device, name) {
    const place = this.actions.devicePlace(device);
    const go = place.reachable
      ? el("button", {
          class: "pair-go device-go",
          type: "button",
          text: "前往",
          "aria-label": `前往 ${name} 正在看的地方`,
          onclick: () => {
            this.closePanel();
            this.actions.onJumpToDevice(device.id);
          },
        })
      : null;
    return this.pairRow(name, place.text, go, {
      class: `device-row${device.role === "mac" ? " mac-row" : ""}`,
      "data-device": device.id,
    });
  },

  /** 外壳更新：Mac 带着外壳时才有这一行，读到之前不占地方（shellRelease 见 ui-settings.js）。 */
  shellRow() {
    const holder = el("div", { class: "shell-app", hidden: "" });
    this.showShell((release) => {
      holder.hidden = !release;
      holder.replaceChildren();
      if (!release) return;
      const update = el("a", { class: "pair-go", href: release.href, text: "更新" });
      holder.append(this.pairRow("iPad App", `Mac 上的版本 ${release.version}`, update));
    });
    return holder;
  },

  // ------------------------------------------------------------ 更多

  /**
   * 「更多」的内容。没有权限的项整项不出现，一组都空了连分隔线一起没有。
   * 名字 | 导出、插入空白页、背景 | 这台设备的开关 | 反馈、日志 | 清空白板
   */
  moreContent() {
    const doc = this.isDocBoard();
    const groups = [];
    if (this.may("manage")) groups.push([this.renameRow()]);

    const actions = [];
    if (this.may("export")) actions.push(this.actionRow("导出…", SHARE, () => this.actions.onExport()));
    if (this.canAddPages()) {
      actions.push(this.actionRow("在这一页后面插入空白页", ADD_PAGE, () => this.actions.onInsertBlankHere()));
    }
    // 没有笔具盘的设备上，这是回到内容唯一的入口
    if (!this.pk) actions.push(this.actionRow("回到内容", FIT, () => this.actions.onFit()));
    const board = actions.length ? [el("div", { class: "more-group" }, actions)] : [];
    if (this.may("settings")) {
      // 文档板的底是原件本身，背景只铺在用户加的空白页上；加页之前就能选好
      const backgrounds = this.backgroundOptions(); // 设置没载入时没有这一段
      if (backgrounds) board.push(el("h2", { class: "more-title", text: doc ? "空白页的背景" : "背景" }), backgrounds);
    }
    if (board.length) groups.push(board);

    const switches = [
      this.switchRow("用手指绘图", this.fingerDraw, (on) => this.setFingerDraw(on)),
      this.switchRow("形状识别", this.shapeLines, (on) => this.setShapeLines(on)),
      this.switchRow("文字工具", this.textToolOn, (on) => this.setTextTool(on)),
    ];
    if (doc) switches.push(this.switchRow("页码滑条", this.scrubberOn, (on) => this.setScrubber(on)));
    if (this.pk) switches.push(this.switchRow("自动最小化", this.pk.autoMin, (on) => (this.pk.autoMin = on)));
    groups.push([el("div", { class: "more-group" }, switches)]);

    const copy = this.actionRow("拷贝最近的日志", COPY_LOG, () => this.actions.onCopyLog());
    this.actions.followCopy(copy);
    groups.push([el("div", { class: "more-group" }, [this.actionRow("提交反馈…", FEEDBACK, () => this.actions.onFeedback()), copy])]);

    if (this.may("clear")) {
      groups.push([this.actionRow("清空白板…", "", () => this.confirmClear(), "danger")]);
    }
    const children = groups.flatMap((nodes, index) => (index ? [el("div", { class: "more-rule" }), ...nodes] : nodes));
    return el("div", { class: "more" }, children);
  },

  /** 点一下就做的一行：先收起「更多」，再做。 */
  actionRow(title, svg, run, extra = "") {
    return el(
      "button",
      {
        class: `more-row${extra ? ` ${extra}` : ""}`,
        type: "button",
        onclick: () => {
          this.closeMore();
          run();
        },
      },
      [el("span", { class: "more-label", text: title }), svg ? el("span", { class: "more-icon", html: svg }) : null]
    );
  },

  switchRow(title, on, set) {
    const input = el("input", { type: "checkbox", role: "switch", "aria-label": title });
    input.checked = !!on;
    input.addEventListener("change", () => set(input.checked));
    return el("label", { class: "more-row" }, [el("span", { class: "more-label", text: title }), input]);
  },

  /** 白板名和铅笔：点了就在原地改，回车或点别处改完，Esc 放弃。 */
  renameRow() {
    const meta = this.meta || {};
    const name = this.nameSent && this.nameSent.id === meta.id ? this.nameSent.name : meta.name;
    const button = el("button", { class: "more-row more-name", type: "button", "aria-label": "重命名" }, [
      el("span", { class: "more-label", text: boardLabel({ ...meta, name }) }),
      el("span", { class: "more-icon", html: RENAME }),
    ]);
    button.addEventListener("click", () => this.editName(button));
    return button;
  },

  editName(button) {
    const board = this.meta;
    if (!board) return;
    const edit = { id: board.id };
    this.nameEdit = edit;
    const input = el("input", {
      class: "more-row more-name more-input",
      type: "text",
      value: board.name || "",
      placeholder: boardLabel({ ...board, name: "" }),
      "aria-label": "白板名称",
      spellcheck: "false",
      enterkeyhint: "done",
      maxlength: "64",
      onkeydown: (event) => {
        if (isComposing(event)) return; // 输入法选词的回车不是「改完了」
        if (event.key !== "Enter" && event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        if (event.key === "Escape") input.value = board.name || "";
        input.blur();
      },
      onblur: () => {
        if (this.nameEdit !== edit) return;
        this.nameEdit = null;
        const name = input.value.trim();
        // 没连着时 onRenameBoard 会说找不到 Mac，名字还是原来的；发出去了就先写上新的，不等 Mac 回话
        if (name !== (board.name || "") && this.actions.onRenameBoard(board.id, name)) {
          this.nameSent = { id: board.id, name };
        }
        this.refreshMore();
      },
    });
    button.replaceWith(input);
    // 在点按里同步聚焦，iPadOS 才弹出键盘
    input.focus();
    input.select();
  },

  /** 白板变了（改名、换背景、换到别的白板）：开着的「更多」跟着重画。正在改名时不动输入框。 */
  refreshMore() {
    if (this.nameEdit) {
      if (this.meta && this.meta.id === this.nameEdit.id) return;
      this.nameEdit = null; // 白板被换掉了：改到一半的名字不算数
    }
    if (this.pk) this.pk.refreshMore();
    if (this.panel && this.panel.kind === "more") this.refreshPanel();
  },

  closeMore() {
    if (this.pk) this.pk.closePop();
    if (this.panel && this.panel.kind === "more") {
      this.closePanel();
      dropChromeFocus();
    }
  },

  // ------------------------------------------------------------ 外壳的版本

  /**
   * 显示 Mac 带着的外壳：先用上次读到的，读到新的再换。
   * 名单和同步一有变化面板、设置就整个重画，每次都等读完再显示的话「更新」会一闪一闪。
   */
  showShell(show) {
    show(this.shellShown || null);
    this.shellRelease().then((release) => {
      const same = JSON.stringify(release) === JSON.stringify(this.shellShown || null);
      this.shellShown = release;
      if (!same) show(release);
    });
  },

  /** Mac 带着哪一版外壳：``{ version, href }``，没带（从源码运行）或读不到就是 null。 */
  async shellRelease() {
    try {
      const response = await fetch("/ipad/version", { cache: "no-store" });
      const info = response.ok ? await response.json() : null;
      if (!info || !info.ipa) return null;
      // 构建号 YYYYMMDD.HHMMSS 写成「12 月 21 日 09:17」：alpha 的版本号都一样，分得开的是构建时间
      const m = /^\d{4}(\d{2})(\d{2})\.(\d{2})(\d{2})/.exec(info.build || "");
      return {
        version: m ? `${Number(m[1])} 月 ${Number(m[2])} 日 ${m[3]}:${m[4]}` : info.version,
        // apple-magnifier:// 新旧外壳都会交给系统打开（ShellViewController 的 decidePolicyFor），由 TrollStore 装上
        href: `apple-magnifier://install?url=${macOrigin()}/ipad/Whiteboard.ipa`,
      };
    } catch (err) {
      reportError("ui-touch.shellRelease 读不到 Mac 带的外壳版本", { message: String(err) });
      return null;
    }
  },
};
