"""新换上的界面打不打得开（docs/backlog/045-web-hotfix.md 第 5 条）。

用着界面包时，服务端往首页最前面插一小段看守脚本。它不属于界面包，界面包坏成什么样它都在；页面起来了它就停。没有界面包时
什么都不插。

**页面自己报「起来了」**：app.js 建好 ``window.whiteboardUp``，看守来问，返回 ``true`` 是收到的白板画出来了，或者 Mac 说
要的白板不在了、不让看（界面是好的）。别的原因被拒绝、收到消息就抛错，都不算。以后的界面包都要有它，没有就当成没起来。

**数的是页面闲着的秒数，不是钟表时间。** 看守每秒往服务端报一次，下面几样都不沾的那一秒才算：

- 服务端没有回话：断线、iPad 锁屏、应用退出。没有页面开着就一秒也没有。
- 页面藏着；电脑睡过去了；页面的主线程没空（机器慢，正忙着）。
- 文件还在下载：有新的界面文件到就从头数，浏览器说页面还没载入完（``readyState``）的也不算。
- 连不上服务端的 WebSocket，见下。
- 在等：问服务端要了白板，它还没给；或者页面说还在等附属模块。这一项有上限 :data:`WAITING`，每到一个文件重新算。

数到 :data:`IDLE`：该到的都到了、又闲了这么久，还是没起来，就是打不开。主线程一直没有空（死循环）另外数，到 :data:`STUCK`。

**「服务端连不上」和「界面自己不会连」怎么分**：不问界面，看守自己看着页面建的每一条 WebSocket（换掉 ``window.WebSocket``，
只听不改），需要时自己连一次 ``/ws``：

==============================================  ====================================================
页面的连接                                      算谁的
==============================================  ====================================================
没建过；或者连上了什么都不发                    界面的，数着
没连着，看守自己也连不上                        服务端的（代理、防火墙拦了 WebSocket），不数：换回去一样连不上
没连着，看守自己连得上                          界面的（地址写错了），数着
发了握手，服务端还没回答                        在等，有上限
服务端读白板出错（以 1011 断开）                服务端的，不数
服务端回答了（给了白板，或者拒绝），还没起来    界面的，数着
==============================================  ====================================================

**文件没取到**：清单里的文件服务端都有，取的是不存在的文件（404）才怪界面；不然是路上丢了，重新载入一次，再丢也不算。

**算谁的数**：编号、是不是 Mac 窗口都是服务端发首页时记下的，不听页面报的；不认识的编号不起作用。

- Mac 应用自己的窗口：从本机来、地址里有 ``window=inset``（page.py 的 ``page_url``），别的浏览器打开的地址里没有。它打不开就退回。
  只有它自己起来了才不再看；认不出来的话接着看，没有坏处。
- 别的设备：以前打开过白板的（app.js 在 localStorage 里记着 ``whiteboard.opened``）打不开才退回。从来没打开过的可能是浏览器太旧，
  换哪一份都打不开，不能让别人的好补丁跟着退掉。起来过没有也由它自己记，一台起来了，别的照样看。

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
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Set, Tuple

from .webbundle import IF_STUCK, RELOAD, WebFiles

log = logging.getLogger(__name__)

IDLE, STUCK, WAITING = 10, 30, 120
# 记着多少个打开过的页面：每个地址几个、一共多少个地址。一台设备反复打开，挤不掉别的设备的
PAGES, ADDRESSES = 16, 64

SCRIPT = r"""
(function (setup) {
  "use strict";
  var before = "";
  try {
    before = localStorage.getItem("whiteboard.opened") || "";
  } catch (err) {
    console.warn("webwatch 用不了 localStorage，不知道以前打开过没有", err);
  }
  if (!setup.window && before === setup.build) return; // 这一份在这台设备上打开过

  var worker, lost = false, error = "", files = 0, seen = {};
  function failed(what) { error = error || String(what).slice(0, 300); }
  addEventListener("error", function (event) {
    if (event.message) failed(event.message + " " + (event.filename || "") + ":" + (event.lineno || 0));
    else if (event.target && event.target.tagName === "SCRIPT") lost = true;
  }, true);
  addEventListener("unhandledrejection", function (event) { failed(event.reason); });
  // 首页自己等不到文件时会停下载入（index.html 的 lost）
  var stop = window.stop;
  window.stop = function () {
    lost = true;
    stop.call(window);
  };

  // 页面的 WebSocket：latest 是最近一条，talk 是和服务端说到哪一步了
  var Socket = window.WebSocket, latest = null, talk = "", reached = null, askedAt = 0;
  function follow(ws) {
    var send = ws.send, sent = false, answered = false;
    latest = ws;
    ws.send = function (data) {
      send.call(ws, data);
      if (!sent) talk = "asked";
      sent = true;
    };
    ws.addEventListener("message", function (event) {
      if (answered) return;
      try {
        answered = JSON.parse(event.data).t !== "pong";
      } catch (err) {
        console.warn("webwatch 收到的不是 JSON", err);
      }
      if (answered) talk = "answered";
    });
    ws.addEventListener("close", function (event) {
      if (event.code === 1011 && !answered) talk = "failed";
    });
  }
  if (window.Proxy && Socket) {
    window.WebSocket = new Proxy(Socket, {
      construct: function (target, args) {
        var ws = Reflect.construct(target, args);
        follow(ws);
        return ws;
      },
    });
  }
  function reach() { // 自己连一次，连上就断开
    if (Date.now() - askedAt < 3000) return;
    askedAt = Date.now();
    var ws, limit;
    function told(ok) {
      clearTimeout(limit);
      if (!ws) return;
      reached = ok;
      ws.onopen = ws.onclose = null;
      ws.close();
      ws = null;
    }
    ws = new Socket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
    limit = setTimeout(function () { told(false); }, 2500);
    ws.onopen = function () { told(true); };
    ws.onclose = function () { told(false); };
  }
  // 页面和服务端：ok 该轮到界面了，wait 在等服务端，no 怪不着界面
  function link() {
    if (latest && latest.readyState !== 1) {
      reach();
      if (!reached) return "no";
    }
    if (talk === "failed") return "no";
    return talk === "asked" ? "wait" : "ok";
  }

  function look() {
    performance.getEntriesByType("resource").forEach(function (entry) {
      var name = entry.name.split("?")[0];
      if (seen[name] || !/\/(static|inksync)\//.test(name)) return;
      seen[name] = true;
      files += 1;
    });
    var up = false, boot = window.whiteboardBoot;
    try {
      up = !!window.whiteboardUp && window.whiteboardUp() === true;
    } catch (err) {
      failed(err);
    }
    worker.postMessage({
      up: up,
      files: files,
      loading: document.readyState !== "complete",
      link: up ? "ok" : boot && boot.waiting ? "wait" : link(),
      lost: lost,
      error: error,
      hidden: document.hidden,
      before: before,
    });
  }

  function pulse() {
    var setup, page, heardAt = 0, before = Date.now(), files = -1, idle = 0, stuck = 0, waited = 0, busy = false;
    onmessage = function (event) {
      if (!setup) {
        setup = event.data;
        setInterval(beat, 1000);
        return;
      }
      heardAt = Date.now();
      page = event.data;
      if (page.up) beat();
    };
    function count(awake) {
      if (!awake || page.hidden) return;
      if (Date.now() - heardAt > 1500) {
        stuck += 1;
        return;
      }
      stuck = 0;
      if (page.files !== files) idle = waited = 0;
      else if (page.loading || page.link === "no") idle = 0;
      else if (page.link === "wait") {
        idle = 0;
        waited += 1;
      } else idle += 1;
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
        body: JSON.stringify({ key: setup.key, build: setup.build, idle: idle, stuck: stuck, waited: waited, page: page }),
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
    window.WebSocket = Socket;
    window.stop = stop;
    if (event.data === "reload") location.reload();
  };
})(SETUP);
"""


@dataclass
class _Page:
    """发出去的一个首页。"""

    build: str
    window: bool  # Mac 应用自己的窗口
    address: str
    at: float = field(default_factory=time.monotonic)


class Watch:
    """看守脚本报来的，和该拿它怎么办。"""

    def __init__(self, files: WebFiles):
        self.files = files
        # 地址 → 编号 → 页面，都是先来的在前
        self._pages: "OrderedDict[str, OrderedDict[str, _Page]]" = OrderedDict()
        # (构建号, 地址)：少了文件，重新载入过一次的；要过包里没有的脚本的
        self._again: Set[Tuple[str, str]] = set()
        self._missing: Set[Tuple[str, str]] = set()

    def into(self, html: str, window: bool, address: str) -> str:
        """给首页插上看守；Mac 窗口打开过的不插。"""
        files = self.files
        if files.current is None or (window and files.opened_in_window):
            return html
        key = secrets.token_hex(16)
        self._remember(key, _Page(files.build, window, address))
        setup = json.dumps({"key": key, "build": files.build, "window": window}).replace("<", "\\u003c")
        script = f"<script>{SCRIPT.replace('SETUP', setup)}</script>"
        # 放在最前面：后面的写坏了也不耽误它
        head = re.search(r"<head\b[^>]*>", html)
        at = head.end() if head else 0
        return html[:at] + script + html[at:]

    def missing(self, address: str) -> None:
        """这台设备要了一个包里没有的脚本。"""
        if self.files.current is not None:
            self._missing.add((self.files.build, address))

    def _remember(self, key: str, page: _Page) -> None:
        # Mac 窗口的单独放：本机别的浏览器也挤不掉它
        whose = "" if page.window else page.address
        pages = self._pages.setdefault(whose, OrderedDict())
        self._pages.move_to_end(whose)
        pages[key] = page
        while len(pages) > PAGES:
            pages.popitem(last=False)
        while len(self._pages) > ADDRESSES:
            del self._pages[next(one for one in self._pages if one)]

    def _page(self, key: Any) -> Optional[_Page]:
        return (
            next((pages[key] for pages in self._pages.values() if key in pages), None) if isinstance(key, str) else None
        )

    async def heard(self, report: Dict[str, Any]) -> str:
        """一个页面报来的一次。返回它接下来做什么：``go`` 接着看，``stop`` 不用看了，``reload`` 重新载入。"""
        files = self.files
        bundle = files.current
        page = self._page(report.get("key"))
        if (page.build if page else report.get("build")) != files.build:
            return "reload"  # 已经换成别的了
        if bundle is None:
            return "stop"
        said = report.get("page") if isinstance(report.get("page"), dict) else {}
        up = said.get("up") is True
        if page is None:
            return "stop" if up else "go"  # 编号不是现在这个服务端给的（应用重启过，或者是编的）：不算数
        if up:
            if page.window:
                await files.opened(bundle.patch)
            return "stop"
        # 秒数是页面报的，不能比它打开的时间还长
        age = time.monotonic() - page.at
        idle, stuck, waited = (min(age, _seconds(report.get(name))) for name in ("idle", "stuck", "waited"))
        if idle < IDLE and stuck < STUCK and waited < WAITING:
            return "go"
        error = " ".join(str(said.get("error") or "").split())[:300]
        where = "Mac 窗口" if page.window else page.address
        if said.get("lost") and not error and stuck < STUCK and (files.build, page.address) not in self._missing:
            again = (files.build, page.address)
            if again in self._again:
                return "go"  # 网一直不好，怪不着界面
            self._again.add(again)
            log.warning("webwatch：界面包 %s 在 %s 上少了脚本文件，重新载入一次再看", bundle.patch, where)
            return "reload"
        why = f"在 {where} 上闲了 {idle:.0f} 秒、卡了 {stuck:.0f} 秒、等了 {waited:.0f} 秒没起来：{error or '没有报错'}"
        if not page.window and not said.get("before"):
            log.warning("webwatch：界面包 %s %s。这台设备没有打开过白板，不退回", bundle.patch, why)
            return "stop"
        await files.give_up(bundle.patch, why, RELOAD if page.window else IF_STUCK)
        return "reload"


def _seconds(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) and value >= 0 else 0.0
