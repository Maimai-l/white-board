// Mac 不在时的白板应用。只有 iPad App 自己带着页面时才有（docs/ipad-shell.md 第 13 节）：普通浏览器
// 的页面要从 Mac 取，Mac 不在就打不开，用不上这里。
//
// 连着 Mac 时记下白板库的名单和这台设备的权限；连不上时用记着的画白板库，看过的白板（本机存着内容）
// 照样换、照样写，没看过的变灰。

import { boardView } from "./boards.js";
import { reportError } from "/inksync/report.js";

const PERMS = "whiteboard.mac.perms";
const LIST = "library"; // 在 inksync 的缓存库里：{boards, folders}，和服务端发来的一样
// 刚断开、刚打开页面时先等一下再变灰：多半一两秒就连上了
const SETTLE_MS = 1000;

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

export class Away {
  constructor(app) {
    this.app = app;
    this.connected = false;
    this.picked = null; // 连不上的时候换到了哪一块：连上之后请 Mac 也换过去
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
    if (connected) this.back();
    else this.timer = setTimeout(() => this.dim(), SETTLE_MS);
  }

  /** 连上了：都打得开。权限可能改过，问一次。 */
  back() {
    this.within(null);
    this.askPerms();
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
    if (msg.t !== "init" && msg.t !== "sync") return;
    // 刚连上：Mac 给的是它现在的那块。连不上时在这里换过，就请它换到那一块
    const { picked } = this;
    this.picked = null;
    if (!picked || picked === msg.board.id || !this.app.ui.may("manage")) return;
    this.app.net.send({ t: "sel", board: picked });
  }

  /** 换到本机存着的一块。没存着返回 false。 */
  async open(id) {
    if (!(await this.app.openCached(id))) return false;
    this.picked = id;
    return true;
  }
}
