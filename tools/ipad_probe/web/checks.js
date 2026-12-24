// 各项检查在页面里跑的部分。App 把整份放进页面再调用其中一个函数，这样不管页面是什么来源、
// 能不能取到别的文件都用得上。每个函数返回一段文字；出错就抛，由 App 显示。

const ask = (request) => new Promise((ok, no) => {
  request.onsuccess = () => ok(request.result);
  request.onerror = () => no(request.error);
});
const done = (tx) => new Promise((ok, no) => {
  tx.oncomplete = ok;
  tx.onerror = tx.onabort = () => no(tx.error || new Error("事务没有完成"));
});
function openDb(name) {
  const request = indexedDB.open(name, 1);
  request.onupgradeneeded = () => request.result.createObjectStore("kv");
  return ask(request);
}

/** 1：读出以前的构建写的记录，再补上这个构建的一行。 */
async function marks(build, line) {
  const add = (old) => ((old || "").split("\n").some((l) => l.startsWith(`构建 ${build} `)) ? old : `${old ? `${old}\n` : ""}${line}`);
  const db = await openDb("probe-marks");
  const before = await ask(db.transaction("kv").objectStore("kv").get("marks"));
  const tx = db.transaction("kv", "readwrite");
  tx.objectStore("kv").put(add(before), "marks");
  await done(tx);
  db.close();
  const kept = localStorage.getItem("probe-marks");
  localStorage.setItem("probe-marks", add(kept));
  return JSON.stringify({ idb: before || "", ls: kept || "" });
}

/** 2：网页自己能说出什么。 */
async function quota() {
  const s = navigator.storage;
  const lines = [`navigator.storage ${s ? "有" : "没有"}`];
  for (const name of ["estimate", "persisted", "persist"]) {
    try {
      lines.push(`${name}() ${s && s[name] ? JSON.stringify(await s[name]()) : "没有这个接口"}`);
    } catch (err) {
      lines.push(`${name}() 出错 ${err}`);
    }
  }
  return lines.join("\n");
}

function socket(url) {
  return new Promise((ok) => {
    let ws;
    const timer = setTimeout(() => ok("5 秒没有结果"), 5000);
    const end = (text) => { clearTimeout(timer); ok(text); };
    try {
      ws = new WebSocket(url);
    } catch (err) {
      end(`不让建：${err}`);
      return;
    }
    ws.onopen = () => { ws.send("你好"); end("连上了"); };
    ws.onerror = () => end("连不上");
    ws.onclose = (event) => end(`关了 ${event.code}`);
  });
}

/** 附带：页面换成自定义协议之后，别的功能还在不在。 */
async function extras(sockets) {
  const lines = [`来源 ${location.origin}　安全上下文 ${isSecureContext}`, navigator.userAgent];
  const text = "x".repeat(1000);
  const form = new FormData();
  form.append("file", new Blob([text]), "a.txt");
  const bodies = { 文字: text, 二进制: new Uint8Array(1000).buffer, Blob: new Blob([text]), 表单文件: form };
  for (const [name, body] of Object.entries(bodies)) {
    try {
      lines.push(`POST ${name} 1000 字节：App 收到 ${await (await fetch("/echo", { method: "POST", body })).text()}`);
    } catch (err) {
      lines.push(`POST ${name}：出错 ${err}`);
    }
  }
  for (const url of sockets) lines.push(`WebSocket ${url}：${await socket(url)}`);
  return lines.join("\n");
}

/** 4：在旧地址下用 cache.js 自己的代码记一个待发队列，像断线时写的那样。 */
async function seed(base, count) {
  for (const db of await indexedDB.databases()) if (db.name === "inksync:") await ask(indexedDB.deleteDatabase(db.name));
  for (const key of Object.keys(localStorage)) if (key.startsWith("inksync:")) localStorage.removeItem(key);
  const { Cache, Journal } = await import(`${base}/inksync/cache.js`);
  const ink = (i) => ({ id: `s${i}`, tool: "pen", w: 3, p: Array.from({ length: 180 }, (_, k) => Math.round(Math.sin(i + k) * 1e5) / 100) });
  const item = (n) => ({ cid: `c${n}`, n, board: "b1", epoch: "e1", since: 1, op: { t: "add", strokes: [ink(n)] } });
  const cache = new Cache();
  await cache.saveBoard("b1", { meta: { id: "b1", name: "出门写的" }, strokes: Array.from({ length: count }, (_, i) => ink(i)), seq: 7, epoch: "e1" });
  const journal = new Journal(cache);
  const three = [1, 2, 3].map(item);
  if (!(await cache.saveOps(three))) throw new Error("待发队列存不下");
  journal.part([item(4)]); // 页面关掉那一刻的一笔，只在 localStorage 里
  return `${location.origin} 写了：3 笔进 IndexedDB，1 笔进 localStorage，1 块 ${count} 笔的白板`;
}

/** 4：把这个来源下存的全部读成一段 JSON。 */
async function dump() {
  const out = { origin: location.origin, dbs: {}, ls: {} };
  for (const { name } of await indexedDB.databases()) {
    if (!name.startsWith("inksync:") && name !== "whiteboard") continue;
    const db = await openDb(name);
    const store = db.transaction("kv").objectStore("kv");
    const [keys, values] = await Promise.all([ask(store.getAllKeys()), ask(store.getAll())]);
    out.dbs[name] = keys.map((key, i) => [key, values[i]]);
    db.close();
  }
  for (const key of Object.keys(localStorage)) if (/^(inksync:|whiteboard\.)/.test(key)) out.ls[key] = localStorage.getItem(key);
  return JSON.stringify(out);
}

/** 4：写进这个来源；已经有的不动，重做一次也没关系。再用 cache.js 读回来。 */
async function take(text, base) {
  const { dbs, ls } = JSON.parse(text);
  for (const [name, rows] of Object.entries(dbs)) {
    const db = await openDb(name);
    const tx = db.transaction("kv", "readwrite");
    const store = tx.objectStore("kv");
    const mine = new Set(await ask(store.getAllKeys()));
    for (const [key, value] of rows) if (!mine.has(key)) store.put(value, key);
    await done(tx);
    db.close();
  }
  for (const [key, value] of Object.entries(ls)) if (localStorage.getItem(key) === null) localStorage.setItem(key, value);
  return readBack(base);
}

async function readBack(base) {
  const { Cache, Journal } = await import(`${base}/inksync/cache.js`);
  const cache = new Cache();
  const items = await new Journal(cache).load();
  const board = await cache.loadBoard("b1");
  const points = items.reduce((sum, item) => sum + item.op.strokes[0].p.length / 3, 0);
  return `${location.origin}：待发 ${items.map((item) => item.cid).join(" ") || "没有"}（${points} 个点），白板 ${board ? board.strokes.length : 0} 笔`;
}

async function wipe() {
  for (const db of await indexedDB.databases()) if (db.name === "inksync:") await ask(indexedDB.deleteDatabase(db.name));
  for (const key of Object.keys(localStorage)) if (key.startsWith("inksync:")) localStorage.removeItem(key);
  return "清掉了";
}
