// 在网页画布上做和 App/Replay.swift 一样的动作，记一样口径的数字（网页自己的诊断面板 perf.js）。
// 由 run.sh 在模拟器的 WKWebView 里跑（callAsyncJavaScript）。改一边的动作要改另一边。
const nap = (ms) => new Promise((ok) => setTimeout(ok, ms));
const until = async (what, find) => {
  for (let i = 0; i < 300; i++) {
    const found = await find();
    if (found) return found;
    await nap(100);
  }
  throw new Error(`等不到 ${what}`);
};
await until("连上服务端", () => window.whiteboard?.net.joined);
const app = window.whiteboard;
const { input, renderer, viewport, perf } = app;
const { boards } = await (await fetch("/api/boards")).json();
const named = (name) => boards.find((board) => board.name.startsWith(name)).id;
perf.toggle(true);

// 面板报一次卡顿就把帧记录清空（perf.js 的 report），所以自己另记一份，同样只留最近 3 秒
let frames = [];
const frame = perf.frame.bind(perf);
perf.frame = (now, dt, ms) => {
  frames.push([now, dt]);
  frames = frames.filter((one) => now - one[0] <= 3000);
  frame(now, dt, ms);
};

// 动作在每帧画之前送进去，和原生那边一样：不多等一帧
let act = null;
const flush = input.flushLive.bind(input);
input.flushLive = () => {
  act?.(performance.now());
  flush();
};

const lines = [];
const ms = (v) => v.toFixed(1);
const view = (x, y, scale) => {
  Object.assign(viewport, { x, y, scale });
  renderer.fullDirty = true;
};

/** 稳一秒，再做 4 秒。step 收到这一步开始之后的秒数。 */
const run = async (name, step) => {
  await nap(1000);
  let began = null;
  await new Promise((done, fail) => {
    act = (now) => {
      if (began === null) {
        webkit.messageHandlers.shot.postMessage(`开始 ${name}`); // run.sh 看着这两行量处理器时间
        began = now;
        frames = [];
        perf.renderMs = 0;
      }
      const at = (now - began) / 1000;
      try {
        if (at < 4) return step(at, now);
      } catch (err) {
        fail(err);
      }
      act = null;
      webkit.messageHandlers.shot.postMessage(`结束 ${name}`);
      done();
    };
  });
  const gaps = frames.map((f) => f[1]);
  lines.push(
    `${name}：帧率 ${((1000 * gaps.length) / gaps.reduce((a, b) => a + b, 0)).toFixed(0)}，最长 ${ms(Math.max(...gaps))} ms，` +
      `渲染 ${ms(perf.renderMs)} ms，停在 ${Math.round(viewport.x)} ${Math.round(viewport.y)}`,
  );
};

const touch = (type, id, x, y) =>
  input.stage.dispatchEvent(
    new PointerEvent(type, { clientX: x, clientY: y, pointerType: "touch", pointerId: 100 + id, isPrimary: id === 1,
      pressure: type === "pointerup" ? 0 : 0.5, buttons: type === "pointerup" ? 0 : 1, bubbles: true, cancelable: true }),
  );
const lift = (...ids) => ids.forEach((id) => touch("pointerup", id, 600, 400));

await app.open(named("写满笔迹"));
await until("五千笔", () => app.state.strokes.length >= 5000); // 第二次起，上一次写的几笔也在
view(0, 0, 1);

// ---- 写字：每秒 240 个采样，走外壳交给网页的那条路，带四个预测的点
input.setShell({ active: true, version: "compare", bridge: 1 });
const write = async (name, tool, every, path) => {
  app.setTool(tool);
  const sample = (at, now, ph) => {
    const [x, y] = path(at);
    return { id: 1, ph, k: "real", t: now / 1000, x, y, f: (0.35 + 0.2 * Math.sin(at * 9)) * 4, fmax: 4, alt: 1, az: 0, ui: null, est: [] };
  };
  const send = (samples, pred) => input.receiveShell({ samples, updates: [], pred });
  let last = 0;
  await run(name, (at, now) => {
    if (!last || Math.floor(last / every) < Math.floor(at / every)) {
      if (last) send([sample(last, now, "up")], null);
      last = Math.max(at, 0.001);
      return send([sample(last, now, "down")], null);
    }
    const samples = [];
    while (last + 1 / 240 <= at) samples.push(sample((last += 1 / 240), now - at * 1000 + last * 1000, "move"));
    send(samples, { id: 1, samples: [1, 2, 3, 4].map((i) => sample(at + i / 240, now + i * 4, "move")) });
  });
  send([sample(4, performance.now(), "up")], null);
};
await write("写字", { tool: "pen", color: "#1c1c1e", width: 3 }, 1, (p) => [60 + (p % 1) * 700, 200 + p * 40 + 60 * Math.sin(p * 14)]);
await write("荧光笔", { tool: "highlighter", color: "#fed031", width: 5 }, 100, (p) => [400 + 300 * Math.sin(p * 9), 200 + p * 100]);

// ---- 拖动
view(0, 0, 1);
let down = false;
await run("拖动", (at) => {
  if (!down) touch("pointerdown", 1, 600, 400);
  down = true;
  touch("pointermove", 1, 600 - 300 * Math.sin(at * 2), 400 - 200 * Math.sin(at * 3));
});
lift(1);

// ---- 缩放
await nap(1500);
view(0, 0, 1);
down = false;
await run("缩放", (at) => {
  if (!down) {
    touch("pointerdown", 1, 500, 400);
    touch("pointerdown", 2, 700, 400);
  }
  down = true;
  const half = 100 * (1 + 0.8 * Math.sin(at * 3));
  touch("pointermove", 1, 600 - half, 400);
  touch("pointermove", 2, 600 + half, 400);
});
lift(1, 2);

// ---- 连显卡一起算：画完读一个像素，逼它画完再往下走
await nap(1500);
const timed = (work, ctx) => {
  const took = [];
  for (let i = 0; i < 12; i++) {
    const began = performance.now();
    work();
    ctx.getImageData(0, 0, 1, 1);
    took.push(performance.now() - began);
  }
  return ms(took.sort((a, b) => a - b)[6]);
};
view(0, 0, 1);
await nap(500);
lines.push(`从头画一屏，等显卡画完：${timed(() => renderer.fullRedraw(), renderer.baseCtx)} ms`);

// ---- 翻页
await app.open(named("40 页论文"));
await until("论文", () => app.state.layers.length === 40);
await nap(2000);
let flicking = false;
await run("翻页", (at) => {
  const phase = (at % 0.5) / 0.25;
  const y = 700 - 500 * Math.min(1, phase);
  if (phase < 1 && !flicking) touch("pointerdown", 1, 600, y);
  if (phase < 1 || flicking) touch("pointermove", 1, 600, y);
  if (phase >= 1 && flicking) touch("pointerup", 1, 600, y);
  flicking = phase < 1;
});
return `\n${lines.join("\n")}\n`;
