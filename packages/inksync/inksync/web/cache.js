// 本地缓存（IndexedDB）。
//
// 作用有两个：断线时仍然看得到内容、服务端重启后页面不会变成一片空白；
// 以及把没发出去的操作存下来，刷新页面也不会丢笔。
//
// 每个存储前缀（createInkPad 的 ``storage`` 选项，默认 ``inksync:<空间>``）一个库，
// 同一来源下的不同项目互不影响。库里的键：
//
//   board:<id>   {meta, strokes, seq, epoch, opened, build}：一块白板的内容，build 是存它的那个版本的页面
//   used         {<id>: 最后使用时间}：清理时按它挑最久没用的
//   op:<cid>     {cid, n, board, op, …}：待发队列里的一项（net.js 的 outbox），n 是先后。写一笔记一条，
//                见 Journal
//   pic:<名字>   {type, data, at}：放到白板上、还没传给服务端的图片文件（picture-upload.js），传到了就删
//   pending      1.3.0 和更早把整个待发队列存成一条；读出来之后换成上面那种
//   last         跟随模式下上次显示的白板
//
// 每个库最多保留 MAX_BOARDS 块白板的内容，超出时删掉最久没用的；待发队列里还有
// 它的操作的白板不删。

import { retried, uid } from "./util.js";

const STORE = "kv";
const OP = "op:";
// 白板已经彻底删除、送不到的，留这么久（毫秒）；和回收站留白板的时间一样
const KEEP_UNDELIVERABLE = 30 * 86400 * 1000;
// 待发队列的一项存哪些（见 net.js 的 outbox）
const KEPT = ["cid", "n", "board", "op", "epoch", "base", "covers", "held", "since", "run"];
export const MAX_BOARDS = 200;
// 1.0.x 的库名（白板应用和嵌入的手写板共用一个）
const LEGACY_DB = "whiteboard";

function idbRequest(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function openDb(name) {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(name, 1);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE)) request.result.createObjectStore(STORE);
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

/** 等事务真的存下。只等一个请求成功的话，之后空间不够还会整个撤回。 */
function txDone(tx) {
  const done = new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = tx.onabort = () => reject(tx.error || new Error("没有存下"));
  });
  // 忽略：等着它的照样收到。放进去那一步当场就抛错时没有人等它，原因由接住那个错的地方记
  done.catch(() => {});
  return done;
}

export class Cache {
  /** ``name`` 是存储前缀，同时是 IndexedDB 的库名。 */
  constructor(name = "inksync:") {
    this.name = name;
    this.db = null;
    this._opening = null;
  }

  async open() {
    if (this.db) return this.db;
    if (!this._opening) {
      this._opening = (async () => {
        try {
          this.db = await openDb(this.name);
          this.db.onclose = () => this._forget(); // 系统关掉的（iPad 上切到后台很久）：下次用时重新打开
          if (this.name === "inksync:") await this._migrate();
        } catch (err) {
          this.db = null; // 忽略：隐私模式等环境下没有 IndexedDB，降级为不缓存
        }
        return this.db;
      })();
    }
    return this._opening;
  }

  _forget() {
    this.db = null;
    this._opening = null;
  }

  /**
   * 开一个事务，返回库里的表；没有 IndexedDB 时是 null。iPad 从后台回来，手上的库可能已经被系统关了而没有
   * 通知，这时重新打开一次。
   */
  async _tx(mode) {
    const db = this.db || (await this.open());
    if (!db) return null;
    try {
      return db.transaction(STORE, mode).objectStore(STORE);
    } catch (err) {
      if (err.name !== "InvalidStateError") throw err;
      console.warn("cache._tx 库已经关了，重新打开", err);
      if (this.db === db) this._forget();
      const again = await this.open();
      return again ? again.transaction(STORE, mode).objectStore(STORE) : null;
    }
  }

  async get(key) {
    try {
      const store = await this._tx("readonly");
      if (!store) return null;
      return (await idbRequest(store.get(key))) ?? null;
    } catch (err) {
      console.warn(`cache.get 读不出 ${key}`, err);
      return null;
    }
  }

  async set(key, value) {
    try {
      const store = await this._tx("readwrite");
      if (!store) return false;
      await idbRequest(store.put(value, key));
      return true;
    } catch (err) {
      console.warn(`cache.set 存不下 ${key}`, err);
      return false;
    }
  }

  /** 存一项，确认真的存下了才返回 true：``set`` 请求成功之后，空间不够还可能整个撤回。 */
  async keep(key, value) {
    try {
      const store = await this._tx("readwrite");
      if (!store) return false;
      const done = txDone(store.transaction);
      store.put(value, key);
      await done;
      return true;
    } catch (err) {
      console.warn(`cache.keep 存不下 ${key}`, err);
      return false;
    }
  }

  /** ``prefix`` 开头的键。 */
  async keys(prefix) {
    try {
      const store = await this._tx("readonly");
      if (!store) return [];
      return await idbRequest(store.getAllKeys(IDBKeyRange.bound(prefix, `${prefix}\uffff`)));
    } catch (err) {
      console.warn(`cache.keys 列不出 ${prefix}`, err);
      return [];
    }
  }

  async remove(key) {
    try {
      const store = await this._tx("readwrite");
      if (!store) return false;
      await idbRequest(store.delete(key));
      return true;
    } catch (err) {
      console.warn(`cache.remove 删不掉 ${key}`, err);
      return false;
    }
  }

  async saveBoard(boardId, payload) {
    const ok = await this.set(`board:${boardId}`, payload);
    await this._touch(boardId);
    return ok;
  }

  loadBoard(boardId) {
    return this.get(`board:${boardId}`);
  }

  /** 存着哪几块白板的内容：连不上 Mac 时只打得开这些。 */
  async boardIds() {
    try {
      const store = await this._tx("readonly");
      const keys = store ? await idbRequest(store.getAllKeys(IDBKeyRange.bound("board:", "board:\uffff"))) : [];
      return keys.map((key) => key.slice(6));
    } catch (err) {
      console.warn("cache.boardIds 列不出存着的白板", err);
      return [];
    }
  }

  /** 最近用过、内容还在的那一块。 */
  async loadRecent() {
    const used = (await this.get("used")) || {};
    for (const id of Object.keys(used).sort((a, b) => used[b] - used[a])) {
      const cached = await this.loadBoard(id);
      if (cached && cached.meta) return cached;
    }
    return null;
  }

  async _touch(boardId) {
    const used = (await this.get("used")) || {};
    used[boardId] = Date.now();
    const ids = Object.keys(used);
    if (ids.length > MAX_BOARDS) {
      const pending = await this.loadPending();
      const busy = new Set(pending.map((item) => item && item.board));
      busy.add(boardId);
      ids.sort((a, b) => used[a] - used[b]);
      for (const id of ids) {
        if (Object.keys(used).length <= MAX_BOARDS) break;
        if (busy.has(id)) continue;
        delete used[id];
        await this.remove(`board:${id}`);
      }
    }
    await this.set("used", used);
  }

  setLast(boardId) {
    return this.set("last", boardId);
  }

  getLast() {
    return this.get("last");
  }

  /**
   * 在一个事务里记下、删掉待发队列的几项。库开着时请求当场就交给浏览器，不等下一轮：页面接着就刷新、
   * 关掉也存得下。不等它落到磁盘上（relaxed）：防的是页面没了，不是断电。返回存下了没有。
   */
  async saveOps(items, removed = []) {
    let tx = null;
    try {
      if (this.db) {
        try {
          tx = this.db.transaction(STORE, "readwrite", { durability: "relaxed" });
        } catch (err) {
          if (err.name !== "InvalidStateError") throw err; // 库被系统关了：走下面，重新打开
        }
      }
      const store = tx ? tx.objectStore(STORE) : await this._tx("readwrite");
      if (!store) return false;
      tx = store.transaction;
      const done = txDone(tx);
      for (const item of items) store.put(item, OP + item.cid);
      for (const key of removed) store.delete(key);
      if (tx.commit) tx.commit();
      await done;
      return true;
    } catch (err) {
      console.warn(`cache.saveOps 记不下 ${items.length} 项待发的操作`, err);
      return false;
    }
  }

  /**
   * 没送到的操作，按写的先后：``{items, old}``。``old`` 是 1.3.0 和更早存成一条的那些里、还没另外记过的，
   * 都在 ``items`` 前面。
   */
  async loadOps() {
    const before = (await this.get("pending")) || [];
    let items = [];
    try {
      const read = async () => {
        const store = await this._tx("readonly");
        return store ? idbRequest(store.getAll(IDBKeyRange.bound(OP, `${OP}\uffff`))) : [];
      };
      items = await retried(read, () => this._forget()); // iPad 上连着库的那条连接会坏：重新打开
    } catch (err) {
      console.warn("cache.loadOps 读不出没送到的操作", err);
    }
    items.sort((a, b) => a.n - b.n);
    const known = new Set(items.map((item) => item.cid));
    const old = before.filter((item) => item && item.cid && item.op && !known.has(item.cid));
    return { items, old: old.map((item, i) => ({ ...item, n: i + 1 })) };
  }

  async loadPending() {
    const { items, old } = await this.loadOps();
    return [...old, ...items];
  }

  /**
   * 1.0.x 的缓存迁进来（只对默认空间的库做一次）：白板内容照搬，待发操作标上
   * 1.0.x 缓存的 ``last`` 白板——1.0.x 的待发操作总是发往连接当时所在的白板。
   * 迁完删掉 1.0.x 的库；出错时保留 1.0.x 数据，下次再试。
   */
  async _migrate() {
    if (!indexedDB.databases) return;
    let names = [];
    try {
      names = (await indexedDB.databases()).map((db) => db.name);
    } catch (err) {
      console.warn("cache._migrate 列不出 IndexedDB 的库，下次再迁", err);
      return;
    }
    if (!names.includes(LEGACY_DB)) return;
    let legacy;
    try {
      legacy = await openDb(LEGACY_DB);
    } catch (err) {
      console.warn("cache._migrate 打不开 1.0.x 的库，下次再迁", err);
      return;
    }
    try {
      const store = legacy.transaction(STORE, "readonly").objectStore(STORE);
      const keysRequest = store.getAllKeys();
      const valuesRequest = store.getAll();
      const keys = await idbRequest(keysRequest);
      const values = await idbRequest(valuesRequest);
      const old = new Map(keys.map((key, i) => [key, values[i]]));
      const last = old.get("last");
      // 所有写入在同一个事务里同步发出，最后等事务完成：旧版 Safari 上事务不会跨 await 保持
      const tx = this.db.transaction(STORE, "readwrite");
      const target = tx.objectStore(STORE);
      const used = {};
      for (const [key, value] of old) {
        if (typeof key !== "string" || !key.startsWith("board:") || !value) continue;
        target.put(value, key);
        used[key.slice(6)] = Date.now();
      }
      if (last) target.put(last, "last");
      const pending = (old.get("pending") || []).filter((item) => item && item.cid && item.op);
      if (pending.length && last) {
        target.put(pending.map((item) => ({ ...item, board: item.board || last })), "pending");
      }
      target.put(used, "used");
      await new Promise((resolve, reject) => {
        tx.oncomplete = resolve;
        tx.onerror = () => reject(tx.error);
        tx.onabort = () => reject(tx.error);
      });
      legacy.close();
      indexedDB.deleteDatabase(LEGACY_DB);
      try {
        for (const key of Object.keys(localStorage)) {
          if (key.startsWith("whiteboard.view.")) localStorage.removeItem(key);
        }
      } catch (err) {
        /* 忽略：读写不了 localStorage 就留着旧的视图位置，不影响使用 */
      }
    } catch (err) {
      console.warn("cache._migrate 迁移 1.0.x 的数据失败，保留旧库下次再试", err);
      try {
        legacy.close();
      } catch (closeErr) {
        /* 忽略：已经关了 */
      }
    }
  }
}

/**
 * 把待发队列记在缓存里，刷新、崩溃、iPad 收回页面都不丢。
 *
 * 写完一笔马上记那一笔（``add``），一次只写一条，不和白板的内容一起等到空闲。收到回执的不急着删：删除和存
 * 白板内容一起做（``sync``），这样缓存里的内容和待发的操作总是同一刻的。来不及删也没关系，下次连上时
 * 服务端会说哪些已经收过。
 *
 * 页面正要没了的时候写的（没抬笔的半笔、刚打的字），WebKit 来不及写进 IndexedDB：还没确认存下的几项另外放进
 * localStorage（``part``），那是当场写完的。每个页面用自己的一个键，切到后台多少次都是同一份；已经在别的键里
 * 的（上一个页面留下的）不再放一遍。下次打开时一起读出来。写进 IndexedDB 了、或者送到了，就从那里去掉。
 *
 * 只动自己记过、读出来过的那几条：同一个浏览器的别的标签页也往同一个库、同一个 localStorage 里记。
 *
 * iPad App 自己带着页面时另有一份在 App 的文件里（``keeper``，见 app-host.js）：写、删都和这里同时，读的时候
 * 几处合起来，网页的库被系统清掉了也补得回来。
 */
export class Journal {
  /** ``onFail()``：写不进去（空间满了、隐私浏览）。一直写不进去只说一次；内容照样在页面上、照样发。 */
  constructor(cache, onFail = () => {}, keeper = null) {
    this.cache = cache;
    this.keeper = keeper;
    this.loaded = false; // 上次留下的读完了，可以照队列删了
    this.onFail = onFail;
    this.saved = new Map(); // cid → {copy, done}：交去写的那一份，和队列里的比，看变了没有；done 是确认存下了
    this.missed = new Map(); // cid → 没存下的那一项：下次存得下时一起补上
    this.legacy = false; // 库里还有 1.3.0 和更早存的那一条
    this.told = false;
    this.prefix = `${cache.name}left:`;
    this.key = this.prefix + uid(8);
    this.aside = []; // [{key, copy}]：这个页面放进、读出过的，现在在 localStorage 的哪个键里
  }

  /** 上次没送到的，按写的先后。白板早就彻底删除、一直送不到的清掉。 */
  async load(now = Date.now()) {
    const [{ items, old }, kept] = await Promise.all([this.cache.loadOps(), this.keeper ? this.keeper.load() : []]);
    for (const item of items) this.saved.set(item.cid, { copy: copyOf(item), done: true });
    this.legacy = old.length > 0;
    const known = new Set([...items, ...old].map((item) => item.cid));
    const all = [...old, ...items];
    for (const item of [...this._readAside(), ...kept]) {
      if (known.has(item.cid)) continue;
      known.add(item.cid);
      all.push(item);
    }
    all.sort((a, b) => a.n - b.n);
    // 几处不一定是同一刻存的：一处已经并进别的一步里的，另一处还单独留着，再排进去就会把旧的样子又写一遍
    const merged = new Set(all.flatMap((item) => item.covers || []));
    const whole = all.filter((item) => !merged.has(item.cid));
    const left = whole.filter((item) => !(item.held === "deleted" && now - (item.since || now) > KEEP_UNDELIVERABLE));
    if (left.length < whole.length) {
      console.warn(`cache.Journal 白板已经彻底删除 30 天，清掉没送到的 ${whole.length - left.length} 项`);
    }
    this.loaded = true;
    return left;
  }

  /** 页面没了的时候放进 localStorage 的。一份坏了不挡住别的；坏的留着不动，记一行。 */
  _readAside() {
    let keys = [];
    try {
      keys = Object.keys(localStorage).filter((key) => key.startsWith(this.prefix));
    } catch (err) {
      console.warn("cache.Journal._readAside 用不了 localStorage", err);
    }
    const found = new Map();
    for (const key of keys) {
      try {
        for (const item of JSON.parse(localStorage.getItem(key))) {
          if (!item || !item.cid || !item.op) throw new Error("里面有一项不完整");
          found.set(item.cid, item);
          this.aside.push({ key, copy: copyOf(item) });
        }
      } catch (err) {
        console.warn(`cache.Journal._readAside 读不全页面关掉时留下的 ${key}`, err);
      }
    }
    return [...found.values()];
  }

  /**
   * 刚写的一项。上次没存下也照样试，只试这一项：一直存不下时，每一笔都把攒着的全写一遍太慢；这一项存下了，
   * 攒着的接着补（见 _write）。
   */
  add(item) {
    if (this.keeper) this.keeper.write([copyOf(item)], []);
    this._write([item], []);
  }

  /**
   * 和整个队列对齐：变了的重写，不在队列里的删掉。上次留下的还没读完时不从文件里删：那几项还没放回队列
   * （文件比库先读完时，它们已经在 ``keeper.items`` 里了）。
   */
  sync(outbox) {
    const kept = new Set(outbox.map((item) => item.cid));
    if (this.keeper) {
      const { items } = this.keeper;
      this.keeper.write(
        outbox.filter((item) => !sameItem(items.get(item.cid), item)).map(copyOf),
        this.loaded ? [...items.keys()].filter((cid) => !kept.has(cid)) : []
      );
    }
    // 送到了的先从 localStorage 里去掉，不管 IndexedDB 用不用得了：一直留着的话，服务端早晚不记得收过，会再做一遍
    this._dropAside(({ copy }) => !kept.has(copy.cid));
    for (const cid of [...this.missed.keys()]) if (!kept.has(cid)) this.missed.delete(cid);
    const removed = [...this.saved.keys()].filter((cid) => !kept.has(cid));
    const changed = outbox.filter((item) => !sameCopy(this.saved.get(item.cid), item));
    if (this.legacy || removed.length || changed.length) this._write(changed, removed, true);
  }

  /** 页面要没了：还没确认存下的几项当场放进 localStorage。 */
  part(outbox) {
    const kept = new Set(outbox.map((item) => item.cid));
    this._dropAside(({ copy }) => !kept.has(copy.cid));
    const elsewhere = new Map();
    for (const one of this.aside) if (one.key !== this.key) elsewhere.set(one.copy.cid, one);
    const items = outbox.filter((item) => {
      const saved = this.saved.get(item.cid);
      return !(saved && saved.done && sameCopy(saved, item)) && !sameCopy(elsewhere.get(item.cid), item);
    });
    if (!items.length) return; // 自己那份里还有的，都已经存下了，等 _write 去掉
    const copies = items.map(copyOf);
    try {
      localStorage.setItem(this.key, JSON.stringify(copies));
    } catch (err) {
      console.warn(`cache.Journal.part 页面关掉前留不下 ${items.length} 项`, err);
      return;
    }
    const mine = new Set(copies.map((copy) => copy.cid));
    this.aside = this.aside.filter((one) => one.key !== this.key);
    this._dropAside(({ copy }) => mine.has(copy.cid)); // 变过的：旧的样子不留
    this.aside.push(...copies.map((copy) => ({ key: this.key, copy })));
  }

  /** ``whole``：写的是整个队列里变了的，写好之后 1.3.0 存的那一条就用不着了。 */
  async _write(items, removed, whole = false) {
    const wrote = items.map((item) => ({ copy: copyOf(item), done: false }));
    for (const one of wrote) {
      this.saved.set(one.copy.cid, one);
      this.missed.delete(one.copy.cid);
    }
    for (const cid of removed) this.saved.delete(cid);
    const keys = removed.map((cid) => OP + cid);
    const legacy = whole && this.legacy;
    if (legacy) keys.push("pending");
    if (await this.cache.saveOps(wrote.map((one) => one.copy), keys)) {
      for (const one of wrote) one.done = true;
      if (legacy) this.legacy = false;
      this._dropAside(({ copy }) => {
        const saved = this.saved.get(copy.cid);
        return !!saved && saved.done && sameCopy(saved, copy);
      });
      if (this.missed.size) this._write([...this.missed.values()], []);
      else this.told = false;
      return;
    }
    // 没存下：下一项存得下时补上，或者下次 sync 再写、再删。等的时候又交去写过的不算
    wrote.forEach((one, i) => {
      if (this.saved.get(one.copy.cid) !== one) return;
      this.saved.set(one.copy.cid, null);
      this.missed.set(one.copy.cid, items[i]);
    });
    for (const cid of removed) if (!this.saved.has(cid)) this.saved.set(cid, null);
    if (!this.told) this.onFail();
    this.told = true;
  }

  /** 从 localStorage 里去掉 ``aside`` 里符合的几项。每份重新读一遍再改：别的标签页可能又往里加过。 */
  _dropAside(match) {
    const gone = new Map(); // 键 → 去掉哪些 cid
    this.aside = this.aside.filter((one) => {
      if (!match(one)) return true;
      if (!gone.has(one.key)) gone.set(one.key, new Set());
      gone.get(one.key).add(one.copy.cid);
      return false;
    });
    for (const [key, cids] of gone) {
      try {
        const left = JSON.parse(localStorage.getItem(key) || "[]").filter((item) => !item || !cids.has(item.cid));
        if (left.length) localStorage.setItem(key, JSON.stringify(left));
        else localStorage.removeItem(key);
      } catch (err) {
        console.warn(`cache.Journal._dropAside 清不掉 ${key} 里的几项`, err); // 下次打开会再读到
      }
    }
  }
}

/** 存下来的样子。发给了哪条连接（link）不存：再读出来时那条连接已经没了。 */
function copyOf(item) {
  const copy = {};
  for (const key of KEPT) if (item[key] !== undefined) copy[key] = item[key];
  return copy;
}

function sameCopy(saved, item) {
  return !!saved && sameItem(saved.copy, item);
}

function sameItem(copy, item) {
  return !!copy && KEPT.every((key) => copy[key] === item[key]);
}

/** 视图位置（缩放和平移），每个存储前缀一份，最多记 MAX_BOARDS 块白板。 */
export class Views {
  constructor(name) {
    this.key = `${name}views`;
    this.data = null;
  }

  _load() {
    if (this.data) return this.data;
    try {
      this.data = JSON.parse(localStorage.getItem(this.key) || "{}") || {};
    } catch (err) {
      // 忽略：读不了或存的东西坏了，就当没记过视图位置
      this.data = {};
    }
    return this.data;
  }

  get(boardId) {
    const view = this._load()[boardId];
    return view && view.scale > 0 ? view : null;
  }

  set(boardId, view) {
    const data = this._load();
    data[boardId] = { scale: view.scale, x: view.x, y: view.y, t: Date.now() };
    const ids = Object.keys(data);
    if (ids.length > MAX_BOARDS) {
      ids.sort((a, b) => (data[a].t || 0) - (data[b].t || 0));
      for (const id of ids.slice(0, ids.length - MAX_BOARDS)) delete data[id];
    }
    try {
      localStorage.setItem(this.key, JSON.stringify(data));
    } catch (err) {
      /* 忽略：存不下就算了，不影响使用 */
    }
  }
}
