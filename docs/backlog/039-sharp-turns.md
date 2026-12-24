# 笔迹转折处的疙瘩

状态：待对齐（做法和对照图已有，等用户同意改笔迹的样子）　　优先：1　　来源：用户 2026-12-24

## 用户原话

- 有时候压感有问题，笔写出来的字迹会出现「毛刺」，你可以研究一下

## 为什么

查了用户 iPad 上录下的 228 笔，毛刺有两个来源：

1. 一笔快写完时突然变粗：力度更新只改了一个点。已在 `claude/pressure-burrs` 修，见 `docs/ipad-shell.zh-CN.md` 7.2 节。
2. 笔往回折的地方，圆笔尖旁边缺一块，看上去像一个疙瘩。228 笔里有 106 笔，某处缺的墨超过半径的三成。这里说的是第 2 个。

原因在 perfect-freehand 的 `getStrokeOutlinePoints`：两侧往外撑的方向是前后两段方向按点积插值出来的，没有归一，
转弯越急撑得越短；超过 90° 时在那个点画一个圆，下一个点又接着缩短，圆就突出来。

## 要做什么

- 不改第三方库。`stroke.js` 的 `strokeOutline` 在 `getStrokePoints` 和 `getStrokeOutlinePoints` 之间加一步 `roundTurns`：
  转角大的点原地重复几次，方向每次转不超过 20°，每一次都按完整的半径撑开。
- `OUTLINE_SMOOTHING` 从 0.5 改成 0.25，转角外侧的圆不会被抽掉太多点。
- `whiteboard/freehand.py`、`inkpdf.py` 同样改，导出和屏幕保持一致。

```js
const TURN_STEP = Math.PI / 9;
function roundTurns(points) {
  const out = [];
  for (let i = 0; i < points.length; i++) {
    const p = points[i];
    out.push(p);
    if (i === 0 || i + 1 >= points.length) continue;
    const [ax, ay] = p.vector, [bx, by] = points[i + 1].vector;
    const angle = Math.atan2(ax * by - ay * bx, ax * bx + ay * by);
    const steps = Math.ceil(Math.abs(angle) / TURN_STEP);
    for (let k = 1; k < steps; k++) {
      const t = (angle * k) / steps, c = Math.cos(t), n = Math.sin(t);
      out.push({ ...p, vector: [ax * c - ay * n, ax * n + ay * c], distance: 0 });
    }
    if (steps > 1) out.push({ ...p, vector: [bx, by], distance: 0 });
  }
  return out;
}
```

原型在同样 228 笔上的结果：

| | 缺墨超过半径三成的笔 | 每笔轮廓点 | 每笔耗时 |
| --- | --- | --- | --- |
| 现在 | 106 | 106 | 32 微秒 |
| 只加 `roundTurns` | 53 | 98 | 36 微秒 |
| 再把间距减半 | 3 | 112 | 35 微秒 |

## 要用户定的

以前写好的字打开后也会按新的画法显示，转折处比现在圆、略饱满。轮廓标准样例（`tests/fixtures/outlines/make.py` 开头）
规定要用户同意才能改。笔画数据不变。

## 验收：黑盒测试

- 折返的一笔画出来，转折处每个方向的墨都到笔尖的半径，没有缺口，也没有破洞（钢笔、马克笔、荧光笔，粗细各一）。
- 屏幕和导出的 PDF 一致。
- 荧光笔转折处不出现更深的色块。
- 在测试 Mac 的 iPad 模拟器里连续写，每帧耗时不变差。

## 不做

- 不改已经保存的笔画数据；1.3.2 及以前写下的第 1 种毛刺留在数据里，打开时照原样显示。
