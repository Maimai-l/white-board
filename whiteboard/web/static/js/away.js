// Mac 不在时的白板应用。只有 iPad App 自己带着页面时才有（docs/ipad-shell.md 第 13 节）：普通浏览器
// 的页面要从 Mac 取，Mac 不在就打不开，用不上这里。
//
// 连着 Mac 时记下白板库的名单和这台设备的权限；连不上时用记着的画白板库，看过的白板（本机存着内容）
// 照样换、照样写，没看过的变灰。
//
// 离线时换过白板的，连上之后请 Mac 也换过来。Mac 先给的是它自己那块：不画它，停在正写着的这块上，等 Mac 换好
// （pad.js 的 staysHere）；不然这一会儿落的笔就写到另一块上去了。

import { boardView } from "./boards.js";
import { appHost } from "/inksync/app-host.js";
import { reportError } from "/inksync/report.js";

const PERMS = "whiteboard.mac.perms";
const LIST = "library"; // 在 inksync 的缓存库里：{boards, folders}，和服务端发来的一样
// 离线时换过白板、Mac 还没换过来。App 重新打开之后还要算数，所以存着
const PICKED = "whiteboard.mac.picked";
// 刚断开、刚打开页面时先等一下再变灰：多半一两秒就连上了
const SETTLE_MS = 1000;
// 配对了的先等 App 和 Mac 同步，再连上哪一边（ipad/Whiteboard/PairLink.swift 的 patience、knock）
const PAIRED_SETTLE_MS = 4000;
// 请 Mac 换白板，等这么久没换就不等了，显示 Mac 上那块
const STAY_MS = 8000;

/**
 * 上次连着 Mac 时的权限清单，空格隔开。真正的拦截在服务端，这里只决定画不画那个入口。还没连过（刚从旧版升级
 * 上来就没有 Mac）时当作能换白板：不然看过的白板都在这台上，却没有地方打开。
 */
export function rememberedPerms() {
  try {
    return localStorage.getItem(PERMS) ?? "manage";
  } catch (err) {
    console.warn("away.rememberedPerms 用不了 localStorage", err);
    return "manage";
  }
}

function rememberedPick() {
  try {
    return localStorage.getItem(PICKED) !== null;
  } catch (err) {
    console.warn("away.rememberedPick 用不了 localStorage", err);
    return false;
  }
}

export class Away {
  constructor(app) {
    this.app = app;
    this.connected = false;
    this.staying = rememberedPick(); // 连不上的时候换过白板：连上之后停在正显示的这块，请 Mac 换过来
    this.asked = null; // 停着的时候又请 Mac 换到了哪一块：那块来了就换过去
    this.stayTimer = 0;
    this.listed = false; // 这次打开已经收到过 Mac 的名单
    // 连着时哪块是当前的由 Mac 的名单说
    app.on("meta", () => {
      if (!this.connected) app.ui.currentBoardId = app.state.id;
    });
    this.restore();
  }

  /** 名单先用上次记着的；没记过（刚从旧版升级上来）就从存着的白板里拼一份。 */
  async restore() {
    const { cache, ui } = this.app;
    let list = await cache.get(LIST);
    if (!list) {
      const boards = [];
      for (const id of await cache.boardIds()) {
        const saved = await cache.loadBoard(id);
        if (saved && saved.meta) boards.push({ ...saved.meta, id });
      }
      boards.sort((a, b) => (b.updated || 0) - (a.updated || 0));
      const folders = [...new Set(boards.map((board) => boardView(board).folder).filter(Boolean))];
      list = { boards, folders };
    }
    if (this.listed) return;
    ui.setBoards(list.boards.map(boardView), this.app.state.id, list.folders || []);
  }

  setOnline(connected) {
    if (connected === this.connected && (connected || this.timer)) return;
    this.connected = connected;
    clearTimeout(this.timer);
    this.timer = 0;
    if (!connected) {
      // 等的时候又断了：还停在这块上，下次连上再请一次
      clearTimeout(this.stayTimer);
      this.asked = null;
    }
    if (connected) this.back();
    else this.timer = setTimeout(() => this.dim(), appHost().paired ? PAIRED_SETTLE_MS : SETTLE_MS);
  }

  /** 连上了：都打得开。权限可能改过，问一次。 */
  back() {
    this.within(null);
    this.askPerms();
    this.app.cache.boardIds().then((ids) => {
      this.app.ui.keptBoards = new Set(ids);
    });
  }

  async dim() {
    const ids = await this.app.cache.boardIds();
    if (!this.connected) this.within(new Set(ids));
  }

  within(ids) {
    const { ui } = this.app;
    if (!ui.within && !ids) return;
    ui.within = ids;
    if (ui.gallery) ui.renderBoards({ opening: false });
  }

  /** 从 Mac 发的首页里读这台设备的权限清单：以前的 Mac 也有，不用新接口。 */
  async askPerms() {
    try {
      const response = await fetch("/_app/index", { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const perms = page.documentElement.dataset.perms;
      if (perms === undefined) throw new Error("首页里没有权限清单");
      this.keepPerms(perms.split(" ").filter(Boolean));
    } catch (err) {
      reportError("away.askPerms 问不到这台设备的权限，照上次的用", { message: String(err) });
    }
  }

  keepPerms(perms) {
    const { ui } = this.app;
    const before = [...ui.perms].sort().join(" ");
    const text = [...perms].sort().join(" ");
    try {
      localStorage.setItem(PERMS, text);
    } catch (err) {
      console.warn("away.keepPerms 记不下权限，下次离线打开时入口会少", err);
    }
    if (text !== before) ui.setPerms(new Set(perms));
  }

  onMessage(msg) {
    if (msg.t === "perms") this.keepPerms(msg.perms || []);
    if (Array.isArray(msg.boards)) {
      this.listed = true;
      this.app.cache.set(LIST, { boards: msg.boards, folders: msg.folders || this.app.ui.folders || [] });
    }
    if ((msg.t === "init" || msg.t === "sync" || msg.t === "switch") && !msg.passed) {
      clearTimeout(this.stayTimer);
      this.stay(null); // 显示的和 Mac 上是同一块了
    }
  }

  /**
   * Mac 给了另一块（``msg``），要不要停在正显示的这块上。刚连上时请 Mac 换过来；等的时候别的设备又换了一块也
   * 不跟，Mac 接着就会换到这一块。这块在 Mac 上没了、或者这台设备不能换白板时（名单里只有 Mac 现在那块），不停。
   */
  stays(msg) {
    if (!this.staying) return false;
    const { net, state } = this.app;
    const here = (msg.boards || []).map(boardView).some((board) => board.id === state.id && !board.trashed);
    if (msg.board.id === this.asked || !here) {
      this.stay(null);
      return false;
    }
    if (msg.t === "switch") return true;
    clearTimeout(this.stayTimer);
    this.stayTimer = setTimeout(() => this.giveUp(), STAY_MS);
    net.send({ t: "sel", board: state.id });
    return true;
  }

  /** Mac 一直没有换过来：不等了，重新取它现在那块。 */
  giveUp() {
    if (!this.app.passing || !this.app.net.joined) return;
    reportError("away.giveUp 请 Mac 换白板没有回应", { board: this.app.state.id });
    this.stay(null);
    this.app.resync();
  }

  /** 发给 Mac 的：停着的时候又要换白板、新建，那块来了要显示。 */
  asks(msg) {
    if (!this.staying) return;
    if (msg.t === "sel") this.asked = msg.board;
    if (msg.t === "newboard") this.stay(null);
  }

  /** 记下离线时换到了 ``board``；null 是不用再停着了。 */
  stay(board) {
    this.asked = null;
    if (!board && !this.staying) return;
    this.staying = !!board;
    try {
      if (board) localStorage.setItem(PICKED, board);
      else localStorage.removeItem(PICKED);
    } catch (err) {
      console.warn("away.stay 记不下离线时换过白板", err);
    }
  }

  /** 换到本机存着的一块。没存着返回 false。 */
  async open(id) {
    if (!(await this.app.openCached(id))) return false;
    this.stay(id);
    return true;
  }
}
