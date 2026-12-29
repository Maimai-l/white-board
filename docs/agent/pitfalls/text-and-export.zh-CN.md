# 踩过的坑：文字、墨迹和导出

- **钢笔和马克笔的点不能抽稀**，轮廓也不能抽稀（是贝塞尔控制点）。粗笔的采样点也不能按笔宽丢：往回折的尖端会缺一块。
- **两种语言各算一份的几何，遇到「差不多一样大」要留余量再比**：并列时留哪个全看浮点误差，两边会选得不一样。
- **Pillow 的 `ImageDraw.polygon` 按 even-odd 填充**：要 nonzero 交给 pdfium 画（inkraster.py）。
- **导出的字和屏幕用同一个字体**：Linux 上 Chrome 把 `sans-serif` 当 Arial（Liberation Sans），textpdf 照 Chrome 找；Mac 上都是苹方。
- **苹方是按 CID 编号的 CFF**：截子集后 CID 和字形序号对不上，pdfium（导出 PNG、Chrome 打开 PDF）拿 CID 当字形序号，
  画错字或不画；Quartz（预览）是对的。`_renumber_cids` 把子集重新编号。Linux CI 没有这种字体，
  测试里用 fontTools 现造一份（test_textpdf 的 `_cid_keyed_font`）。只在 Linux 上测过的导出，要在测试 Mac 上再跑一遍。
- **macOS 15 起苹方换了地方和格式**：在 `FontServices.framework` 里的 `PingFangUI.ttc`，轮廓是苹果自己的 `hvgl`，fontTools 读不了。
  导出曾悄悄退到冬青黑体（A 宽 0.75，苹方 0.66）。现在轮廓问 AppKit 要，现造一个 CFF 嵌进去（`textpdf.SystemFace`）。测试 Mac 是 14.5，碰不到。
- **macOS 15 起苹方小字号的字距更松**：16 号宽 2%，11 号宽 2.2%，100 号 0.4%。Mac 应用的窗口里只有粗体这样，Chrome 里两种都是。量换行、画、编辑都要折成同一个字号（`text.js` 的 `trackingAt`）。
- **字体的问题只有 Mac 上看得到**：CI 的 `window` job 在 macOS 26 上再跑一遍文字和导出的测试。
- **苹方里没有韩文，也没有 ⇒ ⊂ ✓ ℝ 这些符号**：屏幕上由系统换别的字体画，导出要问系统（CoreText 的
  `CTFontCreateForString`，和 WebKit 同一个接口）才对得上。哪个字体都没有的字系统给 LastResort（画方框），要排除。
  这段只有应用自己的环境（有 pyobjc）跑得到：在测试 Mac 上用 `.wt/venv` 跑 `tests/test_textpdf.py`，`.venv` 里没有 pyobjc。
- **iPad 上先有的文字不显示（未解决）**：用户 iPad 是 iPadOS 15.6；Chromium、WebKit 都画得出来。日志已补
  （`hub.open` 记收到几笔几个文字框，`[诊断]` 带设备，页面自查报「载入白板后有文字框没画出来」），等真机重现看日志。
- **contenteditable 末尾垫的换行不是字**：Chromium 是多一个 `\n`，WebKit 是最后一个 span 里的 `<br>`；readEditor 去掉，open 时垫回。
- **页面多大、看到哪一块由 pdfium 说了算**：屏幕上的页面是它画的。`pypdf` 的 `page.cropbox`、`rotation` 不理顺反着写的框、
  不和 MediaBox 取交集，不能直接拿来放笔迹，用 `inkpdf.page_geometry`。改它之后跑 `tests/test_export_odd_pages.py`，里面拿随机写坏的页面和 pdfium 逐个对。
- **pypdf 读一遍再写出去，页面可能就变了**：写坏的数字（`400.5.5`）、指向不存在的对象，两边读出来不一样。
  写完由 `docs._check_pages` 再用 pdfium（`docworker.compare`）核对（看到哪一块、朝向），写了字的页对不上就报错。
- **画 PDF 的页面走 `docworker.shown_page`，只读大小、文字的走 `docworker.open_page`，不直接 `pdf[index]`**：什么都看不到的页它会改成显示整页，规则和 `inkpdf.page_box` 一样，要改一起改。
- **原件的内容流不一定收拾干净**：少写、多写 `Q`，路径、字符串没写完，都会影响接在后面的笔迹。前后加 `q`、`Q` 只对收拾干净的页管用；
  多写的 `Q` 会弹掉我们的 `q`，连原内容都变样。说不准的包成表单（`docs._isolated`）。
  改 `pagecontent.ending` 之后跑 `tests/test_export_content_state.py`，里面拿随机拼的内容流逐个像素和 pdfium 比。
  能补就不包：包起来以后，标签（MCID）指的内容不在页面自己的内容流里，读屏软件读不到。
  判断一段内容流坏没坏之前，先用 `docs._filters` 把 `/Filter` 的各种写法（数组、引用、简写、带参数）统一；pypdf 对坏数据不报错，会当成空的。
- **扫内容流的正则，开头要是一个字符集**（`[(%<qQBE]…`，前后边界往回看）：引擎会成片跳过别的字节，比「前面是边界」开头的快十倍；
  画线的操作符不要一个个拿出来，一张图纸有几百万个。
  重复的组里面，每一段后面都要断得开（`/F12` 的 `12` 不能又算名字又算数字）：不然遇到写坏的内容，尝试的次数成倍地涨，服务端就卡死了。
- **pypdf 解不开压缩数据时不报错，当成空的**；pdfium 照原始字节读。拿 `get_data()` 的结果重写内容之前，先分清是坏了还是本来就空（`docs._decoded`）。
  它还会一直留着解开的那一份，几百页的文件很占内存。
- **同一页在一次打开里只打开一次**：对象编号撞了的 PDF，pdfium 第二次打开那一页会失败；`get_page_size(序号)` 也算一次。
- **批注总在页面内容上面，表单域又在别的批注上面**：笔迹写进页面内容会被盖住，写成批注也盖不过表单域。`annots.bake` 把碰到的画进页面。
  原来的批注要设为隐藏，还要换成空的外观：只隐藏，macOS 的快速查看（qlmanage）照样画；只换空外观，PDFKit 和 poppler 会给高亮这类自己画一份。
  画一个就要把叠在它下面的也画进去（`_with_below`），不然下面的反过来盖住它。
- **往页面资源里加名字之前，先看有没有人用**：用户会把导出的文件再导入、再导出，上次加的名字还在。带内容摘要的（字体）、名字就是数值的（透明度）可以重用，
  带对象编号的不行，编号每次都变。
- **屏幕上画不画一个表单域，看 `annots._seen`**，规则是照 pdfium 试出来的，和规范、和别的阅读器都不完全一样（没有 `/AS` 的勾选框不画，不看 `/V`）。
- **表单域文件里的外观可能是空的或者旧的**：AcroForm 带 `/NeedAppearances`，或者根本没有 `/AP`，阅读器按填的值现画；程序填的表单常这样。
  直接拿 `/AP` 画，填的字就没了。pdfium 建好表单环境、打开页面以后存一份，里面就是现画的外观（`annots.drawn_by_pdfium`）。
- **pdfium 不建表单环境就不画表单域，也不报错**；建了以后每开一页要把整份文件的表单域过一遍（2000 个约 50 毫秒），所以只给有表单域的页建。
- **pypdf 的 `dict.get` 不跟着引用走，也不把 null 当成没有**：读原件里的字典用 `annots._get`，或者先判断有没有再用方括号。
- **`writer.add_page` 不带表单**：AcroForm 不在页面上，批注里的 `/Parent` 也被它去掉（它不拷贝任何一层的 `/Parent`），表单域的名字、值常在上级里。
  逐页拼完要调 `formfields.attach`。原件里没写的联系不要补上（没列进 `/Fields`、没写 `/Parent`），pdfium 会换一种画法。
- **不直接用 `writer.add_page` 拷贝原件的页，用 `pdfpages.copy_pages`**：它顺着引用把别的页也拷贝进来（链接、批注的 `/P`、文章串、结构树……），
  页数里没有，内容却在文件里。先登记成「拷贝过了」它就不往下走。共用一份资源的，还会带上整份文档的图片，要看内容流里用到哪些名字（`pdfresources.trim`）。
  判断用没用到，**拿不准的留下**：表单自己的资源里没有的名字，阅读器到外层、页面上找；`/DefaultRGB` 一类不写名字就生效；
  图片、渐变、透明组的色彩空间可以写成资源里的名字；批注外观、Type 3 字体里的内嵌图，pdfium 到页面上找色彩空间，不看它们自己登记的；没有外观的表单域按 `/DA` 里的字体名画。
  图层的开关（`/OCProperties`）又要自己带上，不然藏着的图层会显示出来。
  改它之后跑 `tests/test_export_left_out.py`（别的页的不能在）和 `tests/test_export_needed.py`（这一页用的不能少），里面把导出的文件拆开找记号，光看画面看不出来。
- **往 writer 里拷贝原件的对象用 `pdfcopy.copied`、`pdfcopy.whole`，不用 pypdf 的 `clone`、`clone_from`**：它顺着引用递归，
  几百页、页页有链接的文档会超过 Python 的层数上限。不要靠 `sys.setrecursionlimit` 绕过去，线程的栈用完整个应用会退出。
  `copied` 和 pypdf 一样只按编号记，要用 `pdfpages.open_reader` 打开的原件：那里一个编号只有一个对象（见下一条）。
- **打开原件用 `pdfpages.open_reader`，不直接 `PdfReader`**：pypdf 把读过的交叉引用流留在缓存里，追加保存的文件会把它的编号给别的对象，
  再要那个编号拿到的还是旧的流。导入时的页数、大小、旋转由 pdfium 读，没有这个问题。
  交叉引用流里标成删掉的对象，pypdf 也会给出删掉以前的内容，`open_reader` 里一起处理了。
  引用里写的世代也是：pdfium 一个编号就是一个对象，pypdf 按写的去找，写错了就当成空的。`open_reader` 打开的照 pdfium 的来，
  所以别处可以只按编号认对象。
- **几处可能共用一个对象**：mupdf、qpdf 一类去重复对象以后，内容一样的动作、空字典只有一份，目录、别的页、要的页指着同一个编号。
  「别处用着」不等于「这一页不要」，不拷贝哪个编号之前先想这一页会不会也用着。
- **PDF 里的名字是字节，不是文字**：pypdf 猜编码、写成 UTF-8，资源表和内容流就对不上了（033 的 B24）。`pdfnames.keep_names` 换掉了它读写名字的
  函数，特别的写法记在名字的 `spelled` 里。拷贝字典时键直接用原来的（`new[key] = …`），写成 `NameObject(key)` 就把写法丢了。
  测试里挑这种名字要当心：「图」的 GBK 编码正好也是合法的 UTF-8，看不出问题。
- **改了页面画出来的样子（`docworker.shown_page`、`docs.render_page`、升级 pypdfium2），`models.DOC_RENDER` 加一**：浏览器把页图存一年，地址不变就一直是旧图。
- **原件里几页可能是同一个页对象**：pypdf 整份克隆后写出去只有一份，改了后一页，前一页就没了。`docs._separate_pages` 先把它们分开。
- **笔迹轮廓的标准只有 `tests/fixtures/outlines/samples.json`**：测试红了改代码，不重新生成样例；什么时候能动样例见旁边的 `make.py`。
- **反复改坏同一个 .py 再跑测试，要关掉字节码缓存**（`PYTHONDONTWRITEBYTECODE=1` 并删掉 `__pycache__`）：
  一秒内改两次、长度又一样时，Python 会接着用上一次的 .pyc，结果是假的。
- **合并文字时，比较前后两份要用改得最少的改法**：有的库自带的比法为了少分几段，会把没动过的字也删了重打（Loro 默认就是），
  另一台同时删掉的那个字就又回来了。内核用自己的（`kernel/src/words/diff.rs`）。
- **交给合并库的位置不能落在一个字中间**（表情占两个 UTF-16 位置）：yrs 会把它切成两半，合并后变成两个「�」。
  随机测试的字里要有占两个位置的，不然测不出来。
- **苹果的彩色表情在小字号时画得比字号大**：18 号时宽 1.22 个字，16 号时 1.31 个，26 号起的整数正好 1 个，不是整数的凑成整数（40.5 号宽 41）。WebKit 和 Core Text 一样，
  Chromium 不一样。所以 `emoji.picture` 要给字号，不能画一张大的再缩小。`☺`、`❤` 后面没有 U+FE0F 时是黑白的字，有才是彩色的。
- **PDF 的 Type 3 字体要有一个叫 `m` 的字**：poppler 按它的宽度估计字有多大，没有时表情被排到另外一行，复制出来不在原处。
- **文字里的位置（`b`、`br`）按 UTF-16 数**，一个表情占两个，不是 Python 的下标：在 Python 里切 `x` 之前先过 `textpdf._whole`，
  校验用 `models.utf16_length`。碰文字的测试都带上表情（行首、行尾、连着几个、带肤色、零宽连接符连成的）。
  页面上按位置切字的（`runsOf`、分行）都要一次走完：别的设备能发来两万个国旗字母、上万个区间，每个位置往前数一遍就卡死。
- **导出几页时，读选中的页以外的东西一律用 `pdfcopy.read`、`pdfcopy.entry`**：别处坏一个对象，pypdf 就抛错，好的页也导不出来。
  页上的东西照旧让它抛错，不能悄悄少内容。
- **要用 pdfium 就在 `docworker.OPS` 里加一个函数，通过 `docproc.call` 调**，别的模块不能 `import pypdfium2`（`tests/test_pdf_process.py` 会查）：
  有的 PDF 让它崩溃、卡死或者吃光内存，和应用在同一个进程里就会一起退出。函数里每做一页先 `task.at(页)`：时限从这时重新算，
  日志里也才有页码。应用崩不崩只有起一个真的进程才测得出，pytest 自己跑在同一个进程里时是整套测试一起没了。
- **测试里要改 pdfium 的函数，先 `pdf_here(monkeypatch)`**（`tests/pdf_here.py`）：平时它在子进程里，改了也没用，测试照样绿。
- **画得慢不等于坏，子进程没了也不等于文件坏**：A1 的矢量图纸一页画二三十秒是正常的。给 `docproc` 加规则时，超时、超内存、
  没开始就断了要分开算，一件事（量字号）失败不能算到别的事（看页、导出）头上。测试里用 `faked(view={"sleep": 0.5})`
  （`tests/test_pdf_process.py`）让某件事变慢、占内存、死掉，不用真的大图纸。
- **正在画的一页会拖住退出**：Python 退出前要等线程池里的线程做完。`docproc.close()` 要在关服务端时调（`routes/docs.py` 的 `stop_reading`），
  写在 `atexit` 里太晚。排在线程池里还没开始的也要拦住，不然关掉以后又开出新的子进程。
- **PDF 的 `gs` 只改它列出来的那几项**（039 审查查出来的）：荧光笔的图形状态写了 `/BM /Darken`，后面别的笔的状态不写 `/BM`，
  就接着按 Darken 混色，浅色的字直接看不见。每种状态都要写全；改了写法要换名字，旧版本导出的文件里可能有同名的旧状态。
  测试要有「荧光笔之后再用别的笔画在它上面」。
- **iPad 的画布上 `globalCompositeOperation = "darken"` 填复杂路径很慢**（每次约 1 毫秒，普通叠加几乎不花时间）：每帧都要重画的
  那张画布不要用它。快慢在模拟器里量，看 `requestAnimationFrame` 的间隔；`performance.now()` 夹着绘图代码量不出来，
  真正的填充在后面才做。
- **编辑器里一行字的基线会被浏览器凑成整数像素**，画布上的不会：行距、字号不是整数时，写完字会跳半个像素。横线上的框照
  `text-editor.js` 的 `shownBaseline` 量出来再挪。
- **在 PDF 里认东西，造的样例过了还要拿真的卷子试**：答题横线按画的线和下划线做完，剑桥的卷子一条也认不出来，它用的是一长串句点；
  OCR 卷子边上的条形码又被当成了二十条横线。
- **同一个位置不要存两份**：答题横线的框以前边写边把 `p` 往上挪、同时在字的开头加空行，浏览器的撤销只退空行、不退 `p`，答案就一条线一条线往上跳。
  现在编辑器里从第一条线排到最后一条，框不动，存的时候才去掉头尾空行（`text-tool.js` 的 `put` 和 `kept`）。
- **不要指望浏览器的撤销会退回我们在 `input` 事件里用 `execCommand` 做的编辑**：Chromium 记成另外一步，WebKit 干脆不退，
  写满换行让掉的空行回不来，下面的答案就错一条线并存下来。横线上的框自己记撤销（`text-tool.js` 的 `remember`、`step`）。
  撤销的测试都要加 `@pytest.mark.webkit`，只跑 Chromium 看不出来。
- **重新选光标会丢掉「接着打粗体」**，浏览器把它记在光标上：挪过光标以后用 `keepBold` 放回去。
- **编辑器有两种，规则写在 `text-tool.js`，浏览器的事写在编辑器里**：`BoxEditor`（`text-editor.js`，整个框一个输入框）和
  `LineEditor`（`text-lines.js`，触摸设备上写横线，每条线一个输入框），方法一样，`use` 决定用哪个。改 `text-tool.js` 时不要直接碰
  输入框的 DOM、选中和 `execCommand`，也不要判断是不是 iPad；要什么就给两种编辑器各加一个方法。
- **随手写期间不要动正在写的输入框**（内容、位置都不动），系统会丢字或者中断。网页不知道是不是随手写：笔碰到输入框，或者没有按键就进来的字
  （建议栏的词也是），都按随手写算，停 1 秒再重排，这期间别的设备的改动也先不合进来（`hold`、`release`）。
- **浏览器不许从一个输入框选到另一个**：跨行选中由 `text-lines.js` 自己画，浏览器的光标停在其中一行。系统菜单的「全选」只选一行，
  靠「没有点、没有按键就来了 `selectstart`」认出来。菜单里的「选择」没有这个事件，不能只看是不是选中了整行：一行只有一个词时两者一样
  （iPadOS 15.5、18.2 的模拟器里调 `WKContentView` 的 `select:`、`selectAll:` 看过）。
- **取消跨行选中时可能没有 `selectionchange`**：浏览器的光标停在末端那一行，点的、End 到的正好是那里，它就没有动。自己画的选中要在
  按下、按键的时候自己取消（`narrow`），不然接着打字会换掉几行。
- **停笔以前可能在两条线上都写了字**：重排时两处改动一起到。只按光标的位置让空行，会让错地方；先把别的线排好（`settleOthers`）。
- **刚清空的节点，WebKit 报的光标位置还是清空以前的**（光标在第二个子节点里时），拿去 `setEnd` 会抛 `IndexSizeError`，撤销只做一半。
  读浏览器的光标位置先限制在节点里还有的长度内。
- **粘贴以后浏览器会另起 `<div>`**：在编辑器里定位要照 `readEditor` 的数法，不能只数 `\n`。
- **Pillow 的 `formats` 不认 `MPO`**：手机拍的带附图的 JPEG 打开后叫 MPO，但登记的名字只有 `JPEG`，把 `MPO` 写进
  `Image.open(formats=…)` 会让所有格式都抛 `KeyError`。
- **Pillow 解得开不等于换得了颜色**：灰度加预乘透明（`La`，macOS 存的 TIFF）解开了，`convert("RGBA")` 却抛 `ValueError`。
  收下之前要把以后画的时候做的都做一遍；画的时候一张出错只能坏它自己。
- **照片的方向，浏览器和 Pillow 认的地方不一样**：JPEG 的 EXIF 都认；PNG、WebP 的 EXIF 有的浏览器不认，XMP 只有 Pillow 认。
  宽高以服务端的为准（`web/picture-turn.js`）。
- **图片总在笔迹下面，次序只在两个地方定**：页面 `web/underlay.js`、导出 `contentkinds.layered`。新写一处画笔画的代码，
  要从这两个里走；橡皮擦掉笔迹后补的背景也包括图片。
- **空白的文档页是另做一份 PDF 再拼进来的**：放在里面的图片每页各一份。要全文件只放一份的，拼好以后再登记
  （`docs.export_pdf` 里的 `picturepdf.objects_of`）。
- **`docworker.py` 和它引用的模块不能引用 inksync**：`inksync` 一引用就带上整个网页服务，读 PDF 的子进程每开一个多花半秒，
  结果是几条卡时限的测试（`test_pdf_process.py`）在忙的机器上每次都红，看起来像是机器慢。
- **iPad 自己导出是另一份实现**：分页（`own-pages.js`）、画什么（`own-export.js`）、拼原件（`kernel/src/pdf.rs`）各自对着
  Mac 的一份。改 `pagination.py` 要重新写 `tests/fixtures/pages.json`（`tests/page_samples.py`），网页那边不跟着改测试会红；
  改 `inkpdf.py`、`annots.py`、`docs.export_pdf` 时看另一份要不要一起改，用 `-p tests.kernel_export` 跑现有的导出测试。
- **even-odd 裁剪里两块重叠的地方会算两次**：分组时判断两段线段的距离不能只看四个端点，交叉的两段端点可以都离得很远。
