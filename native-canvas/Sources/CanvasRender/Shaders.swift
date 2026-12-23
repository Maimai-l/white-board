/// 着色器源码，启动时编译。不做成 .metal 文件：Xcode 26 要另外下载 Metal 工具链，命令行工具里也没有编译器；
/// 这样写，App、模拟器、Mac 上的测试跑的是同一份。
///
/// 只用 Apple 第 2 代显卡（A8，iPadOS 15 支持的最老机型）就有的功能，也不在着色器里读正在画的颜色
/// （programmable blending）：模拟器不支持，测试就测不到真机上走的那条路。
let shaderSource = """
#include <metal_stdlib>
using namespace metal;

// ---------------------------------------------------------------- 笔迹：先累加覆盖率

struct Edge { float2 from; float2 control; float2 to; float right; float straight; };
struct StrokeArgs { float2 shift; float scale; float segments; float2 size; float2 pad; float4 channel; };
struct EdgeOut {
  float4 position [[position]];
  float2 a [[flat]];
  float2 b [[flat]];
  float4 channel [[flat]];
};

static float4 clip(float2 pixel, float2 size) {
  return float4(pixel.x / size.x * 2 - 1, 1 - pixel.y / size.y * 2, 0, 1);
}

constant float2 corners[6] = { {0, 0}, {1, 0}, {0, 1}, {1, 0}, {1, 1}, {0, 1} };

static float2 on(device const Edge &e, float t) {
  return mix(mix(e.from, e.control, t), mix(e.control, e.to, t), t);
}

// 一个实例是一段曲线，分成 segments 段直线，每段一个长方形：从这一段往右，到所在小块的最右边
vertex EdgeOut edgeVertex(uint vertexIndex [[vertex_id]], uint index [[instance_id]],
                          device const Edge *edges [[buffer(0)]], constant StrokeArgs &s [[buffer(1)]]) {
  device const Edge &e = edges[index];
  float segment = float(vertexIndex / 6);
  float2 a = segment == 0 ? e.from : on(e, segment / s.segments);
  float2 b = segment + 1 >= s.segments ? e.to : on(e, (segment + 1) / s.segments);
  if (e.straight > 0) { a = segment == 0 ? e.from : e.to; b = e.to; }
  a = a * s.scale + s.shift;
  b = b * s.scale + s.shift;
  float2 low = floor(min(a, b));
  float2 high = float2(ceil(e.right * s.scale + s.shift.x), ceil(max(a.y, b.y)));
  EdgeOut out;
  out.position = clip(mix(low, high, corners[vertexIndex % 6]), s.size);
  out.a = a;
  out.b = b;
  out.channel = s.channel;
  return out;
}

// x 从 xa 走到 xb 时，clamp(x, 0, 1) 的积分
static float area(float x) { return x <= 0 ? 0 : x >= 1 ? x - 0.5 : x * x * 0.5; }

// 这一段边在这个像素里、它右边占多大面积，向下走是正、向上走是负。整条闭合路径加起来就是覆盖率
fragment float4 edgeFragment(EdgeOut in [[stage_in]]) {
  float2 corner = in.position.xy - 0.5;
  float2 a = in.a - corner, b = in.b - corner;
  float way = 1;
  if (a.y > b.y) { float2 t = a; a = b; b = t; way = -1; }
  float top = clamp(a.y, 0.0, 1.0), bottom = clamp(b.y, 0.0, 1.0);
  float height = bottom - top;
  if (height <= 0) return float4(0);
  float slope = (b.x - a.x) / (b.y - a.y);
  float xa = a.x + (top - a.y) * slope, xb = a.x + (bottom - a.y) * slope;
  float left = abs(xb - xa) < 1e-3 ? clamp((xa + xb) * 0.5, 0.0, 1.0) : (area(xb) - area(xa)) / (xb - xa);
  return in.channel * (way * height * (1 - left));
}

// ---------------------------------------------------------------- 笔迹：再按覆盖率上色

struct QuadArgs { float4 box; float4 from; float2 size; float2 origin; float4 color; float4 channel; };
struct QuadOut { float4 position [[position]]; float2 uv; };

// box 是目标里的像素范围 (x0, y0, x1, y1)，from 是图片里对应的范围 (0 到 1)
vertex QuadOut quadVertex(uint vertexIndex [[vertex_id]], constant QuadArgs &q [[buffer(0)]]) {
  float2 at = corners[vertexIndex];
  QuadOut out;
  out.position = clip(mix(q.box.xy, q.box.zw, at), q.size);
  out.uv = mix(q.from.xy, q.from.zw, at);
  return out;
}

// 覆盖率超过 1 是自己叠着自己，按 1 算（nonzero），荧光笔叠着的地方不会更深
fragment float4 coverFragment(QuadOut in [[stage_in]], constant QuadArgs &q [[buffer(0)]],
                              texture2d<float, access::read> coverage [[texture(0)]]) {
  float sum = dot(coverage.read(uint2(in.position.xy - q.origin)), q.channel);
  return q.color * min(abs(sum), 1.0);
}

// ---------------------------------------------------------------- 底色、页、图片、格线

fragment float4 fillFragment(QuadOut in [[stage_in]], constant QuadArgs &q [[buffer(0)]]) { return q.color; }

fragment float4 imageFragment(QuadOut in [[stage_in]], texture2d<float> image [[texture(0)]],
                              sampler how [[sampler(0)]]) {
  return image.sample(how, in.uv);
}

// 格线：origin 是世界原点（pt），channel 是 (格距 pt, 线宽 pt, 每 pt 几个像素)
fragment float4 gridFragment(QuadOut in [[stage_in]], constant QuadArgs &q [[buffer(0)]]) {
  float2 at = in.position.xy / q.channel.z;
  float2 line = round(round((at - q.origin) / q.channel.x) * q.channel.x + q.origin) + 0.5;
  float2 near = clamp((q.channel.y * 0.5 - abs(at - line)) * q.channel.z + 0.5, 0.0, 1.0);
  return q.color * max(near.x, near.y);
}

// 纸的投影：box 比纸大一圈，from 是像素范围，channel 是纸的范围，origin.x 是模糊半径
fragment float4 shadowFragment(QuadOut in [[stage_in]], constant QuadArgs &q [[buffer(0)]]) {
  float2 off = max(max(q.channel.xy - in.position.xy, in.position.xy - q.channel.zw), 0.0);
  float fade = 1 - smoothstep(0.0, q.origin.x, length(off));
  return q.color * fade * 0.5;
}
"""
