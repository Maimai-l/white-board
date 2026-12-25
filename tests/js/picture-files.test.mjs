// 图片文件：取哪一档、没取到怎么再试（picture-files.js），和放上去的一张怎么保证传到（picture-upload.js）。
// 浏览器里的在 tests/e2e/test_pictures.py。

import assert from "node:assert/strict";
import { mock, test } from "node:test";

import { PictureFiles, levelFor } from "../../packages/inksync/inksync/web/picture-files.js";
import { spanOf, viewScale } from "../../packages/inksync/inksync/web/picture-shrink.js";
import { PictureUploads } from "../../packages/inksync/inksync/web/picture-upload.js";
import { sha256 } from "../../packages/inksync/inksync/web/sha256.js";

const settle = async () => {
  for (let i = 0; i < 20; i++) await Promise.resolve();
  await new Promise((resolve) => setImmediate(resolve));
};

/** 假的 <img>：设了 src 就记下来，测试说取到了、取不到。``size`` 是原图多大，服务端按 w 缩小。 */
function shelf(size = [8000, 6000]) {
  const asked = [];
  const image = () => {
    const img = {
      naturalWidth: 0,
      naturalHeight: 0,
      set src(url) {
        this.url = url;
        if (url) asked.push(this);
      },
      arrive() {
        const level = Number(new URL(url(this), "http://x").searchParams.get("w"));
        const k = viewScale(...size, level);
        [this.naturalWidth, this.naturalHeight] = size.map((side) => Math.round(side * k));
        this.onload();
      },
    };
    return img;
  };
  const url = (img) => img.url;
  return { files: new PictureFiles({ base: "/api/pictures/", image }), asked, urls: () => asked.map(url) };
}

test("the size fetched follows the size on the screen, and the best one at hand is shown meanwhile", async () => {
  const { files, asked, urls } = shelf();
  assert.deepEqual([1, 640, 700, 2600, 99999].map(levelFor), [640, 640, 1280, 2560, 4096]);
  const told = [];
  files.listen((src) => told.push(src));
  assert.equal(files.get("a", 500), null);
  assert.equal(files.get("a", 500), null);
  assert.deepEqual(urls(), ["/api/pictures/a?w=640"], "同一档只要一次");
  asked[0].arrive();
  await settle();
  assert.deepEqual(told, ["a"]);
  assert.equal(files.get("a", 500), asked[0]);
  assert.equal(files.get("a", 2000), asked[0], "清楚的到之前先用小的");
  asked[1].arrive();
  await settle();
  assert.equal(files.get("a", 2000), asked[1]);
  assert.equal(files.get("a", 100), asked[0], "缩小了用小的");
  assert.equal(asked.length, 2);
});

test("a picture smaller than the step is not fetched again when it is enlarged", async () => {
  const { files, asked } = shelf([300, 200]);
  files.get("a", 100);
  asked[0].arrive();
  await settle();
  assert.equal(files.get("a", 4000), asked[0]);
  assert.equal(asked.length, 1);
});

// 和 tests/test_pictures.py 里服务端的是同一张表
test("the page and the server agree on the size of a view", () => {
  for (const [size, span, scale] of [
    [[8000, 6000], 1024, 0.128],
    [[6000, 6000], 4096, 0.682667],
    [[1170, 16000], 4096, 0.819856],
    [[16000, 1170], 1280, 0.256205],
    [[200, 50000], 4096, 0.32768],
    [[400, 200], 4096, 1],
  ]) {
    assert.ok(Math.abs(viewScale(...size, span) - scale) < 1e-6, `${size} ${span}`);
  }
});

test("a long screenshot is fetched wide enough for the screen, and only once when that is all there is", async () => {
  const size = [1170, 16000];
  const { files, asked, urls } = shelf(size);
  const shown = (width) => files.get("a", (width / size[0]) * spanOf(...size)); // 屏幕上画成这么宽
  shown(800);
  assert.deepEqual(urls(), ["/api/pictures/a?w=4096"]);
  asked[0].arrive();
  await settle();
  assert.ok(asked[0].naturalWidth >= 800, `只给了 ${asked[0].naturalWidth} 宽`);
  shown(1170);
  assert.equal(asked.length, 1);
  shown(150);
  assert.deepEqual(urls().slice(1), [], "手上有更清楚的，不用再取");
});

test("a picture that is not there yet is asked for again: when it arrives, after a while, after a reconnection", async () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const { files, asked, urls } = shelf();
    files.get("a", 500);
    asked[0].onerror();
    files.get("a", 500);
    assert.equal(asked.length, 1, "不是每一帧都去要");
    files.arrived("b");
    assert.equal(asked.length, 1);
    files.arrived("a");
    assert.equal(asked.length, 2, "服务端说到了，马上再取");
    assert.notEqual(urls()[1], urls()[0], "换一个地址，浏览器才不会拿出没取到的那一次");
    asked[1].onerror();
    mock.timers.tick(1000);
    assert.equal(asked.length, 2);
    mock.timers.tick(5000);
    assert.equal(asked.length, 3);
    files.retry(); // 还没有结果的也重新要
    assert.equal(asked.length, 4);
    assert.equal(asked[2].url, "");
    for (let i = 3; i < 40 && asked[i]; i++) {
      asked[i].onerror();
      mock.timers.tick(60000);
    }
    assert.ok(asked.length <= 13, `文件真的没了，不能一直去要：${asked.length} 次`);
  } finally {
    mock.timers.reset();
  }
});

test("pictures not seen for a while make room, the ones on the screen stay", async () => {
  let now = 0;
  const clock = mock.method(performance, "now", () => now);
  try {
    const { files, asked } = shelf([4000, 4000]); // 一张 2560 档的是 25 MB
    for (let i = 0; i < 8; i++) {
      now += 10_000;
      files.get(`p${i}`, 2000);
      asked[i].arrive();
      await settle();
    }
    const left = [...files.entries.keys()];
    assert.ok(left.length < 5 && left.includes("p7") && !left.includes("p0"), left.join());
    for (let i = 10; i < 18; i++) files.get(`p${i}`, 2000);
    for (let i = 8; i < 16; i++) {
      asked[i].arrive();
      await settle();
    }
    for (let i = 10; i < 18; i++) assert.ok(files.get(`p${i}`, 2000), "正看着的一张都没扔");
    assert.equal(asked.length, 16, "扔了又取，取了又扔");
  } finally {
    clock.mock.restore();
  }
});

test("waiting for pictures ends when they are there or when the time is up", async () => {
  const { files, asked } = shelf();
  const whole = files.ready(["a", "b", "a"], 400, Infinity);
  assert.equal(asked.length, 2);
  asked[0].arrive();
  asked[1].arrive();
  assert.equal(await whole, true);
  assert.equal(await files.ready(["a"], 400, 1), true);
  assert.equal(await files.ready(["c"], 400, 1), false);
});

test("a picture that could not be fetched before does not hold anything up again", async () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const { files, asked } = shelf();
    const first = files.ready(["a", "b"], 400, 1500);
    asked[0].onerror(); // a 取不到；b 到了
    asked[1].arrive();
    await settle();
    assert.equal(await first, false, "没取到的不等，时间没到就往下走");
    assert.equal(await files.ready(["a", "b"], 400, 1500), false, "换到别的白板再回来，也不等");
    assert.ok(asked.length >= 2);

    // 传到了，或者重新连上了：又值得等
    files.arrived("a");
    const again = files.ready(["a", "b"], 400, 1500);
    asked[asked.length - 1].arrive();
    await settle();
    assert.equal(await again, true);
  } finally {
    mock.timers.reset();
  }
});

/** 就地画的：``image`` 解码要等测试放行，``shrink`` 记下来。 */
function local(size = [4000, 3000]) {
  const loading = [];
  const shrunk = [];
  let open = 0;
  let most = 0;
  const image = () => ({
    naturalWidth: size[0],
    naturalHeight: size[1],
    set src(url) {
      if (!url) return (open -= 1);
      this.url = url;
      open += 1;
      most = Math.max(most, open - shrunk.length);
      loading.push(this);
      return undefined;
    },
  });
  const shrink = async (img, side) => {
    shrunk.push(side);
    return new Blob(["small"]);
  };
  return { files: new PictureFiles({ base: "/api/pictures/", image, shrink }), loading, shrunk, most: () => most };
}

test("photos just chosen are opened one at a time and kept small", async () => {
  const { files, loading, shrunk } = local();
  const sizes = Promise.all(["a", "b", "c"].map((src) => files.keepLocal(src, new Blob([src]))));
  await settle();
  assert.equal(loading.length, 1, "几千万像素的几张一起解，iPad 会把页面关掉");
  const urls = [];
  for (let i = 0; i < 6; i++) {
    urls.push(loading[i].url);
    loading[i].onload();
    await settle();
    assert.equal(loading.length, Math.min(6, i + 2));
  }
  assert.deepEqual(await sizes, Array(3).fill({ width: 4000, height: 3000 }), "大小是原图的");
  assert.equal(shrunk.length, 3);
  assert.ok(Math.max(...shrunk) <= 1600);
  assert.equal(files.get("a", 4000), loading[1], "手上留的是缩小的那份");
});

test("a page that keeps its pictures to itself keeps them whole", async () => {
  const { files, loading, shrunk } = local();
  const size = files.keepLocal("a", new Blob(["a"]), { whole: true });
  await settle();
  loading[0].onload();
  assert.deepEqual(await size, { width: 4000, height: 3000 });
  assert.deepEqual(shrunk, []);
  assert.equal(files.get("a", 4000), loading[0]);
});

// ---------------------------------------------------------------- 传上去

const PNG = Uint8Array.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3, 4]);
const HEIC = new TextEncoder().encode("\0\0\0\x18ftypheic");

/** 一台设备：``answers`` 是服务端依次怎么答（状态码，或者 "lost" 断了），答完了都是 200。 */
function device(answers = [], { online = true, room = true, sizes = { width: 40, height: 20 }, found = sizes, pad = {} } = {}) {
  const log = [];
  const saved = new Map();
  const state = { online };
  const cache = {
    keep: async (key, value) => (room ? (saved.set(key, value), log.push(`keep ${key.slice(0, 7)}`), true) : false),
    keys: async (prefix) => [...saved.keys()].filter((key) => key.startsWith(prefix)),
    get: async (key) => saved.get(key),
    remove: async (key) => (log.push(`forget ${key.slice(0, 7)}`), saved.delete(key)),
  };
  const files = {
    base: "/api/pictures/",
    keepLocal: async () => sizes,
    releaseLocal: async () => log.push("use server copy"),
  };
  const send = async (url, { body }) => {
    const answer = answers.length ? answers.shift() : 200;
    log.push(`post ${answer}`);
    send.urls.push(url);
    if (answer === "lost") throw new TypeError("Failed to fetch");
    const asked = new URL(url, "http://x").searchParams.get("src");
    const measured = asked ? { src: asked, ...found } : { src: "f".repeat(40), width: 7, height: 5 };
    const text = answer === 200 ? JSON.stringify(measured) : `说明 ${answer}`;
    return { ok: answer === 200, status: answer, text: async () => text, json: async () => JSON.parse(text), size: body.size };
  };
  send.urls = [];
  const told = [];
  const make = () =>
    new PictureUploads({ cache, clientId: "me", online: () => state.online, tell: (one) => told.push(one), files, send, ...pad });
  return { uploads: make(), make, log, saved, state, send, told };
}

const quietly = (run) => async () => {
  const warn = mock.method(console, "warn", () => {}); // 传不上去时记的那一行，这里是故意的
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    await run();
  } finally {
    mock.timers.reset();
    warn.mock.restore();
  }
};

test("a picture is written down before it is sent and forgotten only when the server has it", quietly(async () => {
  const one = device();
  const file = await one.uploads.add(new Blob([PNG]));
  await settle();
  assert.deepEqual(file, { src: (await sha256(PNG)).slice(0, 40), width: 40, height: 20 });
  assert.deepEqual(one.log, [`keep pic:${file.src.slice(0, 3)}`, "post 200", `forget pic:${file.src.slice(0, 3)}`, "use server copy"]);
  assert.equal(one.send.urls[0], `/api/pictures?client=me&src=${file.src}`);
}));

test("a device with no room for the picture says so once, and only while the picture has not arrived", quietly(async () => {
  const unsaved = (one) => one.told.filter((note) => note.state === "unsaved").length;
  const linked = device([], { room: false });
  await linked.uploads.add(new Blob([PNG]));
  await settle();
  assert.equal(unsaved(linked), 0, "马上就传到了，不用说");
  const offline = device([], { room: false, online: false });
  await offline.uploads.add(new Blob([PNG]));
  assert.equal(unsaved(offline), 1);
  const refused = device([503, 503, 503], { room: false });
  await refused.uploads.add(new Blob([PNG]));
  await settle();
  mock.timers.tick(2000);
  await settle();
  assert.equal(unsaved(refused), 1, "试一次就说一次的话太吵");
  const kept = device([503]);
  await kept.uploads.add(new Blob([PNG]));
  await settle();
  assert.equal(unsaved(kept), 0);
}));

test("a picture put down offline is sent after the connection returns, even by the next page", quietly(async () => {
  const one = device([], { online: false });
  await one.uploads.add(new Blob([PNG]));
  await settle();
  assert.equal(one.saved.size, 1);
  assert.equal(one.send.urls.length, 0);
  one.uploads.close();
  const next = one.make();
  await next.restore();
  await settle();
  assert.equal(one.send.urls.length, 0);
  one.state.online = true;
  next.link(true);
  await settle();
  assert.equal(one.send.urls.length, 1);
  assert.equal(one.saved.size, 0);
}));

test("a picture sent while it is still being opened is measured and handed over all the same", quietly(async () => {
  const one = device([], { online: false, found: { width: 20, height: 40 } });
  const { src } = await one.uploads.add(new Blob([PNG]));
  one.uploads.close();
  const next = one.make();
  let open = null;
  next.files = { ...next.files, keepLocal: () => new Promise((resolve) => (open = resolve)) };
  const restored = next.restore();
  await settle();
  one.state.online = true;
  next.link(true); // 图还没打开就连上了
  await settle();
  assert.equal(one.saved.size, 0);
  const before = one.log.filter((line) => line === "use server copy").length;
  open({ width: 40, height: 20 });
  await restored;
  await settle();
  assert.equal(one.log.filter((line) => line === "use server copy").length, before + 1, "手上那份换成服务端的");
  assert.deepEqual(next.sizes.get(src), [20, 40]);
}));

test("whatever goes wrong on the way is tried again and the copy stays", quietly(async () => {
  const wrong = ["lost", 400, 403, 404, 500, 507];
  const one = device([...wrong]);
  await one.uploads.add(new Blob([PNG]));
  for (let i = 1; i <= wrong.length; i++) {
    await settle();
    assert.equal(one.send.urls.length, i);
    assert.equal(one.saved.size, 1, `答 ${wrong[i - 1]} 时本机那份没了`);
    mock.timers.tick(60000);
  }
  await settle();
  assert.equal(one.send.urls.length, wrong.length + 1);
  assert.equal(one.saved.size, 0);
  assert.deepEqual(one.told, []);
}));

test("a picture the server will not take is not sent for ever, and the page is told why", quietly(async () => {
  const one = device([422]);
  const { src } = await one.uploads.add(new Blob([PNG]));
  await settle();
  mock.timers.tick(600000);
  await settle();
  assert.equal(one.send.urls.length, 1);
  assert.deepEqual(one.told, [{ src, state: "refused", reason: "说明 422" }]);
}));

test("one picture that does not get through does not hold up the next", quietly(async () => {
  const one = device([500]);
  await one.uploads.add(new Blob([PNG]));
  await one.uploads.add(new Blob([PNG, "2"]));
  await settle();
  mock.timers.tick(2000);
  await settle();
  assert.equal(one.saved.size, 0);
  assert.equal(one.send.urls.length, 3);
}));

test("a kind the page cannot measure goes through the server first", quietly(async () => {
  const one = device();
  assert.deepEqual(await one.uploads.add(new Blob([HEIC])), { src: "f".repeat(40), width: 7, height: 5 });
  assert.equal(one.send.urls[0], "/api/pictures?client=me");
  one.state.online = false;
  await assert.rejects(one.uploads.add(new Blob([HEIC])), /连接电脑后才能添加/);
  const other = device([422]);
  await assert.rejects(other.uploads.add(new Blob([HEIC])), /说明 422/);
}));

test("a picture whose turn browsers disagree about goes through the server, or stays as it is on a page of its own", quietly(async () => {
  const png = new Uint8Array([...PNG.subarray(0, 8), 0, 0, 0, 0, ...Buffer.from("zTXt"), 0, 0, 0, 0]);
  const exif = Buffer.from("Raw profile type exif\0");
  const turned = new Blob([png.subarray(0, 8), Uint8Array.from([0, 0, 0, exif.length]), "zTXt", exif, new Uint8Array(4)]);
  const one = device();
  assert.deepEqual(await one.uploads.add(turned), { src: "f".repeat(40), width: 7, height: 5 });
  assert.equal(one.send.urls[0], "/api/pictures?client=me");
  const own = device([], { pad: { local: true } });
  assert.equal((await own.uploads.add(turned)).width, 40);
}));

test("when the server measures another size, that is the one used", quietly(async () => {
  const corrected = [];
  const one = device([], { found: { width: 20, height: 40 }, pad: { resized: (src) => corrected.push(src) } });
  const { src, width } = await one.uploads.add(new Blob([PNG]));
  assert.equal(width, 40, "放上去时只有这台量的");
  await settle();
  assert.deepEqual(corrected, [src]);
  assert.deepEqual(one.uploads.sizes.get(src), [20, 40]);
  assert.deepEqual(await one.uploads.add(new Blob([PNG])), { src, width: 20, height: 40 }, "再放一次就用对的");

  const same = [];
  const right = device([], { pad: { resized: (name) => same.push(name) } });
  await right.uploads.add(new Blob([PNG]));
  await settle();
  assert.deepEqual(same, []);
}));

test("an upload is given up when nothing moves, however long one that moves takes", quietly(async () => {
  const tries = [];
  const send = (url, { signal, moved }) =>
    new Promise((ok, fail) => {
      tries.push({ moved, done: () => ok({ ok: true, status: 200, json: async () => ({}), text: async () => "" }) });
      signal.addEventListener("abort", () => fail(new Error("放下了")));
    });
  const one = device([], { pad: { send, stalled: 1000 } });
  await one.uploads.add(new Blob([PNG]));
  await settle();
  for (let i = 0; i < 20; i += 1) {
    mock.timers.tick(900);
    tries[0].moved();
  }
  await settle();
  assert.equal(tries.length, 1);
  mock.timers.tick(1000); // 不动了
  await settle();
  mock.timers.tick(2000); // 过一会儿再试
  await settle();
  assert.equal(tries.length, 2);
  tries[1].done();
  await settle();
  assert.equal(one.saved.size, 0);
}));

test("what cannot be used is refused before anything is put on the board", quietly(async () => {
  await assert.rejects(device().uploads.add(new Blob([])), /图片文件为空/);
  await assert.rejects(device([], { sizes: null }).uploads.add(new Blob([PNG])), /无法打开/);
  await assert.rejects(device([], { sizes: { width: 20000, height: 20000 } }).uploads.add(new Blob([PNG])), /图片超过 12000 万像素/);
  const one = device([], { sizes: null });
  await assert.rejects(one.uploads.add(new Blob([PNG])));
  assert.deepEqual([one.saved.size, one.send.urls.length], [0, 0]);
}));

test("a page without an address for pictures asks for nothing and keeps what waits to be sent", quietly(async () => {
  const asked = [];
  const files = new PictureFiles({ image: () => asked.push("image") });
  assert.equal(files.get("a".repeat(40), 300), null);
  assert.equal(await files.ready(["a".repeat(40)], 300, 1000), false);
  assert.deepEqual(asked, []);

  const one = device();
  one.uploads.files = { ...one.uploads.files, base: "" };
  one.saved.set(`pic:${"b".repeat(40)}`, { type: "image/png", data: PNG.buffer, at: 0 });
  await one.uploads.restore();
  await assert.rejects(one.uploads.add(new Blob([PNG])), /无法在这里添加图片/);
  assert.deepEqual([one.saved.size, one.send.urls.length], [1, 0]);
}));
