// 顶栏按钮弹出的几个面板：白板设置、连接其他设备（Mac）、连接状态（iPad），
// 以及白板库左下角「设置」那一页（同样的设置，排成整页）。
//
// 这些方法装到 UI.prototype 上（见 ui.js 末尾），里面的 this 就是那个 UI。
// 面板贴着按钮往下开，同一时间只开一个；点外面或者按 Esc 关上，再点一次按钮也关上。

import { icon } from "./icons.js";
import { inShell, shellCommand } from "/inksync/shell.js";
import { macIcon } from "./mac-chrome.js";
import { closeMenu, dropChromeFocus } from "./ui-menu.js";
import { leave } from "./motion.js";
import { el } from "/inksync/util.js";
import { reportError } from "/inksync/report.js";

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
    this.root.append(panel);
    const state = { kind, anchor, node: panel };
    this.panel = state;
    this.placePanel(state);
    // Mac 顶栏的按钮开着面板时是按下的样子、不出悬停提示，和开着菜单时一样（.tb.open）
    anchor.classList.add(this.touchDevice ? "active" : "open");
    state.outside = (event) => {
      if (panel.contains(event.target) || anchor.contains(event.target)) return;
      this.closePanel();
    };
    state.keys = (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      this.closePanel();
      dropChromeFocus();
    };
    // 面板是在按钮的 click 里打开的，按下已经过去了：马上开始听（见 ui-menu.js）
    addEventListener("pointerdown", state.outside, true);
    addEventListener("keydown", state.keys, true);
  },

  /** 面板的右边和按钮的右边对齐，放不下就往左挪。 */
  placePanel(state) {
    if (!this.touchDevice) {
      this.placeBarPanel(state);
      return;
    }
    const box = state.anchor.getBoundingClientRect();
    const width = state.node.offsetWidth;
    // iPad 右上角那组按钮是一个整体：面板和这一组的右边对齐，不跟着某一个按钮歪出去
    const group = state.anchor.closest(".pill");
    const right = group ? group.getBoundingClientRect().right : box.right + 8;
    const left = Math.max(12, Math.min(right - width, innerWidth - width - 12));
    state.node.style.left = `${left}px`;
    const below = group ? group.getBoundingClientRect().bottom : box.bottom;
    state.node.style.top = `${below + 8}px`;
  },

  /** Mac：挂在按钮下面 10 点，右边比按钮宽出 4 点，从按钮正中的下面长出来（原型的 openPop）。 */
  placeBarPanel({ anchor, node }) {
    const box = anchor.getBoundingClientRect();
    const width = node.offsetWidth;
    const left = Math.max(8, Math.min(box.right + 4 - width, innerWidth - width - 8));
    let top = box.bottom + 10;
    // 工具下面浮着选项条：窗口窄的时候面板横向会碰到它，那就从选项条下沿开，不压住它
    const strip = this.root.querySelector("#props:not([hidden])");
    const t = strip && strip.getBoundingClientRect();
    if (t && t.width && left < t.right + 8 && left + width > t.left - 8) top = Math.max(top, t.bottom + 8);
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
    // 放不下就在面板里滚，离窗口下边留 10 点
    node.style.maxHeight = `calc(100vh - ${top + 10}px)`;
    node.style.transformOrigin = `${box.left + box.width / 2 - left}px top`;
    // 消息条排在面板左边：面板比消息条低一层（见 app.css 的层级），不让开就会被「iPad 已连接」盖住
    document.documentElement.style.setProperty("--notices-right", `${innerWidth - left + 8}px`);
  },

  closePanel() {
    const state = this.panel;
    if (!state) return;
    this.panel = null;
    removeEventListener("pointerdown", state.outside, true);
    removeEventListener("keydown", state.keys, true);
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
    if (kind === "status") return this.statusContent();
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

  settingsContent() {
    const sections = [];
    // 文档板的底是原件本身，背景纹理只铺在用户加的空白页上，这一段在文档板上叫空白页的背景。
    // 没有空白页时也在：加页之前就能选好；而且 iPad 上这往往是唯一的一段，没有它设置按钮
    // 点了什么都不会发生。
    const isDoc = this.meta && this.meta.kind === "doc";
    if (this.may("settings")) sections.push(this.section(isDoc ? "空白页的背景" : "背景", [this.backgroundOptions()]));
    // Mac 顶栏没有「更多」：这台设备自己的开关（文字工具、文档板上的页码滑条）在这一段
    if (!this.touchDevice) sections.push(this.section(this.native ? "这台 Mac" : "这台设备", [this.deviceSwitches()]));
    // 选目录要开本地文件对话框，只有 pywebview 窗口里才有；别的设备看不到这几段。
    // 像控制中心：常改的几项在这里随手改，完整的设置在白板库左下角（所有设置…）
    if (this.native) {
      sections.push(this.section("其他设备可以", [this.permissionList()]));
      sections.push(this.section("存储位置", [this.dataDirCard(macIcon("folder", 16))]));
      // 存储目录 apps/ 下装了应用时才有这一段
      const apps = (this.info && this.info.apps) || [];
      if (apps.length) sections.push(this.section("首页", [this.ipadHomeRow(apps)]));
    }
    if (!sections.length) return null;
    // 触摸设备上段和段之间一道细线；Mac 上每段是一张卡，不用线
    const rule = () => (this.touchDevice ? [el("div", { class: "panel-rule" })] : []);
    const children = sections.flatMap((node, index) => (index ? [...rule(), node] : [node]));
    const clear = !this.touchDevice && this.may("clear");
    if (this.may("manage") || clear) {
      children.push(...rule());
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
    if (this.isDocBoard()) rows.push(row("页码滑条", this.scrubberOn, (on) => on !== this.scrubberOn && this.toggleScrubber()));
    return el("div", { class: "perm-list device-switches" }, rows);
  },

  /** 其他设备可以：四个权限开关。 */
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

  /**
   * 连接其他设备的几样东西：二维码、地址和拷贝、连着的设备、两个链接。顶栏的面板和白板库的
   * 设置页用的是同一份，只是排法不同。下面那个链接把二维码换成 iPad 外壳的安装页。
   * ``deviceIcon(kind)``：设备那一行的图标，不给就是白板库用的那套。
   */
  connectParts(refresh, deviceIcon) {
    const urls = (this.info && this.info.urls) || [];
    const base = urls[0] || "";
    const install = !!this.connectInstall;
    const url = install && base ? `${base}ipad` : base;
    const qr = url
      ? el("img", { class: "connect-qr", src: `/api/qr?text=${encodeURIComponent(url)}`, alt: "连接二维码", width: "156", height: "156" })
      : el("div", { class: "connect-qr empty" });
    const shown = url.replace(/^https?:\/\//, "").replace(/\/$/, "");
    const copy = el("button", {
      class: "lib-btn tinted small",
      type: "button",
      text: "拷贝",
      onclick: async () => {
        try {
          await navigator.clipboard.writeText(url);
          copy.textContent = "已拷贝";
          setTimeout(() => (copy.textContent = "拷贝"), COPIED_MS);
        } catch (err) {
          reportError("ui-settings.connectParts 拷贝地址失败", { message: String(err) });
          this.message("没能拷贝", "close", 3000);
        }
      },
    });
    const rows = this.devices.map((device) => this.deviceRow(device, deviceIcon));
    const devices = rows.length ? rows : [el("p", { class: "panel-note", text: "没有连接的设备" })];
    // 说明的两半：有地方就连成一行，二维码旁边窄，分成两行
    const noteParts = install ? ["用 iPad 相机扫码", "安装白板"] : ["用相机扫码", "或在浏览器中打开"];
    return {
      note: noteParts.join(""),
      noteParts,
      rows,
      qr,
      address: el("div", { class: "panel-row boxed" }, [el("span", { class: "panel-row-text addr", text: shown }), copy]),
      devices: el("div", { class: "panel-stack" }, [el("h3", { class: "group-title", text: "已连接" }), ...devices]),
      links: el("div", { class: "panel-links" }, [
        el("button", {
          class: "link",
          type: "button",
          text: install ? "扫码连接白板" : "在 iPad 上安装白板",
          onclick: () => {
            this.connectInstall = !install;
            refresh();
          },
        }),
        el("button", { class: "link", type: "button", text: "存储描述文件", onclick: () => this.actions.onProfile() }),
      ]),
    };
  },

  /**
   * Mac 上顶栏的连接面板。没有设备连着时主要是让人连上来：标题、说明、大二维码。有设备连着时先列
   * 设备（前往是这时候最常用的），二维码缩小放在下面。
   */
  connectContent() {
    const parts = this.connectParts(() => this.refreshPanel(), macIcon);
    const [first, second] = parts.noteParts;
    const head = parts.rows.length
      ? [
          el("h2", { class: "group-title", text: "已连接" }),
          el("div", { class: "connect-devices" }, parts.rows),
          el("div", { class: "connect-code" }, [
            parts.qr,
            el("p", { class: "panel-note" }, [document.createTextNode(first), el("br"), document.createTextNode(second)]),
          ]),
        ]
      : [
          el("h2", { class: "panel-title", text: "连接其他设备" }),
          el("p", { class: "panel-note", text: parts.note }),
          parts.qr,
        ];
    return { label: "连接其他设备", children: [...head, parts.address, parts.links] };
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
      const parts = this.connectParts(() => this.renderMain(), this.touchDevice ? undefined : macIcon);
      sections.push(
        section("连接其他设备", [
          card([parts.qr, el("div", { class: "settings-connect" }, [el("p", { class: "panel-note", text: parts.note }), parts.address, parts.devices, parts.links])], "connect"),
        ])
      );
      sections.push(section("其他设备可以", [card([this.permissionList()], "list")]));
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
      const status = this.statusContent();
      sections.push(section("连接", [card(status.children)]));
    }
    return el("div", { class: "lib-settings" }, sections);
  },

  /**
   * iPad 上的连接状态：连没连上、连的是哪台 Mac；外壳里可以换一台（只在这里，白板设置里不重复放）。
   * 连没连上已经由按钮的颜色说了（蓝 / 灰），面板里不再加圆点。
   */
  /**
   * 名单里的一台设备：图标、名字、它在第几页；在看同一块白板就有「前往」，点了跳到它
   * 看的地方（和它看到的范围一样大）并收起面板。
   */
  deviceRow(device, deviceIcon = (kind) => icon(`device-${kind}`, 20)) {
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

  /**
   * 外壳里手动更新：Mac 带着哪一版外壳，「更新」把它交给 TrollStore 装上。用户 2026-12-21：找不到任何
   * 手动更新外壳的地方。链接是 apple-magnifier:// 的，新旧外壳都会把非网页链接交给系统打开
   * （ShellViewController 的 decidePolicyFor）。Mac 没带外壳（从源码运行）时这一组不出现。
   */
  shellAppGroup() {
    const group = el("div", { class: "panel-stack shell-app", hidden: "" });
    fetch("/ipad/version", { cache: "no-store" })
      .then((response) => (response.ok ? response.json() : null))
      .then((info) => {
        if (!info || !info.ipa) return;
        // 构建号 YYYYMMDD.HHMMSS 写成「12 月 21 日 09:17」：alpha 的版本号都一样，分得开的是构建时间
        const m = /^\d{4}(\d{2})(\d{2})\.(\d{2})(\d{2})/.exec(info.build || "");
        const version = m ? `${Number(m[1])} 月 ${Number(m[2])} 日 ${m[3]}:${m[4]}` : info.version;
        group.append(
          el("h3", { class: "group-title", text: "iPad App" }),
          el("div", { class: "panel-row" }, [
            el("span", { class: "panel-row-text", text: `Mac 上的版本 ${version}` }),
            el("a", {
              class: "lib-btn tinted small",
              href: `apple-magnifier://install?url=${location.origin}/ipad/Whiteboard.ipa`,
              text: "更新",
            }),
          ])
        );
        group.hidden = false;
      })
      .catch((err) => reportError("ui-settings.shellAppGroup 读不到 Mac 带的外壳版本", { message: String(err) }));
    return group;
  },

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

  /** 兼容老入口：设置、连接都改成从顶栏按钮弹出的面板。 */
  openSettings() {
    const anchor = this.root.querySelector('#topright button[title="白板设置"]');
    if (anchor) this.openPanel("settings", anchor);
  },

  openConnect() {
    if (this.status) this.openPanel(this.touchDevice ? "status" : "connect", this.status);
  },
};
