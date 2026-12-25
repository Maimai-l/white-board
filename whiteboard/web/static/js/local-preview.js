// 手上拖着、裁着的几样东西：过程中只改本机的画面，做完才发一次。套索、文字框、图片都用它。
//
// 过程中的样子直接写在白板内容里（画布、别的界面都照它画），所以要另外记着「原来是什么样」。原来的样子不能只在手势
// 开始时抄一份：做到一半，别的设备可能改了同一样东西，前面可能插了一页、它整个挪了位置，断线重连后整块内容可能换过。
// 拿旧的那份写回去，东西就落到别的页上，或者这台和别的设备从此不一样。
//
// 所以每次都看现在放着的还是不是这里上一次放上去的那一份：
//   * 是：没有人动过，原来的样子就是记着的那份；
//   * 不是：外面换过了。现在放着的才是真的内容，不往回写。
//
//   hold(ids)     开始：记下它们现在的样子
//   show(strokes) 换成过程中的样子（只换没有被外面动过的）
//   disturbed()   外面动过哪几样
//   restore()     做完或者不做了：退回原来的样子，被外面动过的不管
//
// 白板内容的每次变化（change、synced 两个事件；整块换掉只有 synced）之后，用它的一方都要问一次 disturbed。

import { COMMON } from "/inksync/kinds.js";
import { plainStroke } from "/inksync/util.js";

/**
 * 层叠序号不算：自己放上去的东西，回执到了会换成正式的。分组和锁定也不算：别的设备改了它们，手上的接着做，写回去的
 * 也不带它们（boardstate.js 的 update）。下划线开头的是画的时候算出来的缓存。
 */
const counts = (key) => key !== "n" && !COMMON.includes(key) && !key.startsWith("_");

/** 现在放着的 ``now`` 还是当初放上去的那一份吗。遮罩会直接换在同一个对象上，所以逐项看。 */
function untouched(now, seen) {
  const keys = Object.keys(now).filter(counts);
  return keys.length === Object.keys(seen).length && keys.every((key) => now[key] === seen[key]);
}

const look = (stroke) => Object.fromEntries(Object.entries(stroke).filter(([key]) => counts(key)));

// 服务端存的时候坐标取到八分之一（codec.py 的 QUANT），插删页时取到三位小数（doc_pages.py）：差这么一点还是同一处
const NEAR = 0.13;
const near = (a, b) =>
  Array.isArray(a)
    ? Array.isArray(b) && a.length === b.length && a.every((v, i) => near(v, b[i]))
    : a === b || Math.abs(a - b) <= NEAR;

/** 两份内容一样吗。位置（``p``）和擦掉的地方（``m``）差一点点取整的零头不算。 */
export function sameStroke(a, b) {
  const [one, other] = [plainStroke(a), plainStroke(b)];
  const text = (stroke) => JSON.stringify({ ...stroke, n: 0, dev: 0, p: 0, m: 0, ...Object.fromEntries(COMMON.map((key) => [key, 0])) });
  return near(one.p, other.p) && near(one.m || 0, other.m || 0) && text(one) === text(other);
}

export class LocalPreview {
  constructor(app) {
    this.state = app.state;
    this.held = new Map(); // 编号 → { base: 原来的样子, seen: 上一次放上去的 }
  }

  hold(ids) {
    this.held.clear();
    for (const id of ids) {
      const now = this.state.byId.get(id);
      if (now) this.held.set(id, { base: plainStroke(now), seen: look(now) });
    }
  }

  /** 原来的样子，按选中的先后。 */
  bases() {
    return [...this.held.values()].map(({ base }) => base);
  }

  show(strokes) {
    const mine = strokes.filter(({ id }) => this.held.has(id) && this.intact(id));
    for (const stroke of this.state.update(mine)) this.held.get(stroke.id).seen = look(stroke);
  }

  intact(id) {
    const now = this.state.byId.get(id);
    return !!now && untouched(now, this.held.get(id).seen);
  }

  /**
   * 外面动过的：``gone`` 是没有了的，``changed`` 是 ``[原来的, 现在的]``。这几样不再归这里管。整块重取、内容和原来
   * 一样的不算动过，放在 ``again`` 里：现在放着的是原来的样子，要接着做的重新 show 一次。
   */
  disturbed() {
    const found = { gone: [], changed: [], again: [] };
    for (const [id, one] of [...this.held]) {
      if (this.intact(id)) continue;
      let now = this.state.byId.get(id);
      if (now && now.p === one.seen.p) {
        // 别的设备只是擦了它一块，位置还是这里放上去的：擦掉的留着，位置退回去
        this.state.update([{ ...one.base, m: now.m }]);
        now = this.state.byId.get(id);
      }
      if (now && sameStroke(now, one.base)) {
        this.held.set(id, { base: plainStroke(now), seen: look(now) });
        found.again.push(id);
        continue;
      }
      this.held.delete(id);
      if (now) found.changed.push([one.base, plainStroke(now)]);
      else found.gone.push(id);
    }
    return found;
  }

  /** 退回原来的样子，放开。``ids`` 不给就是全部。 */
  restore(ids = [...this.held.keys()]) {
    this.state.update(ids.filter((id) => this.held.has(id) && this.intact(id)).map((id) => ({ ...this.held.get(id).base })));
    for (const id of ids) this.held.delete(id);
  }
}
