// check.sh 在 iPad 模拟器的外壳里跑的每一步：step 是哪一步，返回的话打到标准输出。
// 页面打开之后由外壳（调试构建的 ShellCheck.swift）调用。
const [name, a, b, c] = step.split(" ");
const started = performance.timeOrigin;

const until = async (what, check, limit = 15000) => {
  const end = performance.now() + limit;
  for (;;) {
    const value = await check();
    if (value) return value;
    if (performance.now() > end) throw new Error(`等不到：${what}`);
    await new Promise((done) => setTimeout(done, 20));
  }
};

const pad = name === "service" ? null : await until("页面跑起来", () => window.whiteboard);
const count = () => pad.state.strokes.length;
const sent = () => until("都送到 Mac", () => pad.net.joined && pad.net.outbox.length === 0, 30000);
const frame = () => new Promise((done) => requestAnimationFrame(done));

/** Pencil 写一笔：和外壳送来的采样一样，240 个点一秒，每帧四个。 */
let pen = Math.floor(performance.now()) % 100000;
async function stroke(x, y) {
  const id = (pen += 1);
  const fmax = 4.1666666667;
  let t = performance.now() / 1000;
  for (let i = 0; i < 40; i += 4) {
    const samples = [0, 1, 2, 3].map((k) => ({
      id, ph: i + k === 0 ? "down" : i + k === 39 ? "up" : "move", k: "real", t: (t += 1 / 240),
      x: x + 3 * (i + k) + 0.37, y: y + Math.sin((i + k) / 6) * 8, f: 1.2, fmax, alt: 0.95, az: 2.21, est: [], ui: null,
    }));
    window.whiteboardShell.receive({ bridge: 1, samples, pred: null, updates: [] });
    if (i === 36) return performance.now(); // 抬笔的时候
    await frame();
  }
}

// 别的手写服务（examples/qb-server）的页面，它的库和白板同名。a 是写几笔，b 是写完该有几笔
if (name === "service") {
  const page = await until("刷题页跑起来", () => window.pad && window.pad.board && window.pad);
  const strokes = () => page.snapshot().strokes.length;
  if (Number(a)) {
    await until("连上", () => page.status === "online" && page.shell.active);
    webkit.messageHandlers.whiteboard.postMessage({ type: "say", text: "SERVICE" });
    await until("服务关了", () => page.status === "offline", 40000);
    for (let i = 0; i < Number(a); i += 1) await stroke(100, 420 + i * 30);
    await new Promise((done) => setTimeout(done, 1500)); // 等它进库
  } else await until("送到了", () => page.status === "online");
  await until(`${b} 笔，现在 ${strokes()}`, () => strokes() === Number(b));
  return `刷题页 ${strokes()} 笔`;
}

async function write(n, x) {
  const before = count();
  // 从 200 起：顶上的消息条最多到 150，笔落在上面是点它
  for (let i = 0; i < n; i += 1) await stroke(x, 200 + (i % 20) * 28);
  await until(`写上 ${n} 笔`, () => count() === before + n);
}
const say = (text) => webkit.messageHandlers.whiteboard.postMessage({ type: "say", text });
const kind = () => (window.whiteboardApp ? "自己带的页面" : "Mac 的页面");
const saved = async () => {
  pad.persist();
  await pad.cache.get("last");
  await until("存进网页的库", async () => {
    const board = await pad.cache.loadBoard(pad.state.id);
    return board && board.strokes.length === count();
  });
};
const newBoard = async () => {
  const before = pad.state.id;
  pad.net.send({ t: "newboard", kind: "board" });
  await until("新建白板", () => pad.state.id !== before);
  return pad.state.id;
};

const picture = (src) => new Promise((done, fail) => {
  const img = new Image();
  img.onload = () => done(img);
  img.onerror = () => fail(new Error(`没有 ${src}`));
  img.src = src;
});
/** 缩成 48×68 的灰度，只看版面和内容。 */
const gist = (img) => {
  const canvas = Object.assign(document.createElement("canvas"), { width: 48, height: 68 });
  const g = canvas.getContext("2d");
  // 先缩一半再缩一半，直接缩到这么小有的浏览器只取几个点
  let [from, w, h] = [img, img.naturalWidth, img.naturalHeight];
  while (w > 96) {
    [w, h] = [Math.round(w / 2), Math.round(h / 2)];
    const half = Object.assign(document.createElement("canvas"), { width: w, height: h });
    half.getContext("2d").drawImage(from, 0, 0, w, h);
    from = half;
  }
  g.drawImage(from, 0, 0, 48, 68);
  const { data } = g.getImageData(0, 0, 48, 68);
  return Array.from({ length: 48 * 68 }, (_, i) => Math.round((data[i * 4] + data[i * 4 + 1] + data[i * 4 + 2]) / 3));
};
const apart = (one, two) => one.reduce((sum, value, i) => sum + Math.abs(value - two[i]), 0) / one.length;

const paired = () => window.whiteboardApp.paired;

const steps = {
  /** 连着 Mac：两块白板各写两笔。 */
  async online() {
    await until("连上 Mac", () => pad.net.joined);
    await until("Pencil 走外壳", () => document.documentElement.dataset.shell === "active");
    const first = await newBoard();
    await write(2, 80);
    await sent();
    const second = await newBoard();
    await write(2, 80);
    await sent();
    // 封面走 ArrayBuffer
    const blob = await new Promise((done) => document.querySelector("#base").toBlob(done));
    const { postFile } = await import("/inksync/app-host.js").catch(() => ({}));
    if (postFile) {
      const answer = await postFile(`/api/thumb/${second}`, blob);
      if (!answer.ok) throw new Error(`封面没有收下：${answer.status}`);
      const back = await (await fetch(`/api/thumb/${second}?v=1`)).blob();
      if (Math.abs(back.size - blob.size) > 0) throw new Error(`封面 ${blob.size} 字节，Mac 上 ${back.size}`);
    }
    await saved();
    return `${first} ${second}`;
  },

  /** iPad 自己的白板库，没有 Mac：新建一块写 a 笔，改名、归进文件夹；另一块删进回收站。返回写了的那块。 */
  async own() {
    await until("打开自己的白板库", () => pad.net.joined);
    await until("Pencil 走外壳", () => document.documentElement.dataset.shell === "active");
    const waste = await newBoard();
    const mine = await newBoard();
    await write(Number(a), 80);
    await sent();
    pad.net.send({ t: "rename", board: mine, name: "数学" });
    pad.net.send({ t: "folder", board: mine, folder: "高一" });
    pad.net.send({ t: "delboard", board: waste });
    const { ui } = pad;
    await ui.openBoards();
    await until("白板库里有封面和新名字", () => document.querySelector(`.board-item[data-board="${mine}"]`)?.textContent.includes("数学"));
    await until("删掉的不在名单里", () => !document.querySelector(`.board-item[data-board="${waste}"]`));
    if (ui.may("export")) throw new Error("还不能导出，却有导出的入口");
    return mine;
  },

  /** 再打开自己的白板库：a 有 b 笔，名字和文件夹都在；再写 3 笔。 */
  async ownagain() {
    await until("打开自己的白板库", () => pad.net.joined);
    await until(`${b} 笔都在，现在 ${count()}`, () => pad.state.id === a && count() === Number(b));
    const { boards, folders } = await (await fetch("/api/boards")).json();
    const mine = boards.find((board) => board.id === a);
    if (mine.name !== "数学" || mine.data.folder !== "高一") throw new Error(`名字和文件夹是 ${JSON.stringify(mine)}`);
    if (!folders.includes("高一")) throw new Error(`文件夹只有 ${folders}`);
    if (!boards.some((board) => board.data && board.data.trashed)) throw new Error("回收站里没有删掉的那块");
    await write(3, 300);
    await sent();
    return `${count()} 笔，页面起来到写完 ${Math.round(performance.now())} 毫秒`;
  },

  /** 自己的白板库里导入：图片直接建一块，三页的 PDF 选第 1、3 页；贴一张图片。a 是 PDF 的 base64。返回 PDF 那块。 */
  async ownfiles() {
    await until("打开自己的白板库", () => pad.net.joined);
    const board = document.createElement("canvas");
    [board.width, board.height] = [60, 40];
    board.getContext("2d").fillRect(0, 0, 30, 40);
    const png = await new Promise((done) => board.toBlob(done));
    const shows = async (what, url, width, height) => {
      const image = new Image();
      image.src = url;
      await image.decode();
      if (image.naturalWidth !== width || Math.abs(image.naturalHeight - height) > 1) {
        throw new Error(`${what} 是 ${image.naturalWidth}×${image.naturalHeight}`);
      }
    };
    const page = (index, width) => pad.state.meta.layers[index].src.replace("{w}", width);

    await newBoard();
    const { src } = await pad.pictures.add(png);
    await until("图片送到了", () => !pad.pictures.waiting.size);
    await shows("贴上去的图片", `/api/pictures/${src}?w=640`, 60, 40);

    await pad.importDocs([new File([png], "照片.png", { type: "image/png" })]);
    await until("图片做的文档板", () => pad.state.meta.name === "照片" && pad.state.meta.layers.length === 1);
    await shows("图片做的那一页", page(0, 600), 600, 400);

    const paper = Uint8Array.from(atob(a), (one) => one.charCodeAt(0));
    const importing = pad.importDocs([new File([paper], "讲义.pdf", { type: "application/pdf" })]);
    const card = await until("选页的对话框", () => document.querySelector('.import-dialog [data-page="2"]'));
    const small = card.querySelector("img");
    small.loading = "eager";
    await until("缩略图画出来了", () => small.complete && small.naturalWidth > 0);
    card.click();
    [...document.querySelectorAll(".import-dialog button")].find((one) => one.textContent.trim() === "导入 2 页").click();
    await importing;
    await until("PDF 的两页", () => pad.state.meta.name === "讲义" && pad.state.meta.layers.length === 2);
    const [width, height] = pad.state.meta.data.doc.pages[1];
    await shows("原件的第三页", page(1, 800), 800, (800 * height) / width);
    await shows("封面", `/api/thumb/${pad.state.id}?v=new`, 420, (420 * height) / width);
    await write(2, 80);
    await sent();
    return pad.state.id;
  },

  /** 再打开：导入的 PDF 还在，画得出来。 */
  async ownfilesagain() {
    await until("PDF 那块还开着", () => pad.net.joined && pad.state.id === a && count() === 2);
    const image = new Image();
    image.src = pad.state.meta.layers[0].src.replace("{w}", 400);
    await image.decode();
    return `${image.naturalWidth}×${image.naturalHeight}`;
  },

  /** 没有 Mac 时导出那块 PDF（两页，第一页写了 2 笔）：再导入回来，每一页都和白板上的一样，笔迹在原来的地方。 */
  async ownexport() {
    await until("PDF 那块还开着", () => pad.net.joined && pad.state.id === a && count() === 2);
    const { ownExport } = await import("/static/js/own-export.js");
    const { downloadURL } = await import("/inksync/exporter.js");
    const shown = (index) => picture(pad.state.meta.layers[index].src.replace("{w}", 1200));
    const inked = (image) => {
      // 写字的那一块里有几个深色的点
      const canvas = Object.assign(document.createElement("canvas"), { width: image.naturalWidth, height: image.naturalHeight });
      const g = canvas.getContext("2d");
      g.drawImage(image, 0, 0);
      const at = image.naturalWidth / board.width;
      const { data } = g.getImageData((x0 - board.x) * at, (y0 - board.y) * at, (x1 - x0) * at, (y1 - y0) * at);
      let dark = 0;
      for (let i = 0; i < data.length; i += 4) dark += data[i] + data[i + 1] + data[i + 2] < 380 ? 1 : 0;
      return dark;
    };
    const board = pad.state.meta.layers[0];
    const { strokeBox } = await import("/static/js/own-pages.js");
    const boxes = pad.state.strokes.map(strokeBox);
    const [x0, y0] = [0, 1].map((side) => Math.min(...boxes.map((one) => one[side])));
    const [x1, y1] = [2, 3].map((side) => Math.max(...boxes.map((one) => one[side])));
    const before = [await shown(0), await shown(1)];
    const [bare, plain] = [inked(before[0]), before.map(gist)];

    const started = performance.now();
    const pdf = await ownExport(pad.state, a, { format: "pdf", paper: "a4", dpi: 144 });
    const took = Math.round(performance.now() - started);
    if (pdf.name !== "讲义-批注.pdf") throw new Error(`文件名是 ${pdf.name}`);
    const zip = await ownExport(pad.state, a, { format: "zip", paper: "a4", dpi: 144 });
    const png = await ownExport(pad.state, a, { format: "png", paper: "a4", dpi: 144, select: [0] });
    const image = await picture(URL.createObjectURL(png.blob));
    if (inked(image) < bare + 300) throw new Error(`PNG 上没有笔迹：${bare} → ${inked(image)}`);
    downloadURL(URL.createObjectURL(pdf.blob), pdf.name); // 交给系统的分享面板
    await new Promise((done) => setTimeout(done, 3000));

    const importing = pad.importDocs([new File([pdf.blob], "导出的.pdf", { type: "application/pdf" })]);
    const whole = await until("选页的对话框", () =>
      [...document.querySelectorAll(".import-dialog button")].find((one) => /^导入/.test(one.textContent.trim()) && !one.disabled));
    whole.click();
    await importing;
    await until("导出的 PDF 有两页", () => pad.state.meta.name === "导出的" && pad.state.meta.layers.length === 2);
    const after = [await shown(0), await shown(1)];
    if (inked(after[0]) < bare + 300) throw new Error(`PDF 上没有笔迹：${bare} → ${inked(after[0])}`);
    after.map(gist).forEach((page, index) => {
      const off = apart(page, plain[index]);
      if (off > (index ? 1 : 4)) throw new Error(`第 ${index + 1} 页的内容变了，差 ${off.toFixed(1)}`);
    });
    return `PDF ${pdf.blob.size} 字节、${took} 毫秒，PNG ${png.blob.size}，两页的压缩包 ${zip.blob.size}`;
  },

  /** 配对：连着 Mac 有两块白板，用二维码的内容（a）配好、同步完，页面不重新载入，接着连着 Mac 写。 */
  async pair() {
    await until("连上 Mac", () => pad.net.joined);
    await until("Pencil 走外壳", () => document.documentElement.dataset.shell === "active");
    const first = await newBoard();
    await write(2, 80);
    await sent();
    // Mac 窗口平时会画封面，这里没有窗口：替它存一张，之后 Mac 不在时 iPad 上要有（pairlive）
    const { postFile } = await import("/inksync/app-host.js");
    const cover = await new Promise((done) => document.querySelector("#base").toBlob(done));
    const answer = await postFile(`/api/thumb/${first}`, cover);
    if (!answer.ok) throw new Error(`封面没有收下：${answer.status}`);
    const second = await newBoard();
    await write(2, 80);
    await sent();
    webkit.messageHandlers.whiteboard.postMessage({ type: "pairWith", text: a });
    await until("同步完", () => paired() && paired().synced > 0 && paired().left === 0, 40000);
    await until("还连着 Mac", () => paired().here && pad.net.joined, 30000);
    if (pad.state.id !== second || count() !== 2) throw new Error(`配好之后是 ${pad.state.id}，${count()} 笔`);
    await write(1, 200);
    await sent();
    return `${first} ${second}`;
  },

  /** 配对的 Mac 不在：iPad 自己的白板库里都有。a 三笔，写成 7；b 两笔，写成 5；新建一块写 2 笔。c 是一份 PDF。 */
  async pairoff() {
    await until("自己的白板库接手", () => pad.net.joined && pad.state.id === a && count() === 3);
    const spent = Math.round(performance.now());
    if (paired().here) throw new Error("说连着 Mac");
    await write(4, 300);
    pad.net.send({ t: "sel", board: b });
    await until("换到另一块", () => pad.state.id === b && count() === 2);
    await write(3, 300);
    await sent();
    const page = await picture(`/api/doc/${c}/2?w=1600&v=2`);
    if (page.naturalWidth !== 1600) throw new Error(`PDF 的一页宽 ${page.naturalWidth}`);
    const made = await newBoard();
    await write(2, 80);
    await sent();
    say(`页面起来到能写 ${spent} 毫秒`);
    return made;
  },

  /** Mac 回来了：先同步再连过去，还是在看的那块（a，b 笔）。 */
  async pairback() {
    await until("连到 Mac", () => paired().here && pad.net.joined, 30000);
    await until(`${b} 笔，现在 ${count()}`, () => pad.state.id === a && count() === Number(b));
    return `${Math.round(performance.now())} 毫秒`;
  },

  /** 开着页面，Mac 走了又回来（check.sh 去停它、开它）：一直能写，不用重新载入。 */
  async pairlive() {
    await until("连着 Mac", () => paired().here && pad.net.joined, 30000);
    say("PAIR ON");
    const before = count();
    await until("自己的白板库接手", () => !paired().here && pad.net.joined, 60000);
    const cover = await (await fetch(`/api/thumb/${a}?v=9`)).blob();
    if (!(cover.size > 200)) throw new Error(`Mac 不在时没有 ${a} 的封面，${cover.size} 字节`);
    await write(2, 420);
    await sent();
    say("PAIR AWAY");
    await until("换回 Mac", () => paired().here && pad.net.joined, 60000);
    await write(1, 420);
    await sent();
    await until(`${before + 3} 笔，现在 ${count()}`, () => count() === before + 3);
    return `${pad.state.id} ${count()}`;
  },

  /** 移除：白板都还在 iPad 上，接着写。 */
  async pairend() {
    await until("连着 Mac", () => paired().here && pad.net.joined, 30000);
    const before = count();
    webkit.messageHandlers.whiteboard.postMessage({ type: "pairRemove" });
    await until("只用自己的白板库", () => !paired() && window.whiteboardApp.own && pad.net.joined);
    await write(1, 500);
    await sent();
    await until(`${before + 1} 笔，现在 ${count()}`, () => count() === before + 1);
    return `${count()} 笔`;
  },

  /** 导出：网页里做好的（blob）和 Mac 做好的各下载一份，白板的页面不能被换掉。a 是一块文档板。 */
  async files() {
    await until("连上 Mac", () => pad.net.joined);
    const { downloadURL } = await import("/inksync/exporter.js");
    downloadURL(URL.createObjectURL(new Blob(["一二三"], { type: "text/plain" })), "页面.txt");
    await new Promise((done) => setTimeout(done, 3000)); // 等分享面板出来再点下一个
    downloadURL(`/api/export/${a}?format=pdf`, "文档.pdf");
    await new Promise((done) => setTimeout(done, 3000));
    if (!pad.net.joined) throw new Error("下载之后和 Mac 断开了");
    return "点了两次下载，页面还在";
  },

  /**
   * 连着 Mac：看一份 PDF（a），记下 Mac 画的第 2 页和最后一页是什么样子（只取小的）。
   * 宽度正好是 sheets 的一半：缩小时经过的尺寸要一样，不然一行行的字会缩出不同的条纹，同一页也差很多。
   */
  async look() {
    await until("连上 Mac", () => pad.net.joined);
    const [second, last] = [await picture(`/api/doc/${a}/1?w=800&v=2`), await picture(`/api/doc/${a}/2?w=800&v=2`)];
    localStorage.setItem("check:sheets", JSON.stringify([gist(second), gist(last)]));
    return "看过两页";
  },

  /** Mac 不在：a 的每一页都清楚，没看过的也是；最后一页和 Mac 画的一样。 */
  async sheets() {
    await until("不连了", () => !pad.net.joined);
    const before = performance.now();
    let found = "";
    for (const index of [0, 1, 2]) {
      const page = await picture(`/api/doc/${a}/${index}?w=1600&v=2`);
      if (page.naturalWidth !== 1600) throw new Error(`第 ${index + 1} 页宽 ${page.naturalWidth}`);
      if (index < 2) continue;
      // 字的边缘两边画得不完全一样，所以和另一页比：是同一页的话，差得远没有另一页多
      const [other, same] = JSON.parse(localStorage.getItem("check:sheets")).map((macs) => apart(gist(page), macs));
      if (!(same < other / 2)) throw new Error(`最后一页和 Mac 画的差 ${same.toFixed(1)}，和第 2 页差 ${other.toFixed(1)}`);
      found = `和 Mac 画的差 ${same.toFixed(1)}（另一页 ${other.toFixed(1)}）`;
    }
    const spent = performance.now() - before;
    if (await picture(`/api/doc/${a}/9?w=1600&v=2`).then(() => true, () => false)) throw new Error("没有的一页也给了图");
    return `三页都有，平均 ${Math.round(spent / 3)} 毫秒，${found}`;
  },

  /** Mac 不在：马上看到上次那块（a），写 20 笔，换到另一块（b）写 3 笔。 */
  async away() {
    await until("上次那块", () => pad.state.id === a && count() === 2, 5000);
    await frame();
    const shown = Math.round(performance.timeOrigin + performance.now() - started);
    if (pad.net.joined) throw new Error("Mac 还连着，这一步没有意义");
    await write(20, 300);
    const { ui } = pad;
    await ui.openBoards();
    const card = await until("白板库里有另一块", () => document.querySelector(`.board-item[data-board="${b}"]:not([aria-disabled])`));
    if (!card) throw new Error("看过的白板变灰了");
    ui.openBoard(b);
    await until("换到另一块", () => pad.state.id === b && count() === 2);
    await write(3, 300);
    return `${shown} 毫秒看到`;
  },

  /** 重新打开：a 是现在该看到的白板，b 是该有几笔。 */
  async again() {
    await until(`${b} 笔都在，现在 ${count()}`, () => pad.state.id === a && count() === Number(b), 5000);
    return `${kind()}，${count()} 笔，页面起来到看见 ${Math.round(performance.now())} 毫秒`;
  },

  /**
   * 打开白板库，两块看过的白板（a、b）的封面都要出来。先连着 Mac 看一次（covers），再在 Mac 睡着的时候看（asleep）：
   * 连得上、没有回音，不能一直等它。
   */
  async covers() {
    await sent();
    return steps.library();
  },
  /** 睡着时发出去的一张封面，断了线也不能不管它：Mac 醒来要收到，外壳要说收到了（check.sh 等 POST 200）。 */
  async asleep() {
    const { postFile } = await import("/inksync/app-host.js");
    const blob = await new Promise((done) => document.querySelector("#base").toBlob(done));
    postFile(`/api/thumb/${a}`, blob).then((answer) => say(`POST ${answer.status}`), (err) => say(`POST 没送到 ${err}`));
    return steps.library();
  },
  async library() {
    await until("看过的白板", () => count() > 0, 5000);
    await pad.ui.openBoards();
    for (const id of [a, b]) {
      const cover = await until(`${id} 的封面`, () =>
        [...document.querySelectorAll(`.board-item[data-board="${id}"] *`)].find((node) => node.style.backgroundImage.includes("/api/thumb/")));
      const image = new Image();
      image.src = cover.style.backgroundImage.slice(5, -2);
      await Promise.race([image.decode(), new Promise((_, no) => setTimeout(() => no(new Error(`${id} 的封面出不来`)), 12000))]);
    }
    return `页面起来到封面都在 ${Math.round(performance.now())} 毫秒`;
  },

  /** 从自己带的页面去别的网页（a 是地址），看它能不能借 App 的协议找 Mac。结果由那一页说（stranger.html）。 */
  async stranger() {
    await until("连上 Mac", () => pad.net.joined);
    setTimeout(() => (location.href = a), 300);
    return "去别的网页";
  },

  /** 搬家超时，先打开了页面，那一步晚几秒才回来：这几秒里一直写、一直送到。 */
  async late() {
    await until("连上 Mac", () => pad.net.joined);
    for (let i = 0; i < Number(a); i += 1) {
      await write(1, 500);
      await sent();
      pad.persist();
      await new Promise((done) => setTimeout(done, 1000));
    }
    return `${pad.state.id} ${count()} 笔`;
  },

  /** Mac 回来了：都送到。 */
  async back() {
    await sent();
    await until("App 的文件空了", async () => {
      pad.persist();
      return !(await (await fetch("/_app/unsent")).text()).trim();
    });
    return `送到了，${pad.state.id} ${count()} 笔`;
  },

  /** 接着上次那块再写 a 笔，说是哪块、现在几笔。 */
  async more() {
    await until("上次那块", () => count() > 0, 5000);
    await write(Number(a), 500);
    return `${pad.state.id} ${count()}`;
  },

  /** 在 Mac 的页面里（和升级之前一样）：连着写两笔，等 Mac 没了再写五笔，加一个文字里有半个表情的文字框。 */
  async before() {
    if (window.whiteboardApp) throw new Error("这应该是 Mac 的页面");
    await until("连上 Mac", () => pad.net.joined);
    const board = await newBoard();
    await write(2, 80);
    await sent();
    await saved();
    say(`BOARD ${board}`);
    await until("Mac 关了", () => !pad.net.joined, 40000);
    await write(5, 300);
    const text = { id: `half-${Date.now()}`, tool: "text", x: "半\ud83d", p: [500, 100, 0, 640, 140, 0], color: "#000000", w: 3, fs: 18 };
    pad.insertStrokes([text]);
    await saved();
    return "写了";
  },

  /**
   * 连着 Mac 时快不快（speed.sh）：写字时的帧间隔、一笔抬起到收到回执、换到一块大白板、页图到手。Mac 的页面和
   * 自己带的页面各量一遍，只看前后差多少。a 是大白板有几笔，b 是一份 PDF（base64 之后太长，由服务端的数据目录给）。
   */
  async speed() {
    await until("连上 Mac", () => pad.net.joined);
    await until("Pencil 走外壳", () => document.documentElement.dataset.shell === "active");
    const at = (list, part) => list.sort((x, y) => x - y)[Math.floor((list.length - 1) * part)].toFixed(1);
    const shown = (list) => `${at(list, 0.5)}/${at(list, 0.95)}`;
    const big = await newBoard();
    const gaps = [];
    const trips = [];
    let last = 0;
    let recording = true;
    requestAnimationFrame(function loop(now) {
      if (last) gaps.push(now - last);
      last = now;
      if (recording) requestAnimationFrame(loop);
    });
    for (let i = 0; i < Number(a); i += 1) {
      const lifted = await stroke(60 + (i % 5) * 140, 100 + (i % 20) * 30);
      await new Promise((done) => {
        const look = () => (count() > i && !pad.net.outbox.length ? done() : setTimeout(look, 0));
        look();
      });
      trips.push(performance.now() - lifted);
      await frame();
    }
    recording = false;
    const small = await newBoard();
    await write(1, 80);
    await sent();
    const switches = [];
    for (let i = 0; i < 10; i += 1) {
      for (const [id, n] of [[big, Number(a)], [small, 1]]) {
        const asked = performance.now();
        pad.net.send({ t: "sel", board: id });
        while (!(pad.state.id === id && count() === n)) await new Promise((done) => setTimeout(done, 0));
        if (id === big) switches.push(performance.now() - asked);
      }
    }
    // 翻页要的页图：每张都是第一次要，浏览器和外壳都没有存着
    const pages = [];
    for (let i = 0; i < 30; i += 1) {
      const url = new URL(b, location.origin);
      url.searchParams.set("n", `${Date.now()}-${i}`);
      const asked = performance.now();
      const image = new Image();
      image.src = url;
      await image.decode();
      pages.push(performance.now() - asked);
    }
    return `${kind()}：帧间隔 ${shown(gaps)}，抬笔到回执 ${shown(trips)}，换到大白板 ${shown(switches)}，页图 ${shown(pages)}`;
  },
};

if (!steps[name]) throw new Error(`没有这一步：${name}`);
return await steps[name]();
