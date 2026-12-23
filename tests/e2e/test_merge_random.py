"""几台设备随便改同一批文字框，打了又退格，网随便断，Mac 应用随便重开：最后每台一样，没人删过的字都在，再同步一次什么都不变。

每次插进去的字都是没用过的，所以能逐个对账：一个字不见了，要么有人亲手删过它，要么就是同步弄丢了。
单独的情形各有自己的测试（test_offline_text.py）；这里找的是几件事凑在一起才出的错。种子固定，失败时
照着印出来的步骤能重演。
"""

from __future__ import annotations

import json
import random

import pytest

from e2e.support import open_mac, open_touch, poll_page, wait_delivered

# 只换掉网，别的都是真的。每台设备的网有几种坏法（见 NETWORK 里的 break）和几种恢复的样子（heal）
NETWORK = """() => {
  const Real = WebSocket;
  const net = (window.__net = { up: true, held: null, deaf: null, now: null });
  window.WebSocket = class extends Real {
    constructor(...args) {
      super(...args);
      net.now = this;
      if (!net.up) super.close();
    }
    send(text) {
      if (net.held && net.held.ws === this) net.held.texts.push(text);
      else super.send(text);
    }
    // 卡住的连接，页面不要它了，里面的数据还在路上：先不真的关
    close() {
      if (net.held && net.held.ws === this) return;
      super.close();
    }
    set onmessage(handler) {
      super.onmessage = handler && ((event) => { if (!(net.deaf && net.deaf === this)) handler(event); });
    }
    get onmessage() {
      return super.onmessage;
    }
  };
  const reconnect = () => { net.up = true; __t.reconnect(); };
  const deliver = (held) => { for (const text of held.texts) if (held.ws.readyState === 1) Real.prototype.send.call(held.ws, text); };
  net.break = {
    // 断了，页面马上知道
    cut: () => { net.up = false; __t.loseConnection({ noticed: true }); },
    // 断了，页面还不知道：写的都进了这条连接，两边都收不到
    stall: () => { net.held = { ws: net.now, texts: [] }; net.deaf = net.held.ws; },
    // 写的送得到，回执和别人的改动收不到
    deaf: () => { net.deaf = net.now; },
  };
  net.heal = {
    plain: () => { const { held } = net; net.held = net.deaf = null; if (held) Real.prototype.close.call(held.ws); reconnect(); },
    // 攒着的先送到，回执没了，再重连
    first: () => { const { held } = net; net.held = null; if (held) { deliver(held); Real.prototype.close.call(held.ws); } reconnect(); net.deaf = null; },
    // 新的连接先好，攒着的后到
    after: () => {
      const { held } = net;
      net.deaf = null;
      reconnect();
      net.held = null;
      if (held) {
        const late = setInterval(() => {
          if (!__t.joined()) return;
          clearInterval(late);
          deliver(held);
          Real.prototype.close.call(held.ws);
        }, 10);
      }
    },
  };
}"""

# 一步改动，返回每次改完这台上有哪些字（第一项是改之前）：一次读出来，分几次读的话中间可能收到别的设备的改动
ACT = """([kind, pick, at, cut, word, id, more]) => {
  const boxes = () => __t.strokes().filter((s) => s.tool === 'text').sort((a, b) => (a.id < b.id ? -1 : 1));
  const words = () => boxes().map((s) => s.x).join('');
  const versions = [words()];
  const all = boxes();
  const box = all[pick % Math.max(all.length, 1)];
  if (kind === 'undo') __t.undo();
  else if (kind === 'redo') __t.redo();
  else if (kind === 'new' || !box) {
    __t.addStrokes([{ id, tool: 'text', color: '#000000', w: 1, p: [at * 9, pick * 7, 0, at * 9 + 300, pick * 7 + 40, 0], x: word, fs: 18 }]);
  } else if (kind === 'write') {
    const from = at % (box.x.length + 1);
    __t.changeTexts([{ id: box.id, x: box.x.slice(0, from) + word + box.x.slice(from + cut), b: undefined, br: undefined }]);
  } else if (kind === 'typo') {
    // 打几个字，每个字各是一步，再退格掉几个，接着打：每一步都发出去
    const from = at % (box.x.length + 1);
    const steps = [...word].map((_, n) => word.slice(0, n + 1));
    for (let n = word.length - 1; n >= Math.max(0, word.length - 1 - cut); n--) steps.push(word.slice(0, n));
    steps.push(steps[steps.length - 1] + more);
    for (const step of steps) {
      __t.changeTexts([{ id: box.id, x: box.x.slice(0, from) + step + box.x.slice(from), b: undefined, br: undefined }]);
      versions.push(words());
    }
  } else if (kind === 'move') __t.changeTexts([{ id: box.id, p: box.p.map((v, i) => (i % 3 === 0 ? v + at + 1 : v)) }]);
  else if (kind === 'color') __t.changeTexts([{ id: box.id, color: ['#ff0000', '#00aa00', '#0000ff'][at % 3] }]);
  else if (kind === 'remove') __t.removeStrokes([box.id]);
  return [...versions, words()];
}"""
STATE = """() => JSON.stringify(__t.strokes().filter((s) => s.tool === 'text')
  .sort((a, b) => (a.id < b.id ? -1 : 1))
  .map((s) => [s.id, s.x, s.b || [], s.color, s.fs, s.p.map((v) => Math.round(v * 5))]))"""

KINDS = ["write"] * 6 + ["typo"] * 6 + ["move", "color", "remove", "new", "undo", "undo", "redo"]


def settled(pages, story):
    """都送到了，每台都一样；返回这个样子。"""
    for page in pages:
        wait_delivered(page)
    want = pages[0].evaluate(STATE)
    for who, page in enumerate(pages[1:], 1):
        same = poll_page(page, f"(want) => ({STATE})() === want", arg=want, timeout=10_000)
        assert same, f"第 {who} 台和第 0 台不一样：\n{page.evaluate(STATE)}\n{want}\n{story}"
    return want


@pytest.mark.parametrize("seed", range(6))
def test_whatever_happens_every_device_agrees_and_no_word_is_lost(browser, server, make_server, seed):
    rng = random.Random(seed)
    fresh = map(chr, range(0x4E00, 0x9000))
    pages = [open_mac(browser, server.port), *(open_touch(browser, server.port) for _ in range(2))]
    for page in pages:
        page.evaluate(NETWORK)
        page.evaluate("() => __t.reconnect()")
        page.wait_for_function("() => __t.joined()")
    broken = [False] * len(pages)
    written, deleted, log = set(), set(), []
    running = [server]

    def act(who):
        kind = rng.choice(KINDS)
        word = "".join(next(fresh) for _ in range(rng.randint(1, 3)))
        place = [rng.randrange(6), rng.randrange(12), rng.choice([0, 0, 0, 1, 2])]
        step = [kind, *place, word, f"box-{len(log)}", next(fresh)]
        versions = [set(words) for words in pages[who].evaluate(ACT, step)]
        log.append((who, *step))
        for before, after in zip(versions, versions[1:]):
            written.update(after)
            deleted.update(before - after)

    def toggle(who):
        table = "heal" if broken[who] else "break"
        how = rng.choice(["plain", "first", "after"] if broken[who] else ["cut", "stall", "deaf"])
        broken[who] = not broken[who]
        log.append((who, table, how))
        pages[who].evaluate(f"() => __net.{table}.{how}()")
        if table == "heal":
            pages[who].wait_for_function("() => __t.joined()", timeout=15_000)

    def restart():
        """Mac 应用退出再开：没断网的几台自己连回来。"""
        log.append(("restart",))
        running[0].stop()
        for who, page in enumerate(pages):
            if not broken[who]:
                page.wait_for_function("() => !__t.joined()")
        running[0] = make_server(port=server.port)
        for who, page in enumerate(pages):
            if not broken[who]:
                page.wait_for_function("() => __t.joined()", timeout=15_000)

    def check():
        for who, page in enumerate(pages):
            if broken[who]:
                toggle(who)
        story = "\n".join(map(str, log))
        want = settled(pages, story)
        boxes = json.loads(want)
        words = "".join(box[1] for box in boxes)
        story += f"\n{boxes}"
        lost = written - deleted - set(words)
        assert not lost, f"没人删过的字不见了：{lost}\n{story}"
        assert len(words) == len(set(words)), f"有字重复了\n{story}"
        for page in pages:
            page.evaluate("() => __t.askAgain()")
        assert settled(pages, story) == want, f"再同步一次变了\n{story}"

    for _ in range(3):
        for _ in range(16):
            who = rng.randrange(len(pages))
            luck = rng.random()
            if luck < 0.06:
                restart()
            elif luck < 0.33:
                toggle(who)
            else:
                act(who)
        check()
