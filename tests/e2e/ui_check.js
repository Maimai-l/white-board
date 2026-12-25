// 界面显示检查：在页面里跑，返回一张问题清单（空的就是没问题）。规则的说明在 ui_check.py 开头。
//
// 参数 { bars, popups, blocks }：常驻的条、弹出层、「一块界面」的选择器（同一块里的东西才互相比）。
({ bars, popups, blocks }) => {
  const alone = !document.querySelector("#ui"); // 不是白板界面，是单独的一页（安装页、出错的说明）：整页算一块，可以上下滚
  if (alone) blocks += ", body";
  const problems = [];
  const say = (text) => problems.includes(text) || problems.push(text);
  const vw = innerWidth, vh = innerHeight;
  const styles = new Map();
  const style = (el) => {
    if (!styles.has(el)) styles.set(el, getComputedStyle(el));
    return styles.get(el);
  };
  const box = (r) => ({ left: r.left, top: r.top, right: r.right, bottom: r.bottom });
  const width = (r) => r.right - r.left;
  const height = (r) => r.bottom - r.top;
  const empty = (r) => width(r) <= 1 || height(r) <= 1;
  const both = (a, b) => ({
    left: Math.max(a.left, b.left), top: Math.max(a.top, b.top),
    right: Math.min(a.right, b.right), bottom: Math.min(a.bottom, b.bottom),
  });
  const overlap = (a, b) => !empty(both(a, b));
  const visible = (el) => {
    if (!el || !el.isConnected || !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const short = (text, count) => Array.from(text.trim()).slice(0, count).join("");
  const name = (el) => {
    const label = short(el.getAttribute("aria-label") || el.getAttribute("title") || el.textContent || "", 16);
    const cls = typeof el.className === "string" ? el.className : el.className.baseVal;
    return `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}.${cls.trim().split(/\s+/).join(".")} "${label}"`;
  };
  const at = (r) => `[${[r.left, r.top, r.right, r.bottom].map(Math.round)}]`;
  const find = (list) => [...document.querySelectorAll(list.join(","))].filter(visible); // 按在页面里的先后，后面的在上面
  const barNodes = find(bars);
  const popupNodes = find(popups);

  /**
   * ``rect`` 被外面几层裁掉之后还看得见的部分。``cut``：裁它的是滚不动的那一层，露不出来了；
   * ``lost``：在能滚的那一层里，但在滚动范围的左边或上边，滚不到。
   */
  function clip(el, rect) {
    const seen = box(rect);
    let cut = false, lost = false, away = false; // away：滚到了看不见的地方
    for (let up = el; up && up !== document.body; up = up.parentElement) {
      const s = style(up);
      if ((s.position === "absolute" && s.clipPath !== "none") || s.clip !== "auto") return { seen: { ...seen, right: seen.left }, reader: true };
      if (s.overflowX === "visible" && s.overflowY === "visible") continue;
      const outer = up.getBoundingClientRect();
      const c = {
        left: outer.left + up.clientLeft, top: outer.top + up.clientTop,
        right: outer.right - up.clientLeft, bottom: outer.bottom - up.clientTop,
      };
      if (empty(c) && up !== el) return { seen: { ...seen, right: seen.left }, reader: true }; // 外面整块收起来了
      const canX = /auto|scroll/.test(s.overflowX), canY = /auto|scroll/.test(s.overflowY);
      // 自己带省略号的，横向截断是有意的；多行截断（line-clamp）同理
      const dotted = s.textOverflow === "ellipsis";
      const overX = seen.left < c.left - 2 || seen.right > c.right + 2;
      const overY = seen.top < c.top - 2 || seen.bottom > c.bottom + 2;
      if (overX && !canX && !dotted) cut = true;

      if (overY && !canY && s.webkitLineClamp === "none") cut = true;
      if ((canX && seen.left < c.left - up.scrollLeft - 2) || (canY && seen.top < c.top - up.scrollTop - 2)) lost = true;
      if ((canX && overX) || (canY && overY)) away = true;
      Object.assign(seen, both(seen, c));
      if (empty(seen)) break;
    }
    // 整个在窗口外面的（收起来的边栏）看不见；露出一半的是被窗口裁掉了
    const shown = both(seen, { left: 0, top: 0, right: vw, bottom: vh });
    if (!empty(seen) && !empty(shown) && (width(seen) - width(shown) > 2 || (!alone && height(seen) - height(shown) > 2))) cut = true;
    if (!empty(seen) && empty(shown)) away = true;
    return { seen: shown, cut, lost, away };
  }

  // 1. 在窗口里
  for (const el of [...barNodes, ...popupNodes]) {
    const r = el.getBoundingClientRect();
    if (r.left < -1 || r.top < -1 || r.right > vw + 1 || r.bottom > vh + 1) say(`出了窗口：${name(el)} ${at(r)} / ${vw}×${vh}`);
  }

  if (document.documentElement.scrollWidth > vw + 1) say(`整页横向能滚：${document.documentElement.scrollWidth} > ${vw}`);

  // 2. 不互相压。白板库和全屏的暗底盖住常驻的条是对的，这时不查条；悬停提示本来就浮在条上
  if (!document.querySelector(".gallery, .export-scrim:not([hidden]), .scrim:not(.clear), .app-viewer")) {
    barNodes.forEach((a, i) => {
      for (const b of barNodes.slice(i + 1)) {
        if (!a.contains(b) && !b.contains(a) && overlap(a.getBoundingClientRect(), b.getBoundingClientRect())) say(`条和条压在一起：${name(a)} / ${name(b)}`);
      }
      for (const pop of popupNodes) {
        if (pop.matches(".tipbox") || pop.contains(a) || a.contains(pop)) continue;
        if (overlap(pop.getBoundingClientRect(), a.getBoundingClientRect())) say(`弹出层压住了条：${name(pop)} / ${name(a)}`);
      }
    });
  }

  // 3. 按钮点得到。最上面那一层弹出层开着时，只查它里面的（底下的本来就被盖住）；
  //    白板库开着时只查白板库里的（编辑界面的按钮被它整个盖住是对的）
  const topPopup = popupNodes.filter((el) => !el.matches(".notice, .tipbox, .toast")).at(-1);
  const scope = topPopup || document.querySelector(".gallery, .app-viewer") || document;
  for (const button of scope.querySelectorAll("button, input, select, a[href]")) {
    if (!visible(button) || button.disabled || style(button).pointerEvents === "none" || button.closest('[aria-hidden="true"]')) continue;
    if (["file", "radio", "checkbox"].includes(button.type)) continue;
    const { seen } = clip(button.parentElement, button.getBoundingClientRect());
    const r = button.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (x < seen.left || x > seen.right || y < seen.top || y > seen.bottom) continue; // 滚出去了；裁掉的由第 4 条说
    if (x < 0 || y < 0 || x > vw || y > vh) continue;
    const hit = document.elementFromPoint(x, y);
    if (!hit || !(button === hit || button.contains(hit) || (hit.contains(button) && hit.tagName === "LABEL"))) {
      say(`点不到：${name(button)} 被 ${hit ? name(hit) : "空"} 挡住`);
    }
  }

  // 界面上的每一行字、每个图标和控件，记下看得见的部分和它在哪一块里
  const texts = [], shapes = [];
  const all = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = all.nextNode(); node; node = all.nextNode()) {
    const el = node.parentElement;
    if (!node.textContent.trim()) continue;
    const block = el.closest(blocks);
    if (!block || !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const lines = [...range.getClientRects()].filter((r) => r.width > 0);
    const button = el.closest("button, .lib-btn, .menu-item");
    if (button && new Set(lines.map((r) => Math.round(r.top))).size > 1) say(`按钮里的字折行：${name(button)} "${node.textContent.trim()}"`);
    const text = short(node.textContent, 24);
    if (lines.length > 1 && lines.every((r) => r.width < parseFloat(style(el).fontSize) * 1.5)) say(`字被挤成一列："${text}" ${name(el)}`);
    for (const r of lines) {
      // 量到的一行比字高（上下有字体自己的留白）：取正中一个字号那么高，中文字差不多占满它
      const middle = (r.top + r.bottom) / 2, half = parseFloat(style(el).fontSize) / 2;
      const raw = { left: r.left, right: r.right, top: middle - half, bottom: middle + half };
      const { seen, cut, lost, away, reader } = clip(el, raw);
      if (reader) break; // 只给读屏的
      const where = { el, node, text, block, raw, seen };
      if (cut) say(`字被裁掉一截："${text}" ${name(el)}`);
      if (lost) say(`字滚不到："${text}" ${name(el)}`);
      if (!empty(seen)) texts.push(where);
      else if (!away && style(el).textOverflow === "ellipsis") say(`字被挤没了："${text}" ${name(el)}`);
    }
  }
  const drawn = (svg) => {
    // 图标的画布四周有留白：量它里面画的线，不量整块 svg
    let all = null;
    for (const part of svg.querySelectorAll("path, rect, circle, line, polyline, polygon, ellipse")) {
      const r = part.getBoundingClientRect();
      if (!r.width && !r.height) continue;
      all = all ? { left: Math.min(all.left, r.left), top: Math.min(all.top, r.top), right: Math.max(all.right, r.right), bottom: Math.max(all.bottom, r.bottom) } : box(r);
    }
    return all;
  };
  for (const el of document.querySelectorAll("svg, img, input, select, button, a.lib-btn")) {
    const block = visible(el) && el.closest(blocks);
    if (!block || el.closest('[aria-hidden="true"]:not(svg)')) continue;
    const raw = el.tagName === "svg" ? drawn(el) : box(el.getBoundingClientRect());
    if (!raw) continue;
    const { seen, cut, lost, reader } = clip(el.parentElement, raw);
    if (reader || (el.tagName === "INPUT" && style(el).opacity === "0")) continue;
    if (cut) say(`${el.tagName === "svg" || el.tagName === "IMG" ? "图标" : "控件"}被裁掉一截：${name(el.closest("button") || el)}`);
    if (lost) say(`控件滚不到：${name(el)}`);
    if (!empty(seen)) shapes.push({ el, block, raw, seen, control: /BUTTON|INPUT|SELECT|^A$/.test(el.tagName) });
  }

  // 11. 图标里要有东西：名字写错了，或者图标表里删掉了，画出来是一块空的
  for (const svg of document.querySelectorAll("svg")) {
    if (visible(svg) && svg.closest(blocks) && !svg.childElementCount) say(`图标是空的：${name(svg.parentElement)}`);
  }

  // 10. 图标多大要写明：图标是外框的百分之几、外框又由图标撑开时，各个浏览器算得不一样
  //     （新的用图标自己的 20 点，iPadOS 15 撑满整个菜单）。在新浏览器里看着是对的，只能从写法上查
  const written = (el, side) => (el.computedStyleMap ? String(el.computedStyleMap().get(side)) : "");
  const shrinks = (el) => {
    const s = style(el), outer = el.parentElement && style(el.parentElement);
    if (written(el, "width") !== "auto") return false;
    if (/^inline-|table/.test(s.display) || s.float !== "none") return true;
    if (/absolute|fixed/.test(s.position)) return s.left === "auto" || s.right === "auto" || written(el, "left") === "auto" || written(el, "right") === "auto";
    return !!outer && /flex/.test(outer.display) && /row/.test(outer.flexDirection) && s.flexGrow === "0" && s.flexBasis === "auto";
  };
  for (const svg of document.querySelectorAll("svg")) {
    if (!visible(svg) || !svg.closest(blocks) || !written(svg, "width").endsWith("%")) continue;
    if (shrinks(svg.parentElement)) say(`图标的大小没有写明，旧的 iPad 上会撑得很大：${name(svg.closest("button") || svg)}`);
  }

  // 4. 截断：没有省略号的截断由上面「裁掉一截」说；有省略号的，至少还看得出是什么
  for (const el of new Set(texts.map((t) => t.el))) {
    const s = style(el);
    if (s.textOverflow === "ellipsis" && el.scrollWidth > el.clientWidth + 1 && el.clientWidth < parseFloat(s.fontSize) * 3) {
      say(`截断得只剩省略号：${name(el)} 宽 ${el.clientWidth}`);
    }
  }

  // 5. 字不叠在别的字和图标上，按钮不叠在一起，字和控件不伸出自己的按钮和自己那一块
  // 缩略图上压着勾和页码是有意的
  const onThumb = (image, el) => image.tagName === "IMG" && !!image.closest("button") && image.closest("button") === el.closest("button");
  const inside = (a, b, slack) =>
    a.left >= b.left - slack && a.right <= b.right + slack && a.top >= b.top - slack && a.bottom <= b.bottom + slack;
  // 最近的一层有底色、有边或者是圆角的框：按钮、卡片、面板。字和控件都该在它里面
  const frames = new Map();
  const frame = (el) => {
    if (!el || el === document.body) return null;
    if (frames.has(el)) return frames.get(el);
    const s = style(el);
    const box = el.tagName === "BUTTON" || el.matches(blocks) || (parseFloat(s.borderTopLeftRadius) > 0 && s.display !== "inline");
    const found = box ? el : frame(el.parentElement);
    frames.set(el, found);
    return found;
  };
  const sticksOut = (seen, el, slack) => {
    const f = frame(el);
    return f && !inside(seen, f.getBoundingClientRect(), slack) ? f : null;
  };
  texts.forEach((t, i) => {
    const out = sticksOut(t.seen, t.el, 1);
    if (out) say(`字伸出自己的框："${t.text}" ${name(out)}`);
    for (const other of texts.slice(i + 1)) {
      if (other.node !== t.node && other.block === t.block && overlap(t.seen, other.seen)) say(`字叠在一起："${t.text}" / "${other.text}"`);
    }
    for (const shape of shapes) {
      if (shape.block !== t.block || shape.el.contains(t.el) || !overlap(t.seen, shape.seen) || onThumb(shape.el, t.el)) continue;
      say(`字和${shape.control ? "控件" : "图标"}叠在一起："${t.text}" / ${name(shape.el.closest("button") || shape.el)}`);
    }
  });
  shapes.forEach((a, i) => {
    const out = a.control && sticksOut(a.seen, a.el.parentElement, 0.5);
    if (out) say(`控件伸出自己的框：${name(a.el)} / ${name(out)}`);
    for (const b of shapes.slice(i + 1)) {
      if (a.block !== b.block || a.control !== b.control || a.el.contains(b.el) || b.el.contains(a.el) || onThumb(a.el, b.el)) continue;
      if (overlap(a.seen, b.seen)) say(`${a.control ? "控件" : "图标"}叠在一起：${name(a.el)} / ${name(b.el)}`);
    }
  });

  // 12. 卡片里的字和图标离卡片左右两边至少 EDGE 点（漏写一处内边距，标题和图标就贴在边上）。
  //     按钮、输入框、标签这样的小块不算：它们自己就这么紧；图片可以铺满
  const EDGE = 6;
  const edged = (el) => {
    const s = style(el); // 看得见边的才算：有边框、阴影或者底色
    return parseFloat(s.borderLeftWidth) > 0 || s.boxShadow !== "none" || !/^(transparent|rgba\(.*, 0\))$/.test(s.backgroundColor);
  };
  for (const t of [...texts, ...shapes.filter((x) => x.el.tagName === "svg")]) {
    const card = frame(t.text ? t.el : t.el.parentElement);
    if (card && !edged(card)) continue;
    if (!card || card.tagName === "BUTTON" || t.el.closest("button, input, select")) continue;
    const c = card.getBoundingClientRect();
    if (c.width < 200 || c.height < 40 || !inside(t.raw, c, 1)) continue;
    const gap = Math.min(t.raw.left - c.left, c.right - t.raw.right);
    if (gap < EDGE) say(`贴着卡片的边（${gap.toFixed(1)} 点）：${t.text ? `"${t.text}"` : name(t.el)} / ${name(card)}`);
  }

  // 6. 看得清：字和底色的对比至少 2:1（停用的不算）。系统的次要文字（菜单右边的快捷键、边栏的数目）
  //    就是 2.2:1 左右，定 3:1 会把它们全报出来；比 2:1 还低的是颜色用错了。
  //    底色一层层往外找，半透明的叠起来；碰到图片、渐变就不判
  const parse = (css) => {
    const m = css.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const [r, g, b, a = 1] = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
    return [r, g, b, a];
  };
  const over = (top, under) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3])).concat(1);
  const light = (c) => {
    const [r, g, b] = c.map((v) => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  function backdrop(el) {
    const layers = [];
    for (let up = el; up; up = up.parentElement) {
      const s = style(up);
      if (s.backgroundImage !== "none") return null;
      const c = parse(s.backgroundColor);
      if (!c) return null;
      if (c[3] > 0) layers.push(c);
      if (c[3] === 1) break;
      // 浮在白板上的半透明块：底下是纸，深色模式里纸也是白的
      if (up.parentElement && up.parentElement.id === "ui") { layers.push([255, 255, 255, 1]); break; }
    }
    return layers.reverse().reduce((under, c) => over(c, under), [255, 255, 255, 1]);
  }
  const checked = new Set();
  for (const t of texts) {
    if (checked.has(t.el) || t.el.closest(":disabled, [disabled], [aria-disabled=true]")) continue;
    checked.add(t.el);
    const under = backdrop(t.el);
    const ink = parse(style(t.el).color);
    if (!under || !ink) continue;
    for (let up = t.el; up; up = up.parentElement) ink[3] *= Number(style(up).opacity);
    const a = light(over(ink, under)), b = light(under);
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < 2) say(`看不清：${name(t.el)} 对比度 ${ratio.toFixed(2)}`);
  }

  // 7. 能滚的地方只往一个方向滚：竖着滚的里面有东西比它宽，会左右晃，右边那一截看不到
  // 8. 滚动条画在内容上面（Mac、iPad 都是浮着的），右边让开 6 点
  for (const el of document.querySelectorAll("body *")) {
    const s = style(el);
    if (!/auto|scroll/.test(s.overflowY) || !visible(el) || !el.closest(blocks) || el.tagName === "TEXTAREA") continue;
    if (el.scrollWidth > el.clientWidth + 1 && s.overflowX !== "hidden" && el.scrollHeight > el.clientHeight + 1) say(`竖着滚的地方横向也能滚：${name(el)} ${el.scrollWidth} > ${el.clientWidth}`);
    if (el.scrollHeight <= el.clientHeight + 1) continue;
    const edge = el.getBoundingClientRect().right - el.clientLeft - 6;
    for (const t of [...texts, ...shapes.filter((x) => x.el.tagName !== "BUTTON")]) {
      if (el.contains(t.el) && t.el !== el && t.seen.right > edge) say(`滚动条会盖住：${t.text ? `"${t.text}"` : name(t.el)} / ${name(el)}`);
    }
  }

  // 9. 对得齐：上下排着的同一类东西，左边差 1 到 4 点；左右排着的同一类控件，中线差 1 到 4 点。
  //    差得更多的是有意缩进，差这么一点的是没对齐
  const near = (gap) => Math.abs(gap) > 1 && Math.abs(gap) <= 4;
  // 一排按钮里第二个起，左边在哪由前面的字有多宽决定（换一种字体就变），上下两排不必对上
  const follows = (el) => el.tagName === "BUTTON" && el.previousElementSibling && el.previousElementSibling.tagName === "BUTTON"
    && el.previousElementSibling.getBoundingClientRect().right <= el.getBoundingClientRect().left + 1;
  const groups = new Map();
  for (const t of texts) {
    if (follows(t.el)) continue;
    const line = t.el.className && typeof t.el.className === "string" ? t.el.className.split(/\s+/)[0] : t.el.tagName;
    const key = t.block;
    if (!groups.has(key)) groups.set(key, new Map());
    const g = groups.get(key);
    if (!g.has(line)) g.set(line, []);
    g.get(line).push(t);
  }
  for (const g of groups.values()) {
    for (const list of g.values()) {
      list.forEach((a, i) => {
        const b = list[i + 1];
        if (b && b.el !== a.el && b.el.parentElement.className === a.el.parentElement.className && b.seen.top >= a.seen.bottom - 1 && near(b.seen.left - a.seen.left)) {
          const right = Math.abs(b.seen.right - a.seen.right), centre = Math.abs(b.seen.right + b.seen.left - a.seen.right - a.seen.left) / 2;
          if (right > 1 && centre > 1) say(`左边没对齐："${a.text}" / "${b.text}" 差 ${(b.seen.left - a.seen.left).toFixed(1)}`);
        }
      });
    }
  }
  const rows = new Map();
  for (const x of shapes) if (x.el.tagName === "BUTTON") rows.set(x.el.parentElement, [...(rows.get(x.el.parentElement) || []), x]);
  for (const list of rows.values()) {
    list.forEach((a, i) => {
      const b = list[i + 1];
      if (!b || b.raw.left < a.raw.right - 1) return;
      const gap = (b.raw.top + b.raw.bottom - a.raw.top - a.raw.bottom) / 2;
      if (near(gap)) say(`中线没对齐：${name(a.el)} / ${name(b.el)} 差 ${gap.toFixed(1)}`);
    });
  }
  // 每一行最右边的按钮，和下一行最右边的比右边。左边或者正中对上了的，是按那边排的。只比同一种样子的：
  // 没有底色的图标按钮，点按范围的边看不见，差两点也看不出来
  const looks = (el) => String(el.className).trim().split(/\s+/)[0];
  const stacks = new Map();
  for (const x of shapes) if (x.el.tagName === "BUTTON") stacks.set(x.block, [...(stacks.get(x.block) || []), x]);
  for (const list of stacks.values()) {
    const sameRow = (a, b) => a.raw.top < b.raw.bottom - 1 && b.raw.top < a.raw.bottom - 1;
    const last = list.filter((a) => !list.some((b) => b !== a && sameRow(a, b) && b.raw.right > a.raw.right)).sort((a, b) => a.raw.top - b.raw.top);
    last.forEach((a, i) => {
      const b = last[i + 1];
      if (!b || looks(a.el) !== looks(b.el)) return;
      const right = b.raw.right - a.raw.right, left = b.raw.left - a.raw.left;
      if (near(right) && Math.abs(left) > 1 && Math.abs(right + left) > 2) say(`右边没对齐：${name(a.el)} / ${name(b.el)} 差 ${right.toFixed(1)}`);
    });
  }
  return problems;
}
