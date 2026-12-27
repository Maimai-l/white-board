// 搬家：升级之前网页是从 Mac 载入的，看过的白板和没送到的笔迹存在 http://<主机名>:<端口> 下；App 自己带页面以后
// 来源变了，旧的看不到。OldPages.swift 在两个来源的空白页里各跑这里的函数（docs/ipad-shell.md 13.5 节）。
//
// 每一步都可以再来一遍：搬过去的按编号认，没确认写好之前不删旧的。
//
// 外壳也能打开别的手写服务（例如 examples/qb-server），它们用同样的库名。先认出旧地址是白板才搬、才删，见 whose。

const DB = "inksync:";
const LEFT = "inksync:left:"; // 页面关掉的时候没来得及进库的几笔（cache.js 的 Journal）
const LEGACY_DB = "whiteboard"; // 1.0.x 的库
const wait = (request) => new Promise((resolve, reject) => {
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});
const finished = (tx) => new Promise((resolve, reject) => {
  tx.oncomplete = () => resolve();
  tx.onerror = tx.onabort = () => reject(tx.error || new Error("没有存下"));
});

/**
 * 文字里有半个表情（落单的代理项）时，``JSON.stringify`` 把它写成 ``\ud83d`` 这样的转义，App 的 JSONSerialization
 * 不认，整段都读不了，同一个地址下别的笔迹也搬不成。换成 U+FFFD，Mac 收到了也是这样换（inksync 的 models.py）。
 * 成对的不写成转义，不会碰到。和 util.js 的 ``whole`` 一样，这里是空白页，不能 import。
 */
const whole = (json) => json.replace(/\\(?:u[dD][89a-fA-F][0-9a-fA-F]{2}|[^])/g, (one) => (one.length > 2 ? "\\ufffd" : one));

const has = async (database) => (await indexedDB.databases()).some(({ name }) => name === database);

async function open(create) {
  if (!create && !(await has(DB))) return null;
  const request = indexedDB.open(DB, 1);
  request.onupgradeneeded = () => {
    if (!request.result.objectStoreNames.contains("kv")) request.result.createObjectStore("kv");
  };
  return wait(request);
}

async function withStore(mode, create, work) {
  const db = await open(create);
  if (!db) return null;
  try {
    const tx = db.transaction("kv", mode);
    const done = finished(tx);
    const value = await work(tx.objectStore("kv"));
    await done;
    return value;
  } finally {
    db.close();
  }
}

/**
 * 旧地址下是不是白板。1.0.0 到 1.3.2 每个版本，页面打开一次就留下两样（逐个版本跑起来看过）：
 * - localStorage 的 ``whiteboard.tool``（还有 ``whiteboard.client``、``whiteboard.fingerDraw``、
 *   ``whiteboard.toolbar``、``whiteboard.library.view`` 等，都以 ``whiteboard.`` 开头）；
 * - 库里的 ``last``：跟着大家看同一块时上次看的是哪块，只有白板应用这样打开（1.1 起在 ``inksync:``，1.0.x 在
 *   名叫 ``whiteboard`` 的库里）。
 * 有一样就是：两样分开存，可能只剩一样。别的服务用的手写板（inkpad.js）总是指定白板，两样都没有。
 */
async function whose() {
  const legacy = await has(LEGACY_DB);
  const settings = Object.keys(localStorage).some((key) => key.startsWith("whiteboard."));
  const last = await withStore("readonly", false, async (store) => (await wait(store.getKey("last"))) !== undefined);
  return { ours: legacy || settings || !!last, legacy };
}

const steps = {
  /** 旧地址下有什么：没送到的操作（库里一项一条的、1.3.0 存成一条的、localStorage 里的），别的键，设置。不是白板的什么都不给。 */
  async look() {
    const { ours, legacy } = await whose();
    if (!ours) return { ours, legacy, unsent: [], settings: {}, keys: [] };
    const found = new Map();
    const take = (items) => {
      for (const item of items) if (item && item.cid && item.op && !found.has(item.cid)) found.set(item.cid, item);
    };
    let keys = [];
    await withStore("readonly", false, async (store) => {
      const names = store.getAllKeys();
      const ops = store.getAll(IDBKeyRange.bound("op:", "op:\uffff"));
      const before = store.get("pending");
      keys = await wait(names);
      take(await wait(ops));
      take(((await wait(before)) || []).map((item, i) => ({ n: i + 1, ...item })));
    });
    const settings = {};
    for (const key of Object.keys(localStorage)) {
      const value = localStorage.getItem(key);
      if (key.startsWith(LEFT)) {
        try {
          take(JSON.parse(value));
        } catch (err) {
          throw new Error(`${key} 读不出来：${err}`); // 不能当成没有：这一处这次不删，下次再搬
        }
      } else if (key.startsWith("inksync:") || key.startsWith("whiteboard.")) settings[key] = value;
    }
    return {
      ours,
      legacy,
      unsent: [...found.values()],
      settings,
      keys: keys.filter((key) => typeof key === "string" && (key.startsWith("board:") || key === "last" || key === "library")),
    };
  },

  async read({ key }) {
    const [value, used] = await withStore("readonly", false, (store) => Promise.all([wait(store.get(key)), wait(store.get("used"))]));
    return { value: value ?? null, used: ((used || {})[key.slice(6)]) || 0 };
  },

  /** 新地址下写一条。已经有的，除了更晚用过的那份白板，都不动。 */
  async write({ key, value, used }) {
    if (value === null) return true;
    await withStore("readwrite", true, async (store) => {
      const [has, times] = await Promise.all([wait(store.getKey(key)), wait(store.get("used"))]);
      if (!key.startsWith("board:")) {
        if (has === undefined) store.put(value, key);
        return;
      }
      const all = times || {};
      const id = key.slice(6);
      if (has !== undefined && (all[id] || 0) >= used) return;
      store.put(value, key);
      store.put({ ...all, [id]: used }, "used");
    });
    return true;
  },

  async settle({ settings }) {
    for (const [key, value] of Object.entries(settings)) if (localStorage.getItem(key) === null) localStorage.setItem(key, value);
    return true;
  },

  /** 都搬好了：删掉旧的。1.0.x 的库没有搬，不删。 */
  async clear() {
    if (!(await whose()).ours) return false;
    for (const key of Object.keys(localStorage)) if (key.startsWith(LEFT)) localStorage.removeItem(key);
    if (await withStore("readonly", false, async () => true)) await wait(indexedDB.deleteDatabase(DB));
    return true;
  },
};

return whole(JSON.stringify(await steps[step](JSON.parse(input))));
