// 形状识别：一笔（[[x,y],…]，屏幕像素）认成 线 / 椭圆 / 矩形 / 三角形 / 箭头，认不出返回 null
const H = Math.hypot, PI = Math.PI;
function resample(p, n) {
  let len = 0; const d = [0];
  for (let i = 1; i < p.length; i++) d.push(len += H(p[i][0] - p[i-1][0], p[i][1] - p[i-1][1]));
  const out = []; let j = 0;
  for (let k = 0; k < n; k++) {
    const t = len * k / (n - 1);
    while (j < p.length - 2 && d[j+1] < t) j++;
    const s = d[j+1] - d[j], f = s ? Math.min(1, (t - d[j]) / s) : 0;
    out.push([p[j][0] + (p[j+1][0] - p[j][0]) * f, p[j][1] + (p[j+1][1] - p[j][1]) * f]);
  }
  return { pts: out, len };
}
const toSeg = (q, a, b) => { const dx = b[0]-a[0], dy = b[1]-a[1], l = dx*dx + dy*dy, t = l ? Math.max(0, Math.min(1, ((q[0]-a[0])*dx + (q[1]-a[1])*dy) / l)) : 0; return H(q[0]-a[0]-t*dx, q[1]-a[1]-t*dy); };
const area = (c) => { let s = 0; c.forEach((a, i) => { const b = c[(i+1) % c.length]; s += a[0]*b[1] - b[0]*a[1]; }); return Math.abs(s) / 2; };
// 笔迹到图形边的距离，加上图形边到笔迹的距离（少画一条边也要扣分）；都除以图形大小
function fit(p, poly, size) {
  let s = 0, m = 0;
  for (const q of p) { let d = 1e9; for (let i = 0; i < poly.length; i++) d = Math.min(d, toSeg(q, poly[i], poly[(i+1) % poly.length])); s += d; m = Math.max(m, d); }
  const back = resample([...poly, poly[0]], 48).pts; let g = 0;
  for (const q of back) { let d = 1e9; for (let i = 1; i < p.length; i++) d = Math.min(d, toSeg(q, p[i-1], p[i])); g = Math.max(g, d); }
  return { mean: s / p.length / size, max: m / size, gap: g / size };
}
function hull(p) {
  const s = [...p].sort((a, b) => a[0]-b[0] || a[1]-b[1]), c = (o, a, b) => (a[0]-o[0])*(b[1]-o[1]) - (a[1]-o[1])*(b[0]-o[0]), h = [];
  for (const run of [s, [...s].reverse()]) { const k = h.length; for (const q of run) { while (h.length >= k + 2 && c(h[h.length-2], h[h.length-1], q) <= 0) h.pop(); h.push(q); } h.pop(); }
  return h;
}
function ellipseOf(p) {
  // 按弧长均匀的点求中心和主轴，再用极坐标半径最小二乘修一次
  const h = hull(p); let A = 0, cx = 0, cy = 0;
  h.forEach((a, i) => { const b = h[(i+1) % h.length], k = a[0]*b[1] - b[0]*a[1]; A += k; cx += (a[0]+b[0])*k; cy += (a[1]+b[1])*k; }); cx /= 3*A; cy /= 3*A;
  let xx = 0, yy = 0, xy = 0;
  h.forEach((a0, i) => { const b0 = h[(i+1) % h.length], a = [a0[0]-cx, a0[1]-cy], b = [b0[0]-cx, b0[1]-cy], k = a[0]*b[1] - b[0]*a[1]; xx += k*(a[0]*a[0]+a[0]*b[0]+b[0]*b[0])/12; yy += k*(a[1]*a[1]+a[1]*b[1]+b[1]*b[1])/12; xy += k*(a[0]*b[1]+2*a[0]*a[1]+2*b[0]*b[1]+b[0]*a[1])/24; });
  A /= 2; const m = (xx+yy)/2/A, d = H((xx-yy)/2, xy)/Math.abs(A);
  return { x: cx, y: cy, a: 2*Math.sqrt(m+d), b: 2*Math.sqrt(Math.max(1e-6, m-d)), r: Math.atan2(2*xy, xx-yy)/2 };
}
const ellipsePts = (e, n = 72) => Array.from({ length: n }, (_, i) => { const t = i/n*2*PI, x = e.a*Math.cos(t), y = e.b*Math.sin(t); return [e.x + x*Math.cos(e.r) - y*Math.sin(e.r), e.y + x*Math.sin(e.r) + y*Math.cos(e.r)]; });
function rectOf(p) {
  let best = null;
  for (let k = 0; k < 90; k += 1) { const r = k*PI/180, c = Math.cos(r), s = Math.sin(r), u = p.map(q => q[0]*c + q[1]*s).sort((a, b) => a-b), v = p.map(q => -q[0]*s + q[1]*c).sort((a, b) => a-b), n = p.length-1;
    const w = u[n]-u[0], h = v[n]-v[0]; if (!best || w*h < best.k) best = { k: w*h, r, w, h, u: (u[0]+u[n])/2, v: (v[0]+v[n])/2 }; }
  // 最外面的点总是偏出去一点，按每条边附近的点往里收
  const c = Math.cos(best.r), s = Math.sin(best.r), U = p.map(q => q[0]*c+q[1]*s), V = p.map(q => -q[0]*s+q[1]*c), side = (a, at, tol) => { const z = a.filter(x => Math.abs(x-at) < tol); return z.length ? z.reduce((x, y) => x+y)/z.length : at; };
  const t = Math.min(best.w, best.h)*.12, u0 = side(U, best.u-best.w/2, t), u1 = side(U, best.u+best.w/2, t), v0 = side(V, best.v-best.h/2, t), v1 = side(V, best.v+best.h/2, t), mu = (u0+u1)/2, mv = (v0+v1)/2;
  return { x: mu*c-mv*s, y: mu*s+mv*c, w: u1-u0, h: v1-v0, r: best.r };
}
const rectPts = (q) => [[-1,-1],[1,-1],[1,1],[-1,1]].map(([i, j]) => { const x = i*q.w/2, y = j*q.h/2; return [q.x + x*Math.cos(q.r) - y*Math.sin(q.r), q.y + x*Math.sin(q.r) + y*Math.cos(q.r)]; });
function triOf(p) {
  const h = hull(p), n = h.length; let b = null, k = 0;
  for (let i = 0; i < n; i++) for (let j = i+1; j < n; j++) for (let l = j+1; l < n; l++) { const a = area([h[i], h[j], h[l]]); if (a > k) { k = a; b = [h[i], h[j], h[l]]; } }
  return b;
}
function quadOf(p) {
  // 面积最大的内接四边形：先定对角线，再在两侧各取最远的点
  const h = hull(p), n = h.length; let b = null, k = 0;
  for (let i = 0; i < n; i++) for (let j = i+2; j < n; j++) { let u = 0, v = 0, U = null, V = null; const dx = h[j][0]-h[i][0], dy = h[j][1]-h[i][1];
    for (const q of h) { const s = dx*(q[1]-h[i][1]) - dy*(q[0]-h[i][0]); if (s > u) { u = s; U = q; } if (s < v) { v = s; V = q; } }
    if (U && V && u-v > k) { k = u-v; b = [h[i], V, h[j], U]; } }
  return b;
}
// 四个角都要像角：接近平角的那个其实在一条边上，是三角形
const corners = (q) => q.every((b, i) => { const a = q[(i+3)%4], c = q[(i+1)%4], x = Math.abs(Math.atan2(a[1]-b[1], a[0]-b[0]) - Math.atan2(c[1]-b[1], c[0]-b[0])), g = Math.min(x, 2*PI-x); return g > PI/9 && g < PI*.83; });
function arrowOf(p, len) {
  // 一笔箭头：杆子、尖、折回去画倒钩。尖一般是离起点最远的地方；倒钩往回带时会冲过尖，那就看每个急转弯
  const o = p[0], D = p.map(q => H(q[0]-o[0], q[1]-o[1])), top = Math.max(...D); let t = D.findIndex(d => d > top*.96); while (t < p.length-1 && D[t+1] >= D[t]) t++; // 画完又回到尖上的，算第一次到
  const first = arrowAt(p, t, 0); if (first) return first;
  for (let i = 6; i < p.length-5; i++) { if (D[i] < top*.7) continue; const a = p[i-3], b = p[i], c = p[i+3], x = [b[0]-a[0], b[1]-a[1]], y = [c[0]-b[0], c[1]-b[1]];
    if ((x[0]*y[0]+x[1]*y[1]) < -.2*H(...x)*H(...y)) { let k = i; while (k < p.length-6 && k < i+4 && D[k+1] > D[k]) k++; const w = arrowAt(p, k, .3); if (w) return w; } }
  return null;
}
function arrowAt(p, t, over) {
  const o = p[0];
  const e = p[t], L = H(e[0]-o[0], e[1]-o[1]); if (t < 6 || t > p.length-5) return null;
  const ux = (e[0]-o[0])/L, uy = (e[1]-o[1])/L, side = (q) => (q[0]-e[0])*uy - (q[1]-e[1])*ux, along = (q) => (e[0]-q[0])*ux + (e[1]-q[1])*uy;
  // 杆子差不多直就行；靠近尖的 40% 不看，有人先画一侧倒钩再过尖
  for (let i = 0; i < t; i++) if (along(p[i]) > L*.4 && Math.abs(side(p[i])) > L*.15) return null;
  // 尖以后要折回来，折得不远也不太近
  let l = 0, r = 0, far = 0, hl = 0, outs = 0, away = false, tan = 0; const bit = Math.max(L*.06, 8);
  for (let i = t; i < p.length; i++) {
    const a = along(p[i]), s = side(p[i]), d = H(a, s); far = Math.max(far, a); l = Math.min(l, s); r = Math.max(r, s); if (i > t) hl += H(p[i][0]-p[i-1][0], p[i][1]-p[i-1][1]);
    if (!away && d > bit) { away = true; outs++; } else if (away && d < bit*.6) away = false;
    if (d > bit) tan = Math.max(tan, Math.abs(s)/Math.max(a, 1e-6));
  }
  for (let i = Math.floor(t*.5); i < t; i++) if (along(p[i]) < L*.55) { l = Math.min(l, side(p[i])); r = Math.max(r, side(p[i])); }
  if (over && p.slice(t).some(q => along(q) < -L*over)) return null;
  if (far < bit || far > L*.55 || Math.max(-l, r) > L*.5 || hl > L*1.8 || outs > 3) return null;
  const both = -l > L*.05 && r > L*.05, twice = outs >= 2, one = far > 14 && tan > .25 && tan < 3.5 && hl < L*1.2; // 两侧都有、折了两次、只有一侧但张开了，都算
  // 第一撇要直着出去：字母 b、p 的肚子是弯的
  { const D = (q) => H(q[0]-e[0], q[1]-e[1]); let m = t, k = 0; for (let i = t; i < p.length && D(p[i]) > D(p[m]) - bit*.4; i++) if (D(p[i]) > D(p[m])) m = i;
    for (let i = t+1; i < m; i++) k = Math.max(k, toSeg(p[i], e, p[m])); if (k > Math.max(D(p[m])*.15, 3)) return null; }
  if (!both && !twice) {
    if (!one) return null;
    let m = t, k = 0; for (let i = t; i < p.length; i++) if (H(p[i][0]-e[0], p[i][1]-e[1]) > H(p[m][0]-e[0], p[m][1]-e[1])) m = i;
    for (let i = t+1; i <= m; i++) k = Math.max(k, toSeg(p[i], e, p[m])); if (k > H(p[m][0]-e[0], p[m][1]-e[1])*.12) return null;
    for (let i = m+1; i < p.length; i++) if (toSeg(p[i], e, p[m]) > L*.05) return null; // 回来也要沿原路
  }
  return { a: o, b: e, head: headOf(L, H(far, Math.max(-l, r))) };
}
const headOf = (L, h) => Math.max(14, Math.min(L*.4, 60, h));
/** 先画的一条线（shaft: {a, b}）加上后画的头（一个 V，或者一撇），合成箭头；不像就返回 null */
export function joinArrow(shaft, raw) {
  if (raw.length < 3) return null; raw = thin(raw); const L = H(shaft.b[0]-shaft.a[0], shaft.b[1]-shaft.a[1]), { pts: p, len } = resample(raw, 48); if (L < 40 || len < 10 || len > L*1.3) return null;
  const near = Math.max(24, L*.2), a = p[0], z = p[47], c = H(z[0]-a[0], z[1]-a[1]);
  let v = 0, far = -1; p.forEach((q, i) => { const d = toSeg(q, a, z); if (d > far) { far = d; v = i; } }); if (far < len*.12) v = -1; // 没有折，是一撇
  for (const [from, tip] of [[shaft.a, shaft.b], [shaft.b, shaft.a]]) {
    const r = Math.atan2(tip[1]-from[1], tip[0]-from[0]), open = (q, o) => { const g = Math.abs(Math.atan2(q[1]-o[1], q[0]-o[0]) - r + PI) % (2*PI); return Math.min(g, 2*PI-g); }; // 和杆子折回方向的夹角
    const ok = (g) => g > PI/18 && g < PI*.42, end = (q) => H(q[0]-tip[0], q[1]-tip[1]) < near;
    // 头画成一个小三角：首尾接上，尖朝外
    if (c < len*.25 && len < L*1.2) { const T = triOf(p), s = T && H(Math.max(...p.map(q => q[0]))-Math.min(...p.map(q => q[0])), Math.max(...p.map(q => q[1]))-Math.min(...p.map(q => q[1])));
      if (T && fit(p, T, s).mean < .06) { const u = T.map(q => (q[0]-from[0])*Math.cos(r) + (q[1]-from[1])*Math.sin(r)), k = u.indexOf(Math.max(...u)), g = T[k], [x, y] = T.filter((_, i) => i !== k); if (H(g[0]-tip[0], g[1]-tip[1]) < near + s && ok(open(x, g)) && ok(open(y, g))) return snap({ type: 'arrow', vee: 1, a: from, b: Math.abs((g[0]-from[0])*Math.sin(r)-(g[1]-from[1])*Math.cos(r)) < near ? g : tip, head: headOf(L, s) }); } }
    if (v > 4 && v < 43 && end(p[v]) && ok(open(a, p[v])) && ok(open(z, p[v]))) return snap({ type: 'arrow', vee: 1, a: from, b: tip, head: headOf(L, len/2) });
    if (v < 0 && c > len*.85 && len < L*.5) { const [o, q] = [[a, z], [z, a]].sort((x, y) => H(x[0][0]-tip[0], x[0][1]-tip[1]) - H(y[0][0]-tip[0], y[0][1]-tip[1])).filter(x => end(x[0]))[0] || []; if (o && ok(open(q, o))) return snap({ type: 'arrow', a: from, b: tip, head: headOf(L, len) }); }
  }
  return null;
}
/** 没有停住、也没变直的一笔够不够直，能不能当箭头的杆 */
export function shaftOf(raw) { const s = raw.length > 2 && recognize(raw); return s && s.type === 'line' ? { a: raw[0], b: raw[raw.length-1] } : null; }
// 太密的点只是手抖，先隔开；最后一点留着
const thin = (raw) => { let z = null; const o = raw.filter(q => { if (z && H(q[0]-z[0], q[1]-z[1]) < 2) return false; z = q; return true; }); o.push(raw[raw.length-1]); return o; };
// 故意画的波浪：在连线两侧来回好几次。起伏明显的 3 次就算，起伏小的要 5 次；手抖也会来回，但又小又少
function wavy(p, a, b, chord) {
  const side = p.map(q => ((q[0]-a[0])*(b[1]-a[1]) - (q[1]-a[1])*(b[0]-a[0]))/chord);
  const turns = (swing) => { let n = 0, dir = 0, ext = 0; for (const s of side) { if (!dir) { if (Math.abs(s-ext) > swing/2) { dir = Math.sign(s-ext); ext = s; } } else if ((s-ext)*dir > 0) ext = s; else if (Math.abs(s-ext) > swing) { n++; dir = -dir; ext = s; } } return n; };
  return turns(Math.max(chord*.06, 8)) >= 3 || turns(Math.max(chord*.024, 6)) >= 5;
}
export function recognize(raw, opt = {}) {
  raw = thin(raw); if (raw.length < 3) return null;
  const { pts: p, len } = resample(raw, 96), a = p[0], b = p[95], chord = H(b[0]-a[0], b[1]-a[1]);
  const xs = p.map(q => q[0]), ys = p.map(q => q[1]), size = H(Math.max(...xs)-Math.min(...xs), Math.max(...ys)-Math.min(...ys));
  if (size < 24) return null;
  const w = size < 44 ? null : arrowOf(p, len); // 先看箭头：只画了一侧倒钩的也很像直线
  if (w && (chord > size*.12 || w.head < size*.5)) return snap({ type: 'arrow', ...w });
  // 直线：和现在的 App 同一套门槛
  if (chord >= 24 && len <= chord*1.25 && p.every(q => Math.abs((q[0]-a[0])*(b[1]-a[1]) - (q[1]-a[1])*(b[0]-a[0]))/chord <= Math.max(chord*.1, 4)) && !wavy(p, a, b, chord)) return snap({ type: 'line', a: raw[0], b: raw[raw.length-1] });
  if (size < 44) return null; // 小的多半是字母和标点
  if (chord > size*.3) return null;
  // 收笔时画过头的那一小段不算
  let c = p; for (let i = 70; i < 96; i++) if (H(p[i][0]-a[0], p[i][1]-a[1]) < size*.06) { c = p.slice(0, i+1); break; }
  if (len > size*5) return null; // 来回涂
  const cand = []; const E = ellipseOf(c), R = rectOf(c), T = triOf(c); if (!T) return null;
  cand.push({ type: 'ellipse', g: E, f: fit(c, ellipsePts(E, 48), size), k: 1 });
  if (Math.min(R.w, R.h) > size*.12) cand.push({ type: 'rect', g: R, f: fit(c, rectPts(R), size), k: 1 });
  if (area(T) > size*size*.05) cand.push({ type: 'triangle', g: T, f: fit(c, T, size), k: 1 });
  const Q = quadOf(c); if (Q && area(Q) > size*size*.08 && area(Q) > area(T)*1.3 && corners(Q)) cand.push({ type: 'quad', g: Q, f: fit(c, Q, size), k: 1.45 }); // 四个角随便放总能贴得更紧，要明显更好才算
  if (opt.debug) opt.debug(cand.map(x => [x.type, x.f.mean.toFixed(3), x.f.max.toFixed(3), x.f.gap.toFixed(3)].join(' ')), len/size);
  cand.sort((x, y) => x.f.mean*x.k - y.f.mean*y.k); let z = cand[0]; const sq = cand.find(x => x.type === 'rect'); if (z.type === 'quad' && sq && sq.f.mean < .02 && sq.f.max < .06) z = sq;
  if (z.f.mean > .035 || z.f.max > .12 || z.f.gap > .15) return null;
  if (z.type === 'ellipse') return E.b < size*.08 ? null : snap({ type: 'ellipse', ...E });
  if (z.type === 'rect') return snap({ type: 'rect', ...R });
  return snap({ type: z.type, pts: z.g });
}
// 接近正的就摆正：水平、垂直、正圆、正方形、底边水平
function snap(s) {
  const D = PI/180;
  if (s.type === 'line' || s.type === 'arrow') { const r = Math.atan2(s.b[1]-s.a[1], s.b[0]-s.a[0]), q = Math.round(r/(PI/2))*(PI/2); if (Math.abs(r-q) < 3*D) { const L = H(s.b[0]-s.a[0], s.b[1]-s.a[1]); s.b = [s.a[0]+L*Math.cos(q), s.a[1]+L*Math.sin(q)]; } }
  if (s.type === 'ellipse') { if (s.b/s.a > .85) { s.a = s.b = (s.a+s.b)/2; s.r = 0; s.even = 1; } else { const q = Math.round(s.r/(PI/2))*(PI/2); if (Math.abs(s.r-q) < 10*D) s.r = q; } }
  if (s.type === 'rect') { const q = Math.round(s.r/(PI/2))*(PI/2); if (Math.abs(s.r-q) < 8*D) s.r = q; if (Math.min(s.w, s.h)/Math.max(s.w, s.h) > .88) { s.w = s.h = (s.w+s.h)/2; s.even = 1; } }
  if (s.pts) { const n = s.pts.length, p = s.pts = s.pts.map(q => [...q]); if (n === 4) return square(s); for (let i = 0; i < 3; i++) { const a = p[i], b = p[(i+1)%3], r = Math.atan2(b[1]-a[1], b[0]-a[0]); if (Math.abs(Math.sin(r)) < Math.sin(6*D)) { const y = (a[1]+b[1])/2; p[i] = [a[0], y]; p[(i+1)%3] = [b[0], y]; break; } } }
  return s;
}
// 四边形：对边差不多平行就摆成平行四边形；对角线差不多横平竖直就摆正（菱形）
function square(s) {
  const p = s.pts, c = [0, 1].map(k => (p[0][k]+p[1][k]+p[2][k]+p[3][k])/4), size = H(p[2][0]-p[0][0], p[2][1]-p[0][1]);
  const m = H((p[0][0]+p[2][0]-p[1][0]-p[3][0])/2, (p[0][1]+p[2][1]-p[1][1]-p[3][1])/2); if (m > size*.1) return s;
  const u = [0, 1].map(k => (p[2][k]-p[0][k])/2), v = [0, 1].map(k => (p[3][k]-p[1][k])/2);
  const near = (w) => { const r = Math.atan2(w[1], w[0]), q = Math.round(r/(PI/2))*(PI/2); return Math.abs(r-q) < 8*PI/180 ? [Math.round(Math.cos(q))*H(...w), Math.round(Math.sin(q))*H(...w)] : null; };
  const U = near(u), V = near(v); let e = U && V ? [U, V] : [u, v];
  if (!(U && V)) for (const g of [1, -1]) { const w = [u[0]+g*v[0], u[1]+g*v[1]], z = near(w); if (z) { const d = [(z[0]-w[0])/2, (z[1]-w[1])/2]; e = [[e[0][0]+d[0], e[0][1]+d[1]], [e[1][0]+g*d[0], e[1][1]+g*d[1]]]; } }
  const [a, b] = e; s.pts = [[c[0]-a[0], c[1]-a[1]], [c[0]-b[0], c[1]-b[1]], [c[0]+a[0], c[1]+a[1]], [c[0]+b[0], c[1]+b[1]]]; return s;
}
/** 图形画成的点（一条折线，箭头是一笔连着画的） */
export function outline(s) {
  if (s.type === 'line') return [s.a, s.b];
  if (s.type === 'arrow') { const r = Math.atan2(s.b[1]-s.a[1], s.b[0]-s.a[0]), w = (d) => [s.b[0]-s.head*Math.cos(r+d), s.b[1]-s.head*Math.sin(r+d)]; return [s.a, s.b, w(.5), s.b, w(-.5)]; }
  const p = s.type === 'ellipse' ? ellipsePts(s, 90) : s.type === 'rect' ? rectPts(s) : s.pts; return [...p, p[0]];
}
export const center = (s) => s.pts ? [0, 1].map(k => s.pts.reduce((v, q) => v+q[k], 0)/s.pts.length) : [s.x, s.y];
/** 认出以后笔不抬接着拖：线和箭头挪终点，其余绕中心放大缩小 */
export function drag(s, from, to) {
  const o = JSON.parse(JSON.stringify(s)); if (o.type === 'line' || o.type === 'arrow') { o.b = [s.b[0]+to[0]-from[0], s.b[1]+to[1]-from[1]]; return snap(o); }
  const c = center(s), d = H(from[0]-c[0], from[1]-c[1]) || 1, k = Math.max(.15, H(to[0]-c[0], to[1]-c[1])/d);
  if (o.type === 'ellipse') { o.a *= k; o.b *= k; } else if (o.type === 'rect') { o.w *= k; o.h *= k; } else o.pts = o.pts.map(q => [c[0]+(q[0]-c[0])*k, c[1]+(q[1]-c[1])*k]);
  return o;
}

/** 一笔里带了一侧倒钩的箭头，没有停住：后面再补另一侧时用 */
export function hookOf(raw) { const q = thin(raw); const w = q.length > 5 && arrowOf(resample(q, 96).pts, 0); return w ? { type: 'arrow', ...w } : null; }
