"""ui_check.js 的每一条规则：摆一小块坏的，要报出来；摆对的，一条都不报。"""

from __future__ import annotations

from e2e.support import new_page
from e2e.ui_check import look

STYLE = """
  body { margin: 0; font: 14px/20px sans-serif; background: #fff; color: #000; }
  .panel, #topbar { position: absolute; box-sizing: border-box; background: #fff; }
  .panel { left: 100px; top: 100px; width: 200px; height: 120px; border-radius: 8px; }
  p { margin: 0; }
  button { height: 24px; border: 0; padding: 0 8px; font: inherit; background: #eee; color: #000; }
"""
FINE = '<div class="panel" style="padding: 0 8px"><p>一行字</p><p class="more">又一行</p><button>确定</button> <button>取消</button></div>'
# 上下两排按钮，各选中一个：第二个起的左边跟着前面的字宽走，差几点不算没对齐
SEGMENTS = """<div class="panel" style="padding: 0 8px"><div class="seg"><button style="width: 44px; padding: 0">PDF</button><button class="is-on">PNG</button></div>
  <div class="seg"><button style="width: 47px; padding: 0">低</button><button class="is-on">高</button></div></div>"""
# （怎么坏的，页面，报出来的话里要有的）
BROKEN = [
    ("伸出窗口", '<div class="panel" style="left: 700px">字</div>', "出了窗口"),
    (
        "压住顶栏",
        '<div id="topbar"><div id="topright" style="position:static">顶</div></div>'
        '<div class="panel" style="left:0; top:5px">字</div>',
        "弹出层压住了条",
    ),
    (
        "按钮被盖住",
        '<div class="panel"><button>确定</button><i style="position:absolute; inset:0"></i></div>',
        "点不到",
    ),
    (
        "字被裁掉",
        '<div class="panel"><p style="width:30px; overflow:hidden; white-space:nowrap">很长的一行字</p></div>',
        "字被裁掉一截",
    ),
    (
        "字滚不到",
        '<div class="panel" style="overflow:auto"><p style="margin-top:-30px">一行字</p><p style="height:300px"></p></div>',
        "滚不到",
    ),
    (
        "按钮里折行",
        '<div class="panel"><button style="width:40px; height:60px">删除白板</button></div>',
        "按钮里的字折行",
    ),
    (
        "截得只剩省略号",
        '<div class="panel"><p style="width:20px; overflow:hidden; white-space:nowrap; text-overflow:ellipsis">很长的一行字</p></div>',
        "截断得只剩省略号",
    ),
    (
        "字被挤没",
        '<div class="panel" style="display:flex"><p style="flex:1; min-width:0; overflow:hidden; white-space:nowrap; text-overflow:ellipsis">名字</p>'
        '<p style="flex:none; width:200px">下拉框</p></div>',
        "字被挤没了",
    ),
    ("字被挤成一列", '<div class="panel" style="width:20px"><p>导出</p></div>', "字被挤成一列"),
    ("字叠字", '<div class="panel"><p style="height:8px">第一行</p><p>第二行</p></div>', "字叠在一起"),
    (
        "字叠图标",
        '<div class="panel"><svg width="20" height="20" style="position:absolute; left:0; top:0"><path d="M0 0H20V20H0z"/></svg><p>一行字</p></div>',
        "字和图标叠在一起",
    ),
    ("图标没有画出来", '<div class="panel"><svg width="20" height="20"></svg><p>一行字</p></div>', "图标是空的"),
    (
        "按钮叠按钮",
        '<div class="panel"><button>确定</button><button style="margin-left:-20px">取消</button></div>',
        "控件叠在一起",
    ),
    (
        "字伸出框",
        '<div class="panel" style="width:60px"><p style="white-space:nowrap">一行很长很长的字</p></div>',
        "字伸出自己的框",
    ),
    ("贴着边", '<div class="panel"><p>一行字</p></div>', "贴着卡片的边"),
    ("看不清", '<div class="panel"><p style="color:#ddd">一行字</p></div>', "看不清"),
    (
        "横着也能滚",
        '<div class="panel" style="overflow:auto"><p style="width:240px">一行字</p><p style="height:300px"></p></div>',
        "横向也能滚",
    ),
    (
        "滚动条盖住",
        '<div class="panel" style="overflow:auto; scrollbar-width:none"><p style="text-align:right">右边</p><p style="height:300px"></p></div>',
        "滚动条会盖住",
    ),
    (
        "左边没对齐",
        '<div class="panel"><p class="row">第一行</p><p class="row" style="padding-left:3px">第二行长</p></div>',
        "左边没对齐",
    ),
    (
        "中线没对齐",
        '<div class="panel"><button style="vertical-align:top">确定</button> <button style="vertical-align:top; margin-top:3px">取消</button></div>',
        "中线没对齐",
    ),
    (
        "右边没对齐",
        '<div class="panel"><div style="display:flex; padding-right:3px"><span style="flex:1">地址</span><button>拷贝</button></div>'
        '<div style="display:flex; margin-top:4px"><span style="flex:1">平板</span><button>前往那里</button></div></div>',
        "右边没对齐",
    ),
]


def report(page, body):
    page.set_content(f'<!doctype html><style>{STYLE}</style><div id="ui">{body}</div>')
    return look(page, "rule", shoot=False)


def test_each_rule_reports_what_it_is_for(browser):
    page = new_page(browser, viewport=(800, 560))
    assert report(page, FINE) == []
    assert report(page, SEGMENTS) == []
    silent = {}
    for name, body, said in BROKEN:
        problems = report(page, body)
        if not any(said in problem for problem in problems):
            silent[name] = problems
    assert not silent, "\n".join(f"{name}：没有报，报的是 {problems}" for name, problems in silent.items())

    page.set_content(f"<!doctype html><style>{STYLE}</style><p>{'x' * 400}</p>")
    assert any("整页横向能滚" in problem for problem in look(page, "rule", shoot=False))
