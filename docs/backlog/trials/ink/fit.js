// 稀疏笔画：用尽量少的三次曲线贴采样点（Schneider），再插密
const D=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]),U=(v)=>{const l=Math.hypot(...v)||1;return[v[0]/l,v[1]/l]},S=(a,b)=>[a[0]-b[0],a[1]-b[1]],dot=(a,b)=>a[0]*b[0]+a[1]*b[1];
const B=(c,t)=>{const m=1-t;return[0,1].map(k=>m*m*m*c[0][k]+3*m*m*t*c[1][k]+3*m*t*t*c[2][k]+t*t*t*c[3][k])};
const B1=(c,t)=>{const m=1-t;return[0,1].map(k=>3*m*m*(c[1][k]-c[0][k])+6*m*t*(c[2][k]-c[1][k])+3*t*t*(c[3][k]-c[2][k]))};
const B2=(c,t)=>[0,1].map(k=>6*(1-t)*(c[2][k]-2*c[1][k]+c[0][k])+6*t*(c[3][k]-2*c[2][k]+c[1][k]));
function one(p,u,t1,t2){const a=p[0],z=p.at(-1);let c00=0,c01=0,c11=0,x0=0,x1=0;p.forEach((q,i)=>{const t=u[i],m=1-t,b0=m*m*m,b1=3*m*m*t,b2=3*m*t*t,b3=t*t*t,A=[t1[0]*b1,t1[1]*b1],C=[t2[0]*b2,t2[1]*b2],r=[q[0]-a[0]*(b0+b1)-z[0]*(b2+b3),q[1]-a[1]*(b0+b1)-z[1]*(b2+b3)];c00+=dot(A,A);c01+=dot(A,C);c11+=dot(C,C);x0+=dot(A,r);x1+=dot(C,r)});
 const L=D(a,z),det=c00*c11-c01*c01;let l=Math.abs(det)>1e-9?(x0*c11-x1*c01)/det:0,r=Math.abs(det)>1e-9?(c00*x1-c01*x0)/det:0;if(l<.05*L||r<.05*L||l>3*L||r>3*L)l=r=L/3;return[a,[a[0]+t1[0]*l,a[1]+t1[1]*l],[z[0]+t2[0]*r,z[1]+t2[1]*r],z]}
function chord(p){const u=[0];for(let i=1;i<p.length;i++)u.push(u[i-1]+D(p[i],p[i-1]));return u.map(v=>v/(u.at(-1)||1))}
function fit(p,t1,t2,tol){if(p.length===2){const l=D(p[0],p[1])/3;return[{c:[p[0],[p[0][0]+t1[0]*l,p[0][1]+t1[1]*l],[p[1][0]+t2[0]*l,p[1][1]+t2[1]*l],p[1]],n:1}]}
 let u=chord(p),c,w=0,e;for(let k=0;k<12;k++){c=one(p,u,t1,t2);e=0;p.forEach((q,i)=>{const d=D(B(c,u[i]),q);if(d>e&&i&&i<p.length-1){e=d;w=i}});if(e<tol)return[{c,n:p.length-1}];u=u.map((t,i)=>{const d=S(B(c,t),p[i]),a=B1(c,t),b=B2(c,t),q=dot(a,a)+dot(d,b);return q?Math.min(1,Math.max(0,t-dot(d,a)/q)):t})}
 const pr=S(p[w],p[w-1]),nx=S(p[w+1],p[w]),a=Math.hypot(...pr)||1,b=Math.hypot(...nx)||1;const v=U([pr[0]/a+nx[0]/b,pr[1]/a+nx[1]/b]);return[...fit(p.slice(0,w+1),t1,[-v[0],-v[1]],tol),...fit(p.slice(w),v,t2,tol)]}
export function sparse(flat,opt={}){let p=[];for(let i=0;i<flat.length;i+=3)p.push([flat[i],flat[i+1],flat[i+2]]);if(p.length<4)return flat;
 const g=p.slice(1).map((q,i)=>D(q,p[i])).sort((a,b)=>a-b),med=g[g.length>>1];if(med<1.8)return flat;const len=g.reduce((a,b)=>a+b,0);
 // 起笔、收笔的小钩：很短、方向又和后面差很多的一小段
 for(let k=0;k<2&&p.length>4;k++){const a=U(S(p[1],p[0])),b=U(S(p[2],p[1]));if(D(p[0],p[1])<Math.max(2.6,.09*len)&&dot(a,b)<.5){const f=Math.max(p[0][2],p[1][2]);p.shift();p[0][2]=f}else break}
 {const n=p.length;const a=U(S(p[n-2],p[n-3])),b=U(S(p[n-1],p[n-2]));if(n>4&&D(p[n-1],p[n-2])<Math.max(2,.05*len)&&dot(a,b)<.3)p.pop()}
 const tol=Math.min(3,Math.max(.45,(opt.k??.15)*med));const t1=U(S(p[1],p[0])),t2=U(S(p.at(-2),p.at(-1)));const segs=fit(p,t1,t2,tol);
 const cum=[0];for(let i=1;i<p.length;i++)cum.push(cum[i-1]+D(p[i],p[i-1]));const W=cum.at(-1);const pts=[];for(const s of segs){const L=D(s.c[0],s.c[1])+D(s.c[1],s.c[2])+D(s.c[2],s.c[3]),n=Math.max(3,Math.ceil(L/.8));for(let k=pts.length?1:0;k<=n;k++)pts.push(B(s.c,k/n))}
 let go=0,tot=0;for(let i=1;i<pts.length;i++)tot+=D(pts[i],pts[i-1]);const out=[];pts.forEach((q,i)=>{if(i)go+=D(q,pts[i-1]);const at=go/tot*W;let k=0;while(k<cum.length-2&&cum[k+1]<at)k++;const f=Math.min(1,Math.max(0,(at-cum[k])/((cum[k+1]-cum[k])||1))),h=f*f*(3-2*f);out.push(q[0],q[1],p[k][2]+(p[k+1][2]-p[k][2])*h)});return out}
