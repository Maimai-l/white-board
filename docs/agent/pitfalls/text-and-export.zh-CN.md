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
- **页面多大、看到哪一块由 pdfium 说了算**：屏幕上的页面是它画的。`pypdf` 的 `page.cropbox`、`rotation` 不理顺反着写的框、
  不和 MediaBox 取交集，不能直接拿来放笔迹，用 `inkpdf.page_geometry`。改它之后跑 `tests/test_export_odd_pages.py`，里面拿随机写坏的页面和 pdfium 逐个对。
- **pypdf 读一遍再写出去，页面可能就变了**：写坏的数字（`400.5.5`）、指向不存在的对象，两边读出来不一样。
  写完由 `docs._check_pages` 再用 pdfium 核对（看到哪一块、朝向），写了字的页对不上就报错。
- **笔迹轮廓的标准只有 `tests/fixtures/outlines/samples.json`**：测试红了改代码，不重新生成样例；什么时候能动样例见旁边的 `make.py`。
- **反复改坏同一个 .py 再跑测试，要关掉字节码缓存**（`PYTHONDONTWRITEBYTECODE=1` 并删掉 `__pycache__`）：
  一秒内改两次、长度又一样时，Python 会接着用上一次的 .pyc，结果是假的。
- **文字里的位置（`b`、`br`）按 UTF-16 数**，一个表情占两个，不是 Python 的下标：在 Python 里切 `x` 之前先过 `textpdf._whole`，
  校验用 `models.utf16_length`。碰文字的测试都带上表情（行首、行尾、连着几个、带肤色、零宽连接符连成的）。
  页面上按位置切字的（`runsOf`、分行）都要一次走完：别的设备能发来两万个国旗字母、上万个区间，每个位置往前数一遍就卡死。
