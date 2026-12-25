# 公开的真人笔画

给 `tests/js/shape-real.test.mjs` 用。都来自公开的数据集，没有白板用户的笔迹。

| `from` | 来源 | 许可证 |
| --- | --- | --- |
| `qd` | [Quick, Draw! Dataset](https://github.com/googlecreativelab/quickdraw-dataset)，Google | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| `didi` | [Didi dataset](https://github.com/google-research/google-research/tree/master/didi_dataset)，P. Gervais、T. Deselaers、E. Aksan、O. Hilliges，2020，Google | CC BY 4.0 |
| `uji` | [UJI Pen Characters (Version 2)](https://doi.org/10.24432/C5FG8S)，F. Prat、M. J. Castro、D. Llorens、A. Marzal、J. M. Vilar，2008 | CC BY 4.0 |

这里的是改过的子集：只取一部分，缩放到长边 255，坐标取整，隔 16 毫秒以上留一个点。

- **`tune.jsonl.gz`** 调门槛用，**`check.jsonl.gz`** 只用来验收。两份没有重叠：`qd` 各取原始文件的前一半和后一半，`uji` 按作者分
  （原来的 trn 和 tst），`didi` 是原来的 train 和 test。
- 抽法固定，不挑：每一类按原来的顺序排好，等间隔取这么多笔（每份）。
  - `qd`：只有一笔、`recognized` 为真的，circle、square、triangle、squiggle 各 40，line 30，zigzag、star 各 25。
  - `didi`：按图里的标注把笔画对到图形上，一笔画完的 box、oval、diamond、parallelogram 各 40；从连线这一头画到那一头的
    单独一笔叫 `arrow1`，60 笔，里面有没画头的、涂实的头、从尖起笔的；`text` 是框里的字，150 笔。
  - `uji`：每一笔都算，等间隔取 500 笔。原始数据没有时间，按 10 毫秒一个点算。
- 一行一笔：`kind` 是画的什么，`text` 是写的字，`high` 是写成小写字母约 30 像素高时这一笔的长边，`id` 是原来的编号或者作者，
  `d` 从 (0, 0) 起，每个点三个数：横、竖、毫秒，都是和上一个点的差。

看里面的内容：`zcat tests/fixtures/strokes/tune.jsonl.gz | head`。$1 手势日志没有写明数据的许可证，不放进来。
