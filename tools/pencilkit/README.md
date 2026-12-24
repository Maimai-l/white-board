# 和苹果的笔对照

把同一组笔迹用苹果的 PencilKit 画一遍，再用我们的代码画一遍，并排放在一张图里。改了钢笔、马克笔、荧光笔的样子就跑一次。
要一台有 Xcode 的 Mac；模拟器用 iOS 17 以上的（马克笔对照的 monoline 是 iOS 17 才有的）。

1. 写出笔迹：`python3 tools/pencilkit/specs.py > specs.json`。
2. 编译 `main.swift` 成一个模拟器应用，装进模拟器打开，`SPECS` 指向 `specs.json`，`OUT` 指向放图的文件夹。
   它给每条笔迹存一张 PNG。
3. 在仓库根目录起一个静态服务（`python3 -m http.server`），用 Chromium 打开
   `compare.html?specs=…&apple=…&ours=新的=…,以前=…&show=正则`，截图。参数的意思写在 `compare.html` 开头。

怎么看：

- 每行是一条笔迹，第一列是苹果的。看转角、折返、交叉、点一下，还有荧光笔压在黑字上。
- 有意不一样的：荧光笔的边缘没有苹果那样虚、不随方向变浓；马克笔不随压感变细；钢笔的压感曲线用自己的。

真手写的笔迹用 `tools/ink_check.py` 查。
