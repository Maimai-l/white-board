// 形状识别：画完停住，这一笔变成规整的图形；先画线、再补头，合成箭头。
//
// 这里管什么时候判、变了以后怎么跟着笔走、提交什么。停顿和直线的门槛在 shape.js，认图形和画图形的
// 几何在 shape-fit.js。规则和取舍见 docs/backlog/037-shape-recognition-v2.md。
//
// 认完仍是普通的一笔（同一支笔、同一种颜色），别的设备和旧版本不用认识图形。手写的那一笔只进撤销记录。

import { drag, hookOf, joinArrow, keepInside, outline, recognize, shaftOf } from "./shape-fit.js";
import { PAUSE_MS, PAUSE_RADIUS_PX, PauseTracker } from "./shape.js";
import { evenPressure, strokeTip } from "./stroke.js";

// 记住最近写的几笔：画好几条线再一条条补头，也要找得到那条线
const TRAIL = 12;
// 还按着笔的时候每帧都要把图形整条发给对端：直边上的点少一点
export const LIVE_STEP = 64;

const pairs = (flat) => {
  const out = [];
  for (let i = 0; i + 2 < flat.length; i += 3) out.push([flat[i], flat[i + 1]]);
  return out;
};

/** 一笔力度的中位数：起笔、收笔轻的那几个点不会把整个图形带细。图形没有 ``tip``，换成它那条曲线上的值。 */
function usualForce(stroke, flat = stroke.p) {
  const forces = [];
  for (let i = 2; i < flat.length; i += 3) forces.push(flat[i]);
  forces.sort((a, b) => a - b);
  const force = forces.length ? forces[forces.length >> 1] : 0.5;
  return strokeTip(stroke) ? evenPressure(force) : force;
}

/**
 * 图形的几何按屏幕像素算，原点放在这一笔的起点：坐标很大的地方（大白板的边上）也不丢精度。
 * ``into`` 从白板坐标换进来，``out`` 换回去。
 */
function frameOf(stroke, scale) {
  const [ox, oy] = stroke.p;
  return {
    scale,
    into: ([x, y]) => [(x - ox) * scale, (y - oy) * scale],
    out: ([x, y]) => [x / scale + ox, y / scale + oy],
  };
}

const methods = {
  /** 落笔时每一笔带着的、和形状识别有关的状态。 */
  shapeState(event, x, y, screen) {
    const pause = new PauseTracker();
    pause.reset(...screen, event.timeStamp);
    return {
      // 笔尖停在哪、从什么时候起停在那里（见 notePause）。pauseWall 是同一个锚点按
      // performance.now() 记的时刻，笔停住不发事件时由每帧的 flushLive 判断
      pause,
      pauseWall: performance.now(),
      pauseChecked: null,
      penAt: [x, y], // 笔尖现在在哪（白板坐标，没有平滑过）
      // 认出来的图形（shape-fit.js），没认出来是 null。认出以后笔拖动的是图形，手写的点照旧记在 stroke 里
      shape: null,
      eaten: [], // 合成箭头用掉的那几笔（trail 里的记录）
    };
  },

  /**
   * 送进一个采样（屏幕坐标、事件时间戳），笔尖停够半秒就认一次。
   *
   * 停顿按事件自己的时间戳算，所以「停住、抬笔」这件事只看抬笔那一下的时间戳就
   * 判得出来，不依赖计时器；笔停着不发事件的那段时间由 flushLive 每帧按真实时间补判，
   * 这样笔还按着的时候就能看到它变规整（和 iPad 自带的一样）。
   */
  notePause(draw, screenX, screenY, time) {
    const anchor = draw.pause.t;
    const paused = draw.pause.feed(screenX, screenY, time);
    if (draw.pause.t !== anchor) draw.pauseWall = performance.now();
    if (paused) this.tryShape(draw, anchor);
  },

  /** 笔停着不动时不一定有事件（鼠标停住就不发），每帧按真实时间补判一次。 */
  checkPause(draw) {
    if (!this.shapeLines || draw.shape || this.replaying) return;
    if (performance.now() - draw.pauseWall >= PAUSE_MS) this.tryShape(draw, draw.pause.t);
  },

  /** 停住了：先看能不能和前面的笔合成箭头，再看这一笔本身像什么。同一次停顿只判一次。 */
  tryShape(draw, anchor) {
    if (draw.shape || draw.pauseChecked === anchor) return;
    draw.pauseChecked = anchor;
    const frame = frameOf(draw.stroke, this.viewport.scale);
    const points = this.drawnPoints(draw, frame);
    if (draw.snap) {
      // 沿着尺子画的只可能是直线，方向听尺子的，不摆正
      const line = shaftOf(points);
      if (line) this.takeShape(draw, frame, { type: "line", ...line });
      return;
    }
    if (this.joinHead(draw, frame, points, true)) return;
    const shape = recognize(points, { width: draw.stroke.w * frame.scale });
    if (shape) this.takeShape(draw, frame, shape);
  },

  /** 到现在为止画了什么（``frame`` 里的坐标），最后一点是笔尖所在的地方。 */
  drawnPoints(draw, frame) {
    return [...pairs(draw.stroke.p), draw.penAt].map(frame.into);
  },

  takeShape(draw, frame, shape, eaten = []) {
    draw.drawn = draw.stroke.p.length; // 图形的粗细只看到这里为止的力度，后面是在拖动
    draw.frame = frame;
    draw.base = draw.shape = this.withinPaper(draw, shape);
    draw.from = frame.into(draw.penAt);
    draw.dragged = false;
    draw.force = null;
    draw.shapeDirty = true;
    draw.eaten = eaten;
    this.showEaten(draw, false);
  },

  withinPaper({ limits, frame }, shape) {
    if (!limits) return shape;
    const [x0, y0] = frame.into([limits.x0, limits.y0]);
    const [x1, y1] = frame.into([limits.x1, limits.y1 === undefined ? Infinity : limits.y1]);
    return keepInside(shape, { x0, y0, x1, y1 });
  },

  /** 认出以后笔接着移动。停住时的晃动不算拖。 */
  dragShape(draw) {
    const to = draw.frame.into(draw.penAt);
    if (!draw.dragged && Math.hypot(to[0] - draw.from[0], to[1] - draw.from[1]) <= PAUSE_RADIUS_PX) return;
    draw.dragged = true;
    draw.shape = this.withinPaper(draw, drag(draw.base, draw.from, to, !draw.snap));
    draw.shapeDirty = true;
  },

  /** 图形画成普通的一笔，粗细处处一样。合成的箭头用原来那条线的粗细。 */
  shapeStroke(draw, step) {
    const { id, tool, color, w, dev } = draw.stroke;
    if (draw.force === null) {
      const shaft = draw.eaten.find((entry) => entry.shaft);
      draw.force = shaft ? usualForce(shaft.stroke) : usualForce(draw.stroke, draw.stroke.p.slice(0, draw.drawn));
    }
    const p = outline(draw.shape, { step, flat: tool === "highlighter" }).flatMap((q) => [...draw.frame.out(q), draw.force]);
    return { id, tool, color, w, p, dev };
  },

  /** 还按着笔、箭头已经显示出来时，被它用掉的那几笔先不画；抬笔提交时才真的换掉。 */
  showEaten(draw, shown) {
    if (!draw.eaten.length) return;
    const { hidden } = this.renderer;
    for (const { stroke } of draw.eaten) {
      if (shown) hidden.delete(stroke.id);
      else hidden.add(stroke.id);
    }
    this.renderer.requestFull();
  },

  /**
   * 抬笔了，要用掉的那几笔还是原样吗。按着笔的时候别的设备挪过、擦过一截、换过颜色的，箭头已经对不上它，
   * 换掉还会把人家改过的删掉：不合成。整条被别的设备擦掉的不算，箭头完整留着。
   */
  checkEaten(draw) {
    if (!draw.eaten.every(({ stroke }) => !this.getStroke(stroke.id) || this.untouched(stroke))) this.unjoin(draw);
  },

  /** 这台设备自己撤销或重做了一步：箭头用掉的笔被撤销掉了，马上散开，不等抬笔。 */
  afterHistory() {
    const { draw } = this;
    if (draw && draw.eaten.some(({ stroke }) => !this.getStroke(stroke.id))) this.unjoin(draw);
  },

  /** 不合成了：换下去的几笔画回来，头照手写的样子接着写。 */
  unjoin(draw) {
    this.showEaten(draw, true);
    draw.shape = null;
    draw.eaten = [];
    this.pendingLive = [];
    this.renderer.setLive("local", draw.stroke);
    this.hooks.onLiveRestart?.(draw.stroke);
  },

  // ------------------------------------------------------------- 先线后头

  /** 写完一笔记下来，之后补头时要找它。``shape`` 是认出来的图形，坐标换成白板坐标。 */
  remember(stroke, draw = null) {
    if (!this.shapeLines) return;
    const entry = { stroke, shape: draw ? draw.shape.type : null };
    if (draw && (entry.shape === "line" || entry.shape === "arrow")) {
      entry.ends = [draw.shape.a, draw.shape.b].map(draw.frame.out);
      entry.half = draw.shape.half || 0;
      entry.head = (draw.shape.head || 0) / draw.frame.scale;
    }
    this.trail.push(entry);
    if (this.trail.length > TRAIL) this.trail.shift();
  },

  /** 抬笔了，没停住：是不是给前面的线补的头。 */
  joinLifted(draw) {
    if (!this.trail.length) return;
    const frame = frameOf(draw.stroke, this.viewport.scale);
    this.joinHead(draw, frame, pairs(draw.stroke.p).map(frame.into), false);
  },

  /** 这一笔还原样在板上：没擦掉、没擦过一截、没挪过、没换过笔和颜色。存盘按 1/8 取整，差这么多还算没挪过。 */
  untouched(stroke) {
    const now = this.getStroke(stroke.id);
    if (!now || now.m || now.cut || now.p.length !== stroke.p.length) return false;
    if (now.tool !== stroke.tool || now.color !== stroke.color || now.w !== stroke.w) return false;
    const ends = [0, 1, now.p.length - 3, now.p.length - 2];
    return ends.every((at) => Math.abs(now.p[at] - stroke.p[at]) <= 0.1);
  },

  /**
   * 最近写的、现在还原样在板上的几笔，由新到旧。擦掉的、撤销掉的、挪过的、别的设备擦掉的都不算；
   * 换过笔、颜色或粗细的也不和这一笔合。
   */
  nearby(draw, frame) {
    const { tool, color, w } = draw.stroke;
    const out = [];
    for (let i = this.trail.length - 1; i >= 0; i--) {
      const { stroke, shape, ends, half, head } = this.trail[i];
      if (!this.untouched(stroke)) continue;
      const alike = stroke.tool === tool && stroke.color === color && stroke.w === w;
      const line = shape === "line" || shape === "arrow" ? { a: frame.into(ends[0]), b: frame.into(ends[1]) } : null;
      out.push({
        stroke,
        shape,
        alike,
        line,
        half,
        head: head * frame.scale,
        // 只有前两笔用得到，用到才换算
        get points() {
          return pairs(stroke.p).map(frame.into);
        },
      });
    }
    return out;
  },

  /**
   * 这一笔和前面写的能不能合成箭头，能就换成箭头并返回 true。
   *
   * 直线变直以后，在一端补上 V、小三角或者两撇，抬笔就合成（``held`` 为 false）。线没有变直、先画头再
   * 画线，这两种和写字容易混，要停住（``held``）才算。只画了一撇不算，停住也不算：用直线拼三角形、
   * 平行四边形，下一条边从上一条的一端斜着出去，和一撇分不开，等第二撇画了再合。
   */
  joinHead(draw, frame, points, held) {
    const near = this.nearby(draw, frame);
    const [a, b] = near;
    if (!a || !a.alike) return false;
    const width = draw.stroke.w * frame.scale;
    const join = (line, drawn, straight) => joinArrow(line, drawn, { width, straight });
    const take = (arrow, shaft, others = []) => {
      if (shaft) shaft.shaft = true;
      this.takeShape(draw, frame, arrow, [shaft, ...others].filter(Boolean));
      return true;
    };
    // 同一端上一左一右的两撇。两头各接一条边的是在拼多边形
    const facing = (one, two) =>
      !!one && !!two && !!one.half && one.half === -two.half && Math.hypot(one.a[0] - two.a[0], one.a[1] - two.a[1]) < 1;
    const whole = (arrow) => {
      const { half, ...rest } = arrow;
      return rest;
    };

    // 已经有一侧倒钩的箭头（停住认出来的，或者手画的），补另一侧
    const partial = a.shape === "arrow" ? a.half && { ...a.line, half: a.half, head: a.head } : !a.shape && hookOf(a.points, width);
    if (partial && partial.half) {
      const other = join(partial, points, a.shape === "arrow");
      if (facing(partial, other)) return take({ ...whole(other), head: Math.max(partial.head, other.head) }, a);
    }
    for (const one of near) {
      if (one.shape !== "line" || !one.alike) continue;
      const arrow = join(one.line, points, true);
      if (!arrow) continue;
      if (!arrow.half) return take(arrow, one);
      if (one !== a && facing(join(one.line, a.points, true), arrow)) return take(whole(arrow), one, [a]);
    }
    if (!held) return false;

    // 没变直的手画线，补头时停住
    const handLine = (one) => (one && one.alike && !one.shape ? shaftOf(one.points) : null);
    const first = handLine(a);
    const arrow = first && join(first, points);
    if (arrow && !arrow.half) return take(arrow, a);
    const second = handLine(b);
    const barb = second && join(second, points);
    if (barb && facing(join(second, a.points), barb)) return take(whole(barb), b, [a]);

    // 先画头，再画线
    const mine = shaftOf(points);
    if (!mine) return false;
    const heads = [a, b].map((one) => (one && one.alike && one.shape !== "arrow" ? join(mine, one.points) : null));
    if (heads[0] && !heads[0].half) return take(heads[0], null, [a]);
    if (facing(...heads)) return take(whole(heads[0]), null, [a, b]);
    return false;
  },
};

/** 把形状识别的方法装到 InputController 上。 */
export function installShape(prototype) {
  Object.assign(prototype, methods);
}
