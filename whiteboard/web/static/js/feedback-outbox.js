// 反馈从页面到 Mac 的这一段（docs/backlog/030-feedback-and-logs.md）：交给 Mac；交不到时存在这台设备上，
// 连接以后自动再交，同一份一直用同一个编号，Mac 靠它认出重复的。Mac 收下以后存在 Mac 上，由 Mac 发出去。
//
// 这里只管先后和重试，不碰页面：怎么请求（post、ask）、存在哪（store）、说什么（say）都由外面给，
// 测试在 tests/js/feedback-outbox.test.mjs。

// 点了提交最多等 Mac 这么久（毫秒）。过了就先存在这台设备上、关窗口，接着在后台交
export const PATIENCE_MS = 800;
// Mac 连着、却没有交成：隔这么久再试（毫秒），每次加倍
const RETRY_MS = 5000;
const RETRY_MOST_MS = 15 * 60 * 1000;
// 记着最近这么多份的状态通知：通知可能比提交的返回先到
const HEARD_MOST = 50;

const LOST = { lost: true };

export class Outbox {
  /**
   * ``post(item, signal)`` 交一份：``{ state }`` 收下了，``{ refused: 原因 }`` Mac 说存不了，``{ lost: true }`` 没有交到；
   * ``ask(id)`` 问一份的状态，不知道是 null；
   * ``store`` 是这台设备上的（feedback-store.js）：``items()``、``keep(item)``（返回 "all"、"words" 只存下了字、null 没存下）、
   * ``remove(id)``；
   * ``say(id, state, item)`` 状态变了：Mac 说的几种（sending、network、login、sent），加上 ``mac``（等着连接）、
   * ``refused``（关了窗口之后 Mac 才说存不了，``item`` 是原因）。
   */
  constructor({ store, post, ask, say, setTimer = (run, ms) => setTimeout(run, ms), clearTimer = (timer) => clearTimeout(timer) }) {
    Object.assign(this, { store, post, ask, say, setTimer, clearTimer });
    this.online = false;
    this.kept = new Map(); // 存在这台设备上、还没交给 Mac 的
    this.mine = new Map(); // 从这个页面交的、还没发出去的：编号 → 状态
    this.heard = new Map(); // 收到的通知：编号 → 状态
    this.sending = new Map(); // 正在交的：编号 → AbortController
    this.taken = new Set(); // Mac 收下了的
    this.failures = 0;
    this.timer = 0;
    this.flushing = null;
  }

  /** 读出上次没交出去的。返回它们的编号。 */
  async load() {
    for (const item of await this.store.items()) if (!this.kept.has(item.id)) this.kept.set(item.id, item);
    const ids = [...this.kept.keys()];
    if (this.online) this.flush();
    return ids;
  }

  /**
   * 交一份。返回 ``{}`` 时窗口可以关了：Mac 收下了，或者存在了这台设备上；
   * ``{ refused: 原因 }`` 时哪里都没有存下，窗口不能关。原因是 Mac 说的，或者 ``device``（这台设备上存不下）。
   */
  async submit(item) {
    let result = null;
    const attempt = this.online ? this.deliver(item) : Promise.resolve(LOST);
    attempt.then((value) => (result = value));
    await Promise.race([attempt, new Promise((done) => this.setTimer(done, PATIENCE_MS))]);
    if (result && !result.lost) return result.refused ? { refused: result.refused } : {};

    const how = await this.keep(item);
    if (!how) {
      const last = result || (await attempt); // 这台设备上存不下，还在交的话就等它有结果
      if (last.state) return {};
      return { refused: last.refused || "device" };
    }
    if (result && result.state) return {}; // 存的时候刚好交到了，deliver 里已经收拾好
    if (result && result.refused) {
      this.drop(item.id); // 窗口还开着，由用户再交
      return { refused: result.refused };
    }
    const dropped = item.screen && how === "words";
    const waiting = () => {
      this.tell(item.id, "mac", { dropped });
      if (this.online) this.later();
    };
    if (result) waiting();
    else {
      this.tell(item.id, "sending");
      attempt.then((value) => {
        if (value.lost) waiting();
        else if (value.refused) this.refused(item.id, value.refused);
      });
    }
    return {};
  }

  /** 存在这台设备上。存的这一会儿里要是交到了，就不用留。 */
  async keep(item) {
    const how = await this.store.keep(item);
    if (!how) return null;
    if (this.taken.has(item.id)) this.store.remove(item.id);
    else this.kept.set(item.id, how === "words" ? { ...item, screen: null } : item);
    return how;
  }

  drop(id) {
    if (this.kept.delete(id)) this.store.remove(id);
  }

  async deliver(item) {
    const abort = new AbortController();
    this.sending.set(item.id, abort);
    let result;
    try {
      result = await this.post(item, abort.signal);
    } finally {
      this.sending.delete(item.id);
    }
    if (result.state) {
      const state = this.heard.get(item.id) || result.state;
      this.taken.add(item.id);
      this.mine.set(item.id, null);
      this.drop(item.id);
      this.tell(item.id, state);
    }
    return result;
  }

  tell(id, state, detail) {
    if (this.mine.get(id) === state) return;
    if (state === "sent") this.mine.delete(id);
    else this.mine.set(id, state);
    this.say(id, state, detail);
  }

  refused(id, reason) {
    this.say(id, "refused", reason);
    this.later();
  }

  /** 收到 Mac 的通知。返回是不是从这个页面交的。 */
  hear(id, state) {
    this.heard.delete(id);
    this.heard.set(id, state);
    if (this.heard.size > HEARD_MOST) this.heard.delete(this.heard.keys().next().value);
    // 还在交的等返回了再说，那时用的是这里记下的
    if (!this.mine.has(id) || this.sending.has(id)) return this.mine.has(id) || this.sending.has(id);
    this.tell(id, state);
    return true;
  }

  setOnline(online) {
    if (online === this.online) return;
    this.online = online;
    if (online) {
      this.failures = 0;
      this.catchUp();
      this.flush();
      return;
    }
    this.clearTimer(this.timer);
    this.timer = 0;
    // 断线之前发出去的请求多半没有回音了，不等它超时；连接以后用同一个编号再交
    for (const abort of this.sending.values()) abort.abort();
  }

  /** 断线期间的通知收不到：连接以后把没发完的各问一次。 */
  async catchUp() {
    for (const [id, was] of [...this.mine]) {
      if (this.kept.has(id)) continue;
      this.heard.delete(id);
      const state = await this.ask(id);
      if (state && !this.heard.has(id) && this.mine.get(id) === was) this.tell(id, state);
    }
  }

  /** 把存着的都交一遍，一份接一份；交不成的过一会儿再试，不挡住后面的。 */
  flush() {
    if (!this.flushing) this.flushing = this.deliverKept().finally(() => (this.flushing = null));
    return this.flushing;
  }

  async deliverKept() {
    this.clearTimer(this.timer);
    this.timer = 0;
    let failed = false;
    for (const item of [...this.kept.values()]) {
      if (!this.online) return;
      if (this.sending.has(item.id)) continue;
      const result = await this.deliver(item);
      if (!result.state) failed = true;
    }
    if (failed) this.later();
    else this.failures = 0;
  }

  later() {
    if (!this.online || this.timer) return;
    const wait = Math.min(RETRY_MS * 2 ** this.failures, RETRY_MOST_MS);
    this.failures += 1;
    this.timer = this.setTimer(() => {
      this.timer = 0;
      this.flush();
    }, wait);
  }
}
