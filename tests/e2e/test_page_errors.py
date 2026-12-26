"""每条用例都在查的「页面里出了错」（conftest.py 的 no_page_errors）自己管不管用。"""

from __future__ import annotations

import pytest

from e2e.support import open_mac

THROWN = "() => setTimeout(() => { throw new Error('试一次：抛出'); }, 0)"
REJECTED = "() => { Promise.reject(new Error('试一次：没人接')); }"
REPORTED = "() => console.error('试一次：自己报的', 1)"


@pytest.mark.webkit
@pytest.mark.page_errors("试一次")
@pytest.mark.parametrize("script", [THROWN, REJECTED, REPORTED], ids=["thrown", "rejected", "reported"])
def test_an_error_in_the_page_is_noticed(browser, server, script):
    mac = open_mac(browser, server.port)
    assert browser.page_errors == []
    mac.evaluate(script)
    # 报到这边要一趟往返，等它到
    for _ in range(50):
        if browser.page_errors:
            break
        mac.evaluate("() => new Promise(requestAnimationFrame)")
    assert len(browser.page_errors) == 1 and "试一次" in browser.page_errors[0]


def test_a_missing_file_is_not_the_page_failing(browser, server):
    """404 和断网由浏览器报在控制台上，用例里常常是故意的。"""
    mac = open_mac(browser, server.port)
    assert mac.evaluate("async () => (await fetch('/no-such-file')).status") == 404
