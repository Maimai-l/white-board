# 同步内核原型

`docs/backlog/032-independent-apps.md` 的「先做两个原型」里的第一个：用 Rust 写一份白板的内容、合并规则和存盘，
Mac 和 iPad 用同一份。这里只回答「做不做得到、怎么做」，还没有接进应用，`make` 和 CI 都不编译它。

## 结论

| 问题 | 答案 |
| --- | --- |
| 032 的合并规则做得到吗 | 都做得到，`tests/rules.rs` 每条一个测试 |
| 三条不变的规则 | 随机测试 2 万轮（139 万步，3 到 5 台设备），两个库各跑一遍，都通过；写的过程中它抓出 6 个错，步骤留在 `kept` 里 |
| 笔迹放进合并库吗 | **不放**，用自己的集合。放进去存盘大 2.5 到 2.9 倍，挪过几次之后大十几倍，而且做不到「先看谁见过谁，再比时间」 |
| 文字用 Loro 吗 | **建议换成 yrs**。规则两个库都做得到，但 Loro 带进来一个 MPL-2.0 的依赖，不合许可证的要求 |
| Python、Swift 调得起来吗 | 都可以。Python 跑通 `tests/contract` 里同步内核的 80 条，包括标着「现在的实现还没做到」的；Swift 示例在 Linux 上跑通，Mac 和 iPad 上还没有编译过 |
| `.wbz` | 导入再导出，每一笔的字节都一样；`tests/fixtures/compat/` 的 4 个文件，现在的应用读到的内容前后一样 |

## 怎么合

- **每个字段一个章。** 章是「时间 + 哪台」，时间总比这台见过的都晚，所以先看谁见过谁，互相没见过才比时钟。
  位置、大小、字号、颜色、粗体、文字各合各的。
- **文字框的位置和大小分开**：打字会让框变高，另一台同时在挪它，两样都要留。
- **删除只记「删的人见过哪些改动」。** 有一次改动他没见过，就留下。整块白板同样。
- **擦掉的部分认准是照哪次的位置擦的。** 笔迹被别人挪走之后，照旧位置擦的不能套上去，否则会擦掉没人擦过的墨。
- **换行位置认准是照什么字、多宽排的。** 合并后对不上就不给，由页面重排。
- **设备之间送的是「动过的东西现在的整份样子」**，不是一步一步的操作。所以乱序、重复、中间缺一段都不用特别处理，
  也不用排队等前面的。存盘的文件就是「从头到现在的全部改动」，同一种格式。
- 网页还是收发原来的操作，合并别人的改动之后也换成原来的操作发给它，页面不用改。网页说明它改之前看到的是什么
  （契约里的 `before`）时，只算它真的改了的字段和字。

## 量出来的数

Linux 容器，4 核，别的进程也在跑；每项量三遍，取最快那遍的中位数。笔迹是模仿手写随机生成的，每笔 8 到 88 个点。
绝对值不能当成 iPad 上的，三列之间可以比。

5000 笔（点本身 0.73 MB，现在的 `.wbz` 0.76 MB）和 5 万笔（7.33 MB、7.64 MB）：

| | 自己的集合 | Loro，一笔一个 Map | Loro，一笔一段字节 |
| --- | ---: | ---: | ---: |
| **5000 笔** 存盘 MB | 0.70 | 2.00 | 1.72 |
| 存盘 ms | 33 | 0.5 | 0.4 |
| 读文件，取出每一笔的点 ms | 8 | 24 | 5 |
| 内存 MB | 2.7 | 4.1 | 3.0 |
| 画一笔 µs | 10 | 8 | 4 |
| 找出对方缺的一笔 µs | 45 | 3 | 3 |
| 合进别人的一笔 µs | 19 | 9 | 5 |
| 全部挪 10 次后，存盘 MB | 0.73 | 9.73 | 10.2 |
| 再读文件 ms | 9 | 46 | 20 |
| **5 万笔** 存盘 MB | 6.99 | 20.3 | 17.4 |
| 存盘 ms | 381 | 17 | 13 |
| 读文件，取出每一笔的点 ms | 148 | 548 | 116 |
| 内存 MB | 26 | 29 | 18 |
| 画一笔 µs | 14 | 13 | 5 |
| 找出对方缺的一笔 µs | 965 | 6 | 4 |
| 合进别人的一笔 µs | 32 | 13 | 7 |
| 全部挪 10 次后，存盘 MB | 7.02 | 97.4 | 102 |
| 再读文件 ms | 188 | 814 | 293 |

- 一笔的处理时间三种放法都远小于一帧，不是选择的依据。
- Loro 可以丢掉历史存一份小的（5000 笔 1.08 或 0.88 MB，仍比自己的大），但丢掉之后，更早离线的设备带着改动回来就合不进去。
- Loro 的 Map 是同一个键「改的次数多的赢」，不看时间：离线时来回挪了十次的旧改动，会盖掉别人刚挪的一次。
- 自己的集合慢的两处都能改：存盘是整块重写（在别的线程里压缩，写的时候不挡操作），「找缺的」是从头扫一遍。
  接进应用前要加日志文件（只追加新改动）和按时间排的索引。

文字框，一个字一个字打出来的：

| 几个字 | 库 | 存下来 字节 | 打一个字 µs | 两台都改了，合一次 µs |
| ---: | --- | ---: | ---: | ---: |
| 100 | Loro | 910 | 16 | 156 |
| | yrs | 968 | 5 | 36 |
| 1000 | Loro | 2813 | 37 | 229 |
| | yrs | 2883 | 15 | 73 |
| 5000 | Loro | 19713 | 67 | 291 |
| | yrs | 20347 | 137 | 557 |

## 用不用 Loro

| | Loro 1.21.2 | yrs 0.28.2 |
| --- | --- | --- |
| 这里的全部测试 | 通过 | 通过 |
| 整个内核的依赖 | 108 个包 | 40 个包 |
| 许可证 | 自己是 MIT，带进来 `imbl`、`imbl-sized-chunks`（**MPL-2.0**）和 `xxhash-rust`（BSL-1.0） | 都可以选 MIT 或 Apache |
| 编译出来的动态库（Linux，去掉符号） | 6.3 MB | 1.9 MB |

MPL-2.0 不要求公开自己的代码，不改 `imbl`、在应用里写明许可证和源码在哪里就能用。但这次定的是只用 MIT、Apache、BSD，
而且内核没有用到 Loro 比 yrs 多出来的功能（完整历史、时间旅行），所以建议换成 yrs。

用库的代码只有 `src/words/loro.rs`、`src/words/yrs.rs` 两个小文件，编译时选一个。两个库存下来的字节互相读不了，
**要在第一次给用户用之前定下来**。默认现在还是 Loro（交代的就是它），换过去是改 `Cargo.toml` 的一行。

两台在同一处倒着打字（一直往前面插）各试了 200 次，两个库都没有把两边的字交错开。

UniFFI 也是 MPL-2.0，所以绑定用手写的 C 接口：18 个函数，进出都是 JSON 文字或字节。

## 怎么跑

要 Rust 1.89 以上。命令都在 `kernel/` 里运行；编译多次时把 `CARGO_TARGET_DIR` 指到仓库外面更省事。

```bash
cargo test                                            # 全部测试，随机的跑 1000 轮，一分钟以内
cargo test --no-default-features --features yrs       # 换成 yrs
WB_KERNEL_ROUNDS=20000 cargo test --test random       # 大批；WB_KERNEL_FIRST 换起始的号，WB_KERNEL_THREADS 几个线程
WB_KERNEL_SEED=649 cargo test --test random           # 只跑那一轮
python tests/mutations.py                             # 故意改坏 14 处，每一处都要有测试失败
cargo run --release --example ink_bench               # 上面的表
cargo run --release --example text_bench
```

失败时会打印缩到最短的步骤，抄进 `tests/random.rs` 的 `kept` 就是一条固定的测试。

Python（仓库根目录）：

```bash
(cd kernel && cargo build --release)
PYTHONPATH=kernel/python:packages/inksync python -m pytest kernel/python
WB_CONTRACT_ADAPTER=adapter_kernel PYTHONPATH=kernel/python \
    python -m pytest tests/contract/test_kernel_contract.py tests/contract/test_text_contract.py --runxfail
```

库不在 `kernel/target/release/` 时用 `WB_KERNEL_LIB` 指过去。

Swift，Linux 上（只证明接口和示例是对的）：

```bash
cd kernel/swift
swift build -Xlinker -L<库的目录> -Xlinker -rpath -Xlinker <库的目录>
.build/debug/Demo ../../tests/fixtures/compat/data/boards/compatboard01.wbz
```

### 要在 Mac 和 iPad 上做的

Linux 上三个目标（`aarch64-apple-darwin`、`aarch64-apple-ios`、`aarch64-apple-ios-sim`）的 `cargo check` 都过了，
yrs 版的 iOS 静态库也编译出来了，但没有链接、没有运行过。

1. 有 Xcode 和 rustup 的 Mac：运行 `kernel/swift/xcframework.sh`，做出 Mac、iPad、模拟器各一份的 `kernel/swift/build/WhiteboardKernel.xcframework`。
2. 同一台 Mac，`cd kernel/swift && swift run Demo ../../tests/fixtures/compat/data/boards/compatboard01.wbz`，最后一行要是「全部通过」。
3. 同一台 Mac，`xcodebuild -scheme WhiteboardKernel -destination 'generic/platform=iOS' build`，证明 iPad 版链接得上。
4. 同一台 Mac，跑上面 Python 的两条，再跑 `cargo run --release --example ink_bench`，记下数字。
5. iPad 真机：把这个包加进一个空的 App，在 `Kernel(directory:)` 用应用自己的目录，照 `Sources/Demo/main.swift` 走一遍；
   再看 5 万笔的一块打开要多久、占多少内存。

## 没解决的

接进应用之前必须解决：

- **存盘是整块重写。** 5 万笔一次 0.4 秒、7 MB。要加只追加的日志。
- **删掉的内容一直留着**，撤销和还没回来的设备要用它。要等配过对的设备都确认收到了才能清，得先有设备名单。
- **附件、页面图片、索引、备份都没有做**：存储那条接缝（`open_storage`）没有实现，应用检查数据的钩子也没有接。
- **`layers`（加的页、插入的页）是整个一个字段**：两台离线时各加一页，只留下一台的。要改成一页一页地合。
- **合并后的字可能超过 20000 个**，现在的应用会拒绝这样的文件。

要定规则或者留意的：

- 一台设备的钟快了很多时，互相没见过的改动总是它赢，直到别人见过它的改动为止。
- 两台离线时各画的一笔层叠序号会相同，内核按编号排。现在的页面按收到的先后排，几台会不一样，接入时页面要跟着改。
- 整块替换、层叠顺序变了的合并要网页重取整块（事件 `reset`）。
- 每次打开白板库换一个号，每块白板上记着的号会越来越多，一次多十几个字节。
- 网页发来的整笔没有带 `before` 时，仍会盖掉它没见过的改动：网页要么带上，要么像原生界面那样只发改了哪几个字（`splice`）。

现在的应用里顺带发现的一个问题：文字里有表情时，结尾的粗体会丢。`packages/inksync/inksync/models.py` 的 `_offsets`
拿 UTF-16 的位置和 Python 的字数比，「好的😀」的 `[2, 4]` 会被当成越界，整个粗体不要了。
