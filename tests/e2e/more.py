"""触摸设备上的「更多」：iPad 上开在笔具盘的「…」里，没有笔具盘的设备开在普通工具栏上，内容是同一份
（docs/backlog/036-ipad-corners.md）。Mac 上的同样几项在白板设置里，用 support.py 的那几个函数。
"""

from __future__ import annotations

from e2e import support

MORE = "#pk-host .pk-pop[data-open] .more, .panel-more:not(.leaving) .more"
BUTTON = '#pk-host button[data-act="more"], #toolbar:not(.hidden) button[aria-label="更多"]'


def _desk(page):
    return page.locator("#topbar").count() == 1


def open_more(page):
    """点「更多」，返回打开的那一份内容。已经开着就直接返回。"""
    if not page.locator(MORE).count():
        page.click(BUTTON)
    page.wait_for_selector(MORE)
    return page.locator(MORE)


def close_more(page):
    if page.locator(MORE).count():
        if page.locator('#pk-host .pk-pop[data-side="over"]').count():
            page.touchscreen.tap(160, 110)  # 窄窗口里它盖住了「…」，像用户一样点外面
        else:
            page.click(BUTTON)
    page.wait_for_selector(MORE, state="detached")


def more_items(page):
    """「更多」里从上到下写着什么（看完关上）：每一行的字、背景那一段的标题。"""
    labels = open_more(page).locator(".more-label, .more-title").all_inner_texts()
    close_more(page)
    return labels


def more_switch(page, label):
    return open_more(page).get_by_role("switch", name=label, exact=True)


def more_pick(page, label):
    """点「更多」里的一项；开关就拨一下，然后关上。"""
    if _desk(page):
        support.more_pick(page, label)
        return
    more = open_more(page)
    switch = more.get_by_role("switch", name=label, exact=True)
    if switch.count():
        switch.click()
        close_more(page)
    else:
        more.locator(f'.more-row:has(.more-label:text-is("{label}"))').click()


def more_checked(page, label):
    """「更多」里某个开关是不是开着（看完关上）。"""
    if _desk(page):
        return support.more_checked(page, label)
    checked = more_switch(page, label).is_checked()
    close_more(page)
    return checked
