# 用户 2026-12-17 的一批反馈（board_req）

状态：已发 alpha 1.3.0-alpha.20261218.051345，等真机验证；Mac 图标并进 025　　来源：用户 2026-12-17 发来的 board_req.zip（req.md 和四张截图）

## 已修（分支 claude/user-req-1217）

| 反馈 | 原因 | 改了什么 | 测试 |
| --- | --- | --- | --- |
| 白板库「设置」里点「前往」没反应 | 跳转在白板库后面做了，白板库没关 | 先关白板库再跳；对方在看别的白板时先打开那块 | `test_device_jump.py::test_go_from_the_library_settings_closes_the_library_and_jumps` |
| 浏览器访问的设备显示「没在看」 | 没重现出来：所有设备跟着同一块当前白板，浏览器不动也报了位置 | 报位置失败或画布还没大小时重试，回到前台再报；Mac 日志记 `hub._on_view` | `tests/js/devices.test.mjs`；检查表里一项，要日志 |
| 没有垃圾桶；右键点字没反应；只能选中按 delete | 设计漏了 | 格式条最后的垃圾桶；右键 / 长按菜单：编辑文字、剪切、拷贝、复制、删除；⌘X ⌘C ⌘D | `test_text.py` 的四个用例 |
| 竖着用时尺子拖到剩三分之一就拖不下去 | 尺子范围只在 resize 事件里量，转屏时量到的是横屏高度 | ResizeObserver 量画布 | `test_ruler.py::test_after_turning_the_ipad_the_ruler_reaches_the_bottom` |
| 笔具盘在顶上时右上角那一栏没了 | 以前是淡出 | 挪到笔具盘下面（竖着时挪到左边） | `test_picker.py::test_the_corner_group_gets_out_of_the_pickers_way` |
| 尺子按钮应该升起再落回 | 照笔的样子一直升着 | 点一下升起再落回，开关都一样 | `test_ruler.py::test_the_ruler_button_is_drawn_like_the_pens` |
| 粗细等面板点空白关不掉 | 那份实现靠自己的画布关面板，画布摘掉了 | 点白板关面板，不落笔不平移 | `test_picker.py::test_a_tap_on_the_board_closes_the_size_popover_without_drawing` |
| 写字时左下角冒出随手写的「字」 | WebKit 自己在 WKContentView 上挂了随手写，外壳挂在 webView 上的拦不住（推断，要真机确认） | 只在编辑文字框时打开随手写（要新外壳） | `test_text.py::test_the_ipad_app_gets_scribble_only_while_a_box_is_edited`；外壳那一半只能真机验 |

## 等用户定

1. **橡皮擦和文字**：用户 2026-12-18 定了：橡皮（对象、像素都是）不碰文字。删字用格式条上的垃圾桶、右键 / 长按菜单、Delete 或套索。
2. **Mac 工具栏的图标和「笔工具重构」**：并进 025，先画设计稿。用户原话：「mac版本的笔具盘急需优化图标，没对齐，你根本没有认真设计」
   「这个笔工具我感觉你设计的彻底没想清楚，彻底需要重构」。

## 架构（另起 027）

iPad 离线存、遇到 Mac 再同步；账号或服务器；Mac 没开时 iPad 卡死；远距离协作；多设备测试。见 027。

## 进展

- 2026-12-18：上面八项改完，四个提交在 claude/user-req-1217。
- 2026-12-18：合进 dev（#62，修 dev 的 #63），alpha 1.3.0-alpha.20261218.051345。用户定：橡皮不碰文字。
