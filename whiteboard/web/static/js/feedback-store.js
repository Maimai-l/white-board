// 没交到 Mac 的反馈和写到一半的内容，存在这台设备的浏览器里（docs/backlog/030-feedback-and-logs.md）。
//
// 和笔迹用的是同一份配额，笔迹要紧：没同步的笔迹存不下就没了，反馈的截图没了还有字。所以：
//
// - 用自己的 IndexedDB 库，不用 localStorage：那里一共约 5 MB，页面关掉前没送到的笔迹记在那里（inksync 的 cache.js）；
// - 截图加起来有上限；存截图的那一次连同一块占位的空白一起存，存得下才算，马上把占位的删掉。
//   这样存完以后至少还剩这么多地方给笔迹。iPad 上的白板是 http 地址，没有 navigator.storage，问不到还剩多少；
// - 存不下时只存字。

const DB = "whiteboard-feedback";
const SPARE = 4 << 20; // 存完截图以后至少还要剩下的（字节）：几千笔
const MOST_SCREENS = 16 << 20; // 截图一共最多这么多（字节）
const MOST_ITEMS = 20; // 再多的只存字

const done = (tx) =>
  new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = tx.onabort = () => reject(tx.error || new Error("没有存下"));
  });

const answer = (request) =>
  new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

export class FeedbackStore {
  constructor(reportError) {
    this.reportError = reportError;
    this.opening = null;
  }

  open() {
    if (this.opening) return this.opening;
    const opening = new Promise((resolve, reject) => {
      const request = indexedDB.open(DB, 1);
      request.onupgradeneeded = () => {
        request.result.createObjectStore("items", { keyPath: "id" });
        request.result.createObjectStore("more"); // draft 写到一半的，spare 占位的
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    this.opening = opening;
    const forget = () => {
      if (this.opening === opening) this.opening = null;
    };
    opening.then((db) => {
      db.onclose = forget; // 系统关掉的（iPad 上切到后台很久）
      db.onversionchange = () => (db.close(), forget());
      // 上次存到一半页面就没了的话，占位的还在
      const left = db.transaction("more", "readwrite");
      left.onabort = () => this.reportError("feedback-store.open 这台设备上的反馈读不了或者存不下", { message: String(left.error) });
      left.objectStore("more").delete("spare");
    }, forget);
    return opening;
  }

  /** 开一个事务做一件事。系统把库关了又没有通知时，重新打开一次。 */
  async run(names, mode, work) {
    for (let again = false; ; again = true) {
      const db = await this.open();
      try {
        const tx = db.transaction(names, mode);
        const finished = done(tx);
        const value = work(tx);
        await finished;
        return await value;
      } catch (err) {
        if (again || !err || err.name !== "InvalidStateError") throw err;
        this.opening = null;
      }
    }
  }

  /** 还没交到 Mac 的，先交的在前。 */
  async items() {
    try {
      const items = await this.run(["items"], "readonly", (tx) => answer(tx.objectStore("items").getAll()));
      return items
        .sort((a, b) => a.submitted_at - b.submitted_at)
        .map((item) => ({ ...item, screen: item.screen ? new Blob([item.screen], { type: "image/png" }) : null }));
    } catch (err) {
      this.reportError("feedback-store.items 这台设备上的反馈读不了或者存不下", { message: String(err) });
      return [];
    }
  }

  /** 存一份。返回 ``"all"``、``"words"``（截图没有存下），或者 null（什么都没存下）。 */
  async keep(item) {
    let screen = null;
    try {
      // 存字节，不存 Blob：WebKit 的 IndexedDB 里 Blob 出过取不出来的毛病
      screen = item.screen ? await item.screen.arrayBuffer() : null;
      const others = (await this.items()).filter((other) => other.id !== item.id);
      const used = others.reduce((sum, other) => sum + (other.screen ? other.screen.size : 0), 0);
      if (screen && others.length < MOST_ITEMS && used + screen.byteLength <= MOST_SCREENS) {
        await this.put({ ...item, screen }, new ArrayBuffer(SPARE));
        return "all";
      }
    } catch (err) {
      this.reportError("feedback-store.keep 这台设备上的反馈读不了或者存不下", { message: String(err) });
    }
    try {
      await this.put({ ...item, screen: null }, null);
      return screen ? "words" : "all";
    } catch (err) {
      this.reportError("feedback-store.keep 这台设备上的反馈读不了或者存不下", { message: String(err) });
      return null;
    }
  }

  async put(item, spare) {
    await this.run(["items", "more"], "readwrite", (tx) => {
      tx.objectStore("items").put(item);
      if (spare) tx.objectStore("more").put(spare, "spare");
    });
    if (spare) await this.run(["more"], "readwrite", (tx) => void tx.objectStore("more").delete("spare"));
  }

  async remove(id) {
    try {
      await this.run(["items"], "readwrite", (tx) => void tx.objectStore("items").delete(id));
    } catch (err) {
      this.reportError("feedback-store.remove 这台设备上的反馈读不了或者存不下", { message: String(err) }); // 忽略：下次再交一遍，编号一样，Mac 认得
    }
  }

  /** 写到一半的 ``{ id, text, off }``，没有是 null。 */
  async draft() {
    try {
      return (await this.run(["more"], "readonly", (tx) => answer(tx.objectStore("more").get("draft")))) || null;
    } catch (err) {
      this.reportError("feedback-store.draft 这台设备上的反馈读不了或者存不下", { message: String(err) });
      return null;
    }
  }

  async saveDraft(draft) {
    try {
      await this.run(["more"], "readwrite", (tx) => {
        if (draft) tx.objectStore("more").put(draft, "draft");
        else tx.objectStore("more").delete("draft");
      });
    } catch (err) {
      this.reportError("feedback-store.saveDraft 这台设备上的反馈读不了或者存不下", { message: String(err) });
    }
  }
}
