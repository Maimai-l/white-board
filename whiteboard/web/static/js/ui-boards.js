// 白板库：左边一栏（最近、全部白板、文件夹、应用、回收站），右边是白板的格子或列表。
//
// 这些方法装到 UI.prototype 上（见 ui.js 末尾），里面的 this 就是那个 UI。
//
// Mac 上的样子照 2026-12-21 的原型（docs/backlog/025-mac-ui-excalidraw.md 第五步）：图标是 mac-chrome.js 那套，
// 返回按钮在边栏顶上，新建是弹出面板里的三行。下面凡是按 this.touchDevice 分开写的，另一半就是它；触摸设备
// 的样子不变。
//
// Mac 上：单击选中（⌘ 单击多选），双击打开，右键出菜单，空白处右键是新建 / 导入 /
// 显示方式。iPad 上：点一下打开，长按拎起来，不挪就出菜单，挪了就是拖进文件夹
// （dragsort.js 的 onStill）。卡片都能拖到边栏的文件夹或回收站上。
//
// 列表随时会被广播刷新（别处改了名、新建、删除），所以界面状态（看的是哪一栏、
// 选中了哪些、正在给谁改名）都放在 UI 上，重建时照着画回来。

import { icon } from "./icons.js";
import { startCardDrag } from "./dragsort.js";
import { closeMenu, dropChromeFocus, showMenu } from "./ui-menu.js";
import { leave } from "./motion.js";
import { openOverlay, overlayOpen } from "./overlays.js";
import { KIND_NAMES, boardLabel, byName, iconButton, swallowLiftClick } from "./ui-common.js";
import { boardDate, dayStart, recentGroup } from "./library-days.js";
import { barButton, macIcon } from "./mac-chrome.js";
import { el, isComposing } from "/inksync/util.js";
import { reportError } from "/inksync/report.js";

// 点了一块白板，等这么久还没切过去就提示打不开（正常在一秒以内）
const OPEN_TIMEOUT_MS = 10000;
const APP_PAGE = 60;
// Mac 的右键菜单里直接列着文件夹；多过这么多个就收进子菜单，免得菜单比窗口还高
const MENU_FOLDERS = 8;
// 日期有没有变，最多隔这么久看一次：电脑睡过午夜、改了时区，醒来以后很快就能跟上
const DAY_CHECK_MS = 30000;
// 拖到回收站那一行：dragsort 只认文件夹名，回收站用一个不可能是文件夹名的值
const TRASH_TARGET = "\u0000trash";
const VIEW_KEY = "whiteboard.library.view";
const SORT_KEY = "whiteboard.library.sort";
// 触摸设备上右边这一块窄过它，顶上那一行就收起搜索框和「新建白板」的字
const TIGHT_WIDTH = 600;
// 手动排列就是服务端记的顺序，只有这时候拖卡片能调顺序（和访达的排序方式「无」一样）
const SORTS = [
  { key: "updated", label: "修改时间" },
  { key: "name", label: "名称" },
  { key: "manual", label: "手动排列" },
];

const VIEWS = [
  { key: "grid", label: "图标", icon: "boards" },
  { key: "list", label: "列表", icon: "list" },
];

function remembered(key, allowed, fallback) {
  try {
    const value = localStorage.getItem(key);
    return allowed.includes(value) ? value : fallback;
  } catch (err) {
    console.warn("ui-boards.js remembered：读不到 localStorage，用默认值", key, err);
    return fallback;
  }
}

function remember(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (err) {
    console.warn("ui-boards.js remember：记不住，只在本次打开期间生效", key, err);
  }
}

/** 搜索匹配的范围：显示出来的名字、文件夹名，加上文档板的原件文件名。 */
function boardHaystack(board) {
  const doc = board.kind === "doc" && board.doc ? board.doc.name || "" : "";
  return `${boardLabel(board)} ${board.name || ""} ${board.folder || ""} ${doc}`.toLowerCase();
}

/** 卡片上那个小图标：向下延伸、四向延伸、文档。 */
function kindIcon(board) {
  if (board.kind === "doc") return "doc";
  return board.kind === "note" ? "note" : "board";
}

/** 焦点在输入框、开关、下拉框上：按键归它。 */
function formControl(node) {
  return !!(node && node.closest && node.closest("input, textarea, select"));
}

const KIND_TITLES = { note: "向下延伸", board: "四向延伸", doc: "文档" };

export function installBoards(proto) {
  Object.assign(proto, methods);
}

const methods = {
  setBoards(boards, currentId, folders) {
    // 这里是列表变了（别处改了名、新建、归类），不是重新打开界面
    this.boards = boards;
    if (folders) this.folders = folders;
    this.currentBoardId = currentId;
    const nav = this.libNav || "recent";
    // 正在看的文件夹被别处删掉了，就退回最近，否则会停在一个空壳里
    if (nav.startsWith("folder:") && !this.folders.includes(nav.slice(7))) this.libNav = "recent";
    if (this.selected) {
      const alive = new Set(boards.map((board) => board.id));
      for (const id of [...this.selected]) if (!alive.has(id)) this.selected.delete(id);
    }
    // 新建文件夹并把白板移进去之后，等名单回来再让名字进入编辑
    if (this.pendingFolderEdit && this.folders.includes(this.pendingFolderEdit)) {
      this.folderEdit = { name: this.pendingFolderEdit };
      this.pendingFolderEdit = null;
    }
    // 输入法正在选词：这时重建会把没上屏的字打断，等选完再画
    if (this.composing) this.boardsStale = true;
    else if (this.gallery) this.renderBoards({ opening: false });
  },

  closeGallery() {
    this.composing = false;
    this.boardsStale = false;
    this.opening = null;
    clearTimeout(this.openingTimer);
    // 正在起名的新文件夹，关界面就按当前输入的名字建好（和点别处一样）
    if (!this.rerendering && this.folderEdit && this.folderEdit.commit) this.folderEdit.commit();
    closeMenu();
    this.closeNewBoard();
    if (this.gallery) {
      if (this._libraryUncover) this._libraryUncover();
      this._libraryUncover = null;
      leave(this.gallery);
      this.gallery = null;
      this.actions.onLibraryChange?.();
    }
    if (this._widthWatch) this._widthWatch.disconnect();
    this._widthWatch = null;
    if (this._keyboardWatch) {
      window.visualViewport.removeEventListener("resize", this._keyboardWatch);
      this._keyboardWatch = null;
    }
    this.stopDayWatch();
  },

  /**
   * 打开白板库。先把当前白板的缩略图刷新一遍，免得看到的是旧图。``nav`` 给了就直接停在
   * 那一栏（白板设置面板的所有设置…停在设置）。
   */
  async openBoards(nav = null) {
    this.boardQuery = "";
    this.tight = this.finding = false;
    this.libView = remembered(VIEW_KEY, ["grid", "list"], "grid");
    this.libSort = remembered(SORT_KEY, SORTS.map((sort) => sort.key), "updated");
    // 打开时停在当前白板所在的文件夹，并且选中它；没归类就停在最近
    const current = this.boards.find((board) => board.id === this.currentBoardId);
    this.libNav = nav || (current && current.folder ? `folder:${current.folder}` : "recent");
    this.selected = new Set(current && !nav ? [current.id] : []);
    this.renaming = null;
    this.folderEdit = null;
    if (this.sidebarHidden === undefined) this.sidebarHidden = this.touchDevice && innerWidth < 900;
    if (this.actions.onBoardsOpen) await this.actions.onBoardsOpen();
    await this.loadApps();
    this.renderBoards();
  },

  /** 已安装的应用：每个应用的白板在它自己的空间里，边栏里各占一行。 */
  async loadApps() {
    if (this.within) {
      this.apps = []; // 连不上 Mac，问不到
      return;
    }
    try {
      const response = await fetch("/api/apps");
      this.apps = response.ok ? (await response.json()).apps || [] : [];
    } catch (err) {
      reportError("ui.loadApps 取不到应用列表", { message: String(err) });
      this.apps = [];
    }
  },

  // ------------------------------------------------------------ 数据

  liveBoards() {
    return this.boards.filter((board) => !board.trashed);
  },

  trashedBoards() {
    return this.boards.filter((board) => board.trashed);
  },

  /** 现有的文件夹名，按名字排序。空文件夹也在里面，所以名单是服务端给的。 */
  folderNames() {
    return [...this.folders].sort(byName);
  },

  /** 还没用过的文件夹名，用来给新建的文件夹起个默认名。 */
  freeFolderName() {
    const base = "未命名文件夹";
    if (!this.folders.includes(base)) return base;
    for (let n = 2; ; n += 1) {
      const name = `${base} ${n}`;
      if (!this.folders.includes(name)) return name;
    }
  },

  /** 正在看的文件夹（不在文件夹里是空串）：新建、导入的白板落在这里。 */
  viewFolder() {
    const nav = this.libNav || "recent";
    return nav.startsWith("folder:") ? nav.slice(7) : "";
  },

  sorted(boards) {
    const list = [...boards];
    if (this.libSort === "manual") return list;
    if (this.libSort === "name") {
      list.sort((a, b) => byName(boardLabel(a), boardLabel(b)));
    } else {
      list.sort((a, b) => (b.updated || 0) - (a.updated || 0));
    }
    return list;
  },

  /** 主区域要显示的内容：标题和若干段（段名可以为空）。 */
  libraryContent() {
    const nav = this.libNav || "recent";
    const query = (this.boardQuery || "").trim().toLowerCase();
    const byTime = (list) => [...list].sort((a, b) => (b.updated || 0) - (a.updated || 0));
    if (query) {
      const found = this.liveBoards().filter((board) => boardHaystack(board).includes(query));
      // Mac 上搜索时没有排序按钮，结果总是最近改过的在前
      const boards = this.touchDevice ? this.sorted(found) : byTime(found);
      return { title: "搜索结果", sections: [{ label: "", boards }], empty: "没有匹配的白板" };
    }
    if (nav === "trash") {
      const boards = [...this.trashedBoards()].sort((a, b) => (b.trashed || 0) - (a.trashed || 0));
      return { title: "回收站", sections: [{ label: "", boards }], empty: "回收站为空", trash: true };
    }
    if (nav.startsWith("folder:")) {
      const name = nav.slice(7);
      const boards = this.liveBoards().filter((board) => board.folder === name);
      return { title: name, sections: [{ label: "", boards: this.sorted(boards) }], empty: "文件夹为空", create: true };
    }
    if (nav === "all") {
      return { title: "全部白板", sections: [{ label: "", boards: this.sorted(this.liveBoards()) }], empty: "暂无白板", create: true };
    }
    const groups = { today: [], week: [], earlier: [] };
    for (const board of this.liveBoards()) groups[recentGroup(board.updated || 0)].push(board);
    return {
      title: "最近",
      sections: [
        { label: "今天", boards: byTime(groups.today) },
        { label: "本周", boards: byTime(groups.week) },
        { label: "更早", boards: byTime(groups.earlier) },
      ].filter((section) => section.boards.length),
      empty: "暂无白板",
      create: true,
    };
  },

  // ------------------------------------------------------------ 整体

  /** 画出整个白板库。广播刷新时也走这里，所以先记住焦点，建完再放回去。 */
  renderBoards({ opening = true } = {}) {
    const active = document.activeElement;
    const inside = active && this.gallery && this.gallery.contains(active);
    const focusKey = inside ? active.dataset.focusKey : null;
    const caret = focusKey && active.setSelectionRange ? [active.selectionStart, active.selectionEnd] : null;
    const scroll = this.libScroll ? this.libScroll.scrollTop : 0;
    const sideList = this.touchDevice && this.gallery ? this.libSide.querySelector(".lib-nav-list") : null;
    const sideScroll = sideList ? sideList.scrollTop : 0;

    // 重建会把正在编辑的名字框从页面上拿掉；这不是「改完了」，别让 blur 提交
    this.rerendering = true;
    const wasOpen = !!this.gallery;
    if (this.gallery) this.gallery.remove();
    this.gallery = null;
    this.rerendering = false;

    const gallery = el("div", {
      class: `gallery library${opening && !wasOpen ? " opening" : ""}`,
      "data-touch": this.touchDevice ? "1" : "",
      "data-side": this.sidebarHidden ? "hidden" : "",
    });
    this.gallery = gallery;
    gallery.addEventListener("compositionstart", () => (this.composing = true));
    gallery.addEventListener("compositionend", () => {
      this.composing = false;
      // 晚一步：有的浏览器先发 compositionend，再把字放进输入框
      setTimeout(() => {
        if (!this.boardsStale || this.composing || !this.gallery) return;
        this.boardsStale = false;
        this.renderBoards({ opening: false });
      }, 0);
    });
    if (!wasOpen) this.actions.onLibraryChange?.(); // 开着白板库时别的设备看到「没有在看这块白板」
    this.libSide = this.renderSidebar();
    this.libMain = el("main", { class: "lib-main" });
    gallery.append(this.libSide, this.libMain);
    this.root.append(gallery);
    this.renderMain();
    if (!opening || wasOpen) this.libScroll.scrollTop = scroll;
    // 边栏停在原来滚到的地方：在很长的文件夹列表最后新建一个，不能一下跳回最上面
    if (sideScroll) this.libSide.querySelector(".lib-nav-list").scrollTop = sideScroll;
    this.keepFolderEditVisible();
    this.watchWidth();
    this.watchKeyboard();
    this.coverWithLibrary();
    this.watchDay();
    this.adoptNewBoard();

    if (!focusKey) return;
    const back = gallery.querySelector(`[data-focus-key="${CSS.escape(focusKey)}"]`);
    if (!back) return;
    back.focus({ preventScroll: focusKey.startsWith("board:") });
    if (caret && back.setSelectionRange) back.setSelectionRange(caret[0], caret[1]);
  },

  /** 只重画右边。搜索时不碰边栏，输入框和输入法状态才不会被打断。 */
  fillBoardGrid() {
    if (!this.gallery) return;
    const scroll = this.libScroll ? this.libScroll.scrollTop : 0;
    const active = document.activeElement;
    const focusKey = active && this.libScroll && this.libScroll.contains(active) ? active.dataset.focusKey : null;
    this.renderMain({ keepHead: true });
    this.syncNav();
    this.libScroll.scrollTop = scroll;
    const back = focusKey && this.libScroll.querySelector(`[data-focus-key="${CSS.escape(focusKey)}"]`);
    if (back && back !== document.activeElement) back.focus({ preventScroll: true });
  },

  /** 边栏里哪一行是选中的。Mac 上搜索时一行都不是：结果来自全部白板。 */
  currentNav() {
    if (!this.touchDevice && (this.boardQuery || "").trim()) return "";
    return this.libNav || "recent";
  },

  syncNav() {
    if (this.touchDevice || !this.libSide) return;
    const nav = this.currentNav();
    for (const row of this.libSide.querySelectorAll("[data-nav]")) {
      const current = row.dataset.nav === nav;
      row.classList.toggle("current", current);
      row.setAttribute("aria-current", current ? "page" : "false");
    }
  },

  /**
   * Mac 上白板库常常一直开着：过了零点，「今天」和卡片上的时间要跟着变。定到下一个零点，中间最多隔
   * 半分钟也看一眼（睡过午夜、改了时区），窗口回到前台时马上看。正在改名、拖着白板、开着菜单时先不动，
   * 等下一次看的时候再画。
   */
  watchDay() {
    if (this.touchDevice || this._dayWatch) return;
    const watch = { day: dayStart(Date.now()), timer: 0 };
    watch.check = () => {
      clearTimeout(watch.timer);
      const now = Date.now();
      const busy = this.renaming || this.folderEdit || overlayOpen("menu") || this.root.querySelector(".board-item.lifted");
      if (dayStart(now) !== watch.day && !busy) {
        watch.day = dayStart(now);
        if (this.libNav !== "settings") this.fillBoardGrid();
      }
      watch.timer = setTimeout(watch.check, Math.min(DAY_CHECK_MS, dayStart(Date.now(), 1) - Date.now() + 20));
    };
    addEventListener("focus", watch.check);
    document.addEventListener("visibilitychange", watch.check);
    this._dayWatch = watch;
    watch.check();
  },

  stopDayWatch() {
    const watch = this._dayWatch;
    if (!watch) return;
    clearTimeout(watch.timer);
    removeEventListener("focus", watch.check);
    document.removeEventListener("visibilitychange", watch.check);
    this._dayWatch = null;
  },

  setNav(nav) {
    this.libNav = nav;
    this.boardQuery = "";
    this.finding = false;
    this.selected = new Set();
    this.renaming = null;
    closeMenu();
    if (this.touchDevice && innerWidth < 900) this.sidebarHidden = true;
    this.renderBoards({ opening: false });
  },

  toggleSidebar() {
    this.sidebarHidden = !this.sidebarHidden;
    if (this.gallery) this.gallery.dataset.side = this.sidebarHidden ? "hidden" : "";
  },

  // ------------------------------------------------------------ 边栏

  renderSidebar() {
    const nav = this.currentNav();
    const live = this.liveBoards();
    const desk = !this.touchDevice;
    // 图标名两套：触摸设备用 icons.js 的，Mac 用 mac-chrome.js 的
    const row = ({ key, label, iconName, mac = iconName, count, folder, onclick }) => {
      const current = nav === key;
      const button = el(
        "button",
        {
          class: `lib-nav${current ? " current" : ""}`,
          type: "button",
          "aria-current": current ? "page" : "false",
          "data-nav": key,
          onclick,
        },
        [
          el("span", { class: "lib-nav-icon", html: desk ? macIcon(mac, 16) : icon(iconName, 18) }),
          el("span", { class: "lib-nav-label", text: label }),
          el("span", { class: "lib-nav-count", text: count === undefined ? "" : String(count) }),
        ]
      );
      if (folder !== undefined) {
        button.dataset.folder = folder;
        button.dataset.dropRow = "";
      }
      return button;
    };

    const top = el("div", { class: "lib-side-top pywebview-drag-region" });
    if (this.touchDevice) {
      top.append(iconButton("sidebar", "隐藏边栏", () => this.toggleSidebar()));
      top.append(el("h1", { class: "lib-side-title", text: "白板" }));
    } else {
      const back = this.libBack();
      if (back) top.append(back);
    }

    const list = el("div", { class: "lib-nav-list" }, [
      row({ key: "recent", label: "最近", iconName: "clock", onclick: () => this.setNav("recent") }),
      row({ key: "all", label: "全部白板", iconName: "boards", count: live.length, folder: "", onclick: () => this.setNav("all") }),
    ]);

    // Mac：标题右边一个加号。触摸设备：新建是列表最后的一整行，一个文件夹都没有时不要标题
    const names = this.folderNames();
    if (desk || names.length) {
      list.append(
        el("div", { class: "lib-side-head" }, [
          el("h2", { text: "文件夹" }),
          desk ? barButton("plus", "新建文件夹", () => this.startNewFolder(), { cls: "lib-side-add", key: "⇧⌘N", size: 14 }) : null,
        ])
      );
    }
    for (const name of names) {
      if (this.folderEdit && this.folderEdit.name === name && !this.folderEdit.draft) {
        list.append(this.folderEditRow(name));
        continue;
      }
      const count = live.filter((board) => board.folder === name).length;
      const button = row({
        key: `folder:${name}`,
        label: name,
        iconName: "folder",
        count,
        folder: name,
        onclick: () => this.setNav(`folder:${name}`),
      });
      button.addEventListener("contextmenu", (event) => {
        event.preventDefault();
        this.folderMenu(name, { x: event.clientX, y: event.clientY });
      });
      button.addEventListener("dblclick", () => this.editFolder(name));
      this.longPress(button, (at) => this.folderMenu(name, at));
      list.append(button);
    }
    // 起名就在「新建文件夹」那一行
    const draft = this.folderEdit && this.folderEdit.draft ? this.folderEditRow(null) : null;
    const last = desk ? draft : this.may("manage") ? draft || this.newFolderRow() : null;
    if (last) {
      last.classList.toggle("lib-folder-first", !desk && !names.length);
      list.append(last);
    }

    if (this.apps && this.apps.length && this.may("manage")) {
      list.append(el("div", { class: "lib-side-head" }, [el("h2", { text: "应用" })]));
      for (const name of this.apps) {
        list.append(row({ key: `app:${name}`, label: name, iconName: "tablet", mac: "ipad", onclick: () => this.setNav(`app:${name}`) }));
      }
    }

    list.append(el("div", { class: "lib-side-spacer" }));
    const trash = row({
      key: "trash",
      label: "回收站",
      iconName: "trash",
      count: this.trashedBoards().length || undefined,
      onclick: () => this.setNav("trash"),
    });
    trash.dataset.folder = TRASH_TARGET;
    trash.dataset.dropRow = "";
    list.append(trash);
    // 整个应用的设置：连接其他设备、权限、存储位置（白板设置面板里是这块白板的快捷入口）
    list.append(row({ key: "settings", label: "设置", iconName: "settings", mac: "sliders", onclick: () => this.setNav("settings") }));

    return el("nav", { class: "lib-side", "aria-label": "白板库" }, [top, list]);
  },

  /** 触摸设备上文件夹列表的最后一行。不带 data-folder：拖着白板经过时它不是落点。 */
  newFolderRow() {
    return el(
      "button",
      {
        class: "lib-nav lib-new-folder",
        type: "button",
        title: "新建文件夹",
        "aria-label": "新建文件夹",
        onclick: () => this.startNewFolder(),
      },
      [
        el("span", { class: "lib-nav-icon", html: icon("folderAdd", 18) }),
        el("span", { class: "lib-nav-label", text: "新建文件夹" }),
      ]
    );
  },

  /** 边栏里正在起名或改名的那一行。``name`` 为空表示新建。 */
  folderEditRow(name) {
    const edit = this.folderEdit;
    const fallback = name || edit.value || this.freeFolderName();
    if (edit.value === undefined) edit.value = fallback;
    const input = el("input", {
      class: "lib-nav-edit",
      type: "text",
      value: edit.value,
      "aria-label": "文件夹名称",
      spellcheck: "false",
      maxlength: "64",
      "data-focus-key": "folder-edit",
      oninput: () => {
        edit.value = input.value;
      },
      onkeydown: (event) => {
        if (isComposing(event)) return; // 输入法选词的回车不是「改完了」
        if (event.key === "Enter") {
          event.preventDefault();
          if (commit({ keepEditing: true })) input.blur();
        } else if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          if (name) {
            this.folderEdit = null;
            this.renderBoards({ opening: false });
          } else {
            input.value = fallback;
            commit();
          }
        }
      },
      onblur: () => commit(),
    });
    const commit = ({ keepEditing = false } = {}) => {
      if (this.rerendering || this.folderEdit !== edit) return true;
      const next = input.value.trim() || fallback;
      if (next !== name && this.folders.includes(next)) {
        this.message("已存在同名文件夹", "close", 4000);
        if (keepEditing) {
          input.select();
          return false;
        }
        this.folderEdit = null;
        this.renderBoards({ opening: false });
        return true;
      }
      this.folderEdit = null;
      input.readOnly = true; // 等服务端广播新名单后，这一行会换成正式的文件夹
      if (!name) this.actions.onNewFolder(next);
      else if (next !== name) {
        if (this.libNav === `folder:${name}`) this.libNav = `folder:${next}`;
        this.actions.onRenameFolder(name, next);
      } else this.renderBoards({ opening: false });
      return true;
    };
    edit.commit = commit;
    setTimeout(() => {
      if (!input.isConnected || document.activeElement === input) return;
      input.focus();
      input.select();
    }, 0);
    return el("div", { class: "lib-nav editing" }, [
      el("span", { class: "lib-nav-icon", html: this.touchDevice ? icon("folder", 18) : macIcon("folder", 16) }),
      input,
    ]);
  },

  /**
   * 触摸设备：正在起名的那一行要看得见。屏幕键盘弹出来时窗口不变，只有可见区域（visualViewport）变矮，
   * 键盘盖住边栏下面多高，列表底下就垫多高，再滚到这一行整个露出来；键盘收起后垫的那一截跟着去掉。
   */
  keepFolderEditVisible() {
    const list = this.libSide && this.libSide.querySelector(".lib-nav-list");
    if (!list || !this.touchDevice) return;
    const row = list.querySelector(".lib-nav.editing");
    const view = window.visualViewport;
    const box = list.getBoundingClientRect();
    const covered = row && view ? Math.max(0, box.bottom - (view.offsetTop + view.height)) : 0;
    list.style.paddingBottom = covered ? `${covered}px` : "";
    if (!row) return;
    const at = row.getBoundingClientRect();
    const below = at.bottom - (box.bottom - covered);
    if (below > 0) list.scrollTop += below;
    else if (at.top < box.top) list.scrollTop -= box.top - at.top;
  },

  /** 键盘弹出、收起时跟着调（见 keepFolderEditVisible）。白板库关掉时在 closeGallery 里去掉。 */
  watchKeyboard() {
    if (!this.touchDevice || this._keyboardWatch || !window.visualViewport) return;
    this._keyboardWatch = () => this.keepFolderEditVisible();
    window.visualViewport.addEventListener("resize", this._keyboardWatch);
  },

  /** 新建文件夹：边栏最后多一行，名字直接进入编辑、全选默认名，和访达一样。触摸设备上就在「新建文件夹」那一行。 */
  startNewFolder() {
    closeMenu();
    this.folderEdit = { draft: true, value: this.freeFolderName() };
    this.renderBoards({ opening: false });
    // iPad 要在点按的那一刻同步聚焦，才会弹出键盘
    const input = this.gallery && this.gallery.querySelector('[data-focus-key="folder-edit"]');
    if (input) {
      input.focus();
      input.select();
    }
  },

  editFolder(name) {
    closeMenu();
    this.folderEdit = { name };
    this.renderBoards({ opening: false });
    const input = this.gallery && this.gallery.querySelector('[data-focus-key="folder-edit"]');
    if (input) {
      input.focus();
      input.select();
    }
  },

  folderMenu(name, at) {
    showMenu(
      [
        { label: "重命名", onSelect: () => this.editFolder(name) },
        { label: "在此新建白板", onSelect: () => this.openNewBoard(null, name) },
        "-",
        {
          label: "删除文件夹",
          danger: !this.touchDevice,
          onSelect: () =>
            this.confirm("trash", "删除这个文件夹", () => this.actions.onDeleteFolder(name), {
              verb: "删除",
              note: "其中的白板将保留在全部白板中",
            }),
        },
      ],
      at,
      { root: this.root, label: name }
    );
  },

  // ------------------------------------------------------------ 主区域

  renderMain({ keepHead = false } = {}) {
    const main = this.libMain;
    if (!main) return;
    const nav = this.libNav || "recent";
    if (nav.startsWith("app:")) {
      this.renderAppMain(nav.slice(4));
      return;
    }
    if (nav === "settings") {
      this.renderSettingsMain();
      return;
    }
    const content = this.libraryContent();
    if (!keepHead || !this.libHead) {
      main.textContent = "";
      this.libHead = this.renderHead(content);
      this.libScroll = el("div", { class: "lib-scroll" });
      this.libScroll.addEventListener("click", (event) => {
        if (event.target.closest(".board-item, .lib-row")) return;
        this.clearSelection();
      });
      this.libScroll.addEventListener("contextmenu", (event) => {
        if (event.target.closest(".board-item, .lib-row")) return;
        event.preventDefault();
        this.clearSelection();
        this.backgroundMenu({ x: event.clientX, y: event.clientY });
      });
      main.append(this.libHead, this.libScroll);
    } else {
      this.updateHead(content);
    }
    this.fillContent(content);
  },

  /**
   * 返回按钮，触摸设备上在顶栏最左边，Mac 上在边栏顶上红绿灯旁边：写着正在编辑的那块白板的名字（别的设备换了白板，列表广播过来
   * 重画时跟着换），点一下关掉白板库回到它，和 Esc 一样。那块白板进了回收站就不显示。
   */
  libBack() {
    const current = this.boards.find((board) => board.id === this.currentBoardId);
    if (!current || current.trashed) return null;
    const name = boardLabel(current);
    if (!this.touchDevice) {
      const back = barButton("back", `返回 ${name}`, () => this.openBoard(current.id), { cls: "lib-back", label: name, size: 16 });
      back.lastChild.classList.add("lib-back-label");
      return back;
    }
    return el(
      "button",
      {
        class: "lib-back",
        type: "button",
        title: `返回 ${name}`,
        "aria-label": `返回 ${name}`,
        onclick: () => this.openBoard(current.id),
      },
      [el("span", { class: "lib-back-icon", html: icon("back", 20) }), el("span", { class: "lib-back-label", text: name })]
    );
  },

  renderHead(content) {
    const search = el("input", {
      class: "board-search",
      type: "search",
      placeholder: "搜索",
      "aria-label": "搜索白板",
      value: this.boardQuery || "",
      spellcheck: "false",
      "data-focus-key": "search",
      oninput: () => {
        this.boardQuery = search.value;
        this.fillBoardGrid();
      },
      onkeydown: (event) => {
        if (isComposing(event)) return; // 输入法组字时的 Esc 是取消组字
        if (event.key !== "Escape" || !(search.value || this.finding)) return;
        event.stopPropagation(); // 别让 Esc 顺手把整个界面关掉
        if (!search.value) {
          this.stopFind();
          return;
        }
        search.value = this.boardQuery = "";
        this.fillBoardGrid();
      },
    });
    this.libTitle = el("h1", { class: "lib-title", text: content.title });
    this.libNote = el("span", { class: "lib-note" });
    const heading = el("div", { class: "lib-heading" }, [this.libTitle, this.libNote]);
    this.libAction = el("div", { class: "lib-action" });
    if (this.touchDevice) {
      const head = this.touchHead(heading, this.touchControls(search));
      this.updateHead(content);
      return head;
    }
    const head = el("header", { class: "lib-head pywebview-drag-region" }, [heading]);
    this.fillDeskHead(head, search);
    this.updateHead(content);
    return head;
  },

  /**
   * 触摸设备的顶上（docs/backlog/018-library-back.md）：一行控件，左边是边栏和返回，右边是 ``controls``；大标题在
   * 下一行，左边和卡片对齐。
   */
  touchHead(heading, controls = []) {
    const side = iconButton("sidebar", "显示边栏", () => this.toggleSidebar(), "lib-show-side");
    return el("header", { class: "lib-head" }, [
      el("div", { class: "lib-bar" }, [side, this.libBack(), el("span", { class: "spacer" }), ...controls]),
      heading,
    ]);
  },

  /**
   * 右边几样：搜索框、显示方式和排序的菜单、新建（回收站里是清空，见 updateHead）。右边这一块窄的时候
   * （watchWidth）搜索收成图标，点开占满这一行，旁边是取消；新建只剩加号。
   */
  touchControls(search) {
    const box = el("label", { class: "search-box" }, [el("span", { class: "search-icon", html: icon("search", 15) }), search]);
    const find = el("button", {
      class: "lib-round lib-find",
      type: "button",
      "aria-label": "搜索白板",
      html: icon("search", 17),
      onclick: () => this.startFind(),
    });
    const cancel = el("button", { class: "lib-cancel", type: "button", text: "取消", onclick: () => this.stopFind() });
    this.libViewButton = el("button", {
      class: "lib-round lib-view",
      type: "button",
      "aria-haspopup": "menu",
      onclick: (event) => this.viewMenu(event.currentTarget),
    });
    return [box, cancel, find, this.libViewButton, this.libAction];
  },

  /** 打字搜索。窄的时候先把输入框展开；在点按里同步聚焦，iPadOS 才弹出键盘。 */
  startFind() {
    this.finding = this.tight;
    this.syncWidth();
    const search = this.gallery.querySelector(".board-search");
    if (search) search.focus();
  },

  /** 不搜了：字清掉，输入框收回去。 */
  stopFind() {
    this.finding = false;
    this.syncWidth();
    const search = this.gallery.querySelector(".board-search");
    search.blur();
    search.value = this.boardQuery = "";
    this.fillBoardGrid();
  },

  syncWidth() {
    this.gallery.toggleAttribute("data-tight", !!this.tight);
    this.gallery.toggleAttribute("data-find", !!this.finding);
  },

  /**
   * 触摸设备按右边这一块现在的宽度排顶上那一行：边栏开合、转屏、分屏都会变，iPadOS 15 没有容器查询。
   * 搜着的时候变窄了，输入框留着，不然看不出为什么只剩几块。
   */
  watchWidth() {
    if (!this.touchDevice) return;
    const { gallery, libMain } = this;
    const measure = () => {
      if (gallery !== this.gallery) return;
      const tight = libMain.clientWidth < TIGHT_WIDTH;
      if (tight === this.tight) return;
      const search = gallery.querySelector(".board-search");
      this.tight = tight;
      this.finding = tight && !!search && (!!search.value || search === document.activeElement);
      this.syncWidth();
    };
    if (this._widthWatch) this._widthWatch.disconnect();
    this._widthWatch = new ResizeObserver(measure);
    this._widthWatch.observe(libMain);
    measure();
    this.syncWidth(); // 广播来了整个重画，宽度没变也要给新的这份写上
  },

  /** Mac 顶上那一条的右半边：显示方式、排序、搜索、新建，都是和白板顶栏一样的按钮。 */
  fillDeskHead(head, search) {
    this.libViewSeg = el("div", { class: "lib-seg", role: "radiogroup", "aria-label": "显示方式" });
    for (const [key, iconName, tip] of [
      ["grid", "boards", "以图标显示"],
      ["list", "list", "以列表显示"],
    ]) {
      this.libViewSeg.append(
        el("button", {
          type: "button",
          role: "radio",
          "aria-label": tip,
          "data-tip": tip,
          "aria-checked": String(this.libView === key),
          "data-view": key,
          html: macIcon(iconName, 18),
          onclick: () => this.setLibView(key),
        })
      );
    }
    const sortLabel = (SORTS.find((sort) => sort.key === this.libSort) || SORTS[0]).label;
    this.libSortButton = barButton("sort", `排序方式 ${sortLabel}`, (event) => this.sortMenu(event.currentTarget), {
      cls: "lib-sort",
      size: 18,
    });
    this.libSortButton.setAttribute("aria-haspopup", "menu");
    const box = el("label", { class: "search-box" }, [
      el("span", { class: "search-icon", html: macIcon("search", 15) }),
      search,
    ]);
    head.append(this.libViewSeg, this.libSortButton, box, this.libAction);
  },

  /** 搜索时标题和右上角的按钮跟着变，但不重建输入框。 */
  updateHead(content) {
    if (this.libTitle) this.libTitle.textContent = content.title;
    this.updateSelectionNote();
    const trash = !!content.trash;
    const action = this.libAction;
    if (!action) return;
    if (!this.touchDevice) {
      const searching = !!(this.boardQuery || "").trim();
      this.libSortButton.hidden = !this.canSort() || searching;
      // 回收站里没有新建；清空回收站在内容顶上那一条里（fillContent）
      action.hidden = trash;
      if (!action.firstChild) {
        const create = barButton("plus", "新建白板", () => this.toggleNewBoard(create), {
          cls: "lib-new",
          key: "⌘N",
          label: "新建白板",
          size: 18,
        });
        create.setAttribute("aria-haspopup", "dialog");
        action.append(create);
      }
      return;
    }
    this.updateViewButton();
    action.textContent = "";
    if (trash) {
      const empty = this.emptyTrashButton("lib-btn lib-empty");
      empty.setAttribute("aria-label", "清空回收站");
      empty.replaceChildren(el("span", { class: "lib-empty-icon", html: icon("trash", 18) }), el("span", { text: "清空回收站" }));
      empty.disabled = !this.trashedBoards().length;
      action.append(empty);
      return;
    }
    action.append(
      el("button", {
        class: "lib-btn primary lib-new",
        type: "button",
        "aria-label": "新建白板",
        "aria-haspopup": "dialog",
        html: icon("add", 15),
        onclick: (event) => {
          event.stopPropagation();
          this.openNewBoard(event.currentTarget, this.viewFolder());
        },
      }, [el("span", { text: "新建白板" })])
    );
  },

  emptyTrashButton(cls) {
    return el("button", {
      class: cls,
      type: "button",
      text: "清空回收站",
      onclick: () =>
        this.confirm("trash", "清空回收站", () => this.actions.onEmptyTrash(), {
          verb: "清空",
          note: "回收站中的白板将永久删除",
        }),
    });
  },

  updateSelectionNote() {
    if (!this.libNote) return;
    const count = this.selected ? this.selected.size : 0;
    this.libNote.textContent = count > 1 ? `已选择 ${count} 项` : "";
  },

  setLibView(view) {
    this.libView = view;
    remember(VIEW_KEY, view);
    for (const button of this.libViewSeg ? this.libViewSeg.children : []) {
      button.setAttribute("aria-checked", String(button.dataset.view === view));
    }
    this.fillBoardGrid();
  },

  /** 最近按时间分组，回收站按删除时间排，用不着排序；在回收站里搜到的是全部白板，又用得着。 */
  canSort() {
    const nav = this.libNav || "recent";
    return nav === "trash" ? !!(this.boardQuery || "").trim() : nav !== "recent";
  },

  sortItems() {
    return SORTS.map((sort) => ({
      label: sort.label,
      radio: this.touchDevice,
      checked: this.libSort === sort.key,
      onSelect: () => {
        this.libSort = sort.key;
        remember(SORT_KEY, sort.key);
        this.renderBoards({ opening: false });
      },
    }));
  },

  sortMenu(anchor) {
    showMenu(this.sortItems(), anchor, { root: this.root, label: "排序方式", align: "right", toggle: true });
  },

  /** 触摸设备：显示方式和排序合在一个按钮里，图标是现在的显示方式。 */
  viewMenu(anchor) {
    const views = VIEWS.map((view) => ({
      label: view.label,
      radio: true,
      checked: this.libView === view.key,
      onSelect: () => this.setLibView(view.key),
    }));
    const items = this.canSort() ? [...views, "-", ...this.sortItems()] : views;
    showMenu(items, anchor, { root: this.root, label: "显示方式", align: "right", toggle: true });
  },

  updateViewButton() {
    const view = VIEWS.find((one) => one.key === this.libView) || VIEWS[0];
    const sort = SORTS.find((one) => one.key === this.libSort) || SORTS[0];
    const says = this.canSort() ? [`显示方式 ${view.label}`, `排序方式 ${sort.label}`] : [`显示方式 ${view.label}`];
    this.libViewButton.setAttribute("aria-label", says.join(", "));
    this.libViewButton.innerHTML = icon(view.icon, 18) + icon("chevronDown", 12);
  },

  fillContent(content) {
    const scroll = this.libScroll;
    scroll.textContent = "";
    const boards = content.sections.flatMap((section) => section.boards);
    if (content.trash) {
      const hint = el("p", { class: "lib-hint", text: "白板会在 30 天后永久删除" });
      if (this.touchDevice) scroll.append(hint);
      else if (boards.length) scroll.append(el("div", { class: "lib-trash-note" }, [hint, this.emptyTrashButton("lib-btn small")]));
    }
    if (!boards.length) {
      const empty = el("div", { class: "gallery-empty" }, [el("p", { text: content.empty })]);
      if (content.create && !(this.boardQuery || "").trim()) {
        empty.append(
          el("button", {
            class: this.touchDevice ? "lib-btn primary" : "lib-btn",
            type: "button",
            text: "新建白板",
            onclick: (event) => {
              event.stopPropagation();
              if (!this.touchDevice) {
                this.toggleNewBoard(event.currentTarget);
                return;
              }
              this.openNewBoard(event.currentTarget, this.viewFolder());
            },
          })
        );
      }
      scroll.append(empty);
      return;
    }
    if (this.libView === "list") {
      scroll.append(this.boardTable(content));
      return;
    }
    for (const section of content.sections) {
      if (!section.boards.length) continue;
      const block = el("section", { class: "lib-section" });
      if (section.label) block.append(el("h2", { class: "lib-section-title", text: section.label }));
      const grid = el("div", { class: "gallery-grid" });
      if (!this.touchDevice) {
        grid.setAttribute("role", "listbox");
        grid.setAttribute("aria-multiselectable", "true");
        grid.setAttribute("aria-label", section.label || content.title);
      }
      for (const board of section.boards) grid.append(this.boardItem(board, grid, content));
      block.append(grid);
      scroll.append(block);
    }
  },

  // ------------------------------------------------------------ 一块白板

  /** 连不上 Mac、这台上又没存着内容的白板打不开（``within`` 见 away.js）。 */
  outOfReach(id) {
    return !!this.within && !this.within.has(id) && id !== this.currentBoardId;
  },

  /** 标成打不开的样子；点了还是有回应（openBoard 说明要连接 Mac）。 */
  markReach(node, id) {
    if (this.outOfReach(id)) node.setAttribute("aria-disabled", "true");
    return node;
  },

  boardItem(board, grid, content) {
    const selected = this.selected && this.selected.has(board.id);
    const card = el("div", {
      class: `board-card${selected ? " selected" : ""}${board.id === this.currentBoardId ? " active" : ""}`,
      style: { backgroundImage: `url(/api/thumb/${board.id}?v=${Math.floor(board.updated || 0)})` },
    });
    const item = el("div", { class: "board-item", "data-board": board.id }, [
      card,
      el("div", { class: "board-meta" }, [this.boardNameNode(board), this.boardSub(board, content)]),
    ]);
    if (!this.touchDevice) {
      if (board.kind === "doc") card.classList.add("doc");
      this.makeOption(item, board, selected, "option");
    }
    this.bindBoardPointer(item, card, board, grid, content);
    return this.markReach(item, board.id);
  },

  /** Mac：一块白板能用 Tab 走到（按 Enter 打开，见 bindLibraryKeys），读屏知道它选没选中。 */
  makeOption(node, board, selected, role) {
    node.classList.toggle("selected", !!selected);
    node.setAttribute("role", role);
    node.setAttribute("tabindex", "0");
    node.setAttribute("aria-selected", String(!!selected));
    node.dataset.focusKey = `board:${board.id}`;
  },

  boardSub(board, content) {
    const kind = kindIcon(board);
    const when = content && content.trash ? board.trashed : board.updated;
    if (!this.touchDevice) {
      // 时间和名字左边对齐，种类的小图标淡淡地跟在后面
      return el("div", { class: "board-sub" }, [
        el("span", { class: "board-date", text: boardDate(when || 0), "data-tip": new Date((when || 0) * 1000).toLocaleString("zh-CN") }),
        el("span", { class: "board-kind", role: "img", "aria-label": KIND_TITLES[kind], "data-tip": KIND_TITLES[kind], html: macIcon(kind, 12) }),
      ]);
    }
    return el("div", { class: "board-sub" }, [
      el("span", {
        class: "board-kind",
        title: KIND_TITLES[kind],
        "aria-label": KIND_TITLES[kind],
        html: icon(kind, 14),
      }),
      el("span", {
        class: "board-date",
        text: boardDate(when || 0),
        title: new Date((when || 0) * 1000).toLocaleString("zh-CN"),
      }),
    ]);
  },

  /** 名字：平时是文字，改名时换成输入框。 */
  boardNameNode(board) {
    if (this.renaming !== board.id) {
      const label = boardLabel(board);
      const tip = this.touchDevice ? { title: label } : { "data-tip": label, "data-tip-cut": "" };
      return el("div", { class: "board-name", text: label, ...tip });
    }
    const input = el("input", {
      class: "board-name editing",
      type: "text",
      // 打字途中名单变了会重建这一格：接着用已经打的字
      value: this.renameText ?? (board.name || ""),
      placeholder: boardLabel(board),
      "aria-label": "白板名称",
      spellcheck: "false",
      maxlength: "64",
      "data-focus-key": `name:${board.id}`,
      onclick: (event) => event.stopPropagation(),
      ondblclick: (event) => event.stopPropagation(),
      oninput: () => {
        this.renameText = input.value;
      },
      onkeydown: (event) => {
        if (isComposing(event)) return; // 输入法选词的回车不是「改完了」
        if (event.key === "Enter") {
          event.preventDefault();
          input.blur();
        } else if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          input.value = board.name || "";
          input.blur();
        }
      },
      onblur: () => {
        if (this.rerendering || this.renaming !== board.id) return;
        this.renaming = null;
        const next = input.value.trim();
        if (next !== (board.name || "")) this.actions.onRenameBoard(board.id, next);
        this.fillBoardGrid();
      },
    });
    setTimeout(() => {
      if (!input.isConnected || document.activeElement === input) return;
      input.focus();
      input.select();
    }, 0);
    return input;
  },

  startRename(board) {
    closeMenu();
    this.renaming = board.id;
    this.renameText = null;
    this.fillBoardGrid();
    const input = this.gallery && this.gallery.querySelector(`[data-focus-key="name:${CSS.escape(board.id)}"]`);
    if (input) {
      input.focus();
      input.select();
    }
  },

  /**
   * 卡片（或列表里的一行）上的手势：点、双击、右键、拖。触摸设备上点一下就打开，
   * 长按由 dragsort 判断：拎起来不挪就是菜单。
   */
  bindBoardPointer(item, handle, board, grid, content) {
    const trash = !!(content && content.trash);
    // 只有手动排列、没在搜索时，拖卡片才是调顺序；别的时候只能拖进文件夹或回收站
    const reorder =
      this.libSort === "manual" && !trash && (this.libNav || "recent") !== "recent" && !(this.boardQuery || "").trim();
    item.addEventListener("click", (event) => {
      if (event.target.closest("input")) return;
      if (this.touchDevice && !trash) {
        this.openBoard(board.id);
        return;
      }
      this.pick(board.id, event.metaKey || event.ctrlKey);
    });
    item.addEventListener("dblclick", (event) => {
      if (event.target.closest("input") || trash) return;
      this.openBoard(board.id);
    });
    item.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      if (!this.selected.has(board.id)) this.pick(board.id, false);
      this.boardMenu(board, { x: event.clientX, y: event.clientY }, trash);
    });
    handle.addEventListener("pointerdown", (event) => {
      if (event.target.closest("input")) return;
      startCardDrag(event, {
        card: handle,
        item,
        id: board.id,
        grid,
        gallery: this.libScroll,
        root: this.root,
        reorder,
        folderOf: (id) => {
          const one = this.boards.find((entry) => entry.id === id);
          if (one && one.trashed) return TRASH_TARGET;
          return (one && one.folder) || "";
        },
        onFile: (id, folder) => this.dropBoards(id, folder),
        onReorder: (ids) => this.actions.onReorderBoards(ids),
        onRefresh: () => this.fillBoardGrid(),
        onStill: () => {
          const box = handle.getBoundingClientRect();
          this.boardMenu(board, { x: box.left + 12, y: box.bottom + 8 }, trash);
        },
      });
    });
  },

  /** 选中一块。``add`` 为真时是 ⌘ 单击：加进来或者去掉。 */
  pick(id, add) {
    if (!this.selected) this.selected = new Set();
    if (add) {
      if (this.selected.has(id)) this.selected.delete(id);
      else this.selected.add(id);
    } else {
      this.selected = new Set([id]);
    }
    this.syncSelection();
  },

  clearSelection() {
    if (!this.selected || !this.selected.size) return;
    this.selected = new Set();
    this.syncSelection();
  },

  /** 只改选中的样子，不重建（双击的第二下要落在同一个元素上）。 */
  syncSelection() {
    if (!this.gallery) return;
    for (const node of this.gallery.querySelectorAll("[data-board]")) {
      const on = this.selected.has(node.dataset.board);
      node.classList.toggle("selected", on);
      if (!this.touchDevice) node.setAttribute("aria-selected", String(on));
      const card = node.querySelector(".board-card");
      if (card) card.classList.toggle("selected", on);
    }
    this.updateSelectionNote();
  },

  /** 菜单和拖动作用在哪几块：点的这块在选中里就是整个选中，否则只有它。 */
  targetsOf(board) {
    if (this.selected && this.selected.has(board.id) && this.selected.size > 1) return [...this.selected];
    return [board.id];
  },

  /**
   * 打开一块白板。白板库一直开着，等点的那块到了（setMeta 里的 boardArrived）再关：先关的话，
   * 切过去之前看到的是上一块白板，像是打开错了。
   */
  openBoard(id) {
    closeMenu();
    if (this.outOfReach(id)) {
      this.message(["无法打开这块白板", "连接 Mac 后才能打开"], "connect", 4000);
      return;
    }
    const current = this.meta && this.meta.id;
    if (!this.gallery || id === current) {
      this.closeGallery();
      this.actions.onSelectBoard(id);
      return;
    }
    this.opening = id;
    clearTimeout(this.openingTimer);
    this.openingTimer = setTimeout(() => {
      if (this.opening !== id) return;
      this.opening = null;
      reportError("ui-boards.openBoard 等不到切换", { board: id, waited: OPEN_TIMEOUT_MS });
      this.message("无法打开这块白板", "close", 4000);
    }, OPEN_TIMEOUT_MS);
    this.actions.onSelectBoard(id);
  },

  /** 换了白板：正在打开的就是这块的话，关掉白板库。 */
  boardArrived(id) {
    if (!this.opening || this.opening !== id) return;
    this.opening = null;
    clearTimeout(this.openingTimer);
    this.closeGallery();
  },

  boardMenu(board, at, trash) {
    const ids = this.targetsOf(board);
    if (trash) {
      showMenu(
        [
          { label: "恢复", onSelect: () => ids.forEach((id) => this.actions.onRestoreBoard(id)) },
          "-",
          {
            label: "永久删除",
            danger: true,
            onSelect: () =>
              this.confirm("trash", ids.length > 1 ? `永久删除 ${ids.length} 块白板` : "永久删除这块白板", () =>
                ids.forEach((id) => this.actions.onPurgeBoard(id)), { verb: "删除" }),
          },
        ],
        at,
        { root: this.root, label: boardLabel(board) }
      );
      return;
    }
    if (!this.touchDevice) {
      showMenu(this.deskBoardMenu(board, ids), at, { root: this.root, label: boardLabel(board) });
      return;
    }
    const single = ids.length === 1;
    const folders = this.folderNames();
    const current = board.folder || "";
    const moveTo = (folder) => ids.forEach((id) => this.actions.onMoveBoard(id, folder));
    const submenu = [];
    if (current || !single) submenu.push({ label: "不放在文件夹中", onSelect: () => moveTo("") });
    for (const name of folders) {
      submenu.push({ label: name, checked: single ? name === current : undefined, disabled: single && name === current, onSelect: () => moveTo(name) });
    }
    if (submenu.length) submenu.push("-");
    submenu.push({ label: "新建文件夹", onSelect: () => this.moveToNewFolder(ids) });
    const items = [];
    if (single) items.push({ label: "打开", onSelect: () => this.openBoard(board.id) }, "-");
    if (single) items.push({ label: "重命名", onSelect: () => this.startRename(board) });
    items.push({ label: "移到文件夹", submenu });
    if (single) {
      items.push({ label: "复制", onSelect: () => this.actions.onDuplicateBoard(board.id) });
      if (this.may("export")) {
        items.push({
          label: "导出…",
          onSelect: () => {
            this.closeGallery();
            this.actions.onExportBoard(board.id);
          },
        });
      }
    }
    items.push("-", { label: "移到回收站", onSelect: () => this.trashBoards(ids) });
    showMenu(items, at, { root: this.root, label: boardLabel(board) });
  },

  /** 新建一个文件夹把这几块放进去，边栏里它的名字直接进入编辑。 */
  moveToNewFolder(ids) {
    const name = this.freeFolderName();
    this.pendingFolderEdit = name;
    ids.forEach((id) => this.actions.onMoveBoard(id, name));
  },

  /** Mac 的右键菜单（原型的 boardMenu）：文件夹直接列在里面，现在的那个打勾；选了几块时只有移动和回收站。 */
  deskBoardMenu(board, ids) {
    const single = ids.length === 1;
    const names = this.folderNames();
    const current = single ? board.folder || "" : null;
    const moveTo = (folder) => ids.forEach((id) => this.actions.onMoveBoard(id, folder));
    const folders = names.map((name) => ({ label: name, checked: current === name, onSelect: () => moveTo(name) }));
    if (names.length) folders.push({ label: "不放在文件夹中", checked: current === "", onSelect: () => moveTo("") });
    folders.push({ label: "新建文件夹", onSelect: () => this.moveToNewFolder(ids) });
    const items = [];
    if (single) {
      items.push(
        { label: "打开", onSelect: () => this.openBoard(board.id) },
        { label: "重命名", onSelect: () => this.startRename(board) },
        { label: "复制", onSelect: () => this.actions.onDuplicateBoard(board.id) }
      );
      if (this.may("export")) {
        items.push({
          label: "导出…",
          onSelect: () => {
            this.closeGallery();
            this.actions.onExportBoard(board.id);
          },
        });
      }
      items.push("-");
    }
    if (names.length > MENU_FOLDERS) items.push({ label: "移到文件夹", submenu: folders });
    else items.push({ caption: "移到文件夹" }, ...folders);
    items.push("-", { label: "移到回收站", danger: true, onSelect: () => this.trashBoards(ids) });
    return items;
  },

  trashBoards(ids) {
    closeMenu();
    for (const id of ids) this.actions.onDeleteBoard(id);
    if (this.selected) for (const id of ids) this.selected.delete(id);
  },

  /** 卡片拖到了边栏上：文件夹、全部白板（拿出文件夹）或者回收站。 */
  dropBoards(id, folder) {
    const one = this.boards.find((entry) => entry.id === id);
    const ids = one ? this.targetsOf(one) : [id];
    if (folder === TRASH_TARGET) {
      this.trashBoards(ids);
      return;
    }
    for (const each of ids) {
      const entry = this.boards.find((board) => board.id === each);
      if (entry && entry.trashed) this.actions.onRestoreBoard(each);
      this.actions.onMoveBoard(each, folder);
    }
  },

  backgroundMenu(at) {
    const items = [];
    if (this.libNav !== "trash") {
      items.push(
        { label: "新建白板", shortcut: "⌘N", onSelect: () => this.openNewBoard(null, this.viewFolder()) },
        { label: "新建文件夹", shortcut: "⇧⌘N", onSelect: () => this.startNewFolder() },
        "-",
        { label: "导入 PDF 或图片…", shortcut: "⌘I", onSelect: () => this.pickDoc(this.viewFolder()) },
        "-"
      );
    }
    items.push(
      { label: "以图标显示", checked: this.libView === "grid", onSelect: () => this.setLibView("grid") },
      { label: "以列表显示", checked: this.libView === "list", onSelect: () => this.setLibView("list") }
    );
    showMenu(items, at, { root: this.root, label: "白板库" });
  },

  /** Mac 的列表：名称、修改时间、文件夹、种类四列，一行 30，隔一行一道淡灰。 */
  deskTable(content) {
    const table = el("div", { class: "lib-table", role: "grid", "aria-label": content.title, "aria-multiselectable": "true" }, [
      el(
        "div",
        { class: "lib-row head", role: "row" },
        ["名称", content.trash ? "删除时间" : "修改时间", "文件夹", "种类"].map((text) => el("span", { role: "columnheader", text }))
      ),
    ]);
    const cell = (text) => el("span", { class: "lib-cell", role: "gridcell", text });
    for (const section of content.sections) {
      if (!section.boards.length) continue;
      const group = el("div", { class: "lib-rows", role: "rowgroup", "aria-label": section.label || null });
      // 小标题在这一组的外面：里面只有白板，隔行的底色从每组第一行数起
      if (section.label) table.append(el("div", { class: "lib-row-group", role: "presentation", text: section.label }));
      for (const board of section.boards) {
        const thumb = el("span", {
          class: `board-card mini${board.kind === "doc" ? " doc" : ""}`,
          style: { backgroundImage: `url(/api/thumb/${board.id}?v=${Math.floor(board.updated || 0)})` },
        });
        const when = content.trash ? board.trashed : board.updated;
        const row = el("div", { class: "lib-row board-item", "data-board": board.id }, [
          el("span", { class: "lib-cell-name", role: "gridcell" }, [thumb, this.boardNameNode(board)]),
          cell(boardDate(when || 0)),
          cell(board.folder || ""),
          cell(KIND_NAMES[board.kind] || KIND_NAMES.board),
        ]);
        this.makeOption(row, board, this.selected && this.selected.has(board.id), "row");
        this.bindBoardPointer(row, thumb, board, group, content);
        group.append(this.markReach(row, board.id));
      }
      table.append(group);
    }
    return table;
  },

  /** 触摸设备的列表：名称、文件夹、修改时间三列，选中、右键、拖动和卡片一样。 */
  boardTable(content) {
    if (!this.touchDevice) return this.deskTable(content);
    const table = el("div", { class: "lib-table", role: "table", "aria-label": content.title });
    table.append(
      el("div", { class: "lib-row head", role: "row" }, [
        el("span", { role: "columnheader", text: "名称" }),
        el("span", { role: "columnheader", text: "文件夹" }),
        el("span", { role: "columnheader", text: content.trash ? "删除时间" : "修改时间" }),
      ])
    );
    for (const section of content.sections) {
      if (!section.boards.length) continue;
      const group = el("div", { class: "lib-rows", role: "rowgroup" });
      if (section.label) group.append(el("div", { class: "lib-row-group", role: "row", text: section.label }));
      for (const board of section.boards) {
        const selected = this.selected && this.selected.has(board.id);
        const thumb = el("span", {
          class: "board-card mini",
          style: { backgroundImage: `url(/api/thumb/${board.id}?v=${Math.floor(board.updated || 0)})` },
        });
        const when = content.trash ? board.trashed : board.updated;
        const row = el("div", { class: `lib-row board-item${selected ? " selected" : ""}`, role: "row", "data-board": board.id }, [
          el("span", { class: "lib-cell-name", role: "cell" }, [thumb, this.boardNameNode(board)]),
          el("span", { class: "lib-cell", role: "cell", text: board.folder || "" }),
          el("span", { class: "lib-cell", role: "cell", text: boardDate(when || 0) }),
        ]);
        this.bindBoardPointer(row, thumb, board, group, content);
        group.append(this.markReach(row, board.id));
      }
      table.append(group);
    }
    return table;
  },

  // ------------------------------------------------------------ 新建

  /** 新建白板：选向下延伸（笔记）或四向延伸（大白板）。 */
  openNewBoard(anchor, folder) {
    closeMenu();
    this.closeNewBoard();
    const pick = (kind) => {
      this.closeNewBoard();
      this.closeGallery();
      this.actions.onNewBoard(kind, folder || "");
    };
    if (!this.touchDevice) {
      this.openDeskNewBoard(anchor, folder || "", pick);
      return;
    }
    const tile = (kind, label, art) =>
      el("button", { class: "kind-tile", type: "button", onclick: () => pick(kind) }, [
        el("span", { class: "kind-art", html: art }),
        el("span", { class: "kind-label", text: label }),
      ]);
    const panel = el("div", { class: "lib-new-panel", role: "dialog", "aria-label": "新建白板" }, [
      el("h2", { text: "新建白板" }),
      el("div", { class: "kind-tiles" }, [
        tile("note", "向下延伸", NOTE_ART),
        tile("board", "四向延伸", BOARD_ART),
      ]),
      // iPad 上没有右键菜单，导入就放在这里（Mac 上空白处右键或 ⌘I 也行）
      el("button", {
        class: "link lib-import",
        type: "button",
        text: "导入 PDF 或图片…",
        onclick: () => {
          this.closeNewBoard();
          this.pickDoc(folder || "");
        },
      }),
    ]);
    panel.addEventListener("click", (event) => event.stopPropagation());
    this.root.append(panel);
    const box = anchor && anchor.isConnected ? anchor.getBoundingClientRect() : null;
    if (box) {
      panel.style.top = `${box.bottom + 8}px`;
      panel.style.left = `${Math.max(12, Math.min(box.right - panel.offsetWidth, innerWidth - panel.offsetWidth - 12))}px`;
    } else {
      panel.style.top = `${Math.max(12, (innerHeight - panel.offsetHeight) / 3)}px`;
      panel.style.left = `${(innerWidth - panel.offsetWidth) / 2}px`;
    }
    const close = () => this.closeNewBoard();
    const uncover = openOverlay({ kind: "popover", node: panel, onOutside: close, onEscape: close });
    this.newBoardPanel = { panel, uncover };
  },

  /** Mac：点按钮开，再点一下收起。 */
  toggleNewBoard(anchor) {
    if (this.newBoardPanel && this.newBoardPanel.anchor === anchor) {
      this.closeNewBoard();
      return;
    }
    this.openNewBoard(anchor, this.viewFolder());
  },

  /** 新建面板开着时整个白板库被广播重画了：按钮换成了新的那个，接着保持按下的样子。 */
  adoptNewBoard() {
    const state = this.newBoardPanel;
    if (!state || !state.anchor || state.anchor.isConnected) return;
    state.anchor = this.gallery.querySelector(".lib-new");
    if (state.anchor) state.anchor.classList.add("open");
  },

  /**
   * Mac 的新建白板：弹出面板里三行，白板、笔记、导入。挂在按钮下面 10 点，右边比按钮宽出 4 点（和顶栏的
   * 面板一样，见 placeBarPanel）；没有按钮可挂（右键菜单里选的）时在窗口中间偏上。
   */
  openDeskNewBoard(anchor, folder, pick) {
    const row = (kind, title, note, run) =>
      el("button", { class: "kind-tile", type: "button", onclick: run }, [
        el("span", { class: "kind-pic", html: macIcon(kind, 18) }),
        el("span", { class: "kind-text" }, [el("span", { text: title }), el("span", { class: "kind-note", text: note })]),
      ]);
    const panel = el("div", { class: "lib-new-panel", role: "dialog", "aria-label": "新建白板" }, [
      row("board", KIND_NAMES.board, KIND_TITLES.board, () => pick("board")),
      row("note", KIND_NAMES.note, KIND_TITLES.note, () => pick("note")),
      el("div", { class: "kind-sep", role: "separator" }),
      row("doc", "导入 PDF 或图片…", "导入为新白板", () => {
        this.closeNewBoard();
        this.pickDoc(folder);
      }),
    ]);
    this.root.append(panel);
    const box = anchor && anchor.isConnected ? anchor.getBoundingClientRect() : null;
    const width = panel.offsetWidth;
    // 回收站里按 ⌘N：新建按钮藏着，挂不上去
    const hangs = !!(box && box.width);
    if (hangs) {
      const left = Math.max(8, Math.min(box.right + 4 - width, innerWidth - width - 8));
      panel.style.left = `${left}px`;
      panel.style.top = `${box.bottom + 10}px`;
      panel.style.transformOrigin = `${box.left + box.width / 2 - left}px top`;
      anchor.classList.add("open");
    } else {
      panel.style.left = `${(innerWidth - width) / 2}px`;
      panel.style.top = `${Math.max(12, (innerHeight - panel.offsetHeight) / 3)}px`;
      panel.style.transformOrigin = "center";
    }
    const state = { panel, anchor: hangs ? anchor : null };
    state.uncover = openOverlay({
      kind: "popover",
      node: panel,
      contains: (target) => panel.contains(target) || !!(state.anchor && state.anchor.contains(target)),
      onOutside: () => this.closeNewBoard(),
      onEscape: () => {
        this.closeNewBoard();
        dropChromeFocus();
      },
    });
    this.newBoardPanel = state;
  },

  closeNewBoard() {
    if (!this.newBoardPanel) return;
    if (this.newBoardPanel.anchor) this.newBoardPanel.anchor.classList.remove("open");
    this.newBoardPanel.uncover();
    leave(this.newBoardPanel.panel);
    this.newBoardPanel = null;
  },

  // ------------------------------------------------------------ 键盘

  /** 焦点在哪一块白板上，回车能打开它：回收站里的、连它一起选了好几块的不算。 */
  focusedBoard(node) {
    const id = node && node.dataset && node.dataset.board;
    if (!id || this.libNav === "trash") return null;
    return this.selected && this.selected.size > 1 && this.selected.has(id) ? null : id;
  },

  /** 白板库是盖在白板上的一层。广播来了会整个重画，``node`` 跟着换，登记的还是同一层。 */
  coverWithLibrary() {
    if (this._libraryUncover) return;
    const ui = this;
    this._libraryUncover = openOverlay({
      kind: "library",
      get node() {
        return ui.gallery;
      },
      ownFields: true, // 搜索、改名的输入框
      keys: (event) => this.libraryKey(event),
      onEscape: (event) => {
        if (formControl(event.target)) return;
        if (this.selected && this.selected.size) this.clearSelection();
        else if (this.currentBoardId) this.closeGallery();
      },
    });
  },

  /** 白板库自己的快捷键，用上了返回 true。 */
  libraryKey(event) {
    const meta = event.metaKey || event.ctrlKey;
    const key = event.key.toLowerCase();
    if (meta && key === "n") {
      if (event.shiftKey) this.startNewFolder();
      else this.openNewBoard(this.gallery.querySelector(".lib-new"), this.viewFolder());
      return true;
    }
    if (meta && key === "i") {
      this.pickDoc(this.viewFolder());
      return true;
    }
    if (meta && key === "f") {
      this.startFind();
      return true;
    }
    if (formControl(event.target)) return false;
    const button = event.target.closest && event.target.closest("button");
    // 焦点在里面的按钮上（用 Tab 走过去的）：回车是按这个按钮
    if (event.key === "Enter" && button && this.gallery.contains(button)) return false;
    // 焦点在某一块上：打开它，不管选中的是哪块
    const focused = event.key === "Enter" && this.focusedBoard(event.target);
    if (focused) {
      this.openBoard(focused);
      return true;
    }
    const { selected } = this;
    if (event.key === "Enter" || (meta && (key === "o" || event.key === "ArrowDown"))) {
      if (!selected || selected.size !== 1 || this.libNav === "trash") return false;
      this.openBoard([...selected][0]);
      return true;
    }
    if (meta && event.key === "Backspace" && selected && selected.size) {
      if (this.libNav !== "trash") this.trashBoards([...selected]);
      return true;
    }
    return false;
  },

  // ------------------------------------------------------------ 导入

  /** 弹一个文件选择框，选中的 PDF / 图片交给上层去建板。 */
  pickDoc(folder = this.viewFolder()) {
    closeMenu();
    const input = el("input", {
      type: "file",
      multiple: "",
      accept: ".pdf,.png,.jpg,.jpeg,.gif,.bmp,.webp,.tif,.tiff,application/pdf,image/*",
      style: { display: "none" },
    });
    input.addEventListener("change", () => {
      const files = [...(input.files || [])];
      input.remove();
      if (!files.length) return;
      // 和新建白板一样：选好文件就回到白板上，导入完成后切到新的那块
      this.closeGallery();
      this.actions.onNewDoc(files, folder);
    });
    this.root.append(input);
    input.click();
  },

  /**
   * 拖进窗口的文件落在哪个文件夹。白板库开着：指在边栏的文件夹上就是那个，否则是
   * 正在看的那一栏；关着就是当前白板所在的文件夹。
   */
  dropFolder(currentId, event = null) {
    if (this.gallery) {
      const row = event && event.target && event.target.closest && event.target.closest(".lib-side [data-folder]");
      if (row && row.dataset.folder !== TRASH_TARGET) return row.dataset.folder;
      return this.viewFolder();
    }
    const current = this.boards.find((board) => board.id === currentId);
    return (current && current.folder) || "";
  },

  /**
   * 拖着文件经过窗口：白板库里在主区域上盖一层「导入为新白板」，指到边栏的文件夹上
   * 就只亮那一行；白板里是一圈蓝框加一句提示。``event`` 为空表示拖走了或放下了。
   */
  showDrop(event) {
    const library = this.gallery;
    const old = this.root.querySelector(".drop-zone");
    if (this._dropRow) {
      this._dropRow.classList.remove("drop-target");
      this._dropRow = null;
    }
    if (!event) {
      if (old) old.remove();
      return;
    }
    const row = library && event.target && event.target.closest && event.target.closest(".lib-side [data-folder]");
    if (row && row.dataset.folder && row.dataset.folder !== TRASH_TARGET) {
      row.classList.add("drop-target");
      this._dropRow = row;
      if (old) old.remove();
      return;
    }
    const folder = library ? this.viewFolder() : "";
    const title = folder ? `导入到 ${folder}` : "导入为新白板";
    if (old && old.dataset.title === title) return;
    if (old) old.remove();
    const zone = el("div", { class: `drop-zone ${library ? "in-library" : "in-board"}`, "data-title": title, "aria-hidden": "true" }, [
      el("div", { class: "drop-zone-card" }, [
        el("span", { class: "drop-zone-icon", html: icon("doc", 40) }),
        el("span", { class: "drop-zone-title", text: title }),
        el("span", { class: "drop-zone-note", text: "支持 PDF 和图片" }),
      ]),
    ]);
    (library ? this.libMain : this.root).append(zone);
  },

  // ------------------------------------------------------------ 应用

  /** 只有标题的顶上：设置、应用。 */
  plainHead(title) {
    const heading = el("div", { class: "lib-heading" }, [el("h1", { class: "lib-title", text: title })]);
    if (this.touchDevice) return this.touchHead(heading);
    return el("header", { class: "lib-head pywebview-drag-region" }, [heading]);
  },

  /** 边栏选中设置时的右边：顶栏只有标题，下面是 ui-settings.js 的 librarySettings。 */
  renderSettingsMain() {
    const main = this.libMain;
    const scroll = this.libScroll && this.libScroll.isConnected ? this.libScroll.scrollTop : 0;
    main.textContent = "";
    this.libHead = null;
    main.append(this.plainHead("设置"));
    this.libScroll = el("div", { class: "lib-scroll" }, [this.librarySettings()]);
    main.append(this.libScroll);
    this.libScroll.scrollTop = scroll;
  },

  renderAppMain(name) {
    const main = this.libMain;
    main.textContent = "";
    this.libHead = null;
    const app = (this.openApp && this.openApp.name === name && this.openApp) || { name, boards: [], total: 0 };
    this.openApp = app;
    main.append(this.plainHead(name));
    this.libScroll = el("div", { class: "lib-scroll" });
    this.boardGrid = el("div", { class: "gallery-grid" });
    this.libScroll.append(this.boardGrid);
    main.append(this.libScroll);
    this.fillAppGrid(app);
    if (!app.loaded && !app.loading) this.loadAppBoards(app);
  },

  async loadAppBoards(app) {
    app.loading = true;
    try {
      const response = await fetch(
        `/api/spaces/${encodeURIComponent(app.name)}/boards?offset=${app.boards.length}&limit=${APP_PAGE}`
      );
      if (!response.ok) throw new Error(String(response.status));
      const page = await response.json();
      app.boards.push(...(page.boards || []));
      app.total = page.total || app.boards.length;
      app.loaded = true;
    } catch (err) {
      reportError("ui.loadAppBoards 取不到应用的白板", { app: app.name, message: String(err) });
      app.failed = true;
    }
    app.loading = false;
    if (this.openApp === app && this.gallery && this.libNav === `app:${app.name}`) this.fillAppGrid(app);
  },

  fillAppGrid(app) {
    const grid = this.boardGrid;
    if (!grid) return;
    grid.textContent = "";
    for (const board of app.boards) {
      const card = el("div", {
        class: "board-card app-board",
        title: "只读查看",
        onclick: () => this.actions.onViewAppBoard(app.name, board),
      });
      grid.append(
        el("div", { class: "board-item" }, [
          card,
          el("div", { class: "board-meta" }, [
            el("div", { class: "board-name", text: board.name || board.id }),
            el("div", { class: "board-sub" }, [el("span", { class: "board-date", text: boardDate(board.updated) })]),
          ]),
        ])
      );
    }
    if (app.failed) grid.append(el("p", { class: "gallery-empty", text: "无法读取这个应用的白板" }));
    else if (app.loaded && !app.boards.length) grid.append(el("p", { class: "gallery-empty", text: "这个应用暂无白板" }));
    if (app.boards.length < app.total) {
      grid.append(
        el("div", { class: "board-item" }, [
          el("button", {
            class: "board-card add more",
            text: `再显示 ${Math.min(APP_PAGE, app.total - app.boards.length)} 块`,
            onclick: () => this.loadAppBoards(app),
          }),
        ])
      );
    }
  },

  // ------------------------------------------------------------ 触摸

  /** 触摸设备上长按一个元素（边栏里的文件夹）：按住 500ms 不动就弹菜单。 */
  longPress(node, onHold) {
    if (!this.touchDevice) return;
    node.addEventListener("pointerdown", (event) => {
      if (event.pointerType === "mouse") return;
      const start = { x: event.clientX, y: event.clientY };
      let fired = false;
      const timer = setTimeout(() => {
        fired = true;
        const box = node.getBoundingClientRect();
        onHold({ x: box.left + 12, y: box.bottom + 4 });
      }, 500);
      const stop = (up) => {
        clearTimeout(timer);
        removeEventListener("pointermove", move);
        removeEventListener("pointerup", stop);
        removeEventListener("pointercancel", stop);
        // 长按出了菜单，松手时补的那一下 click 别再把文件夹打开
        if (fired && up && up.type === "pointerup") swallowLiftClick();
      };
      const move = (moved) => {
        if (Math.hypot(moved.clientX - start.x, moved.clientY - start.y) > 10) stop();
      };
      addEventListener("pointermove", move);
      addEventListener("pointerup", stop);
      addEventListener("pointercancel", stop);
    });
  },
};

// 新建白板里两块大图：向下延伸是一页往下长，四向延伸是往四边长
const NOTE_ART = `<svg width="64" height="72" viewBox="0 0 64 72" fill="none" stroke="currentColor" stroke-width="1.6"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 46V8a4 4 0 0 1 4-4h32a4 4 0 0 1 4 4v38"/>
  <path class="faint" d="M20 16h24M20 24h24M20 32h16"/><path class="faint" d="M12 52v4M12 62v2M52 52v4M52 62v2"/>
  <path d="M32 42v24M26 60l6 6 6-6"/></svg>`;
const BOARD_ART = `<svg width="72" height="72" viewBox="0 0 72 72" fill="none" stroke="currentColor" stroke-width="1.6"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="24" y="24" width="24" height="24" rx="3"/>
  <path class="faint" d="M30 32h12M30 38h8"/><path d="M36 18V4M31 9l5-5 5 5"/><path d="M36 54v14M31 63l5 5 5-5"/>
  <path d="M18 36H4M9 31l-5 5 5 5"/><path d="M54 36h14M63 31l5 5-5 5"/></svg>`;
