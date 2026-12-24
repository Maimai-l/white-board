"""和 test_random_sessions.py 一样，设备换成真的页面代码（pad.js、net.js、boardstate.js，在 node 里跑）。

只看「大家都一样、一笔不少」：两台改了同一个文字框时服务端合起来，标准答案不会合。
"""

from __future__ import annotations

import ink
import pytest
from device import Pages
from tests.node_here import node_path
from test_random_sessions import ROUNDS, many, replay
from world import EVERYDAY

pytestmark = pytest.mark.skipif(node_path() is None, reason="没有 node")

# 服务端重开时回执也丢了的单独一条，和 test_random_sessions.py 一样
PAGE = {**EVERYDAY, "cut-unheard": 3}


@pytest.fixture(scope="module")
def page_device(tmp_path_factory):
    pages = Pages(tmp_path_factory.mktemp("pages"))
    yield pages.device
    pages.close()


def test_pages_end_up_with_the_same_board(backend, page_device):
    many(backend, PAGE, page_device, exact=False, rounds=ROUNDS // 2)


# 出过的毛病，最短的步骤（033 的 A20、A21）
FOUND = {
    "offline-clear-then-draw-and-bite": [("draw", 0), ("clear", 0), ("draw", 0), ("bite", 0, 0, 1)],
    "erase-undo-move": [("enter", 0), ("draw", 0), ("erase", 0), ("undo", 0), ("move", 0, 0, 1)],
    "offline-rename": [("enter", 0), ("cut", 0), ("rename", 0), ("enter", 0), ("enter", 1), ("draw", 1)],
}


@pytest.mark.parametrize("steps", FOUND.values(), ids=FOUND)
def test_problems_of_the_page_found_before_in_the_fewest_steps(backend, page_device, steps):
    replay(backend, steps, page_device, exact=False)


def test_drawing_while_the_board_is_still_loading(backend, page_device):
    """连上了、白板还没传到时擦掉一块：传到之后才发，只发一遍（A22）。"""
    steps = [("draw", 0), ("join", 0), ("bite", 0, 0, 1), ("send", 0, 1), ("cut", 0)]
    replay(backend, steps, page_device, exact=False)


def test_an_undo_while_the_board_is_loading_comes_after_what_was_waiting(backend, page_device):
    """断线时挪了一笔，连上了、白板还没传到时撤销：撤销不能赶在挪动前面发出去（A22）。"""
    steps = [("enter", 0), ("draw", 0), ("send", 0, 1), ("recv", 0, 1), ("cut", 0), ("move", 0, 0, 1)]
    replay(backend, [*steps, ("join", 0), ("undo", 0)], page_device, exact=False)


def test_a_box_kept_against_a_delete_stays_after_an_undo_offline(backend, page_device):
    """删框时别人刚改过，框留下了，这台没收到回执就断了，断线时又撤销：连上以后两边一样。"""
    steps = [
        ("join", 0),
        ("join", 1),
        ("recv", 1, 2, 247),
        ("recv", 0, 3, 305),
        ("type", 0, 853, 769),
        ("type", 1, 85, 971),
        ("send", 0, 1),  # 先后由测试定：用 burst 一起发的话，服务端先收到 1 号的那几次测不出来
        ("send", 1, 1),
        ("erase", 1, 361, 498),
        ("cut", 1, 48, 231),
        ("undo", 1, 851, 425),
    ]
    replay(backend, steps, page_device, exact=False)


def test_a_text_box_deleted_while_the_board_was_loading_stays_deleted(backend, page_device):
    """白板还没传到时删掉刚写的文字框：传到之后框不能又冒出来，再被挪走就和服务端不一样了。"""
    steps = [
        ("join", 1),
        ("cut", 1, 689, 598),
        ("type", 1, 91, 658),
        ("join", 1, 471, 477),
        ("erase", 1, 638, 848),
        ("draw", 1, 192, 291),
        ("cut", 1, 160, 588),
        ("move", 1, 591, 658),
        ("move", 1, 861, 395),
    ]
    replay(backend, steps, page_device, exact=False)


def test_ink_sent_while_the_board_is_fetched_again_goes_with_its_page(page_device):
    """正要重新取整块时写的，宿主没说照着哪一版写的：照着上次给的那一版，那之后页往下挪了，它也跟着挪。

    只能这样测：白板自己的页面（pad.js）每次都说清楚照着哪一版，走不到这里；直接用 net.js 的才会。
    """
    page = page_device("one", "b")
    page.hello()
    board = {"id": "b", "name": "", "canvas": {}}
    page.receive({"t": "init", "board": board, "epoch": "r.1.0f0f0f0f-s", "seq": 1, "strokes": []})
    page.forget_epoch()
    page.send_plain(ink.add({**ink.stroke("low"), "p": [0, 500, 1, 10, 500, 1]}))
    moved = {**board, "moves": [{"from": "0", "to": "beef", "at": 100, "dy": 824}]}
    page.receive({"t": "init", "board": moved, "epoch": "q.2.0f0f0f0f.beef-s", "seq": 1, "strokes": [], "applied": []})
    (item,) = page.outbox
    assert item["op"]["strokes"][0]["p"][1] == 1324
