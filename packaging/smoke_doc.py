"""打包后的冒烟测试：建一块文档板，确认 PDF 真的能渲染、能导出；坏 PDF 不让应用退出；二维码接口能用。

pdfium 是个动态库，PyInstaller 漏掉它的话本地跑没事、打出来的 .app 一碰
文档板就炸，所以这一步必须在打包产物上跑，而不是在源码上跑。读 PDF 的子进程用的是包里的
同一个可执行文件，起不起得来也只有在这里才看得出。
"""

from __future__ import annotations

import io
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BAD_PDFS = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "bad-pdf"


def make_pdf() -> bytes:
    import pypdf

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def status_of(request) -> int:
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def check_bad_pdfs(base: str) -> str:
    """让 pdfium 崩溃、吃光内存的两份 PDF：只有它们打不开。没问题返回空的。"""
    nested = (BAD_PDFS / "nested.pdf").read_bytes()
    if status_of(urllib.request.Request(f"{base}/api/doc?name=nested.pdf", data=nested)) != 400:
        return "吃光内存的 PDF 没有被拒绝"
    crash = (BAD_PDFS / "crash.pdf").read_bytes()
    with urllib.request.urlopen(f"{base}/api/doc?name=crash.pdf", data=crash, timeout=60) as response:
        board = json.load(response)["board"]["id"]
    pages = [status_of(f"{base}/api/doc/{board}/{index}?w=320") for index in range(3)]
    if pages != [200, 404, 200]:
        return f"只该有第 2 页画不出来，三页各是 {pages}"
    return ""


def main(base: str) -> int:
    request = urllib.request.Request(f"{base}/api/doc?name=smoke.pdf", data=make_pdf(), method="POST")
    with urllib.request.urlopen(request, timeout=60) as response:
        board = json.load(response)["board"]
    # 元数据 v2：原件信息在 data.doc，每页是一个图片层
    doc = (board.get("data") or {}).get("doc") or {}
    if not doc.get("pages") or (board.get("canvas") or {}).get("mode") != "fixed" or not board.get("layers"):
        print("文档板建出来了但元数据不对：", board)
        return 1

    with urllib.request.urlopen(f"{base}/api/doc/{board['id']}/0?w=320", timeout=60) as response:
        page = response.read()
    if len(page) < 600:
        print("页面渲染结果太小，pdfium 多半没打进去")
        return 1

    with urllib.request.urlopen(f"{base}/api/export/{board['id']}", timeout=60) as response:
        exported = response.read()
    if not exported.startswith(b"%PDF"):
        print("导出的不是 PDF")
        return 1

    print(f"文档板可用：{len(doc['pages'])} 页，位图 {len(page)} 字节，导出 {len(exported)} 字节")

    try:
        problem = check_bad_pdfs(base)
    except OSError as exc:  # 应用跟着退出了，连不上
        problem = repr(exc)
    if problem:
        print("坏 PDF 影响了应用：", problem)
        return 1
    print("坏 PDF 只影响它自己")

    # 连接弹窗的二维码由 segno 生成，同样要确认它打进了包里
    with urllib.request.urlopen(f"{base}/api/qr?text=http%3A%2F%2Fmac.local%3A8848%2F", timeout=60) as response:
        qr = response.read()
    if b"<svg" not in qr:
        print("二维码接口没有返回 SVG，segno 多半没打进去")
        return 1
    print(f"二维码可用：{len(qr)} 字节")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8877"))
