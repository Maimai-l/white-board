// 界面上所有的图标都画在这里，iPad 和 Mac 用同一套图形，只有大小、粗细、颜色不同（docs/backlog/042-shared-icons.md）。
// 别的文件里不另画，tests/test_icons.py 会检查。
//
// 24 格的线稿，描边用 currentColor。改图形后用 tests/e2e/test_chrome.py 的
// test_toolbar_icons_sit_in_the_middle_of_their_buttons 量一下，工具栏上的偏出半个像素就要调 shift。

const path = (d) => `<path d="${d}"/>`;
/** 整个图标挪一点，让外接框落在 24 格正中。 */
const shift = (dx, dy, body) => `<g transform="translate(${dx} ${dy})">${body}</g>`;

const FOLDER = path("M3.36 7.44a1.92 1.92 0 0 1 1.92-1.92h3.6l2.04 2.28h7.8a1.92 1.92 0 0 1 1.92 1.92v7.8a1.92 1.92 0 0 1-1.92 1.92H5.28a1.92 1.92 0 0 1-1.92-1.92z");

const GROUP_DOTS = [[4.8, 4.8], [4.8, 19.2], [19.2, 4.8], [19.2, 19.2]]
  .map(([x, y]) => `<circle cx="${x}" cy="${y}" r="1.86" fill="currentColor" stroke="none"/>`).join("");
const LOCK_BODY = `<rect x="5.28" y="10.56" width="13.44" height="9.6" rx="2.4"/>`;

export const ICONS = {
  // 三种白板：横的一张写了字的白板，竖的一页往下接的笔记，折角的文件
  board: `<rect x="2.8" y="4.8" width="18.4" height="14.4" rx="2.4"/>` +
    path("M6.4 14.6c1.6-4.6 3.2-5.6 3.9-4.2.8 1.7-1.5 4.2.3 4.4 1.5.1 1.8-3 3.3-3 1.2 0 .5 2 1.7 2 .7 0 1.2-.5 1.8-1.2"),
  note: path("M5.5 14.5V5.3a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v9.2M5.5 17.8v2.9M18.5 17.8v2.9M9 7.8h6M9 11.3h6M9 14.8h3.5"),
  doc: path("M13.5 3.3H7.5a2 2 0 0 0-2 2v13.4a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V8.3zM13.5 3.3v3a2 2 0 0 0 2 2h3M9 12.5h6M9 16.2h6"),

  // 工具
  pen: shift(0.37, -0.37, path("M4 20h4L18.5 9.5a2.83 2.83 0 0 0-4-4L4 16v4z") + path("M13.5 6.5l4 4")),
  marker: shift(0.15, -0.15,
    path("M14.2 4.8a1.8 1.8 0 0 1 2.5 0l2.5 2.5a1.8 1.8 0 0 1 0 2.5L10.3 18.7 5.3 13.7z") +
    path("M5.3 13.7L4 20l6.3-1.3") + path("M12.4 6.6l5 5")),
  highlighter: shift(0, 0.63,
    path("M3 19h4L17.5 8.5a2.83 2.83 0 0 0-4-4L3 15v4") + path("M12.5 5.5l4 4") + path("M4.5 13.5l4 4") +
    path("M21 15v4h-8l4-4z")),
  eraser: path("M10.08 19.44 5.04 14.4a1.8 1.8 0 0 1 0-2.52l7.8-7.8a1.8 1.8 0 0 1 2.52 0l4.68 4.68a1.8 1.8 0 0 1 0 2.52l-7.8 8.16M8.4 8.52l6.96 6.96M7.68 19.44h12"),
  // Mac 上能点选也能框选，触摸设备上只能圈，不是同一个动作：箭头和一圈绳子（左下角一个结，拖一条绳尾）
  select: path("M6.24 4.08v14.4l3.72-3.48 2.76 5.64 2.4-1.2-2.76-5.52 5.16-.36z"),
  lasso: path("M4.03 13.25C3.37 12.28 3 11.17 3 10c0-3.87 4.03-7 9-7s9 3.13 9 7-4.03 7-9 7c-1.91 0-3.69-.46-5.14-1.26") +
    path("M5 13a2 2 0 1 0 0 4 2 2 0 1 0 0-4z") + path("M5 17c0 1.42.32 2.8 1 4"),
  text: path("M5.76 6.84V5.16h12.48v1.68M12 5.16v13.68M9.72 18.84h4.56"),
  undo: path("M8.88 5.52 4.8 9.6l4.08 4.08M4.8 9.6h9.12a5.04 5.04 0 0 1 0 10.08H11.28"),
  redo: path("M15.12 5.52 19.2 9.6l-4.08 4.08M19.2 9.6H10.08a5.04 5.04 0 0 0 0 10.08h2.64"),
  // 字号：大小两个 A
  size: path("M3.12 18.72 7.68 6h.96L13.2 18.72M4.8 14.4h6.72M20.64 18.72v-4.92a2.4 2.4 0 0 0-2.4-2.4c-1.2 0-2.16.48-2.52 1.44M20.64 15H18a1.92 1.92 0 0 0 0 3.84c1.44 0 2.64-1.08 2.64-2.52"),

  // 动作
  trash: path("M4.56 6.72h14.88M9.36 6.72V5.28a1.44 1.44 0 0 1 1.44-1.44h2.4a1.44 1.44 0 0 1 1.44 1.44v1.44M6.48 6.72l.84 11.88a1.92 1.92 0 0 0 1.92 1.8h5.52a1.92 1.92 0 0 0 1.92-1.8l.84-11.88M10.2 10.32v6.24M13.8 10.32v6.24"),
  dup: `<rect x="8.4" y="8.4" width="11.76" height="11.76" rx="2.4"/>` +
    path("M15.6 5.88v-.36A1.92 1.92 0 0 0 13.68 3.6H5.52A1.92 1.92 0 0 0 3.6 5.52v8.16A1.92 1.92 0 0 0 5.52 15.6h.36M14.28 11.64v5.28M11.64 14.28h5.28"),
  // 拷贝是复制去掉加号
  copy: `<rect x="8.4" y="8.4" width="11.76" height="11.76" rx="2.4"/>` +
    path("M15.6 5.88v-.36A1.92 1.92 0 0 0 13.68 3.6H5.52A1.92 1.92 0 0 0 3.6 5.52v8.16A1.92 1.92 0 0 0 5.52 15.6h.36"),
  // 裁剪是两个直角错开，旋转是顺时针转一圈
  crop: path("M7.2 3.36v11.52a1.92 1.92 0 0 0 1.92 1.92h11.52M3.36 7.2h11.52a1.92 1.92 0 0 1 1.92 1.92v11.52"),
  // 四角的点：分组连成实线框，取消分组散开
  group: GROUP_DOTS + path("M4.8 4.8h14.4v14.4H4.8z") + `<rect x="8.64" y="8.64" width="6.72" height="6.72" rx="1.44"/>`,
  ungroup: GROUP_DOTS + path("M9.6 4.8h4.8M9.6 19.2h4.8M4.8 9.6v4.8M19.2 9.6v4.8"),
  lock: LOCK_BODY + path("M8.28 10.56V7.56a3.72 3.72 0 0 1 7.44 0v3"),
  unlock: LOCK_BODY + path("M8.28 10.56V7.2a3.72 3.72 0 0 1 7.2-1.32"),
  turn: path("M18.96 9.96A7.44 7.44 0 1 0 19.2 14.64M19.08 5.04v4.92h-4.92"),
  cut: `<circle cx="6" cy="17.5" r="2.6"/><circle cx="18" cy="17.5" r="2.6"/>` + path("M7.5 15.4 16.8 3.5M16.5 15.4 7.2 3.5"),
  share: path("M12 14.64V3.48M8.28 6.96 12 3.24l3.72 3.72M8.4 10.32H6.72A1.92 1.92 0 0 0 4.8 12.24v6.72a1.92 1.92 0 0 0 1.92 1.92h10.56a1.92 1.92 0 0 0 1.92-1.92v-6.72a1.92 1.92 0 0 0-1.92-1.92H15.6"),
  addPage: path("M7 3.8h7l4 4V20H7zM14 3.8v4h4M12.5 11.5v5M10 14h5"),
  fit: path("M4 9V4.8h4.4") + path("M15.6 4.8H20V9") + path("M20 15v4.2h-4.4") + path("M8.4 19.2H4V15"),
  plus: path("M6.72 12h10.56M12 6.72v10.56"),
  minus: path("M6.72 12h10.56"),
  close: path("M6 6l12 12") + path("M18 6L6 18"),
  check: path("M5 12.5l4.5 4.5L19 7.5"),
  search: `<circle cx="10.56" cy="10.56" r="6"/>` + path("m15.12 15.12 4.68 4.68"),
  sort: path("M7.68 18.72V5.28M4.32 8.64l3.36-3.36 3.36 3.36M16.32 5.28v13.44M12.96 15.36l3.36 3.36 3.36-3.36"),
  more: `<circle cx="6.5" cy="12" r="1.2" fill="currentColor"/><circle cx="12" cy="12" r="1.2" fill="currentColor"/>` +
    `<circle cx="17.5" cy="12" r="1.2" fill="currentColor"/>`,
  download: path("M12 4.5v10.5") + path("M8 11l4 4 4-4") + path("M5 19.5h14"),
  info: `<circle cx="12" cy="12" r="8.6"/>` + path("M12 11.2v5") + path("M12 7.9h.01"),

  // 箭头
  back: path("M14.64 5.28 7.92 12l6.72 6.72"),
  down: path("m6 9.12 6 6 6-6"),
  right: path("M9.75 6.75 15 12l-5.25 5.25"),
  updown: path("m8.16 9.6 3.84-3.84L15.84 9.6M8.16 14.4l3.84 3.84 3.84-3.84"),

  // 白板库
  boards: `<rect x="3.84" y="3.84" width="6.96" height="6.96" rx="1.68"/><rect x="13.2" y="3.84" width="6.96" height="6.96" rx="1.68"/>` +
    `<rect x="3.84" y="13.2" width="6.96" height="6.96" rx="1.68"/><rect x="13.2" y="13.2" width="6.96" height="6.96" rx="1.68"/>`,
  list: path("M4.8 6.72h14.4M4.8 12h14.4M4.8 17.28h14.4"),
  clock: `<circle cx="12" cy="12" r="8.4"/>` + path("M12 7.2v5.04l3.36 1.92"),
  folder: FOLDER,
  folderAdd: FOLDER + path("M12 11v5.2M9.4 13.6h5.2"),
  sidebar: `<rect x="3.2" y="4.6" width="17.6" height="14.8" rx="2.6"/>` + path("M9.2 4.6v14.8"),
  sliders: path("M4.08 7.68h6.24M15.36 7.68h4.56M4.08 16.32h2.88M12 16.32h7.92") +
    `<circle cx="12.84" cy="7.68" r="2.52"/><circle cx="9.48" cy="16.32" r="2.52"/>`,

  // 设备：平板、笔记本、显示器；连接是带两道信号的平板，速写页的是带两道信号的笔记本
  ipad: `<rect x="5.52" y="3.12" width="12.96" height="17.76" rx="2.4"/>` + path("M10.56 18h2.88"),
  mac: `<rect x="4.8" y="5.28" width="14.4" height="9.84" rx="1.68"/>` + path("M2.64 18.48h18.72"),
  browser: `<rect x="3.36" y="4.56" width="17.28" height="11.76" rx="1.92"/>` + path("M8.88 19.92h6.24M12 16.32v3.6"),
  connect: `<rect x="3.5" y="4" width="10.5" height="16" rx="2.2"/>` + path("M7.7 17h2.1") +
    path("M17 9.2a4 4 0 0 1 0 5.6M19.7 6.6a7.6 7.6 0 0 1 0 10.8"),
  connectMac: `<rect x="3.6" y="7.2" width="9.6" height="7.2" rx="1.2"/>` + path("M2.7 17.1h12.6") +
    path("M16.68 9.12a2.4 2.4 0 0 1 0 3.36") + path("M18.72 7.2a5.04 5.04 0 0 1 0 7.2"),
};

// Tabler 的线条图标（https://tabler.io/icons，MIT）：反馈和它的提示（docs/backlog/030-feedback-and-logs.md）、触摸设备长按的菜单
// （035 的设计稿）用这一套，线比上面的细
const TABLER = {
  "tabler-loader-2": path("M12 3a9 9 0 1 0 9 9"),
  "tabler-alert-circle": path("M3 12a9 9 0 1 0 18 0a9 9 0 1 0 -18 0") + path("M12 8v4") + path("M12 16h.01"),
  "tabler-check": path("M5 12l5 5l10 -10"),
  absent: path("M7 17.5a4 4 0 0 1-.6-7.95A5.5 5.5 0 0 1 17 8.6a4.5 4.5 0 0 1 .3 8.9M12 11.5v8m-2.8-2.6L12 19.7l2.8-2.8"),
  "tabler-cloud-off": path("M9.58 5.548c.24 -.11 .492 -.207 .752 -.286c1.88 -.572 3.956 -.193 5.444 1c1.488 1.19 2.162 3.007 1.77 4.769h.99c1.913 0 3.464 1.56 3.464 3.486c0 .957 -.383 1.824 -1.003 2.454m-2.997 1.033h-11.343c-2.572 -.004 -4.657 -2.011 -4.657 -4.487c0 -2.475 2.085 -4.482 4.657 -4.482c.13 -.582 .37 -1.128 .7 -1.62") +
    path("M3 3l18 18"),
  "tabler-user-circle": path("M3 12a9 9 0 1 0 18 0a9 9 0 1 0 -18 0") + path("M9 10a3 3 0 1 0 6 0a3 3 0 1 0 -6 0") +
    path("M6.168 18.849a4 4 0 0 1 3.832 -2.849h4a4 4 0 0 1 3.834 2.855"),
  "tabler-device-laptop": path("M3 19l18 0") +
    path("M5 7a1 1 0 0 1 1 -1h12a1 1 0 0 1 1 1v8a1 1 0 0 1 -1 1h-12a1 1 0 0 1 -1 -1l0 -8"),
  "tabler-message": path("M8 9h8") + path("M8 13h6") +
    path("M18 4a3 3 0 0 1 3 3v8a3 3 0 0 1 -3 3h-5l-5 3v-3h-2a3 3 0 0 1 -3 -3v-8a3 3 0 0 1 3 -3h12"),
  "tabler-copy": path("M7 9.667a2.667 2.667 0 0 1 2.667 -2.667h8.666a2.667 2.667 0 0 1 2.667 2.667v8.666a2.667 2.667 0 0 1 -2.667 2.667h-8.666a2.667 2.667 0 0 1 -2.667 -2.667l0 -8.666") +
    path("M4.012 16.737a2.005 2.005 0 0 1 -1.012 -1.737v-10c0 -1.1 .9 -2 2 -2h10c.75 0 1.158 .385 1.5 1"),
  "tabler-clipboard": path("M9 5h-2a2 2 0 0 0 -2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2 -2v-12a2 2 0 0 0 -2 -2h-2") +
    path("M9 5a2 2 0 0 1 2 -2h2a2 2 0 0 1 2 2a2 2 0 0 1 -2 2h-2a2 2 0 0 1 -2 -2"),
  "tabler-photo-plus": path("M15 8h.01") + path("M12.5 21h-6.5a3 3 0 0 1 -3 -3v-12a3 3 0 0 1 3 -3h12a3 3 0 0 1 3 3v6.5") +
    path("M3 16l5 -5c.928 -.893 2.072 -.893 3 0l4 4") + path("M14 14l1 -1c.67 -.644 1.45 -.824 2.182 -.54") + path("M16 19h6") + path("M19 16v6"),
  "tabler-file-plus": path("M14 3v4a1 1 0 0 0 1 1h4") +
    path("M17 21h-10a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2h7l5 5v11a2 2 0 0 1 -2 2") + path("M12 11l0 6") + path("M9 14l6 0"),
  "tabler-file-text": path("M14 3v4a1 1 0 0 0 1 1h4") +
    path("M17 21h-10a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2h7l5 5v11a2 2 0 0 1 -2 2") +
    path("M9 9l1 0") + path("M9 13l6 0") + path("M9 17l6 0"),
};

/**
 * 一个图标。``size`` 是屏幕上的点数，``weight`` 是线宽（24 格里的）；线宽在样式里改也行。
 * ``view`` 只取 24 格里的一块，用在图形要占满（或少占）自己那一格的地方，不是方的再给 ``height``。
 * 宽高一定写成属性：旧的 iPad 上没写明的图标会撑得很大。
 */
export function icon(name, size = 24, { height = size, weight, view = "0 0 24 24", cls } = {}) {
  const tabler = TABLER[name];
  if (!tabler && !ICONS[name]) console.error(`icons.js 里没有图标 ${name}`);
  const style = cls || (tabler ? "tabler" : "");
  return `<svg${style ? ` class="${style}"` : ""} aria-hidden="true" viewBox="${view}" width="${size}" height="${height}" fill="none" stroke="currentColor"
    stroke-width="${weight || (tabler ? 1.6 : 1.9)}" stroke-linecap="round" stroke-linejoin="round">${tabler || ICONS[name] || ""}</svg>`;
}

/** Mac 顶栏上的三支笔：竖着的笔身各有各的笔尖，笔尖填的是这支笔现在的颜色。22 格。 */
const PENS = {
  pen: ["M8 3a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v8.2l-3 8.4-3-8.4z", "M8 11.2h6l-3 8.4z"],
  marker: ["M6.5 3a1 1 0 0 1 1-1h7a1 1 0 0 1 1 1v7.2l-2.4 2.2H8.9l-2.4-2.2z", "M8.9 12.4h4.2v5a2.1 2.1 0 0 1-4.2 0z"],
  highlighter: ["M5.5 3a1 1 0 0 1 1-1h9a1 1 0 0 1 1 1v6.4l-2 2.2h-7l-2-2.2z", "M7.5 11.6h7v8.1l-7-2.5z"],
};

export function penIcon(kind, color) {
  const [body, tip] = PENS[kind];
  return `<svg class="mic" aria-hidden="true" viewBox="0 0 22 22" width="22" height="22" fill="none" stroke="currentColor"
    stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round">${path(body)}<path class="pen-tip" d="${tip}" style="fill:${color}"/></svg>`;
}

/** 导出 WBZ 时右边那张写了字的纸。 */
export const FILE_ART =
  `<svg width="72" height="88" viewBox="0 0 72 88" aria-hidden="true">` +
  `<path d="M8 4h38l18 18v58a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4V8a4 4 0 0 1 4-4z" fill="#ffffff" stroke="rgba(60,60,67,.3)" stroke-width="1.5"/>` +
  `<path d="M46 4v14a4 4 0 0 0 4 4h14" fill="none" stroke="rgba(60,60,67,.3)" stroke-width="1.5"/>` +
  `<path d="M16 46c6-8 10 6 16-2s10-6 14 0 6 4 10-2" fill="none" stroke="#1c1c1e" stroke-width="2.2" stroke-linecap="round"/>` +
  `<path d="M16 58c8-4 14 4 22 0s10-2 16 2" fill="none" stroke="#1c1c1e" stroke-width="2.2" stroke-linecap="round"/></svg>`;
