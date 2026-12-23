# 踩过的坑：文字、墨迹和导出

- **送进 perfect-freehand 的点不能抽稀**，它输出的轮廓也不能抽稀（是贝塞尔控制点）。
- **Pillow 的 `ImageDraw.polygon` 按 even-odd 填充**：要 nonzero 交给 pdfium 画（inkraster.py）。
- **导出的字和屏幕用同一个字体**：Linux 上 Chrome 把 `sans-serif` 当 Arial（Liberation Sans），textpdf 照 Chrome 找；Mac 上都是苹方。
- **苹方是按 CID 编号的 CFF**：截子集后 CID 和字形序号对不上，pdfium（导出 PNG、Chrome 打开 PDF）拿 CID 当字形序号，
  画错字或不画；Quartz（预览）是对的。`_renumber_cids` 把子集重新编号。Linux CI 没有这种字体，
  测试里用 fontTools 现造一份（test_textpdf 的 `_cid_keyed_font`）。只在 Linux 上测过的导出，要在测试 Mac 上再跑一遍。
- **苹方里没有韩文，也没有 ⇒ ⊂ ✓ ℝ 这些符号**：屏幕上由系统换别的字体画，导出要问系统（CoreText 的
  `CTFontCreateForString`，和 WebKit 同一个接口）才对得上。哪个字体都没有的字系统给 LastResort（画方框），要排除。
  这段只有应用自己的环境（有 pyobjc）跑得到：在测试 Mac 上用 `.wt/venv` 跑 `tests/test_textpdf.py`，`.venv` 里没有 pyobjc。
- **iPad 上先有的文字不显示（未解决）**：用户 iPad 是 iPadOS 15.6；Chromium、WebKit 都画得出来。日志已补
  （`hub.open` 记收到几笔几个文字框，`[诊断]` 带设备，页面自查报「载入白板后有文字框没画出来」），等真机重现看日志。
- **contenteditable 末尾垫的换行不是字**：Chromium 是多一个 `\n`，WebKit 是最后一个 span 里的 `<br>`；readEditor 去掉，open 时垫回。
- **笔迹轮廓的标准只有 `tests/fixtures/outlines/samples.json`**：测试红了改代码，不重新生成样例；什么时候能动样例见旁边的 `make.py`。
- **反复改坏同一个 .py 再跑测试，要关掉字节码缓存**（`PYTHONDONTWRITEBYTECODE=1` 并删掉 `__pycache__`）：
  一秒内改两次、长度又一样时，Python 会接着用上一次的 .pyc，结果是假的。
