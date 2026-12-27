// 编辑文字框的编辑器：接打字、说出现在的字和选中的位置。怎么存、怎么同步、撤销都在 text-tool.js。
//
// 有两种，对 text-tool.js 是同一套方法，位置都按整个框的字数：
//   * 这里的 BoxEditor：整个框是一个 contenteditable，换行、选中、撤销多半交给浏览器；
//   * text-lines.js 的 LineEditor：触摸设备上写答题横线用，每条线一个输入框，随手写落在哪条线就进哪条线。

import { el } from "/inksync/util.js";
import { BOLD_WEIGHT, PAD_X, PAD_Y, TEXT_FONT, fillRuns, rowHeight, textFrame, trackingAt, wellFormed } from "/inksync/text.js";

/**
 * 编辑器里最后一个看得见的节点（跳过空的文字和零宽字符），不管套在几层 span、b 里面。
 */
function lastLeaf(root) {
  let node = root.lastChild;
  while (node) {
    if (node.nodeType === 3 && !node.nodeValue.replace(/\u200b/g, "")) {
      node = node.previousSibling || (node.parentNode !== root ? node.parentNode.previousSibling : null);
      continue;
    }
    if (node.nodeType === 1 && node.tagName !== "BR" && node.lastChild) {
      node = node.lastChild;
      continue;
    }
    return node;
  }
  return null;
}

/**
 * 把编辑器里的 DOM 读回字和粗体区间。不同浏览器换行的写法不一样（Chromium 在 pre-wrap 里是
 * "\n"，WebKit 可能是 <br> 或 <div>），这里都认。
 *
 * 最后那一个换行是浏览器垫着让光标所在的空行看得见的，不是字：WebKit 垫的是 <br>，而且放在最后一个
 * span、b 里面；Chromium 在 pre-wrap 里垫的是一个 "\n"（行尾回车之后是 "hello\n\n"）。以前多读出
 * 这一个换行，框就比看到的多一行、底边也拖不上去（用户 2026-12-13 截图）。反过来，打开一个以换行结尾的
 * 框时也要垫上一个（见 open），不然最后那个空行在编辑器里看不见。
 */
export function readEditor(root, visit = null) {
  let text = "";
  const bold = [];
  let boldStart = -1;
  const setBold = (on) => {
    if (on && boldStart < 0) boldStart = text.length;
    if (!on && boldStart >= 0) {
      if (text.length > boldStart) bold.push(boldStart, text.length);
      boldStart = -1;
    }
  };
  const walk = (node, isBold) => {
    for (const child of node.childNodes) {
      if (child.nodeType === 3) {
        const value = child.nodeValue.replace(/​/g, "");
        if (!value) continue;
        setBold(isBold);
        if (visit) visit(text.length, child);
        text += value;
        continue;
      }
      if (child.nodeType !== 1) continue;
      const tag = child.tagName;
      if (tag === "BR") {
        if (visit) visit(text.length, child);
        if (child === placeholder) continue;
        setBold(isBold);
        text += "\n";
        continue;
      }
      if ((tag === "DIV" || tag === "P") && text && !text.endsWith("\n")) {
        setBold(false);
        text += "\n";
      }
      let childBold = isBold;
      if (tag === "B" || tag === "STRONG") childBold = true;
      const weight = child.style && child.style.fontWeight;
      if (weight) childBold = weight === "bold" || Number(weight) >= 600;
      walk(child, childBold);
    }
  };
  const last = lastLeaf(root);
  const placeholder = last && last.nodeType === 1 && last.tagName === "BR" ? last : null;
  walk(root, false);
  setBold(false);
  if (!placeholder && last && last.nodeType === 3 && last.nodeValue.endsWith("\n") && text.endsWith("\n")) {
    text = text.slice(0, -1);
  }
  for (let i = bold.length - 1; i >= 0; i--) bold[i] = Math.min(bold[i], text.length);
  // 相邻的区间并起来
  const merged = [];
  for (let i = 0; i < bold.length; i += 2) {
    if (bold[i] >= bold[i + 1]) continue; // 只剩垫着的那个换行的区间
    if (merged.length && merged[merged.length - 1] === bold[i]) merged[merged.length - 1] = bold[i + 1];
    else merged.push(bold[i], bold[i + 1]);
  }
  return { text: wellFormed(text), bold: merged };
}

/** 选中的一段在字里的起止位置；光标不在编辑器里时返回 null。 */
function selectionIn(root) {
  const selection = getSelection();
  if (!selection.rangeCount) return null;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return null;
  return [offsetIn(root, range.startContainer, range.startOffset), offsetIn(root, range.endContainer, range.endOffset)];
}

/** DOM 里的一处（``node``、``offset``）是 ``root`` 里第几个字。 */
export function offsetIn(root, node, offset) {
  const head = document.createRange();
  head.setStart(root, 0);
  head.setEnd(node, offset);
  const copy = document.createElement("div");
  copy.append(head.cloneContents(), "\u0001"); // 垫在后面：末尾的换行不会被当成占位的
  return readEditor(copy).text.indexOf("\u0001");
}

/**
 * 第几个字在 DOM 里的哪一处：``positions`` 每个给一组 ``[node, offset]``。和 readEditor 一样数：换行有 ``\n``、``<br>``、
 * 浏览器另起的 ``<div>`` 几种写法。
 */
export function spotsIn(root, positions) {
  const spots = positions.map(() => null);
  readEditor(root, (at, node) => {
    const text = node.nodeType === 3;
    const last = at + (text ? node.nodeValue.length : 0);
    for (const [i, position] of positions.entries()) {
      if (spots[i] || position < at || position > last) continue;
      spots[i] = text ? [node, position - at] : [node.parentNode, [...node.parentNode.childNodes].indexOf(node)];
    }
  });
  return spots.map((spot) => spot || [root, root.childNodes.length]);
}

/** 选中编辑器里 [start, end) 这一段。 */
function select(root, start, end) {
  const [from, to] = spotsIn(root, [start, end]);
  const range = document.createRange();
  range.setStart(...from);
  range.setEnd(...to);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}

const shownBaselines = new Map();

/** 这个字号、行距的一行字，编辑器里的基线离行的上边多远（量出来的）。 */
export function shownBaseline(stroke) {
  const key = `${stroke.fs}/${rowHeight(stroke)}`;
  if (!shownBaselines.has(key)) {
    // 没有内容的 inline-block 底边坐在基线上
    const mark = el("span", { style: { display: "inline-block" } });
    const row = el("div", { text: "国", style: { position: "fixed", visibility: "hidden", fontFamily: TEXT_FONT } });
    Object.assign(row.style, { fontSize: `${stroke.fs}px`, lineHeight: `${rowHeight(stroke)}px` });
    row.append(mark);
    document.body.append(row);
    shownBaselines.set(key, mark.getBoundingClientRect().bottom - row.getBoundingClientRect().top);
    row.remove();
  }
  return shownBaselines.get(key);
}

/** 一处能打字的地方。 */
export const typingBox = (label) => (
  el("div", {
    class: "text-editor",
    contenteditable: "true",
    role: "textbox",
    "aria-multiline": "true",
    "aria-label": label,
    spellcheck: "false",
  })
);

export class BoxEditor {
  constructor() {
    this.root = typingBox("文字");
    this.root.style.fontFamily = TEXT_FONT;
    this.root.hidden = true;
    // 笔正在往里写、写完要重新排：只有每条线一个输入框的才有（LineEditor）
    this.writing = false;
    this.pending = false;
  }

  get hidden() {
    return this.root.hidden;
  }

  show() {
    this.root.hidden = false;
  }

  close() {
    this.root.hidden = true;
    this.root.textContent = "";
  }

  get focused() {
    return document.activeElement === this.root;
  }

  focus() {
    this.root.focus({ preventScroll: true });
  }

  blur() {
    this.root.blur();
  }

  /** 编辑器里的 ``{ text, bold }``。 */
  read() {
    return readEditor(this.root);
  }

  fill(stroke) {
    fillRuns(this.root, stroke);
    // 以换行结尾的字：最后一个空行要垫一个 <br> 才看得见（readEditor 读的时候不算它）
    if ((stroke.x || "").endsWith("\n")) this.root.append(document.createElement("br"));
  }

  clear() {
    this.root.textContent = "";
  }

  /** 选中的 ``[从, 到]``；光标不在这里是 null。 */
  range() {
    return selectionIn(this.root);
  }

  select(start, end) {
    select(this.root, start, end);
  }

  /** 光标放在屏幕上的 (x, y)；那里没有字返回 false。 */
  placeCaret([x, y]) {
    let range = null;
    if (document.caretRangeFromPoint) range = document.caretRangeFromPoint(x, y);
    else if (document.caretPositionFromPoint) {
      const pos = document.caretPositionFromPoint(x, y);
      if (pos) {
        range = document.createRange();
        range.setStart(pos.offsetNode, pos.offset);
      }
    }
    if (!range || !this.root.contains(range.startContainer)) return false;
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    return true;
  }

  caretToEnd() {
    const range = document.createRange();
    range.selectNodeContents(this.root);
    range.collapse(false);
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }

  /** 光标处（选中的字）是不是粗体。 */
  get bold() {
    return document.queryCommandState("bold");
  }

  /** 做一次编辑，名字和 execCommand 的一样。 */
  run(name, value) {
    document.execCommand(name, false, value);
  }

  /**
   * 在光标处插入几行。光标后面还有补的空行，整段交给浏览器的话，它会把中间几行包进 <div>，丢掉粗体，
   * 所以一行一行地插。
   */
  insertRows(text) {
    const { bold } = this;
    for (const [i, row] of text.split("\n").entries()) {
      if (i) document.execCommand("insertLineBreak");
      if (this.bold !== bold) document.execCommand("bold");
      if (row) document.execCommand("insertText", false, row);
    }
  }

  /** 这次输入浏览器自己做得对。 */
  handles() {
    return true;
  }

  /** 选中了几行、要我们自己拷贝的那一段；浏览器会做的是 null。 */
  get spanning() {
    return null;
  }

  /** 几步改动一起做。 */
  batch(run) {
    return run();
  }

  /** 笔写着的那一行现在就算写完。 */
  settle() {}

  /** 摆到框的位置：排版用世界单位，整体按当前缩放变换。``auto``：这是点一下打出来的字，高矮跟着字走。 */
  place(stroke, { left, top, scale, auto }) {
    const { fs } = stroke;
    const frame = textFrame(stroke);
    const { style } = this.root;
    // 自动宽度：编辑器跟着字变宽，不换行；定宽的框：宽度是框的宽度，字在里面换行
    style.width = stroke.aw ? "max-content" : `${frame.x1 - frame.x0}px`;
    style.minWidth = stroke.aw ? `${2 * fs * PAD_X + 2}px` : "";
    style.whiteSpace = stroke.aw ? "pre" : "pre-wrap";
    style.minHeight = auto ? "" : `${frame.y1 - frame.y0}px`;
    style.fontSize = `${fs}px`;
    style.letterSpacing = `${trackingAt(fs)}em`;
    style.setProperty("--bold-spacing", `${trackingAt(fs, true)}em`);
    style.lineHeight = `${rowHeight(stroke)}px`;
    style.padding = `${fs * PAD_Y}px ${fs * PAD_X}px`;
    style.color = stroke.color;
    style.transform = `translate(${left}px, ${top}px) scale(${scale})`;
    this.root.querySelectorAll("b").forEach((b) => {
      b.style.fontWeight = String(BOLD_WEIGHT);
    });
  }
}
