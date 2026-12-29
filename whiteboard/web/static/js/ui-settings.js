// 按钮弹出的几个面板：白板设置、连接其他设备（Mac），连接、更多（触摸设备，内容在 ui-touch.js），
// 以及白板库左下角「设置」那一页（同样的设置，排成整页）。
//
// 这些方法装到 UI.prototype 上（见 ui.js 末尾），里面的 this 就是那个 UI。
// 面板贴着按钮往下开，同一时间只开一个；点外面或者按 Esc 关上，再点一次按钮也关上。

import { icon } from "./icons.js";
import { inShell, shellCommand } from "/inksync/shell.js";
import { macIcon } from "./mac-chrome.js";
import { closeMenu, dropChromeFocus } from "./ui-menu.js";
import { leave } from "./motion.js";
import { openOverlay } from "./overlays.js";
import { el } from "/inksync/util.js";
import { reportError } from "/inksync/report.js";
import { pairState } from "./paired.js";
import { MacPairing } from "./ui-pairing.js";

// 可以放开给别的设备的权限，顺序就是设置面板里的顺序；键与 config.REMOTE_PERMISSIONS 一致。
// 每一行只有名字，都是「动词 + 白板」，不加说明（docs/ui-text.md）。
const PERMISSIONS = [
  { key: "manage", title: "管理白板" },
  { key: "settings", title: "设置白板" },
  { key: "clear", title: "清空白板" },
  { key: "export", title: "导出白板" },
];

const BACKGROUNDS = [
  { key: "blank", title: "空白" },
  { key: "grid", title: "方格" },
  { key: "lines", title: "横线" },
  { key: "dots", title: "点阵" },
];

// 拷贝按钮写「已拷贝」多久之后变回「拷贝」
const COPIED_MS = 1400;

export function installSettings(proto) {
  Object.assign(proto, methods);
}

/** 存储位置显示成访达里那样：家目录换成 ~。 */
function shortPath(path) {
  return String(path || "").replace(/^\/Users\/[^/]+/, "~");
}

const methods = {
  // ------------------------------------------------------------ 面板

  /** 点按钮：没开就开，开着的是同一个就关。 */
  togglePanel(kind, anchor) {
    if (this.panel && this.panel.kind === kind) {
      this.closePanel();
      return;
    }
    this.openPanel(kind, anchor);
  },

  openPanel(kind, anchor) {
    this.closePanel();
    closeMenu();
    this.closePopover();
    const body = this.panelContent(kind);
    if (!body) {
      // 按钮在、面板却没有内容：不能悄悄什么都不做，记下来查
      reportError("ui-settings.openPanel 面板没有内容", { kind, board: this.meta && this.meta.kind });
      return;
    }
    const panel = el("div", { class: `panel panel-${kind}`, role: "dialog", "aria-label": body.label }, body.children);
    panel.addEventListener("pointerdown", (event) => event.stopPropagation());
    // 白板库开着时它在白板库上面（设置里的「添加设备…」、iPad 请求配对）
    panel.toggleAttribute("data-over", !!this.gallery);
    this.root.append(panel);
    const state = { kind, anchor, node: panel, again: anchor.dataset.panelAnchor };
    this.panel = state;
    this.placePanel(state);
    // Mac 顶栏的按钮开着面板时是按下的样子、不出悬停提示，和开着菜单时一样（.tb.open）
    anchor.classList.add(this.touchDevice ? "active" : "open");
    state.dismiss = openOverlay({
      kind: "panel",
      node: panel,
      contains: (target) => panel.contains(target) || anchor.contains(target),
      onOutside: () => this.closePanel(),
      onEscape: () => {
        this.closePanel();
        dropChromeFocus();
      },
      ownFields: true, // 改名框（ui-touch.js）
    });
  },

  placePanel(state) {
    if (this.touchDevice) this.placeTouchPanel(state);
    else this.placeBarPanel(state);
  },

  /** Mac：挂在按钮下面 10 点，右边比按钮宽出 4 点，从按钮正中的下面长出来（原型的 openPop）。 */
  placeBarPanel(state) {
    const { node } = state;
    // 设置页重画过：按钮换了一个
    if (!state.anchor.isConnected && state.again) {
      state.anchor = this.root.querySelector(`[data-panel-anchor="${state.again}"]`) || state.anchor;
    }
    const { anchor } = state;
    const box = anchor.getBoundingClientRect();
    const width = node.offsetWidth;
    // 从设置页里打开的和按钮左边对齐：那一行按钮靠左
    const start = state.again ? box.left - 14 : box.right + 4 - width;
    const left = Math.max(8, Math.min(start, innerWidth - width - 8));
    let top = box.bottom + 10;
    // 工具下面浮着选项条：窗口窄的时候面板横向会碰到它，那就从选项条下沿开，不压住它
    const strip = this.gallery ? null : this.root.querySelector("#props:not([hidden])");
    // 量它停下来的位置：正在长出来的时候 getBoundingClientRect 是动画走到一半的
    if (strip && left < strip.offsetLeft + strip.offsetWidth + 8 && left + width > strip.offsetLeft - 8) {
      top = Math.max(top, strip.offsetTop + strip.offsetHeight + 8);
    }
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
    // 放不下就在面板里滚，离窗口下边留 10 点
    node.style.maxHeight = `calc(100vh - ${top + 10}px)`;
    node.style.transformOrigin = `${box.left + box.width / 2 - left}px top`;
    // 消息条排在面板左边：面板比消息条低一层（见 picker.css 的层级），不让开就会被「iPad 已连接」盖住
    document.documentElement.style.setProperty("--notices-right", `${innerWidth - left + 8}px`);
  },

  closePanel() {
    const state = this.panel;
    if (!state) return;
    // 正在里面改名：先算改完，再关
    if (state.node.contains(document.activeElement)) document.activeElement.blur();
    this.panel = null;
    if (state.kind === "connect") {
      this.macPairing().closed();
      this.connectInstall = false;
    }
    state.dismiss();
    state.anchor.classList.remove("active", "open");
    document.documentElement.style.removeProperty("--notices-right");
    leave(state.node);
  },

  /** 内容变了（换了白板、权限、连接的设备）：原地重画，不关面板。 */
  refreshPanel() {
    const state = this.panel;
    if (!state) return;
    const body = this.panelContent(state.kind);
    if (!body) {
      this.closePanel();
      return;
    }
    state.node.replaceChildren(...body.children);
    this.placePanel(state);
  },

  panelContent(kind) {
    if (kind === "settings") return this.settingsContent();
    if (kind === "connect") return this.connectContent();
    if (kind === "status") return this.connectionContent();
    if (kind === "more") return { label: "更多", children: [this.moreContent()] };
    return null;
  },

  /** 面板里的一段：小标题加内容；两段之间一道细线。 */
  section(title, children) {
    return el("section", { class: "panel-section" }, [
      title ? el("h2", { class: "group-title", text: title }) : null,
      ...children,
    ]);
  },

  // ------------------------------------------------------------ 白板设置

  /** Mac 顶栏上的白板设置。触摸设备上没有这个面板：背景、清空在「更多」里（ui-touch.js），别的在白板库的设置里。 */
  settingsContent() {
    const sections = [];
    // 文档板的底是原件本身，背景纹理只铺在用户加的空白页上，这一段在文档板上叫空白页的背景。
    // 没有空白页时也在：加页之前就能选好。
    const isDoc = this.meta && this.meta.kind === "doc";
    if (this.may("settings")) sections.push(this.section(isDoc ? "空白页的背景" : "背景", [this.backgroundOptions()]));
    // Mac 顶栏没有「更多」：这台设备自己的开关（文字工具、文档板上的页码滑条）在这一段
    sections.push(this.section(this.native ? "这台 Mac" : "这台设备", [this.deviceSwitches()]));
    // 选目录要开本地文件对话框，只有 pywebview 窗口里才有；别的设备看不到这几段。
    // 像控制中心：常改的几项在这里随手改，完整的设置在白板库左下角（所有设置…）
    if (this.native) {
      sections.push(this.section("浏览器访问权限", [this.permissionList()]));
      sections.push(this.section("存储位置", [this.dataDirCard(macIcon("folder", 16))]));
      // 存储目录 apps/ 下装了应用时才有这一段
      const apps = (this.info && this.info.apps) || [];
      if (apps.length) sections.push(this.section("首页", [this.ipadHomeRow(apps)]));
    }
    const children = [...sections];
    const clear = this.may("clear");
    if (this.may("manage") || clear) {
      children.push(
        el("div", { class: "panel-foot" }, [
          clear
            ? el("button", {
                class: "lib-btn clear-btn",
                type: "button",
                text: "清空白板…",
                onclick: () => {
                  this.closePanel();
                  this.confirmClear();
                },
              })
            : null,
          this.may("manage")
            ? el("button", { class: "link panel-more", type: "button", text: "所有设置…", onclick: () => this.openAllSettings() })
            : null,
        ])
      );
    }
    return { label: "白板设置", children };
  },

  /** 白板设置面板底部的所有设置…：关掉面板，打开白板库停在设置那一页。 */
  openAllSettings() {
    this.closePanel();
    this.openBoards("settings");
  },

  /** 这台设备自己的开关：文字工具；文档板上多一个页码滑条。改了马上生效，记在这台设备上。 */
  deviceSwitches() {
    const row = (title, on, set) => {
      const input = el("input", { type: "checkbox", role: "switch", "aria-label": title });
      input.checked = !!on;
      input.addEventListener("change", () => set(input.checked));
      return el("label", { class: "perm-row" }, [el("span", { class: "perm-text" }, [el("span", { class: "perm-title", text: title })]), input]);
    };
    const rows = [row("文字工具", this.textToolOn, (on) => this.setTextTool(on))];
    if (this.isDocBoard()) rows.push(row("页码滑条", this.scrubberOn, (on) => this.setScrubber(on)));
    return el("div", { class: "perm-list device-switches" }, rows);
  },

  /** 浏览器访问权限：四个权限开关。 */
  permissionList() {
    return el("div", { class: "perm-list" }, PERMISSIONS.map((item) => this.permissionRow(item)));
  },

  /** 设置改了以后，开着的面板和白板库的设置页都跟着重画。 */
  refreshSettingsViews() {
    this.refreshPanel();
    if (this.gallery && this.libNav === "settings") this.renderMain();
  },

  backgroundOptions() {
    const row = el("div", { class: "bg-opts", role: "radiogroup", "aria-label": "背景" });
    const current = (this.meta && this.meta.pattern) || "grid";
    for (const { key, title } of BACKGROUNDS) {
      row.append(
        el(
          "button",
          {
            class: `bg-opt${current === key ? " active" : ""}`,
            type: "button",
            role: "radio",
            "aria-checked": String(current === key),
            title,
            onclick: () => this.actions.onMeta({ background: key }),
          },
          [el("span", { class: `bg-swatch bg-${key}` }), el("span", { class: "bg-label", text: title })]
        )
      );
    }
    return row;
  },

  dataDirCard(folder = icon("folder", 16)) {
    const path = (this.info && this.info.data_dir) || "";
    return el("div", { class: "panel-stack store-list" }, [
      el("div", { class: "panel-row" }, [
        el("span", { class: "panel-row-icon", html: folder }),
        // 放不下会截断：指针停上去显示整个路径
        el("span", { class: "panel-row-text addr", text: shortPath(path), "data-tip": path }),
        el("button", {
          class: "lib-btn tinted small",
          type: "button",
          text: "更改…",
          onclick: async () => {
            const dir = await this.actions.onChooseDir();
            if (!dir) return;
            if (this.info) this.info.data_dir = dir;
            this.toast("check");
            this.refreshSettingsViews();
          },
        }),
      ]),
      el("div", { class: "panel-row" }, [
        el("button", { class: "link", type: "button", text: "在访达中显示", onclick: () => this.actions.onOpenDir() }),
      ]),
    ]);
  },

  /**
   * 一项权限一行：名字和一个开关。真正的拦截在服务端，
   * 这里改的是本地进程里的配置。
   */
  permissionRow({ key, title }) {
    const granted = (this.info && this.info.remote_permissions) || {};
    const input = el("input", { type: "checkbox", role: "switch" });
    input.checked = !!granted[key];
    input.addEventListener("change", async () => {
      const next = await this.actions.onRemotePermission(key, input.checked);
      if (!next) return;
      input.checked = !!next[key];
      if (this.info) this.info.remote_permissions = next;
    });
    return el("label", { class: "perm-row" }, [
      el("span", { class: "perm-text" }, [el("span", { class: "perm-title", text: title })]),
      input,
    ]);
  },

  /** 首页那一行：名字在左，下拉框在右。 */
  ipadHomeRow(apps) {
    return el("div", { class: "panel-row home-row" }, [
      el("span", { class: "panel-row-text", text: "其他设备打开时进入" }),
      this.ipadHomeCard(apps),
    ]);
  },

  /** iPad 打开时进入白板还是某个应用（docs/embed.md）。 */
  ipadHomeCard(apps) {
    const current = (this.info && this.info.ipad_home) || "";
    const select = el("select", { class: "home-select", title: "首页", "aria-label": "其他设备打开时进入" }, [
      el("option", { value: "", text: "白板" }),
      ...apps.map((name) => el("option", { value: name, text: name })),
    ]);
    select.value = current;
    select.addEventListener("change", async () => {
      const next = await this.actions.onIpadHome(select.value);
      if (next === null || next === undefined) {
        select.value = current;
        return;
      }
      if (this.info) this.info.ipad_home = next;
      this.toast("check");
    });
    return select;
  },

  // ------------------------------------------------------------ 连接其他设备

  /** 连接面板里的几样东西：这台 Mac 的地址、iPad 上装外壳的二维码。``refresh`` 是换了一种码之后重画。 */
  connectParts(refresh) {
    const urls = (this.info && this.info.urls) || [];
    const base = urls[0] || "";
    const install = !!this.connectInstall;
    const url = install && base ? `${base}ipad` : base;
    const qr = url
      ? el("img", { class: "connect-qr", src: `/api/qr?text=${encodeURIComponent(url)}`, alt: "安装二维码", width: "104", height: "104" })
      : el("div", { class: "connect-qr empty" });
    const shown = url.replace(/^https?:\/\//, "").replace(/\/$/, "");
    const copy = el("button", {
      class: "lib-btn tinted small",
      type: "button",
      text: "拷贝",
      onclick: async () => {
        try {
          await navigator.clipboard.writeText(url);
          this.copied = { url, until: performance.now() + COPIED_MS };
          this.sayCopied();
        } catch (err) {
          reportError("ui-settings.connectParts 拷贝地址失败", { message: String(err) });
          this.message("无法拷贝", "close", 3000);
        }
      },
    });
    // 名单变了这几样会重画：刚拷贝过的还写着「已拷贝」。写剪贴板的那一会儿里也可能重画，所以写完了叫的是
    // 现在摆着的那个按钮，不一定是点下去的那个
    const sayCopied = () => {
      const left = this.copied && this.copied.url === url ? this.copied.until - performance.now() : 0;
      copy.textContent = left > 0 ? "已拷贝" : "拷贝";
      if (left > 0) setTimeout(sayCopied, left);
    };
    sayCopied();
    this.sayCopied = sayCopied;
    return {
      base,
      install,
      qr,
      address: el("div", { class: "panel-row boxed" }, [el("span", { class: "panel-row-text addr", text: shown }), copy]),
      installLink: el("button", {
        class: "link",
        type: "button",
        text: install ? "扫码连接白板" : "在 iPad 上安装白板",
        onclick: () => {
          this.connectInstall = !install;
          refresh();
        },
      }),
    };
  },

  /** Mac 上的配对（ui-pairing.js）。 */
  macPairing() {
    return (this.pairing ||= new MacPairing(this));
  },

  /** 服务端说配对的事：有 iPad 请求配对、配好了、名单变了（app.js）。 */
  pairingMessage(msg) {
    this.macPairing().onMessage(msg);
  },

  /**
   * Mac 上顶栏的连接面板。有设备连着时先列设备（前往是这时候最常用的），底下「添加设备」；没有设备连着、
   * 点了添加、有 iPad 请求配对时是二维码和配对码。码亮出来以后不会因为别的设备连上来就换掉：有人正在扫、
   * 正在拷贝地址；配好了才换成名单。
   */
  connectContent() {
    const label = "连接其他设备";
    const pairing = this.macPairing();
    if (this.status) delete this.status.dataset.asked;
    const rows = this.devices.map((device) => this.deviceRow(device, macIcon));
    if (!rows.length && pairing.fresh) rows.push(this.pairedRow(pairing.fresh));
    const adding = !rows.length || pairing.adding;
    pairing.adding = adding;
    pairing.want(adding);
    if (!adding) {
      return {
        label,
        children: [
          el("h2", { class: "group-title", text: "已连接" }),
          el("div", { class: "connect-devices" }, rows),
          this.togetherRow("perm-row"),
          el("button", {
            class: "connect-add",
            type: "button",
            onclick: () => {
              pairing.adding = true;
              this.refreshPanel();
            },
          }, [el("span", { text: "添加设备" }), el("span", { class: "connect-add-mark", html: icon("right", 14) })]),
        ].filter(Boolean),
      };
    }
    const parts = this.connectParts(() => this.refreshPanel());
    const title = pairing.asked ? `${pairing.asked} 请求配对` : label;
    return {
      label,
      children: [
        el("h2", { class: "group-title", text: parts.install ? "在 iPad 上安装白板" : title }),
        parts.install
          ? el("div", { class: "connect-code" }, [parts.qr, el("div", { class: "pair-how" }, [el("p", { class: "pair-lead", text: "使用 iPad 相机扫码" })])])
          : pairing.codeBlock(parts.base),
        parts.install ? null : el("p", { class: "panel-note", text: "使用相机扫码或在浏览器中打开" }),
        parts.address,
        el("div", { class: "panel-links" }, [parts.installLink]),
      ].filter(Boolean),
    };
  },

  /** 刚配好、第一次同步还没连上来的那台。 */
  pairedRow({ id, name }) {
    return el("div", { class: "device-row", "data-device": id }, [
      el("span", { class: "device-icon", html: macIcon("ipad") }),
      el("span", { class: "device-text" }, [el("span", { class: "device-name", text: name }), el("span", { class: "device-place", text: "正在同步" })]),
    ]);
  },

  // ------------------------------------------------------------ 白板库的设置页

  /**
   * 白板库左下角设置那一页的内容（docs/backlog/013-app-settings.md）。Mac 窗口里是完整的
   * 设置；别的设备上只有连接（连的是哪台 Mac，外壳里可以换一台）。
   */
  librarySettings() {
    const card = (children, extra = "") => el("div", { class: `settings-card${extra ? ` ${extra}` : ""}` }, children);
    const section = (title, children) =>
      el("section", { class: "settings-section" }, [el("h2", { class: "settings-title", text: title }), ...children]);
    const sections = [];
    if (this.native) {
      sections.push(section("已配对设备", [this.pairedCard()]));
      sections.push(section("浏览器访问权限", [card([this.permissionList()], "list")]));
      sections.push(section("存储位置", [card([this.touchDevice ? this.dataDirCard() : this.dataDirCard(macIcon("folder", 16))])]));
      const apps = (this.info && this.info.apps) || [];
      if (apps.length) {
        sections.push(
          section("首页", [
            card([this.ipadHomeRow(apps)]),
          ])
        );
      }
    } else {
      const pair = pairState();
      if (pair) sections.push(...this.pairedSettings(pair, section, card));
      const status = pair && (pair.paired || pair.own) ? null : this.statusContent();
      if (status) sections.push(section("连接", [card(status.children)]));
    }
    // 触摸设备的在「更多」里（ui-touch.js）
    const feedback = this.touchDevice && !this.native ? null : this.actions.feedbackRows();
    if (feedback) sections.push(section("反馈", [feedback]));
    return el("div", { class: "lib-settings" }, sections);
  },

  /** 设置里的已配对设备，最后一行是添加、安装、存储描述文件。 */
  pairedCard() {
    const show = (install) => (event) => {
      this.connectInstall = install;
      this.macPairing().adding = true;
      this.togglePanel("connect", event.currentTarget);
    };
    return this.macPairing().card([
      el("button", { class: "link", type: "button", text: "添加设备…", "data-panel-anchor": "add", onclick: show(false) }),
      el("button", { class: "link", type: "button", text: "在 iPad 上安装白板", "data-panel-anchor": "install", onclick: show(true) }),
      el("button", { class: "link", type: "button", text: "存储描述文件", onclick: () => this.actions.onProfile() }),
    ]);
  },

  /**
   * 名单里的一台设备：图标、名字、它在第几页；在看同一块白板就有「前往」，点了跳到它
   * 看的地方（和它看到的范围一样大）并收起面板。
   */
  deviceRow(device, deviceIcon = (kind) => icon(kind, 20)) {
    const place = this.actions.devicePlace ? this.actions.devicePlace(device) : { text: "", reachable: false };
    const kind = device.role === "ipad" ? "ipad" : device.role === "mac" ? "mac" : "browser";
    const text = el("span", { class: "device-text" }, [
      el("span", { class: "device-name", text: device.label }),
      place.text ? el("span", { class: "device-place", text: place.text }) : null,
    ]);
    const go = place.reachable
      ? el("button", {
          class: this.touchDevice ? "link device-go" : "lib-btn tinted small device-go",
          type: "button",
          text: "前往",
          "aria-label": `前往 ${device.label} 正在看的地方`,
          onclick: () => {
            this.closePanel();
            this.actions.onJumpToDevice(device.id);
          },
        })
      : null;
    return el("div", { class: "device-row", "data-device": device.id }, [
      el("span", { class: "device-icon", html: deviceIcon(kind) }),
      text,
      go,
    ]);
  },

  /** 外壳里手动更新：Mac 带着哪一版外壳，「更新」把它交给 TrollStore 装上。Mac 没带外壳时这一组不出现。 */
  shellAppGroup() {
    const group = el("div", { class: "panel-stack shell-app", hidden: "" });
    this.showShell((release) => {
      group.hidden = !release;
      group.replaceChildren();
      if (!release) return;
      group.append(
        el("h3", { class: "group-title", text: "iPad App" }),
        el("div", { class: "panel-row" }, [
          el("span", { class: "panel-row-text", text: `Mac 上的版本 ${release.version}` }),
          el("a", { class: "lib-btn tinted small", href: release.href, text: "更新" }),
        ])
      );
    });
    return group;
  },

  /** 白板库的设置页上「连接」那一张卡（别的设备上）：连没连上、连的是哪台 Mac、别的设备。 */
  statusContent() {
    const info = this.info || {};
    const online = this.netStatus === "online";
    const host = info.hostname ? `${info.hostname}:${info.port || ""}` : "";
    const row = el("div", { class: "panel-row" }, [el("span", { class: "panel-row-text", text: host || "Mac" })]);
    if (!online) {
      row.append(
        el("button", {
          class: "lib-btn tinted small",
          type: "button",
          text: "重试",
          onclick: () => this.actions.onReconnect(),
        })
      );
    }
    if (inShell()) {
      row.append(
        el("button", {
          class: "lib-btn tinted small",
          type: "button",
          text: "换一台 Mac",
          onclick: () => {
            if (shellCommand("rediscover")) this.closePanel();
          },
        })
      );
    }
    const children = [el("h2", { class: "panel-title", text: online ? "已连接" : "未连接" }), row];
    if (inShell() && online) children.push(this.shellAppGroup());
    if (online && this.devices.length) {
      children.push(
        el("div", { class: "panel-stack device-list" }, [
          el("h3", { class: "group-title", text: "其他设备" }),
          ...this.devices.map((device) => this.deviceRow(device)),
        ])
      );
    }
    return { label: "连接状态", children };
  },
};
