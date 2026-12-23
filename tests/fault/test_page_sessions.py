"""和 test_random_sessions.py 一样，设备换成真的页面代码（pad.js、net.js、boardstate.js，在 node 里跑）。

只看「大家都一样、一笔不少」：页面在白板传到之前就会先发操作，标准答案跟不上它的先后。
页面已知的毛病由 ``xfail(strict=True)`` 的守着；修好一条，就把它的动作从 ``LEFT_OUT`` 里去掉。
"""

from __future__ import annotations

import shutil

import pytest
from device import Pages
from test_random_sessions import ROUNDS, many, replay
from world import EVERYDAY

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="没有 node")

# 清空、撤销碰上 A20，改名碰上 A21；``join`` 是连上了、白板还没传到的那一阵，碰上 A22
LEFT_OUT = ("clear", "undo", "rename", "join")
PAGE = {kind: share for kind, share in EVERYDAY.items() if kind not in LEFT_OUT}
PAGE["enter"] = EVERYDAY["join"]


@pytest.fixture(scope="module")
def page_device(tmp_path_factory):
    pages = Pages(tmp_path_factory.mktemp("pages"))
    yield pages.device
    pages.close()


def test_pages_end_up_with_the_same_board(backend, page_device):
    many(backend, PAGE, page_device, exact=False, rounds=ROUNDS // 2)


ACKS = "033 的 A20：断线时清空或撤销之后接着擦、挪，连上以后这台设备自己显示的还是擦、挪之前的（034 第 10 条）"
META = "033 的 A21：断线时改了纸张、名字，重连后页面认不出自己是哪块白板，不再收别人的改动（034 第 10 条）"
EARLY = "033 的 A22：连上了、白板还没传到时做的先发一遍，传到后又重发一遍（034 第 10 条）"

KNOWN = {
    "offline-clear-then-draw-and-bite": (ACKS, [("draw", 0), ("clear", 0), ("draw", 0), ("bite", 0, 0, 1)]),
    "erase-undo-move": (ACKS, [("enter", 0), ("draw", 0), ("erase", 0), ("undo", 0), ("move", 0, 0, 1)]),
    "offline-rename": (META, [("enter", 0), ("cut", 0), ("rename", 0), ("enter", 0), ("enter", 1), ("draw", 1)]),
    "bite-while-the-board-is-loading": (
        EARLY,
        [("draw", 0), ("join", 0), ("bite", 0, 0, 1), ("send", 0, 1), ("cut", 0)],
    ),
}


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param(steps, id=name, marks=pytest.mark.xfail(strict=True, reason=reason, raises=AssertionError))
        for name, (reason, steps) in KNOWN.items()
    ],
)
def test_known_problems_of_the_page_in_the_fewest_steps(backend, page_device, steps):
    replay(backend, steps, page_device, exact=False)
