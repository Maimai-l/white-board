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
await step("editor", () => {});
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
await step("settings", async () => { escape(); await nap(600); (await named(".lib-side .lib-nav", "设置")).click(); });
return JSON.stringify(states);
