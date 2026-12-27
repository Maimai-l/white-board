// 在页面里跑（callAsyncJavaScript）：把 iPad 上的主要界面走一遍，记下每个控件多大、在哪。check.sh 拿两个系统的结果比，每个界面各截一张图。
const nap = (ms) => new Promise((ok) => setTimeout(ok, ms));
const q = (selector) => document.querySelector(selector);
const until = async (find, what) => {
  for (let i = 0; i < 80; i++) {
    const found = find();
    if (found) return found;
    await nap(100);
  }
  throw new Error(`等不到 ${what}`);
};
const node = (selector) => until(() => q(selector), selector);
const named = (selector, text) =>
  until(() => [...document.querySelectorAll(selector)].find((el) => el.textContent.includes(text)), `${selector} ${text}`);
const classes = (el) => (typeof el.className === "string" ? el.className : el.className.baseVal).trim().split(/\s+/).join(".");
const seen = (el) => {
  const r = el.getBoundingClientRect(), s = getComputedStyle(el);
  return r.width > 1 && r.height > 1 && s.visibility !== "hidden" && s.opacity !== "0"
    && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
};
const states = {};
const step = async (name, act) => {
  await act();
  await nap(900); // 动画走完；两个系统的快慢不一样，量的是停下来的样子
  states[name] = [...document.querySelectorAll("#ui svg, #ui img, #ui button, #ui input, #ui [class]")].filter(seen).map((el) => {
    const r = el.getBoundingClientRect();
    return [`${el.tagName.toLowerCase()}.${classes(el)} < ${classes(el.parentElement)}`, ...[r.left, r.top, r.width, r.height].map(Math.round)];
  });
  // 白板卡片上的时间换成固定的：两版前后走，时间总是不同
  const texts = document.createTreeWalker(q("#ui"), NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) texts.currentNode.data = texts.currentNode.data.replace(/^\s*\d\d:\d\d\s*$/, "09:41");
  // 图片跟着动画变大小时画过的样子会留着，停下来以后重画一次
  const pictures = [...document.querySelectorAll('#ui img, #ui [style*="background-image"]')].filter(seen);
  for (const shown of ["hidden", ""]) {
    for (const el of pictures) el.style.visibility = shown;
    await nap(100);
  }
  webkit.messageHandlers.shot.postMessage(name);
  await nap(1800); // 等 check.sh 截好图
};
const escape = () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));

await until(() => window.whiteboard?.net.joined && q("#pk-host .pk-picker"), "连上服务端");
const { boards } = await (await fetch("/api/boards")).json();
const doc = boards.find((b) => b.name === "ipad-sim");
whiteboard.open(doc.id);
await until(() => whiteboard.net.joined && q("#topleft").textContent.includes("ipad-sim"), "文档板");
await nap(1500);
await step("editor", () => until(() => q(".scrubber").dataset.state === "hidden", "页码滑条淡出"));
// 荧光笔盖在黑字上：看字有没有变淡，写着的时候（highlighting）和抬笔以后（highlighted）颜色一不一样
const pen = (type, x, y) => whiteboard.input.stage.dispatchEvent(new PointerEvent(type, {
  clientX: x, clientY: y, pointerType: "pen", pointerId: 7, isPrimary: true, pressure: type === "pointerup" ? 0 : 0.05,
  buttons: type === "pointerup" ? 0 : 1, bubbles: true, cancelable: true,
}));
await step("highlighting", async () => {
  pen("pointerdown", 180, 170);
  for (let i = 1; i <= 60; i++) pen("pointermove", 180 + i * 6, i % 12 < 6 ? 170 + (i % 6) * 40 : 370 - (i % 6) * 40);
  pen("pointerup", 540, 170);
  q('#pk-host [data-tool="marker"]').click();
  for (const y of [200, 280, 360]) {
    pen("pointerdown", 150, y);
    for (let x = 156; x <= 600; x += 6) { pen("pointermove", x, y + Math.sin(x / 60) * 6); if (x % 60 === 0) await nap(16); }
    if (y !== 360) pen("pointerup", 600, y);
  }
});
await step("highlighted", () => { pen("pointerup", 600, 360); q('#pk-host [data-tool="pen"]').click(); });
await step("more", async () => { q('#pk-host button[data-act="more"]').click(); await node("#pk-host .pk-pop[data-open] .more"); });
await step("feedback", async () => { (await named(".more-row", "提交反馈")).click(); await node(".feedback-dialog"); });
await step("export", async () => {
  (await named(".feedback-dialog button", "取消")).click();
  await nap(600);
  q('#pk-host button[data-act="more"]').click();
  (await named(".more-row", "导出")).click(); 
  await node(".export-card");
});
await step("status", async () => { (await named(".export-footer button", "取消")).click(); await nap(600); q("#status").click(); });
await step("library", async () => { escape(); q('#topleft button[aria-label="白板库"]').click(); await node(".gallery.library .board-item[data-board]"); });
await step("board-menu", async () => {
  const card = q(".board-item[data-board]"), r = card.getBoundingClientRect();
  card.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, button: 2, clientX: r.left + 60, clientY: r.top + 60 }));
  await node(".menu .menu-item");
});
await step("new-board", async () => { escape(); await nap(600); q(".lib-new").click(); await node(".lib-new-panel"); });
await step("sidebar", async () => { escape(); await nap(600); q('button[aria-label="显示边栏"]').click(); });
await step("settings", async () => { (await named(".lib-side .lib-nav", "设置")).click(); });
// 下一台打开的是同一块白板，写过的要撤掉
for (let i = 0; i < 4; i++) { whiteboard.undo(); await nap(200); }
return JSON.stringify(states);
