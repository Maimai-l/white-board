// 分组和锁定（docs/backlog/035-paste-image.md「分组和锁定」）：写在图上的自动进组，点一样选中整组，进到组里单独改，
// 分组、取消分组、锁定、解锁。进不进组怎么判在 group-rules.js。
//
// 选中以后由谁管：一张图片加写在上面的笔迹归 picture-tool.js（框是图片的边，四边还能裁剪），别的组归 lasso.js
// （外面一个框，四个角）；lead() 说归不归图片工具。单独选中的一样照旧各归各的工具。
//
// 组和锁是每一样东西自己的 grp、lock 两项，只有 tagStrokes 能改：别的设备同时挪它们不冲突。

import { isPicture } from "/inksync/pictures.js";
import { selectionBounds } from "/inksync/selection.js";
import { strokeBBox } from "/inksync/stroke.js";
import { isText } from "/inksync/text.js";
import { el, uid } from "/inksync/util.js";
import { groupTags, groupingOf, homeOf, membersOf, runOn, topmost } from "./group-rules.js";
import { icon } from "./icons.js";
import { pickAt } from "./mac-hover.js";
import { visibleBox } from "./picture-place.js";

// 点两下：隔多久、离多远以内（和文字框、图片一样）
const DOUBLE_MS = 400;
const DOUBLE_PX = 24;

const NAMES = { group: "分组", ungroup: "取消分组" };
const KEYS = { group: "⌘G", ungroup: "⇧⌘G" };

export class Groups {
  constructor(app) {
    this.app = app;
    this.ui = app.ui;
    this.desk = !app.ui.touchDevice;
    this.entered = null; // 进到了哪一组里面，见 inside
    this.last = null; // 上一次点在哪一组上
    this.run = null; // 正连着写的几笔（group-rules.js 的 runOn）
    this.from = 0;
    this.see = (picture, x, y) => app.pictureTool.sees(picture, x, y);
    app.on("strokestart", () => (this.from = performance.now()));
    app.on("strokeend", (stroke) => this.joinInk(stroke));
    app.on("change", () => this.dropLocked());
    app.on("synced", () => this.dropLocked());
  }

  // ------------------------------------------------------------------ 写在图上的进组

  /** 各张图片看得见的部分。锁定的也算：写在上面的照样进组。 */
  pictures() {
    const pages = this.app.pictureTool.pages();
    return this.app.state.strokes
      .filter(isPicture)
      .map((one) => ({ id: one.id, n: one.n || 0, box: visibleBox(one, pages) }))
      .filter(({ box }) => box);
  }

  /** 刚写完、还没放上白板的一笔：该进组就写上，和它连着写的几笔跟着一起改。不另记撤销，撤销的是这一笔。 */
  joinInk(stroke) {
    const pictures = this.pictures();
    const { state, viewport } = this.app;
    if (!pictures.length) {
      this.run = null;
      return;
    }
    if (this.run) this.run.inks = this.run.inks.filter(({ id }) => state.byId.has(id));
    const ink = { id: stroke.id, home: homeOf(stroke, pictures), box: strokeBBox({ ...stroke }), from: this.from, to: performance.now() };
    this.run = runOn(this.run && this.run.inks.length ? this.run : null, ink, viewport.scale);
    const grp = this.groupOn(this.run.home);
    if (grp) stroke.grp = grp;
    this.app.tagStrokes(this.run.inks.map(({ id }) => ({ id, grp })), { quiet: true }); // 白板上没有的那一笔会跳过
  }

  /** 刚写完的一个新文字框：中心在图片上就进组。 */
  wrote(id) {
    const { x0, y0, x1, y1 } = strokeBBox(this.app.state.byId.get(id));
    const grp = this.groupOn(topmost(this.pictures(), (x0 + x1) / 2, (y0 + y1) / 2));
    if (grp) this.app.tagStrokes([{ id, grp }], { quiet: true });
  }

  /** 图片 ``id`` 那一组的编号。还没有组就用图片自己的编号开一组：两台设备同时写上去的也在一组。 */
  groupOn(id) {
    const picture = id && this.app.state.byId.get(id);
    if (!picture) return null;
    if (!picture.grp) this.app.tagStrokes([{ id, grp: id }], { quiet: true });
    return picture.grp || id;
  }

  // ------------------------------------------------------------------ 选中的是哪些

  selected() {
    const { lasso, pictureTool, text } = this.app;
    if (lasso.selection) return lasso.selection.ids;
    return pictureTool.selected ? pictureTool.ids() : text.selected ? [text.selected] : [];
  }

  strokes(ids = this.selected()) {
    return ids.map((id) => this.app.state.byId.get(id)).filter(Boolean);
  }

  /** 正在哪一组里面单独改一样；没有是 null。选中的不在那一组了，或者又选中了整组，就是出来了。 */
  inside() {
    const chosen = this.entered ? this.strokes() : [];
    const one = chosen.find(({ grp }) => grp === this.entered);
    return one && chosen.length < membersOf(this.app.state.strokes, one).length ? this.entered : null;
  }

  /**
   * 点到 ``stroke`` 时该整组选中的编号；不在组里、已经进到这一组里面（``inside``）是 null。组里有锁定的也是 null：
   * 锁着的不能跟着动，点到谁就是谁。
   */
  whole(stroke, inside = this.inside()) {
    if (!stroke || !stroke.grp || stroke.grp === inside) return null;
    const members = membersOf(this.app.state.strokes, stroke);
    return members.length > 1 && !members.some(({ lock }) => lock) ? members.map(({ id }) => id) : null;
  }

  /** ``ids`` 正好是一张图片和写在上面的笔迹：返回图片的编号，归图片工具管。 */
  lead(ids) {
    const chosen = this.strokes(ids);
    const pictures = chosen.filter(isPicture);
    if (pictures.length !== 1 || chosen.some(isText)) return null;
    const whole = this.whole(pictures[0], null);
    return whole && whole.length === ids.length && whole.every((id) => ids.includes(id)) ? pictures[0].id : null;
  }

  /** 手指点的窗口坐标上，在组里的那一样；上面压着不在组里的字、图片时没有。没有是 null。 */
  hit(clientX, clientY) {
    const { state, viewport } = this.app;
    const [x, y] = this.app.toWorld(clientX, clientY);
    const want = (one) => !one.lock && (one.grp || isText(one) || isPicture(one));
    const scale = this.desk ? viewport.scale : viewport.scale / 2; // 手指粗，离得远一倍也算
    const found = pickAt(state, x, y, scale, { want, see: this.see });
    return this.whole(found, null) && found;
  }

  /** 手指点的这一下归这里吗。进到组里以后点一个文字框还是文字工具的。 */
  takes(clientX, clientY) {
    const hit = this.hit(clientX, clientY);
    return !!hit && !(isText(hit) && this.app.text.enabled !== false && hit.grp === this.inside());
  }

  /** 选中这几样，归哪个工具管就交给谁。 */
  choose(ids) {
    const { lasso, text, pictureTool } = this.app;
    this.entered = null;
    const [only] = ids.length === 1 ? this.strokes(ids) : [];
    if (this.desk) lasso.choose(ids);
    else if (only && isText(only) && text.enabled !== false) {
      if (lasso.selection) lasso.clear();
      text.select(only.id);
    }
    else if (lasso.missing) pictureTool.select(this.lead(ids) || ids.find((id) => isPicture(this.app.state.byId.get(id))), true);
    else if (!lasso.handOver(ids)) lasso.select(lasso.withoutLocked(ids), true);
  }

  /** 同上；Mac 上只有选择工具能选，先换成它。 */
  show(ids) {
    const { tools } = this.ui;
    if (this.desk && !this.app.lasso.missing && tools.current !== "lasso") tools.select("lasso");
    this.choose(ids);
  }

  /** 进到 ``stroke`` 那一组里，只选中它。 */
  enter(stroke) {
    this.choose([stroke.id]);
    this.entered = stroke.grp;
  }

  /**
   * 点在 ``stroke`` 上、它的整组是 ``ids``：没选中就选中整组；已经选中的，``again`` 说这一下算不算再点了一下
   * （iPad 上都算，Mac 上要很快点两下），算就进到组里。返回进去了没有。
   */
  tap(stroke, ids, [x, y], again) {
    const { last } = this;
    const now = performance.now();
    this.last = { grp: stroke.grp, at: now, x, y };
    const chosen = this.selected();
    if (!ids.every((id) => chosen.includes(id)) || chosen.length !== ids.length) {
      this.choose(ids);
      if (again) return false;
    }
    const quick = last && last.grp === stroke.grp && now - last.at < DOUBLE_MS && Math.hypot(x - last.x, y - last.y) < DOUBLE_PX;
    if (!again && !quick) return false;
    this.last = null;
    this.enter(stroke);
    return true;
  }

  /** 选中的被别的设备锁上了：手上做到一半的不算，放开。 */
  dropLocked() {
    if (!this.strokes().some(({ lock }) => lock)) return;
    this.clear();
  }

  clear() {
    const { lasso, pictureTool, text } = this.app;
    lasso.cancelDrag();
    text.cancelDrag();
    if (pictureTool.selected) pictureTool.forget();
    if (lasso.selection) lasso.clear();
    if (text.selected) text.select(null);
  }

  // ------------------------------------------------------------------ 动作

  /** 选中的能不能分组（"group"）、取消分组（"ungroup"），都不能是 ""。 */
  grouping(ids) {
    return groupingOf(this.strokes(ids));
  }

  act(action) {
    this[action]();
  }

  group() {
    if (this.grouping() !== "group") return;
    const tags = groupTags(this.app.state.strokes, this.strokes(), uid(12));
    this.app.tagStrokes(tags);
    this.choose(this.strokes(tags.map(({ id }) => id)).filter(({ lock }) => !lock).map(({ id }) => id));
  }

  /** 取消以后图片单独选中，马上就能只挪它；别的还都选着。写在上面的不会再自动进组。 */
  ungroup() {
    if (this.grouping() !== "ungroup") return;
    const { pictureTool } = this.app;
    const ids = this.selected().slice();
    this.run = null;
    this.app.tagStrokes(ids.map((id) => ({ id, grp: null })));
    this.choose(pictureTool.selected ? [pictureTool.selected] : ids);
  }

  /** 锁定选中的，闪一下锁：平时页面上没有记号。 */
  lock() {
    const chosen = this.strokes();
    if (!chosen.length) return;
    this.clear();
    this.app.tagStrokes(chosen.map(({ id }) => ({ id, lock: 1 })));
    const { x0, y0, x1, y1 } = selectionBounds(chosen);
    const [x, y] = this.app.viewport.toScreen((x0 + x1) / 2, (y0 + y1) / 2);
    const { left, top } = this.app.input.rect();
    const inWindow = (value, size) => `${Math.min(Math.max(value, 40), size - 40)}px`;
    const node = el("div", { class: "lock-flash", "aria-hidden": "true", html: icon("lock", 24), style: { left: inWindow(x + left, innerWidth), top: inWindow(y + top, innerHeight) } });
    node.addEventListener("animationend", () => node.remove());
    this.ui.root.append(node);
  }

  /** 解锁 ``stroke``，它那一组里锁着的一起；解开就选中，马上能挪。 */
  unlock(stroke) {
    const members = membersOf(this.app.state.strokes, stroke);
    this.app.tagStrokes(members.filter(({ lock }) => lock).map(({ id }) => ({ id, lock: null })));
    this.show(this.whole(stroke, null) || [stroke.id]);
  }

  // ------------------------------------------------------------------ 菜单和快捷键

  /** 选区菜单里的分组（取消分组）和锁定，``ids`` 是给谁的；``before`` 是做之前先选中它们。 */
  menuItems(ids = this.selected(), before = () => {}) {
    const kind = this.grouping(ids);
    const run = (action) => () => (before(), this.act(action));
    return [
      ...(kind ? [{ label: NAMES[kind], icon: kind, ...(this.desk ? { shortcut: KEYS[kind] } : {}), onSelect: run(kind) }] : []),
      { label: "锁定", icon: "lock", onSelect: run("lock") },
    ];
  }

  canEdit() {
    return this.app.pictureTool.canEdit() || this.app.lasso.canEdit();
  }

  /** 右键、长按的地方有锁定的：菜单里的解锁，几样叠着时是最上面那样。没有是空的。 */
  unlockItems(clientX, clientY) {
    if (!this.canEdit()) return [];
    const [x, y] = this.app.toWorld(clientX, clientY);
    const hit = pickAt(this.app.state, x, y, this.app.viewport.scale, { see: this.see, want: ({ lock }) => !!lock });
    return hit ? [{ label: "解锁", icon: "unlock", onSelect: () => this.unlock(hit) }] : [];
  }

  /** 长按（没拿着选择工具时右键）带文字这样的一组：整组的菜单。图片加笔迹的在 picture-tool.js。没有是 null。 */
  contextItems(clientX, clientY) {
    const { lasso } = this.app;
    if (!lasso.canEdit() || (this.desk && lasso.active)) return null;
    const ids = this.whole(this.hit(clientX, clientY));
    return ids && !this.lead(ids) ? lasso.menuItems(ids, () => this.show(ids)) : null;
  }

  /** ⌘G 分组，⇧⌘G 取消分组。处理了返回 true。 */
  onKey(event) {
    if (!(event.metaKey || event.ctrlKey) || event.altKey || event.key.toLowerCase() !== "g" || !this.selected().length) return false;
    event.preventDefault(); // 浏览器的查找下一个
    const { lasso, pictureTool } = this.app;
    if (this.canEdit() && !lasso.drag && !pictureTool.drag && !pictureTool.crop) this.act(event.shiftKey ? "ungroup" : "group");
    return true;
  }
}
