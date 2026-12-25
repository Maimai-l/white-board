"""字很多的文字框：量换行的工夫随字数增加，断在哪里和一个字一个字量的一样（docs/backlog/033-silent-data-loss.md）。"""

from __future__ import annotations

import pytest

from e2e.support import new_board, open_mac, open_pages, wait_delivered
from e2e.test_text import EDITOR, TEXT_MAC, drag, wait_text
from e2e.test_text_on_lines import paste

pytestmark = pytest.mark.webkit

# 问浏览器一个字在哪里，它要把那个节点从头看一遍：每问一次，记下那个节点有多少字。不看钟，机器快慢都一样
COUNT_WORK = """() => {
  window.looked = 0;
  for (const name of ["getClientRects", "getBoundingClientRect"]) {
    const ask = Range.prototype[name];
    Range.prototype[name] = function () {
      window.looked += this.startContainer.textContent.length;
      return ask.call(this);
    };
  }
}"""
PHRASE = "加速度的方向与合力的方向相同它们的大小成正比"


def written_box(page, text):
    """拖出一个框，粘贴 ``text``，写完。"""
    page.click(TEXT_MAC)
    drag(page, (300, 200), (700, 300))
    page.wait_for_selector(EDITOR, state="visible")
    paste(page, text)
    page.keyboard.press("Escape")
    wait_text(page, text)


def rows(page):
    return [row["text"] for row in page.evaluate("() => __t.textRows()")]


@pytest.mark.parametrize(
    "phrase", [PHRASE, "velocity and time ", "aGVsbG8gd29ybGQ"], ids=["chinese", "words", "one-word"]
)
def test_four_times_the_text_takes_about_four_times_the_work(browser, server, phrase):
    """没有换行符的一整段：字数是 4 倍，工夫也大约是 4 倍，不是 16 倍。"""
    mac = open_mac(browser, server.port)
    mac.evaluate(COUNT_WORK)
    work = []
    for length in (2_000, 8_000):
        new_board(mac)
        before = mac.evaluate("() => looked")
        written_box(mac, (phrase * length)[:length].strip())
        work.append(mac.evaluate("() => looked") - before)
    assert work[0] > 2_000, "没有量过换行"
    assert work[1] < 8 * work[0], work


def test_long_text_breaks_at_the_same_places_on_both_screens(browser, server):
    """写得很长的字，另一台设备上每一行都和这台一样，一个字不少。"""
    mac, other = open_pages(browser, server.port)
    text = (PHRASE + "，The net force on it，") * 60
    written_box(mac, text)
    wait_delivered(mac)
    wait_text(other, text)
    shown = rows(mac)
    assert len(shown) > 60
    assert "".join(shown) == text
    assert rows(other) == shown


# 一个字一个字量，慢，但是不会错：每个字最后一个框的上边比前一个字低，就是新的一行
COMPARE = r"""async ({ first, last }) => {
  const { fillRuns, measureBreaks, textLines, TEXT_FONT } = await import(new URL("/inksync/text.js", location.href).href);
  const slowly = (stroke) => {
    const box = document.createElement("div");
    Object.assign(box.style, {
      position: "fixed", left: "-100000px", top: "0", visibility: "hidden", whiteSpace: "pre-wrap", overflowWrap: "break-word",
      lineBreak: "strict", fontFamily: TEXT_FONT, fontSize: "100px", lineHeight: "1.4", fontKerning: "normal",
      width: `${Math.max(1, ((stroke.p[3] - 0.8 * stroke.fs) * 100) / stroke.fs)}px`,
    });
    document.body.append(box);
    fillRuns(box, stroke);
    const starts = [];
    const range = document.createRange();
    let at = 0;
    let above = null;
    for (const { firstChild: node } of box.childNodes) {
      for (let i = 0; i < node.length; i++, at++) {
        if (stroke.x[at] === "\n") above = null;
        else {
          range.setStart(node, i);
          range.setEnd(node, i + 1);
          const rect = [...range.getClientRects()].pop();
          if (!rect || (!rect.width && !rect.height)) continue;
          if (above !== null && rect.top > above + 50) starts.push(at);
          above = rect.top;
        }
      }
    }
    box.remove();
    return starts;
  };

  const wrong = [];
  let breaks = 0;
  for (let seed = first; seed <= last; seed++) {
    let state = Math.imul(seed, 2654435761) >>> 0 || 1;
    const below = (n) => {
      state = (state ^ (state << 13)) >>> 0;
      state ^= state >>> 17;
      state = (state ^ (state << 5)) >>> 0;
      return state % n;
    };
    for (let i = 0; i < 5; i++) below(2);
    const pick = (list) => list[below(list.length)];
    const letters = (n, alphabet) => Array.from({ length: n }, () => pick(alphabet)).join("");
    // 汉字按字断，标点不在行首，英文按词断，很长的词从中间断；表情不切开
    const parts = [
      () => letters(1 + below(12), "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会"),
      () => pick("，。、；：！？（）「」“”《》—…"),
      () => letters(1 + below(9), "abcdefghijklmnopqrstuvwxyzAVTW") + pick([" ", " ", " ", ", ", ". ", "-", "/", ") ", " ("]),
      () => letters(20 + below(300), "AVAWToLTYafi0123456789/+=-_?&%"),
      () => " ".repeat(1 + below(5)),
      () => "\n".repeat(1 + below(2)),
      () => pick(["😀", "👍🏽", "👨‍👩‍👧‍👦", "🇨🇳🇯🇵", "1️⃣", "❤️", "e\u0301", "𠮷", "テスト", "안녕 "]),
      // 看不见的、没有宽度的、落单的，还有不用空格断词的：单独取一段出来排，断的地方容易和整段里不一样
      () => pick(["\u200d", "\ufe0f", "\u0301", "\u200b", "\u0007", "🇨", "ภาษาไทยไม่มีช่องว่าง", "مرحبا "]),
    ];
    const kinds = pick([[0], [0, 1], [2], [2, 3], [0, 6], [0, 0, 1, 2], [0, 2, 7], [6, 7], [0, 1, 2, 3, 4, 5, 6, 7]]);
    const length = pick([150, 201, 500, 1100]);
    let x = "";
    while (x.length < length) x += parts[pick(kinds)]();
    const fs = pick([9.5, 18, 18, 31.7]);
    const stroke = { tool: "text", x, fs, p: [0, 0, 0, pick([fs * (2.8 + below(30)), 60 + below(700)]), 30, 0] };
    if (below(2)) stroke.lh = fs * (1 + below(10) / 10);
    if (below(2)) {
      const cuts = new Set(Array.from({ length: 2 + below(9) }, () => 1 + below(x.length - 1)));
      stroke.b = [...cuts].sort((a, b) => a - b).slice(0, cuts.size & ~1);
    }
    const linesOf = (starts) => JSON.stringify(textLines({ ...stroke, br: starts }));
    const want = slowly(stroke);
    breaks += want.length;
    const got = linesOf(measureBreaks({ ...stroke, br: [1] })); // 存着的位置不影响重新量
    const same = () => got === linesOf(want) && got === JSON.stringify(textLines(stroke));
    // WebKit 第一次排一段字，和再排一次，偶尔不一样：不一样时再慢慢量一遍
    if (!same() && got !== linesOf(slowly(stroke))) wrong.push(seed);
  }
  return { wrong, breaks };
}"""


def test_long_text_breaks_where_measuring_every_character_breaks_it(browser, server):
    """随机的字（中英文、很长的词、空格、表情、粗体、几种字号和行距）：每一行都和一个字一个字量出来的一样。"""
    page = open_mac(browser, server.port)
    done = page.evaluate(COMPARE, {"first": 1, "last": 150})
    assert done["breaks"] > 2_000
    assert done["wrong"] == []
