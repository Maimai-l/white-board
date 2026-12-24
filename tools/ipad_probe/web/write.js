// 写字页：手写板就是正式的 inksync，Pencil 的采样由 App 照正式外壳的格式送来。
// 三个时间都从采样自己的时间戳算起：送到页面、画完的那一帧、再下一帧开始。
// 之后还有屏幕自己显示的时间，两种打开方式一样，这里量不到。

import { createInkPad } from "/inksync/inkpad.js";
import { TEXT_FONT, fontFor } from "/inksync/text.js";

const errors = [];
addEventListener("error", (event) => errors.push(event.message));
addEventListener("unhandledrejection", (event) => errors.push(String(event.reason)));

const pad = createInkPad(document.querySelector("#pad"), {
  board: "probe", storage: "probe-write:", transport: "local", initial: {}, fingerDraw: true, role: "ipad",
});

const list = { 送到页面: [], 画完: [], 下一帧: [] };
const seen = { batches: 0, samples: 0, most: 0, predicted: 0, updates: 0, force: [], tilt: [] };
const web = { events: 0, coalesced: 0, predicted: 0, pressure: [], tilt: [], lag: [] };
const frames = [];
let offset = null; // App 的时钟减去页面的时钟，毫秒
let writing = 0;

const shell = window.whiteboardShell;
const receive = shell.receive;
shell.receive = (batch) => {
  receive(batch);
  seen.batches += 1;
  seen.samples += batch.samples.length;
  seen.most = Math.max(seen.most, batch.samples.length);
  seen.updates += batch.updates.length;
  if (batch.pred) seen.predicted = Math.max(seen.predicted, batch.pred.samples.length);
  for (const sample of batch.samples) {
    seen.force.push(sample.f);
    seen.tilt.push((sample.alt * 180) / Math.PI);
  }
  const last = batch.samples[batch.samples.length - 1];
  if (!last || offset === null) return;
  const since = () => performance.now() + offset - last.t * 1000;
  writing = performance.now();
  list.送到页面.push(since());
  // 手写板自己的这一帧排在前面，轮到这里时已经画完
  requestAnimationFrame(() => {
    list.画完.push(since());
    requestAnimationFrame(() => list.下一帧.push(since()));
  });
};

let previous = 0;
function frame(now) {
  if (previous && performance.now() - writing < 100) frames.push(now - previous);
  previous = now;
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

// 网页自己收到的笔事件：App 不送采样时只能靠它们
addEventListener("pointermove", (event) => {
  if (event.pointerType !== "pen") return;
  web.events += 1;
  web.lag.push(performance.now() - event.timeStamp);
  web.pressure.push(event.pressure);
  web.tilt.push(event.altitudeAngle === undefined ? event.tiltX : (event.altitudeAngle * 180) / Math.PI);
  if (event.getCoalescedEvents) web.coalesced = Math.max(web.coalesced, event.getCoalescedEvents().length);
  if (event.getPredictedEvents) web.predicted = Math.max(web.predicted, event.getPredictedEvents().length);
}, { capture: true, passive: true });

document.querySelector("#font").style.fontFamily = TEXT_FONT;
document.querySelector("#font").textContent = "字体对照：白板 手写 骨直角 Ag 0123456789";

const at = (values, q) => [...values].sort((a, b) => a - b)[Math.min(values.length - 1, Math.floor(values.length * q))];
const ms = (values) => (values.length ? `中位 ${at(values, 0.5).toFixed(1)}，九成在 ${at(values, 0.9).toFixed(1)} 以内，最长 ${at(values, 1).toFixed(1)}` : "没有");
const range = (values) => (values.length ? `${at(values, 0).toFixed(3)} 到 ${at(values, 1).toFixed(3)}` : "没有");

window.probeClock = () => performance.now();
window.probeOffset = (value) => { offset = value; };
window.probeReset = () => {
  for (const values of [...Object.values(list), frames, seen.force, seen.tilt, web.pressure, web.tilt, web.lag]) values.length = 0;
  Object.assign(seen, { batches: 0, samples: 0, most: 0, predicted: 0, updates: 0 });
  Object.assign(web, { events: 0, coalesced: 0, predicted: 0 });
};
window.probeSummary = () => {
  const context = document.createElement("canvas").getContext("2d");
  const width = (text, font) => { context.font = font; return context.measureText(text).width.toFixed(2); };
  const sample = "白板 手写 骨直角 Ag 012";
  return [
    `来源 ${location.origin}　手写板 ${pad.board ? "正常" : "没起来"}　${pad.snapshot().strokes.length} 笔　App 送采样 ${pad.shell.active ? "通" : "不通"}`,
    ...Object.entries(list).map(([name, values]) => `采样到${name}（毫秒）：${ms(values)}`),
    `采样 ${seen.samples} 个，${seen.batches} 批，一批最多 ${seen.most} 个，预测最多 ${seen.predicted} 个，力度修正 ${seen.updates} 次`,
    `压力 ${range(seen.force)}，笔和屏幕的夹角 ${range(seen.tilt)} 度`,
    `写的时候的帧间隔（毫秒）：${ms(frames)}`,
    `网页自己的笔事件 ${web.events} 个，延迟（毫秒）${ms(web.lag)}，压力 ${range(web.pressure)}，夹角 ${range(web.tilt)}`,
    `getCoalescedEvents ${"getCoalescedEvents" in PointerEvent.prototype ? `有，最多 ${web.coalesced}` : "没有"}，getPredictedEvents ${"getPredictedEvents" in PointerEvent.prototype ? `有，最多 ${web.predicted}` : "没有"}`,
    `字宽：白板的字体 ${width(sample, fontFor(100))}，粗体 ${width(sample, fontFor(100, true))}，系统字体 ${width(sample, "100px system-ui")}，衬线 ${width(sample, "100px serif")}`,
    errors.length ? `页面报错：${errors.join("；")}` : "页面没有报错",
  ].join("\n");
};
