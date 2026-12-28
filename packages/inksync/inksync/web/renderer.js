// 双层画布渲染。
//
// base：已提交的笔画。只在视口变化或内容变化时整屏重绘；新笔画直接增量画上去。
// live：正在书写的笔画（本机的和对端的）。每帧清空重画，保证落笔即见。

import { ImageLayers, layerBox } from "./layers.js";
import { pictureFiles } from "./picture-files.js";
import { spanOf } from "./picture-shrink.js";
import { isPicture, pictureScale } from "./pictures.js";
import { Spare, drawUnder, sheetAt, splitUnder } from "./underlay.js";
import { addMaskPath, drawStroke, inkBlend, maskBounds, strokeBBox } from "./stroke.js";
import { kindOf } from "./kinds.js";
import { TAU } from "./util.js";

const PAPER = "#ffffff";
// 纸张之外那一片。原来是 #e6e8ee，偏蓝（蓝比红高 8），和界面上那套 iOS 系统灰
// 不是一个色系；改成 systemGray5 #e5e5ea，和 css/base.css 里的 --surface（#f2f2f7，
// 也就是 systemGray6）同族，只差明度。
const OUTSIDE = "#e5e5ea";
// 拖动时画布不重画，只用 CSS 挪（见 followView）。挪动停下这么久、或者离上次补画过了
// 这么久，就把露出来的边补上
const SETTLE_IDLE_MS = 60;
const SETTLE_EVERY_MS = 250;
// 停下这么久才把页上的小图换成清楚的：连着翻页时两下之间会顿一下，那时换图正好卡住下一下
const SWAP_IDLE_MS = 120;
// 动着的时候隔这么久重新算一次该取哪些页图
const PLAN_EVERY_MS = 50;
// 纸的边缘不描线，改成一层投影：线在高分屏上是一根硬边，纸看着像贴在底色上；
// 投影才有纸浮在上面的意思。颜色用 iOS 分隔线那一套的基色 rgb(60,60,67)。
const SHADOW = "rgba(60, 60, 67, .2)";
const SHADOW_BLUR = 16;
const SHADOW_LIFT = 3;
const LINE = "#d7dbe6";
const GRID_STEP = 40;
const MIN_PATTERN_PX = 14;
const MAX_DPR = 2.5;

/** 缩小时把网格逐级合并，避免糊成一片灰；返回屏幕像素步长。 */
function patternStep(scale) {
  let step = GRID_STEP * scale;
  if (step <= 0) return 0;
  while (step < MIN_PATTERN_PX) step *= 2;
  return step;
}

/**
 * 画无限延伸的背景纹理。
 *
 * `tx`/`ty` 是世界原点在目标画布上的位置，纹理据此对齐，所以平移缩放之后
 * 线条仍然落在同样的世界坐标上。
 */
function drawPattern(ctx, kind, scale, tx, ty, width, height) {
  const step = patternStep(scale);
  if (kind === "blank" || step < 6) return;
  const offsetX = ((tx % step) + step) % step;
  const offsetY = ((ty % step) + step) % step;

  ctx.save();
  ctx.strokeStyle = LINE;
  ctx.fillStyle = LINE;
  ctx.lineWidth = Math.max(0.5, Math.min(1, scale));
  if (kind === "dots") {
    const radius = Math.max(0.8, Math.min(1.8, 1.2 * scale));
    for (let x = offsetX; x <= width; x += step) {
      for (let y = offsetY; y <= height; y += step) {
        ctx.beginPath();
        ctx.arc(x, y, radius, 0, TAU);
        ctx.fill();
      }
    }
  } else {
    ctx.beginPath();
    if (kind === "grid") {
      for (let x = offsetX; x <= width; x += step) {
        ctx.moveTo(Math.round(x) + 0.5, 0);
        ctx.lineTo(Math.round(x) + 0.5, height);
      }
    }
    for (let y = offsetY; y <= height; y += step) {
      ctx.moveTo(0, Math.round(y) + 0.5);
      ctx.lineTo(width, Math.round(y) + 0.5);
    }
    ctx.stroke();
  }
  ctx.restore();
}

/** 背景样式：``meta.background`` 是 ``{pattern, paper}``（1.0.x 是字符串）。 */
export function backgroundOf(meta) {
  const background = meta && meta.background;
  if (typeof background === "string") return { pattern: background, paper: PAPER };
  return {
    pattern: (background && background.pattern) || (meta ? "grid" : "blank"),
    paper: (background && background.paper) || PAPER,
  };
}

function strokeRect(stroke) {
  const box = strokeBBox(stroke);
  return [box.x0, box.y0, box.x1, box.y1];
}

/**
 * 一笔底下的纸是不是深色的：荧光笔在深色纸上换一种混色，见 stroke.js 的 inkBlend。
 *
 * 纸色只用在普通白板和文档板的空白页上，文档自己的页总是浅的。文档板上一笔算哪一页看它的中间，
 * 和导出一样（docs.group_by_page）。
 */
function paperUnder(state) {
  const { paper } = backgroundOf(state.meta);
  const channel = (at) => parseInt(paper.slice(at, at + 2), 16) || 0;
  const dark = /^#[0-9a-f]{6}$/i.test(paper) && 0.299 * channel(1) + 0.587 * channel(3) + 0.114 * channel(5) < 128;
  const sheets = dark ? state.layers.filter((layer) => layer.sheet) : [];
  if (!sheets.length) return () => dark;
  const boxes = sheets.map((sheet) => layerBox(sheet));
  return (stroke) => {
    if (stroke.tool !== "highlighter") return false;
    const box = strokeBBox(stroke);
    return !sheets[sheetAt(boxes, (box.y0 + box.y1) / 2)].src;
  };
}

/** 各页的位置，没有分页是空的。 */
function sheetBoxes(layers) {
  return layers.filter((layer) => layer.sheet).map((layer) => layerBox(layer));
}

/** 两个包围盒有没有交叠。 */
function overlaps(a, b) {
  return !(a.x1 < b.x0 || a.x0 > b.x1 || a.y1 < b.y0 || a.y0 > b.y1);
}

/**
 * 按层叠顺序画一批笔画（不含笔迹下面的图片，那些算背景，见 underlay.js），并把被橡皮啃掉的地方用背景补回去。
 *
 * 为什么是「把背景画回去」而不是「从墨迹里减掉」：减掉一组互相重叠的胶囊做不到。
 * even-odd 算的是对称差不是并集，而一次拖动里相邻两段胶囊在共用的那个圆端点处
 * 必然重叠，重叠处被算两次成了偶数、判定成「不擦」，擦痕就成了一排断开的小块；
 * nonzero 换个绕向也减不干净。反过来，把并集**填**出来是容易的：同向绕的子路径
 * 用 nonzero 正好就是并集。
 *
 * 顺序上：一条笔画的遮罩可以盖住它自己和它下面的笔画——下面那些当时被同一下橡皮
 * 一起擦到了，盖住是对的；它上面的笔画是擦完之后才画的，不能盖。所以遇到一条压在
 * 待补区域上、自己又没有遮罩的笔画时，先把背景补上再画它。
 *
 * 橡皮擦不掉的（文字框）例外：压在下面的字没有一起被擦到，补完背景要在同一块里再画一遍，
 * 不然擦掉写在字上的批注，屏幕上的字也跟着没了（数据和导出里都还在）。
 *
 * 同一下橡皮擦到的那些笔画在层叠顺序上通常是连着的，所以这里攒成一批补一次，
 * 而不是每条笔画补一次。
 */
function paintStrokes(ctx, strokes, repaintBackground, isDark) {
  let path = null;
  let box = null;
  const kept = []; // 已经画过的、橡皮擦不掉的
  const flush = () => {
    if (!path) return;
    ctx.save();
    ctx.clip(path);
    ctx.save();
    repaintBackground(ctx, box);
    ctx.restore();
    for (const stroke of kept) if (overlaps(strokeBBox(stroke), box)) drawStroke(ctx, stroke);
    ctx.restore();
    path = null;
    box = null;
  };
  for (const stroke of strokes) {
    const { erase } = kindOf(stroke);
    const masked = erase && stroke.m && stroke.m.length; // 擦不掉的带着遮罩：不是挖下面这些的
    if (box && !masked && overlaps(strokeBBox(stroke), box)) flush();
    drawStroke(ctx, stroke, inkBlend(stroke, isDark(stroke)));
    if (!erase) kept.push(stroke);
    if (!masked) continue;
    if (!path) path = new Path2D();
    addMaskPath(path, stroke);
    const grown = maskBounds(stroke.m);
    if (!box) box = grown;
    else {
      box.x0 = Math.min(box.x0, grown.x0);
      box.y0 = Math.min(box.y0, grown.y0);
      box.x1 = Math.max(box.x1, grown.x1);
      box.y1 = Math.max(box.y1, grown.y1);
    }
  }
  flush();
}

export class Renderer {
  constructor(baseCanvas, liveCanvas, state, viewport) {
    this.hidden = new Set();
    this.base = baseCanvas;
    // 拖动、缩放时用 CSS 挪这张画布（followView），按左上角算
    this.base.style.transformOrigin = "0 0";
    this.live = liveCanvas;
    this.baseCtx = baseCanvas.getContext("2d", { alpha: false });
    // 实时层**不要**开 desynchronized。试过，为的是「延迟低一点、慢帧上少丢指针
    // 事件」，结果是：采样率一点没变（面板上的「新位置」还是 64/s），而写字时
    // 出现闪烁。原因在 drawLive——它每帧先 clearRect 掉上一帧的范围再重画整条
    // 实时笔画，而 desynchronized 绕开了合成器同步，清和画之间的中间状态会被
    // 显示出来。要再试的话先把 drawLive 改成不清空重画。
    this.liveCtx = liveCanvas.getContext("2d");
    this.state = state;
    this.viewport = viewport;
    this.dpr = 1;
    this.viewW = 0;
    this.viewH = 0;
    this.fullDirty = true;
    this.liveStrokes = new Map();
    this.cursor = null;
    this._liveDrawn = false;
    this._liveClip = null;
    this.dirty = null;
    // 视野变了（平移、缩放）。只是平移的话不整屏重画：把画好的内容挪过去，只补露出来的边。
    this.viewDirty = false;
    // 底层画布现在画的是哪个视野（取整到设备像素后的），挪内容时按它算位移
    this.drawn = null;
    // 正在补的那一块（CSS 像素），只在 redrawScreen 里有
    this.clipRect = null;
    // 拖动中底层画布被 CSS 挪了多少（CSS 像素）；null 是没挪。挪着的时候画布上的内容
    // 还是按 drawn 那个视野画的
    this.offset = null;
    this.movedAt = 0;
    this.settledAt = 0;
    // 画了几次：整屏、挪动后补边、补块，以及拖动中只用 CSS 挪的帧。测试和性能面板看
    this.stats = { full: 0, scroll: 0, rect: 0, moved: 0, page: 0 };
    // 图片层（题图、文档页）。有新的图能画了只记下来，由 paintImages 挑时候画那一页
    this.images = new ImageLayers(() => {
      this.imagesDirty = true;
    });
    this.imagesDirty = false;
    this.plannedAt = 0;
    this.spare = new Spare();
    // 刚能画、或者换成更清楚的图片（笔迹下面那种，不是图片层），等手停了重画它占的地方
    this.arrived = new Set();
    this.unlisten = pictureFiles.listen((src) => this.arrived.add(src));
    // 屏幕上的每一层现在画的是多宽的图（0：还没有图）。补边补出来的几条不一样时记最糊的
    this.painted = new Map();
    this.resize();
  }

  resize() {
    const rect = this.base.getBoundingClientRect();
    this.viewW = Math.max(1, Math.round(rect.width));
    this.viewH = Math.max(1, Math.round(rect.height));
    this.dpr = Math.min(window.devicePixelRatio || 1, MAX_DPR);
    for (const canvas of [this.base, this.live]) {
      canvas.width = Math.round(this.viewW * this.dpr);
      canvas.height = Math.round(this.viewH * this.dpr);
    }
    this._liveClip = null;
    this.fullDirty = true;
    this.drawn = null;
    this.setOffset(null);
  }

  /** 不用这块画布了：图片到了不再通知它。 */
  close() {
    this.unlisten();
  }

  /** 用 CSS 把底层画布挪到位（拖动中，见 followView）；null 是放回原处。 */
  setOffset(offset) {
    this.offset = offset;
    if (!offset) this.base.style.transform = "";
    else if (offset.k === 1) this.base.style.transform = `translate3d(${offset.x}px, ${offset.y}px, 0)`;
    else this.base.style.transform = `translate3d(${offset.x}px, ${offset.y}px, 0) scale(${offset.k})`;
  }

  requestFull() {
    this.fullDirty = true;
    this.dirty = null;
  }

  /** 视野变了：平移时挪已画好的内容，缩放或挪得太远时整屏重画（见 tick）。 */
  requestView() {
    this.viewDirty = true;
  }

  /**
   * 画布的像素大小还对不对得上它在屏幕上的大小。对得上返回 null；对不上返回一份说明，
   * 写进诊断（窗口、visualViewport、像素比），用来查是哪种情况漏掉了 resize。
   */
  sizeMismatch() {
    const width = this.base.clientWidth;
    const height = this.base.clientHeight;
    if (!width || !height) return null; // 还没排版或者藏起来了
    const dpr = Math.min(window.devicePixelRatio || 1, MAX_DPR);
    if (Math.abs(width - this.viewW) <= 1 && Math.abs(height - this.viewH) <= 1 && dpr === this.dpr) return null;
    const vv = window.visualViewport;
    return {
      was: [this.viewW, this.viewH, this.dpr],
      now: [width, height, dpr],
      inner: [innerWidth, innerHeight],
      visual: vv ? [Math.round(vv.width), Math.round(vv.height), Math.round(vv.offsetLeft), Math.round(vv.offsetTop), vv.scale] : null,
    };
  }

  /**
   * 只重画世界坐标里的这一块。擦除用它：整屏重绘是「和白板上一共有多少笔成正比」，
   * 几千笔的板上一次就要十几毫秒，而擦除每一帧都要重来一次——iPad 上就是这里卡。
   *
   * 加笔画有 drawCommitted 可以直接往上叠，删笔画不行：墨迹已经合成在底图里了，
   * 只能把那一块连背景一起重画。好在有了空间索引，重画一小块只需要碰到那一小块
   * 里的笔画。
   */
  requestRect(x0, y0, x1, y1) {
    if (this.fullDirty) return;
    const box = this.dirty;
    if (!box) {
      this.dirty = { x0, y0, x1, y1 };
      return;
    }
    if (x0 < box.x0) box.x0 = x0;
    if (y0 < box.y0) box.y0 = y0;
    if (x1 > box.x1) box.x1 = x1;
    if (y1 > box.y1) box.y1 = y1;
  }

  _applyTransform(ctx) {
    const { scale, x, y } = this.viewport;
    ctx.setTransform(scale * this.dpr, 0, 0, scale * this.dpr, x * this.dpr, y * this.dpr);
  }

  // ------------------------------------------------------------------ 背景

  /** 铺一张纸，四周带投影。投影是屏幕像素单位的，不跟着缩放变。 */
  paintPaper(ctx, left, top, width, height, color = PAPER) {
    // 只补一小块、而这块整个在纸里面时，投影根本看不见：直接铺纸色。大矩形算模糊投影很贵，
    // 文档板翻页时每帧都要补边，每一页都算一遍投影就卡了。
    const clip = this.clipRect;
    if (clip && clip.left >= left && clip.right <= left + width && clip.top >= top && clip.bottom <= top + height) {
      ctx.fillStyle = color;
      ctx.fillRect(clip.left, clip.top, clip.right - clip.left, clip.bottom - clip.top);
      return;
    }
    ctx.save();
    ctx.shadowColor = SHADOW;
    ctx.shadowBlur = SHADOW_BLUR;
    ctx.shadowOffsetY = SHADOW_LIFT;
    ctx.fillStyle = color;
    ctx.fillRect(left, top, width, height);
    ctx.restore();
  }

  pageRect() {
    const limits = this.state.limits;
    if (!limits) return null;
    const { scale, x, y } = this.viewport;
    const left = x + limits.x0 * scale;
    const top = y + limits.y0 * scale;
    return {
      left,
      top,
      width: (limits.x1 - limits.x0) * scale,
      height:
        limits.y1 === undefined
          ? this.viewH - Math.min(top, 0) + 2
          : (limits.y1 - limits.y0) * scale,
      open: limits.y1 === undefined,
    };
  }

  /**
   * 把后续绘制限制在纸上；返回是否需要 restore。
   *
   * 有纸张图片层（``sheet``，例如文档板的一页页）时，纸就是这些页：页与页之间的空隙和页外
   * 是底色，笔迹写出页边的部分不显示（和导出时裁掉的一致）。没有纸张层时是画布范围
   * （column、fixed 画布）。
   */
  clipToPage(ctx) {
    const sheets = this.state.layers.filter((layer) => layer.sheet);
    if (sheets.length) {
      const { scale, x, y } = this.viewport;
      ctx.save();
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      ctx.beginPath();
      // 只放屏幕上（或正在补的那一块里）看得见的页。几十页的矩形拼成的裁剪区域，每次
      // save 都要整屏算一遍蒙版：文档板翻页时这一项占了九成以上的时间。
      const area = this.clipRect || { left: 0, top: 0, right: this.viewW, bottom: this.viewH };
      for (const layer of sheets) {
        const left = layer.x * scale + x;
        const top = layer.y * scale + y;
        const width = layer.width * scale;
        const height = (layer.height || layer.width) * scale;
        if (left > area.right || top > area.bottom || left + width < area.left || top + height < area.top) continue;
        ctx.rect(left, top, width, height);
      }
      ctx.clip();
      return true;
    }
    const page = this.pageRect();
    if (!page) return false;
    ctx.save();
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.beginPath();
    ctx.rect(page.left, page.top, page.width, page.height);
    ctx.clip();
    return true;
  }

  /** 这一帧要用的图片层：换了白板或图片层就重新来，并按视野加载。 */
  syncImages() {
    const layers = this.state.layers;
    this.images.setLayers(this.state.id, layers);
    if (layers.length) {
      const view = this.viewport.visibleRect(this.viewW, this.viewH);
      const now = performance.now();
      this.plannedAt = now;
      this.images.update(view, this.viewport.scale, this.dpr, this.moving(now), now);
    }
    return layers;
  }

  /**
   * 视野还在动：手指拖着、松手后在滑，或者刚停下一小会儿。这一帧刚挪了、还没画的也算：一帧拖得久了，
   * 只看上次是什么时候动的，会以为手已经停了。
   */
  moving(now) {
    return this.viewDirty || (this.movedAt > 0 && now - this.movedAt < SETTLE_IDLE_MS);
  }

  /**
   * 新到的页图什么时候画上去。手没停时不为它重画：动着的时候画一整页要整屏处理一次像素，
   * 拖动就顿一下（backlog 031）。停下之后，还是白纸的页马上画，糊的等 SWAP_IDLE_MS 再换清楚的；
   * 只重画那一页在屏幕上的部分。
   */
  paintImages(now) {
    const layers = this.state.layers;
    if (!layers.length) return;
    const moving = this.moving(now);
    // 停下之后还要再算两回：刚停下时，以及「翻得飞快」过去之后（那时才去要清楚的图）
    if (moving || this.images.motion.fast ? now - this.plannedAt >= PLAN_EVERY_MS : this.wasMoving) this.syncImages();
    if (this.imagesDirty && !moving) this.syncImages(); // 恢复取图、重新连上：没有动过也要重新算
    this.wasMoving = moving;
    if (!this.imagesDirty || moving || this.offset || this.fullDirty) return;
    const idle = now - this.movedAt >= SWAP_IDLE_MS;
    let waiting = false;
    for (const [index, width] of [...this.painted]) {
      const best = this.images.sharpness(index);
      if (best <= width) continue;
      if (width && !idle) {
        waiting = true;
        continue;
      }
      this.stats.page += 1;
      if (!(layers[index].height > 0)) {
        this.requestFull(); // 没给高度的图取到之后才知道多高，占的地方变了
        break;
      }
      const box = this.images.box(index);
      this.requestRect(box.x, box.y, box.x + box.w, box.y + box.h);
    }
    this.imagesDirty = waiting;
  }

  /** 图片到了：只重画它们占的地方。和页图一样，手没停时不为它重画。 */
  paintPictures(now) {
    if (!this.arrived.size || this.moving(now) || this.offset) return;
    for (const stroke of this.fullDirty ? [] : this.state.strokes) {
      if (isPicture(stroke) && this.arrived.has(stroke.src)) this.requestRect(...strokeRect(stroke));
    }
    this.arrived.clear();
  }

  /** 这一页（或它落在 clipRect 里的那一条）刚画上了 ``width`` 宽的图。 */
  notePainted(index, width, left, top, right, bottom) {
    const clip = this.clipRect;
    const whole =
      !clip ||
      (clip.left <= Math.max(0, left) &&
        clip.top <= Math.max(0, top) &&
        clip.right >= Math.min(this.viewW, right) &&
        clip.bottom >= Math.min(this.viewH, bottom));
    const before = this.painted.get(index);
    this.painted.set(index, whole || before === undefined ? width : Math.min(before, width));
  }

  /**
   * 画图片层。``which``：``below``（笔迹下方，不含 sheet）、``sheets``（带纸张的层）或
   * ``above``（笔迹上方）。坐标是屏幕像素（调用方已设好 dpr 变换）。
   */
  drawImages(ctx, which) {
    const layers = this.state.layers;
    if (!layers.length) return;
    const { scale, x, y } = this.viewport;
    const view = this.viewport.visibleRect(this.viewW, this.viewH);
    const { paper, pattern } = backgroundOf(this.state.meta);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    for (let index = 0; index < layers.length; index++) {
      const layer = layers[index];
      const above = layer.z === "above";
      if (which === "above" ? !above : above) continue;
      if ((which === "sheets") !== !!layer.sheet && which !== "above") continue;
      const box = this.images.box(index);
      if (box.y + box.h < view.y0 || box.y > view.y1 || box.x + box.w < view.x0 || box.x > view.x1) {
        this.painted.delete(index);
        continue;
      }
      const left = x + box.x * scale;
      const top = y + box.y * scale;
      const width = box.w * scale;
      const height = box.h * scale;
      if (layer.sheet) this.paintPaper(ctx, left, top, width, height, paper);
      if (!layer.src) {
        // 只有纸张的层（文档板上的空白页）：纸上铺这块白板的背景纹理
        if (pattern && pattern !== "blank") {
          ctx.save();
          ctx.beginPath();
          ctx.rect(left, top, width, height);
          ctx.clip();
          drawPattern(ctx, pattern, scale, x, y, this.viewW, this.viewH);
          ctx.restore();
        }
        continue;
      }
      const img = this.images.get(index);
      this.notePainted(index, this.images.sharpness(index), left, top, left + width, top + height);
      if (!img) continue;
      try {
        this.drawImagePart(ctx, img, left, top, width, height);
      } catch (err) {
        /* 忽略：图还没解码好，下一帧再说 */
      }
    }
  }

  /**
   * 画一张图片，只补一小块（clipRect）时只取图上落在这块里的那部分：整页的图缩放一遍
   * 很贵，翻页时每帧只露出一条边。源矩形四周多取几个像素，缩放时边上的取样和整张画的一样。
   */
  drawImagePart(ctx, img, left, top, width, height) {
    const clip = this.clipRect;
    const iw = img.naturalWidth || img.width;
    const ih = img.naturalHeight || img.height;
    if (!clip || !iw || !ih) {
      ctx.drawImage(img, left, top, width, height);
      return;
    }
    const kx = iw / width;
    const ky = ih / height;
    const pad = 3;
    const sx0 = Math.max(0, Math.floor((clip.left - left) * kx) - pad);
    const sy0 = Math.max(0, Math.floor((clip.top - top) * ky) - pad);
    const sx1 = Math.min(iw, Math.ceil((clip.right - left) * kx) + pad);
    const sy1 = Math.min(ih, Math.ceil((clip.bottom - top) * ky) + pad);
    if (sx1 <= sx0 || sy1 <= sy0) return;
    ctx.drawImage(img, sx0, sy0, sx1 - sx0, sy1 - sy0, left + sx0 / kx, top + sy0 / ky, (sx1 - sx0) / kx, (sy1 - sy0) / ky);
  }

  drawBackground(ctx) {
    const { scale, x, y } = this.viewport;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    const layers = this.syncImages();
    const { pattern, paper } = backgroundOf(this.state.meta);

    // 带纸张的图片层（例如文档页）：底色上一页页铺开，不画背景纹理
    if (layers.some((layer) => layer.sheet)) {
      ctx.fillStyle = OUTSIDE;
      ctx.fillRect(0, 0, this.viewW, this.viewH);
      this.drawImages(ctx, "sheets");
      this.drawImages(ctx, "below");
      return;
    }
    const page = this.pageRect();
    if (!page) {
      ctx.fillStyle = paper;
      ctx.fillRect(0, 0, this.viewW, this.viewH);
      drawPattern(ctx, pattern, scale, x, y, this.viewW, this.viewH);
      this.drawImages(ctx, "below");
      return;
    }

    // column、fixed 画布：纸张之外是底色，页首上方也不画纸。
    ctx.fillStyle = OUTSIDE;
    ctx.fillRect(0, 0, this.viewW, this.viewH);
    // column 只向下无限延伸，下边没有真正的纸边。pageRect 给的高度到屏幕底就截住了，
    // 直接画的话投影会在屏幕底下压出一条暗边，所以往下多铺出一个模糊半径。
    const tail = page.open ? SHADOW_BLUR * 2 : 0;
    this.paintPaper(ctx, page.left, page.top, page.width, page.height + tail, paper);
    ctx.save();
    ctx.beginPath();
    ctx.rect(page.left, page.top, page.width, page.height);
    ctx.clip();
    drawPattern(ctx, pattern, scale, x, y, this.viewW, this.viewH);
    this.drawImages(ctx, "below");
    ctx.restore();
  }

  /** 笔迹上方的图片层（``z: "above"``）：画在笔迹之后。 */
  drawForeground(ctx) {
    if (!this.state.layers.some((layer) => layer.z === "above")) return;
    ctx.save();
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    this.drawImages(ctx, "above");
    ctx.restore();
  }

  // ------------------------------------------------------------------ 绘制

  fullRedraw() {
    this.stats.full += 1;
    this.drawn = { scale: this.viewport.scale, x: this.viewport.x, y: this.viewport.y };
    this.setOffset(null);
    this.settledAt = performance.now();
    this.painted.clear();
    const ctx = this.baseCtx;
    this.drawBackground(ctx);
    // 拖动中画布被挪开时露出来的是它后面的底色：和这块板纸外（或纸）的颜色一致，看着
    // 只是边上还没画上内容，不会闪一下白
    const outside = this.state.layers.some((layer) => layer.sheet) || this.pageRect();
    const backdrop = outside ? OUTSIDE : backgroundOf(this.state.meta).paper;
    if (this.base.parentElement && this._backdrop !== backdrop) {
      this._backdrop = backdrop;
      this.base.parentElement.style.backgroundColor = backdrop;
    }
    const clipped = this.clipToPage(ctx);
    this._applyTransform(ctx);
    const view = this.viewport.visibleRect(this.viewW, this.viewH);
    const visible = this.state.strokes.filter((stroke) => {
      if (this.hidden.has(stroke.id)) return false;
      const bbox = strokeBBox(stroke);
      return overlaps(bbox, view);
    });
    this.paintContents(ctx, visible, view);
    if (clipped) ctx.restore();
    this.drawForeground(ctx);
    ctx.setTransform(1, 0, 0, 1, 0, 0);
  }

  /** 图片，然后是笔迹和文字。``strokes`` 按写的先后；``area`` 是要画的那一块（白板坐标）。 */
  paintContents(ctx, strokes, area) {
    const [under, rest] = splitUnder(strokes);
    const sheets = under.length ? sheetBoxes(this.state.layers) : [];
    drawUnder(ctx, under, sheets, area);
    const background = (target, box) => {
      if (!under.some((stroke) => overlaps(strokeBBox(stroke), box))) {
        this.drawBackground(target);
        return;
      }
      const { scale, x, y } = this.viewport;
      const pixels = [box.x0 * scale + x - 1, box.y0 * scale + y - 1, (box.x1 - box.x0) * scale + 2, (box.y1 - box.y0) * scale + 2];
      this.spare.fill(target, pixels.map((value) => value * this.dpr), (spare) => {
        this.drawBackground(spare);
        this._applyTransform(spare);
        drawUnder(spare, under, sheets, area);
      });
    };
    paintStrokes(ctx, rest, background, paperUnder(this.state));
  }

  /** 只重画脏矩形那一块：背景和落在里面的笔画，都夹在这块里画。 */
  redrawRect(box) {
    const { scale, x, y } = this.viewport;
    const pad = 2;
    const left = Math.max(0, Math.floor(box.x0 * scale + x) - pad);
    const top = Math.max(0, Math.floor(box.y0 * scale + y) - pad);
    const right = Math.min(this.viewW, Math.ceil(box.x1 * scale + x) + pad);
    const bottom = Math.min(this.viewH, Math.ceil(box.y1 * scale + y) + pad);
    if (right <= left || bottom <= top) return;
    // 一整屏都脏了的话，夹着画反而多一层开销，不如老老实实整屏来
    if ((right - left) * (bottom - top) > this.viewW * this.viewH * 0.6) {
      this.fullRedraw();
      return;
    }
    this.redrawScreen(left, top, right, bottom);
  }

  /** 重画屏幕上的一块（CSS 像素）：背景和落在里面的笔画，都夹在这块里画。 */
  redrawScreen(left, top, right, bottom) {
    this.stats.rect += 1;
    const ctx = this.baseCtx;
    const [wx0, wy0] = this.viewport.toWorld(left, top);
    const [wx1, wy1] = this.viewport.toWorld(right, bottom);
    const box = { x0: wx0, y0: wy0, x1: wx1, y1: wy1 };
    ctx.save();
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.beginPath();
    ctx.rect(left, top, right - left, bottom - top);
    ctx.clip();
    // 这一块之外不会画上去：图片和纸的投影按它少画（drawImagePart、paintPaper）
    this.clipRect = { left, top, right, bottom };
    try {
      this.paintScreen(ctx, box);
    } finally {
      this.clipRect = null;
    }
    ctx.restore();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
  }

  paintScreen(ctx, box) {
    this.drawBackground(ctx);
    const clipped = this.clipToPage(ctx);
    this._applyTransform(ctx);
    const inside = this.state.near(box.x0, box.y0, box.x1, box.y1, 0).filter((stroke) => {
      if (this.hidden.has(stroke.id)) return false;
      const bbox = strokeBBox(stroke);
      return overlaps(bbox, box);
    });
    // near() 按格子一格格找，出来的先后和层叠无关；后写的要画在上面
    inside.sort((a, b) => a.n - b.n);
    this.paintContents(ctx, inside, box);
    if (clipped) ctx.restore();
    this.drawForeground(ctx);
  }

  /** 增量画一条已提交的笔画，避免整屏重绘。 */
  drawCommitted(stroke) {
    if (this.fullDirty || this.hidden.has(stroke.id)) return;
    // 画布正被 CSS 挪着，或者视野刚变、下一帧才挪（viewDirty）：上面的内容是按旧视野画的，记成脏块，
    // 下一帧落实挪动后再画。画在笔迹下面的也不能直接往上叠
    if (this.offset || this.viewDirty || kindOf(stroke).under) {
      this.requestRect(...strokeRect(stroke));
      return;
    }
    this.snapped(() => this.paintCommitted(stroke));
  }

  paintCommitted(stroke) {
    // 笔迹上方还有图片层时不能直接往上叠，得连那一层一起重画
    if (this.state.layers.some((layer) => layer.z === "above")) {
      this.requestRect(...strokeRect(stroke));
      return;
    }
    const ctx = this.baseCtx;
    const clipped = this.clipToPage(ctx);
    this._applyTransform(ctx);
    drawStroke(ctx, stroke, inkBlend(stroke, paperUnder(this.state)(stroke)));
    if (clipped) ctx.restore();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
  }

  /**
   * 不画这些笔画（正在编辑的文字框由编辑器自己显示，画布上再画一遍就重影了）。
   * 传空数组恢复。
   */
  setHidden(ids) {
    this.hidden = new Set(ids || []);
    this.requestFull();
  }

  setLive(id, stroke) {
    if (stroke) this.liveStrokes.set(id, stroke);
    else this.liveStrokes.delete(id);
  }

  clearLive() {
    this.liveStrokes.clear();
  }

  /** 正在书写的那一笔占多大（画布像素），用来只清这一块而不是整屏。 */
  liveBounds() {
    let x0 = Infinity;
    let y0 = Infinity;
    let x1 = -Infinity;
    let y1 = -Infinity;
    for (const stroke of this.liveStrokes.values()) {
      if (stroke.p.length < 3) continue;
      const bbox = strokeBBox(stroke);
      if (bbox.x0 < x0) x0 = bbox.x0;
      if (bbox.y0 < y0) y0 = bbox.y0;
      if (bbox.x1 > x1) x1 = bbox.x1;
      if (bbox.y1 > y1) y1 = bbox.y1;
    }
    if (this.cursor) {
      const { x, y, r } = this.cursor;
      if (x - r < x0) x0 = x - r;
      if (y - r < y0) y0 = y - r;
      if (x + r > x1) x1 = x + r;
      if (y + r > y1) y1 = y + r;
    }
    if (x0 === Infinity) return null;

    const { scale, x, y } = this.viewport;
    const pad = 3;
    const left = Math.max(0, Math.floor((x0 * scale + x - pad) * this.dpr));
    const top = Math.max(0, Math.floor((y0 * scale + y - pad) * this.dpr));
    const right = Math.min(this.live.width, Math.ceil((x1 * scale + x + pad) * this.dpr));
    const bottom = Math.min(this.live.height, Math.ceil((y1 * scale + y + pad) * this.dpr));
    if (right <= left || bottom <= top) return null;
    return [left, top, right - left, bottom - top];
  }

  /**
   * 正在画的荧光笔要和底层画布上的字混色（inkBlend）：它在另一张画布上，画布之间的混色由 CSS 管。
   * 不这样做的话，写的时候字被盖淡，抬笔那一下又变黑。
   */
  blendLive(isDark) {
    let blend = "";
    for (const stroke of this.liveStrokes.values()) {
      if (stroke.tool === "highlighter" && stroke.p.length >= 3) blend = inkBlend(stroke, isDark(stroke));
    }
    if (this.live.style.mixBlendMode !== blend) this.live.style.mixBlendMode = blend;
  }

  drawLive() {
    const ctx = this.liveCtx;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    // 只清上一帧画过的范围：iPad 是 2 倍像素的全屏画布，整屏清空每帧都要好几毫秒。
    if (this._liveClip) ctx.clearRect(...this._liveClip);
    else ctx.clearRect(0, 0, this.live.width, this.live.height);
    this._liveClip = this.liveBounds();
    const isDark = paperUnder(this.state);
    this.blendLive(isDark);
    if (!this._liveClip) return;
    const clipped = this.clipToPage(ctx);
    this._applyTransform(ctx);
    for (const stroke of this.liveStrokes.values()) {
      if (kindOf(stroke).under) continue; // 这张画布在笔迹上面，画上去就盖住字了：要动就改 state 里的那一份
      // 这张画布上没有别的墨，和底下的字混色归 blendLive 管。这里用 darken 结果一样，但 iPad 上每层
      // 要多花一毫秒，来回涂上几秒就跟不上笔
      if (stroke.p.length >= 3) drawStroke(ctx, stroke, "source-over");
    }
    if (this.cursor) {
      ctx.lineWidth = 1 / this.viewport.scale;
      ctx.strokeStyle = "rgba(0,0,0,.45)";
      ctx.beginPath();
      ctx.arc(this.cursor.x, this.cursor.y, this.cursor.r, 0, TAU);
      ctx.stroke();
    }
    if (clipped) ctx.restore();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
  }

  /**
   * 平移：把底层画布已画好的内容整体挪过去，只重画露出来的边。缩放变了、挪出大半屏、
   * 或者之前没整屏画过，就返回 false 让调用方整屏重画。
   *
   * 调用前视野已经取整到设备像素（见 tick），所以位移是整数个设备像素，挪过去的笔迹和
   * 原地重画的一模一样，不会糊、也看不出接缝。
   */
  scrollDrawn() {
    const drawn = this.drawn;
    const { scale, x, y } = this.viewport;
    if (!drawn || drawn.scale !== scale) return false;
    const dx = x - drawn.x;
    const dy = y - drawn.y;
    if (!dx && !dy) return true;
    // 几乎没有能留下的：不如整屏来
    if (this.kept(dx, dy) < 0.1) return false;
    this.stats.scroll += 1;
    const ctx = this.baseCtx;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    // 同一块画布画到自己身上：规范要求先取一份副本再画，WebKit 和 Chromium 都照办
    // （test_pan_render 在两边都跑）
    ctx.drawImage(this.base, Math.round(dx * this.dpr), Math.round(dy * this.dpr));
    this.drawn = { scale, x, y };
    const W = this.viewW;
    const H = this.viewH;
    // 露出来的竖条和横条；多补 1 个像素，挡住边上抗锯齿的半透明像素
    if (dx > 0) this.redrawScreen(0, 0, Math.min(W, Math.ceil(dx) + 1), H);
    if (dx < 0) this.redrawScreen(Math.max(0, Math.floor(W + dx) - 1), 0, W, H);
    if (dy > 0) this.redrawScreen(0, 0, W, Math.min(H, Math.ceil(dy) + 1));
    if (dy < 0) this.redrawScreen(0, Math.max(0, Math.floor(H + dy) - 1), W, H);
    return true;
  }

  /** 挪了 (dx, dy) 之后，画好的内容还有多少留在屏幕上（0–1）。 */
  kept(dx, dy) {
    return Math.max(0, 1 - Math.abs(dx) / this.viewW) * Math.max(0, 1 - Math.abs(dy) / this.viewH);
  }

  tick() {
    this.snapped(() => this.paintFrame());
  }

  /**
   * 按取整到设备像素的视野画：平移时挪内容才不会落在半个像素上把笔迹挪糊。和真实视野
   * 差不到半个设备像素；两层画布都这样画，彼此对得上。画完把视野原样还回去。
   */
  snapped(paint) {
    const view = this.viewport;
    const exactX = view.x;
    const exactY = view.y;
    view.x = Math.round(exactX * this.dpr) / this.dpr;
    view.y = Math.round(exactY * this.dpr) / this.dpr;
    try {
      paint();
    } finally {
      view.x = exactX;
      view.y = exactY;
    }
  }

  /**
   * 拖动和双指缩放：画布一个像素都不画，用 CSS 把已经画好的内容挪过去、放大缩小，和手指
   * 一起走。iPad 上整屏画布每帧改一遍（重画也好、自己挪自己也好）都要整屏拷一次像素，
   * 拖动就卡；挪图层是合成器的事，几乎不花时间。露出来的边、缩放时糊掉的笔迹留给 settle
   * 补画。挪出一整屏、缩放超过一倍返回 false，整屏重画。
   *
   * 画布上的点按 drawn 画在 p = 世界 * drawn.scale + drawn.x；现在应该在
   * 世界 * scale + x = (p - drawn.x) * k + x，k = scale / drawn.scale。
   * 所以 CSS 是 translate(x - drawn.x * k) scale(k)，原点在左上角（构造时设好）。
   */
  followView() {
    const drawn = this.drawn;
    if (!drawn) return false;
    const { scale, x, y } = this.viewport;
    const k = scale / drawn.scale;
    if (k < 0.5 || k > 2) return false;
    const tx = x - drawn.x * k;
    const ty = y - drawn.y * k;
    if (k === 1 ? this.kept(tx, ty) < 0.1 : Math.abs(tx) > this.viewW || Math.abs(ty) > this.viewH) return false;
    this.stats.moved += 1;
    this.setOffset(tx || ty || k !== 1 ? { x: tx, y: ty, k } : null);
    return true;
  }

  /**
   * 把 CSS 挪的那段落实到画布上：只平移的话内容挪过去、补上露出来的边；缩放过就整屏重画
   * （放大缩小过的像素是糊的）。图层放回原处。
   */
  settle() {
    if (!this.scrollDrawn()) this.fullDirty = true;
    if (!this.fullDirty) {
      this.setOffset(null);
      this.fillBlankPages();
    }
    this.settledAt = performance.now();
  }

  /**
   * 翻得比图快，屏幕上露出来的是白纸：图到了就趁补边画上去，不等手停。糊的换清楚的不在这里做
   * （见 paintImages）。
   */
  fillBlankPages() {
    if (!this.imagesDirty) return;
    const { scale, x, y } = this.viewport;
    for (const [index, width] of [...this.painted]) {
      if (width || !this.images.get(index) || !(this.state.layers[index].height > 0)) continue;
      const box = this.images.box(index);
      const left = Math.max(0, Math.floor(box.x * scale + x));
      const top = Math.max(0, Math.floor(box.y * scale + y));
      const right = Math.min(this.viewW, Math.ceil((box.x + box.w) * scale + x));
      const bottom = Math.min(this.viewH, Math.ceil((box.y + box.h) * scale + y));
      if (right <= left || bottom <= top) continue;
      this.stats.page += 1;
      this.redrawScreen(left, top, right, bottom);
    }
  }

  paintFrame() {
    const now = performance.now();
    this.paintImages(now);
    this.paintPictures(now);
    if (this.viewDirty) {
      this.viewDirty = false;
      this.movedAt = now;
      if (!this.fullDirty && !this.followView()) this.fullDirty = true;
    }
    if (this.offset && !this.fullDirty) {
      // 停下来了、挪着太久了、或者有地方要重画（它要按现在的视野画）：先把挪动落实
      const { x, y, k } = this.offset;
      const uncovered = k === 1 && this.kept(x, y) < 0.4; // 露出大半屏了，别等
      if (this.dirty || uncovered || now - this.movedAt >= SETTLE_IDLE_MS || now - this.settledAt >= SETTLE_EVERY_MS) {
        this.settle();
      }
    }
    if (this.fullDirty) {
      this.fullDirty = false;
      this.dirty = null;
      this.fullRedraw();
    } else if (this.dirty) {
      const box = this.dirty;
      this.dirty = null;
      this.redrawRect(box);
    }
    const hasLive = this.liveStrokes.size > 0 || this.cursor !== null;
    if (hasLive || this._liveDrawn) {
      this.drawLive();
      this._liveDrawn = hasLive;
    }
  }

  /**
   * ``renderToCanvas`` 之前等图片到齐，最多等 ``timeout`` 毫秒。``scale``：打算画多大，和 renderToCanvas 的一样。
   */
  static picturesReady(state, { scale = 1, timeout = 3000 } = {}) {
    const shown = state.strokes.filter(isPicture);
    const pixels = Math.max(0, ...shown.map((stroke) => pictureScale(stroke) * scale * spanOf(...stroke.size)));
    return pictureFiles.ready(shown.map((stroke) => stroke.src), pixels, timeout);
  }

  /**
   * 离屏导出：把指定的世界矩形渲染成一张 canvas。
   *
   * ``background``：画纸张和背景纹理；``images``：与 ``meta.layers`` 一一对应的已加载图片
   * （省略时不画图片层）。贴在白板上的图片用手上有的，没有的画灰框：先等 ``picturesReady``。
   */
  static renderToCanvas(state, { scale = 1, background = true, bounds, images = null } = {}) {
    const area = bounds || { x0: 0, y0: 0, x1: 1, y1: 1 };
    const width = Math.max(1, Math.round((area.x1 - area.x0) * scale));
    const height = Math.max(1, Math.round((area.y1 - area.y0) * scale));
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    const { pattern, paper } = backgroundOf(state.meta);
    const layers = state.layers || [];
    const drawLayers = (target, above) => {
      if (!images) return;
      layers.forEach((layer, index) => {
        if ((layer.z === "above") !== above || !images[index]) return;
        const box = layerBox(layer, images[index]);
        target.drawImage(images[index], box.x, box.y, box.w, box.h);
      });
    };
    const [under, rest] = splitUnder(state.strokes);
    const sheets = sheetBoxes(layers);
    const paint = (target) => {
      target.save();
      target.setTransform(1, 0, 0, 1, 0, 0);
      if (background || images) {
        target.fillStyle = paper;
        target.fillRect(0, 0, width, height);
        if (background && !layers.some((layer) => layer.sheet)) {
          drawPattern(target, pattern, scale, -area.x0 * scale, -area.y0 * scale, width, height);
        } else if (background && pattern && pattern !== "blank") {
          // 文档板上的空白页：只在那几张纸上铺背景纹理
          for (const layer of layers) {
            if (!layer.sheet || layer.src) continue;
            const box = layerBox(layer, null);
            target.save();
            target.beginPath();
            target.rect((box.x - area.x0) * scale, (box.y - area.y0) * scale, box.w * scale, box.h * scale);
            target.clip();
            drawPattern(target, pattern, scale, -area.x0 * scale, -area.y0 * scale, width, height);
            target.restore();
          }
        }
      } else {
        target.clearRect(0, 0, width, height);
      }
      target.setTransform(scale, 0, 0, scale, -area.x0 * scale, -area.y0 * scale);
      drawLayers(target, false);
      drawUnder(target, under, sheets, area);
      target.restore();
    };
    paint(ctx);
    ctx.setTransform(scale, 0, 0, scale, -area.x0 * scale, -area.y0 * scale);
    const spare = new Spare();
    const repaint = (target, box) => {
      if (!under.length) return paint(target);
      const pixels = [box.x0 - area.x0, box.y0 - area.y0, box.x1 - box.x0, box.y1 - box.y0].map((value) => value * scale);
      return spare.fill(target, pixels, paint, background || !!images);
    };
    paintStrokes(ctx, rest, repaint, paperUnder(state));
    drawLayers(ctx, true);
    return canvas;
  }
}
