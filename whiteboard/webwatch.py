"""新换上的界面打不打得开（docs/backlog/045-web-hotfix.md 第 5 条）。

换上界面包以后，每种页面（Mac、iPad）第一次打开时，服务端往首页最前面插一小段看守脚本。它不属于界面包，界面包坏成
什么样它都在；页面起来了它就停，这种页面以后不再插。没有界面包时什么都不插。

**页面自己报"起来了"**：app.js 建好 ``window.whiteboardUp``，看守来问。返回 ``"up"`` 是白板画出来了；``"waiting"`` 是
连上过 Mac、要了白板，Mac 还没给，这不怪页面。以后的界面包都要有它，没有就当成没起来。

**数的是页面闲着的秒数，不是钟表时间。** 看守每秒往服务端报一次，只有下面几样都成立的那一秒才算：

- 服务端回了话。断线、iPad 锁屏、应用退出时这一秒不算，没有页面开着就一秒也没有。
- 页面正显示着，页面的主线程在这一秒里有空（机器慢、正忙着的不算）。
- 没有新的界面文件到（网慢、还在下载的从头数）。
- 不是在等 Mac 给白板。

数到 :data:`IDLE`：该到的都到了、又闲了这么久，还是没起来，就是打不开。主线程一直没有空（死循环）另外数，到
:data:`STUCK` 才算。脚本文件没取到、页面又没有报错的，可能只是 Wi-Fi 丢了一个文件，重新载入一次再看。

计时放在 Worker 里：主线程卡死时，在 Chromium 上它照样能报。WebKit 上 Worker 的请求也要经过主线程，报不出来：Mac 窗口
由应用自己看（webhang），iPad 上的看不出来，和断线分不开，只能从「帮助」菜单退回。
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import time
from collections import OrderedDict
from typing import Any, Dict, Set, Tuple

from .webbundle import WebFiles

log = logging.getLogger(__name__)

IDLE, STUCK = 10, 30
# 同时记着多少个打开过的页面
KEPT = 64

SCRIPT = r"""
(function (setup) {
  "use strict";
  var worker, lost = false, error = "", files = 0, seen = {};
  function failed(what) { error = error || String(what).slice(0, 300); }
  addEventListener("error", function (event) {
    if (event.message) failed(event.message + " " + (event.filename || "") + ":" + (event.lineno || 0));
    else if (event.target && event.target.tagName === "SCRIPT") lost = true;
  }, true);
  addEventListener("unhandledrejection", function (event) { failed(event.reason); });

  function look() {
    performance.getEntriesByType("resource").forEach(function (entry) {
      var name = entry.name.split("?")[0];
      if (seen[name] || !/\/(static|inksync)\//.test(name)) return;
      seen[name] = true;
      files += 1;
    });
    var up = "";
    try {
      up = window.whiteboardUp ? window.whiteboardUp() : "";
    } catch (err) {
      failed(err);
    }
    worker.postMessage({ up: up, files: files, lost: lost, error: error, hidden: document.hidden });
  }

  function pulse() {
    var setup, page, heardAt = 0, before = Date.now(), files = -1, idle = 0, stuck = 0, busy = false;
    onmessage = function (event) {
      if (!setup) {
        setup = event.data;
        setInterval(beat, 1000);
        return;
      }
      heardAt = Date.now();
      page = event.data;
      if (page.up === "up") beat();
    };
    function count(awake) {
      if (!awake || page.hidden) return;
      if (Date.now() - heardAt > 1500) {
        stuck += 1;
        return;
      }
      stuck = 0;
      if (page.files !== files || page.up === "waiting") idle = 0;
      else idle += 1;
      files = page.files;
    }
    function beat() {
      var now = Date.now(), awake = now - before < 3000;
      if (now - before > 500) before = now;
      if (busy) return;
      busy = true;
      var abort = new AbortController();
      var limit = setTimeout(function () { abort.abort(); }, 2500);
      fetch(setup.url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: setup.key, build: setup.build, kind: setup.kind, idle: idle, stuck: stuck, page: page }),
        signal: abort.signal,
      })
        .then(function (response) {
          if (!response.ok) throw new Error("HTTP " + response.status);
          return response.json();
        })
        .then(function (answer) {
          count(awake);
          if (answer.next !== "go") postMessage(answer.next);
        })
        .catch(function (err) { console.warn("webwatch Mac 没有回音，这一秒不算", err); })
        .then(function () {
          clearTimeout(limit);
          busy = false;
        });
    }
  }

  try {
    var code = new Blob(["(" + pulse + ")()"], { type: "text/javascript" });
    worker = new Worker(URL.createObjectURL(code));
  } catch (err) {
    console.warn("webwatch 起不了 Worker，不看这一次", err);
    return;
  }
  setup.url = location.origin + "/api/web/watch";
  worker.postMessage(setup);
  look();
  document.addEventListener("visibilitychange", look);
  var timer = setInterval(look, 500);
  worker.onmessage = function (event) {
    clearInterval(timer);
    document.removeEventListener("visibilitychange", look);
    worker.terminate();
    if (event.data === "reload") location.reload();
  };
})(SETUP);
"""


class Watch:
    """看守脚本报来的，和该拿它怎么办。"""

    def __init__(self, files: WebFiles):
        self.files = files
        self._opened: "OrderedDict[str, float]" = OrderedDict()  # 哪个页面什么时候给出去的
        self._again: Set[Tuple[str, str]] = set()  # (构建号, 哪种页面)：少了文件，重新载入过一次的

    def into(self, html: str, kind: str) -> str:
        """给首页插上看守；这种页面打开过、没问题的不插。"""
        if self.files.opened_on(kind):
            return html
        key = secrets.token_hex(8)
        self._remember(key)
        setup = json.dumps({"key": key, "build": self.files.build, "kind": kind}).replace("<", "\\u003c")
        script = f"<script>{SCRIPT.replace('SETUP', setup)}</script>"
        # 放在最前面：后面的写坏了也不耽误它
        head = re.search(r"<head\b[^>]*>", html)
        at = head.end() if head else 0
        return html[:at] + script + html[at:]

    def _remember(self, key: str) -> float:
        opened = self._opened.setdefault(key, time.monotonic())
        while len(self._opened) > KEPT:
            self._opened.popitem(last=False)
        return opened

    async def heard(self, report: Dict[str, Any]) -> str:
        """一个页面报来的一次。返回它接下来做什么：``go`` 接着看，``stop`` 不用看了，``reload`` 重新载入。"""
        files = self.files
        bundle = files.current
        if report.get("build") != files.build:
            return "reload"  # 已经换成别的了
        if bundle is None:
            return "stop"
        kind = "ipad" if report.get("kind") == "ipad" else "mac"
        page = report.get("page") if isinstance(report.get("page"), dict) else {}
        if page.get("up") == "up":
            await files.opened(kind)
            return "stop"
        # 秒数是页面报的，不能比它打开的时间还长
        age = time.monotonic() - self._remember(str(report.get("key"))[:32])
        idle, stuck = (min(age, _seconds(report.get(name))) for name in ("idle", "stuck"))
        if idle < IDLE and stuck < STUCK:
            return "go"
        error = str(page.get("error") or "")[:300]
        if page.get("lost") and not error and idle >= IDLE and (files.build, kind) not in self._again:
            self._again.add((files.build, kind))
            log.warning("webwatch：界面包 %s 在 %s 上少了脚本文件，重新载入一次再看", bundle.patch, kind)
            return "reload"
        why = f"在 {kind} 上闲了 {idle:.0f} 秒、卡了 {stuck:.0f} 秒没起来：{error or '没有报错'}"
        # Mac 窗口没起来的话直接重新载入它：卡死的页面自己做不到。它好好的就不打断
        await files.give_up(bundle.patch, why, window=not files.opened_on("mac"))
        return "reload"


def _seconds(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) and value >= 0 else 0.0
