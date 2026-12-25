// 触摸设备上选中东西之后的操作条（docs/backlog/042-shared-icons.md 第 4 步）：浅色，图标下面写着字，跟着框走。
// 粘贴的图片（035）用同一条，所以放哪几个按钮、框和圆点在哪里都由调用的人给。
//
// 放在框下面；下面放不下（出了屏幕、碰到笔具盘）放上面，上面也放不下就放在框里、让开圆点。

import { el } from "/inksync/util.js";
import { icon } from "./icons.js";
import { chromeBoxes } from "./ui-common.js";

// 离框多远
const GAP = 18;
// 离屏幕边、离笔具盘这些至少多远
const EDGE = 8;
// 放在框里时，圆点四周让出多少（圆点的半径加上手指点得到的余地）
const DOT_ROOM = 16;

const touches = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
const grown = (box, by) => ({ left: box.left - by, top: box.top - by, right: box.right + by, bottom: box.bottom + by });

/**
 * ``width`` × ``height`` 的一条放在哪：``frame`` 是框 {x0, y0, x1, y1}，``dots`` 是圆点，``screen`` 是 {width, height}，
 * ``bars`` 是屏幕上不能碰的几块 {left, top, right, bottom}。返回左上角 {left, top}；框整个在屏幕外时是 null。
 */
export function placeBar({ width, height, frame, dots, screen, bars }) {
  if (frame.x1 <= 0 || frame.y1 <= 0 || frame.x0 >= screen.width || frame.y0 >= screen.height) return null;
  const middle = Math.max(EDGE, Math.min(screen.width - width - EDGE, (frame.x0 + frame.x1 - width) / 2));
  const walls = bars.map((box) => grown(box, EDGE));
  // 上沿定在 top 时的左边：尽量居中，被挡住就往旁边挪，挪到不挨着框了就算放不下
  const leftAt = (top, blocks) => {
    if (top < EDGE || top + height > screen.height - EDGE) return null;
    const fits = (left) =>
      left >= EDGE && left + width <= screen.width - EDGE &&
      !blocks.some((box) => touches({ left, top, right: left + width, bottom: top + height }, box));
    const beside = blocks.flatMap((box) => [box.left - width, box.right]).filter((left) => left < frame.x1 && left + width > frame.x0);
    const free = [middle, ...beside].filter(fits).sort((a, b) => Math.abs(a - middle) - Math.abs(b - middle));
    return free.length ? free[0] : null;
  };
  for (const top of [frame.y1 + GAP, frame.y0 - GAP - height]) {
    const left = leftAt(top, walls);
    if (left !== null) return { left, top };
  }
  const inside = [...walls, ...dots.map(([x, y]) => grown({ left: x, top: y, right: x, bottom: y }, DOT_ROOM))];
  const lowest = Math.min(frame.y1 - GAP, screen.height - EDGE) - height;
  const tops = [lowest, ...inside.map((box) => box.top - height)].filter((top) => top <= lowest).sort((a, b) => b - a);
  for (const top of tops) {
    const left = leftAt(top, inside);
    if (left !== null) return { left, top };
  }
  return { left: middle, top: Math.max(EDGE, lowest) }; // 哪里都有东西挡着：至少在屏幕里
}

export class SelectionBar {
  /** ``layer``：盖满窗口的一层；``root``：#ui，笔具盘和角上的按钮在它里面。 */
  constructor(layer, root) {
    this.root = root;
    this.node = el("div", { class: "selection-bar", role: "toolbar", hidden: "" });
    this.asked = null;
    this.items = null;
    layer.append(this.node);
    // 笔具盘挪走、收起、展开：停稳以后重新找地方。关了动画的设备上没有过渡，松手之后、转屏之后就到位
    root.addEventListener("transitionend", (event) => {
      if (event.target.matches(".pk-picker")) this.place();
    });
    for (const type of ["pointerup", "resize"]) addEventListener(type, () => requestAnimationFrame(() => this.place()));
  }

  /**
   * ``label`` 给读屏；``items`` 从左到右：``{ icon, label, onPress(event) }``，或者 "-"（隔开）。同一个数组不重建按钮，
   * 所以调用的人把它存着。``frame``、``dots`` 是窗口坐标，和 SelectionFrame.show 的一样。
   */
  show(label, items, frame, dots) {
    if (this.items !== items) {
      this.items = items;
      this.node.setAttribute("aria-label", label);
      this.node.replaceChildren(...items.map((item) => (item === "-" ? el("i") : this.button(item))));
      this.size = null;
    }
    this.asked = { frame, dots };
    this.node.hidden = false;
    this.place();
  }

  hide() {
    this.asked = null;
    this.node.hidden = true;
  }

  button({ icon: name, label, onPress }) {
    return el("button", {
      type: "button",
      html: icon(name, 23, { weight: 1.7 }),
      onclick: (event) => {
        event.stopPropagation();
        onPress(event);
      },
    }, [el("span", { text: label })]);
  }

  place() {
    if (!this.asked) return;
    const { node } = this;
    node.hidden = false; // 藏着的量不出大小
    this.size = this.size || { width: node.offsetWidth, height: node.offsetHeight };
    const at = placeBar({ ...this.size, ...this.asked, screen: { width: innerWidth, height: innerHeight }, bars: chromeBoxes(this.root) });
    node.hidden = !at;
    if (at) Object.assign(node.style, { left: `${at.left}px`, top: `${at.top}px` });
  }
}
