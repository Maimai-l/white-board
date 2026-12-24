// 线条风格图标（24×24，描边用 currentColor），界面里只用图标不用文字。

const path = (d) => `<path d="${d}"/>`;
/** 整个图标挪一点，让外接框落在 24 格正中。 */
const shift = (dx, dy, body) => `<g transform="translate(${dx} ${dy})">${body}</g>`;

export const ICONS = {
  // 工具栏的几件工具和撤销、重做：同一套 24 格的线稿（照 Tabler / Excalidraw 那一路画），
  // 每个图标按它的外接框挪到正中（shift），一排放在一起视觉上齐平。改图形后用
  // tests/e2e/test_chrome.py 的 test_toolbar_icons_sit_in_the_middle_of_their_buttons 量一下，偏出半个像素就要调 shift。
  pen: shift(0.37, -0.37, path("M4 20h4L18.5 9.5a2.83 2.83 0 0 0-4-4L4 16v4z") + path("M13.5 6.5l4 4")),
  marker: shift(0.15, -0.15,
    path("M14.2 4.8a1.8 1.8 0 0 1 2.5 0l2.5 2.5a1.8 1.8 0 0 1 0 2.5L10.3 18.7 5.3 13.7z") +
    path("M5.3 13.7L4 20l6.3-1.3") + path("M12.4 6.6l5 5")),
  highlighter: shift(0, 0.63,
    path("M3 19h4L17.5 8.5a2.83 2.83 0 0 0-4-4L3 15v4") + path("M12.5 5.5l4 4") + path("M4.5 13.5l4 4") +
    path("M21 15v4h-8l4-4z")),
  eraser: shift(-0.5, 0,
    path("M19 20h-10.5l-4.21-4.3a1 1 0 0 1 0-1.41l10-10a1 1 0 0 1 1.41 0l5 5a1 1 0 0 1 0 1.41l-9.2 9.3") +
    path("M18 13.3l-6.3-6.3")),
  // 套索：一圈绳子，左下角一个结，拖一条绳尾
  lasso: path("M4.03 13.25C3.37 12.28 3 11.17 3 10c0-3.87 4.03-7 9-7s9 3.13 9 7-4.03 7-9 7c-1.91 0-3.69-.46-5.14-1.26") +
    path("M5 13a2 2 0 1 0 0 4 2 2 0 1 0 0-4z") + path("M5 17c0 1.42.32 2.8 1 4"),
  // 文字：一个 T
  text: path("M5 5h14") + path("M12 5v14") + path("M9.5 19h5"),
  undo: shift(-0.5, 0, path("M9 14l-4-4 4-4") + path("M5 10h11a4 4 0 1 1 0 8h-1")),
  redo: shift(0.5, 0, path("M15 14l4-4-4-4") + path("M19 10H8a4 4 0 1 0 0 8h1")),
  trash: path("M4.5 7h15") + path("M9.5 7V4.8h5V7") + path("M6.8 7l1 12.2h8.4L17 7") +
    path("M10.3 10.5v5.5") + path("M13.7 10.5v5.5"),
  boards: path("M4 4.5h6.2v6.2H4zM13.8 4.5H20v6.2h-6.2zM4 13.3h6.2v6.2H4zM13.8 13.3H20v6.2h-6.2z"),
  add: path("M12 5v14") + path("M5 12h14"),
  settings: path("M4 8h5") + path("M13 8h7") + path("M4 16h9") + path("M17 16h3") +
    `<circle cx="11" cy="8" r="2.4"/><circle cx="15" cy="16" r="2.4"/>`,
  image: path("M4.5 5.5h15v13h-15z") + path("M4.5 15l4.2-4 4 3.6 3-2.6 3.8 3.4") +
    `<circle cx="9" cy="9.3" r="1.5"/>`,
  tablet: path("M6.5 3.5h11a1.5 1.5 0 0 1 1.5 1.5v14a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 5 19V5a1.5 1.5 0 0 1 1.5-1.5z") +
    path("M10.5 17.6h3"),
  zoomIn: `<circle cx="11" cy="11" r="6.2"/>` + path("M15.6 15.6L20 20") + path("M11 8.6v4.8") + path("M8.6 11h4.8"),
  zoomOut: `<circle cx="11" cy="11" r="6.2"/>` + path("M15.6 15.6L20 20") + path("M8.6 11h4.8"),
  fit: path("M4 9V4.8h4.4") + path("M15.6 4.8H20V9") + path("M20 15v4.2h-4.4") + path("M8.4 19.2H4V15"),
  close: path("M6 6l12 12") + path("M18 6L6 18"),
  back: path("M14.5 5.5L8 12l6.5 6.5"),
  search: `<circle cx="10.6" cy="10.6" r="6"/>` + path("M15 15l4.6 4.6"),
  check: path("M5 12.5l4.5 4.5L19 7.5"),
  folder: path("M4 6.8h5.4l1.8 2.2H20v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18V6.8z"),
  // 文件夹里一个加号
  folderAdd: path("M4 6.8h5.4l1.8 2.2H20v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18V6.8z") + path("M12 11.6v5.2M9.4 14.2h5.2"),
  folderOpen: path("M4 18.4V6.8h5.4l1.8 2.2h6.6v2.2") +
    path("M4.2 18.4l2.6-6.4h14l-2.6 6.4H4.2z"),
  download: path("M12 4.5v10.5") + path("M8 11l4 4 4-4") + path("M5 19.5h14"),
  note:
    path("M6.6 3.8h10.8v12.6H6.6z") +
    path("M9.2 7.4h5.6M9.2 10.3h5.6M9.2 13.2h3.4") +
    path("M12 17.6v3.6") +
    path("M9.9 19.2 12 21.4l2.1-2.2"),
  board:
    path("M7.4 7.4h9.2v9.2H7.4z") +
    path("M12 5.4V2.3M10.7 3.5 12 2.2l1.3 1.3") +
    path("M12 18.6v3.1M10.7 20.5 12 21.8l1.3-1.3") +
    path("M5.4 12H2.3M3.5 10.7 2.2 12l1.3 1.3") +
    path("M18.6 12h3.1M20.5 10.7 21.8 12l-1.3 1.3"),
  doc:
    path("M7 3.6h6.6L18 8v12.4H7z") +
    path("M13.4 3.8V8H17.8") +
    path("M9.6 12.4h5.4M9.6 15.4h5.4M9.6 18.2h3"),
  // 圆角条代表工具栏本身，箭头指向它要去的那一边
  dockTop: `<rect x="3.6" y="3" width="16.8" height="4.6" rx="2.3"/>` +
    path("M12 20.6v-9.2") + path("M8.8 14.6 12 11.4l3.2 3.2"),
  dockBottom: `<rect x="3.6" y="16.4" width="16.8" height="4.6" rx="2.3"/>` +
    path("M12 3.4v9.2") + path("M8.8 9.4 12 12.6l3.2-3.2"),
  info: `<circle cx="12" cy="12" r="8.6"/>` + path("M12 11.2v5") + path("M12 7.9h.01"),
  refresh: path("M19.4 12a7.4 7.4 0 1 1-2.2-5.3") + path("M19.8 4.7v4.3h-4.3"),
  hand: path("M9.6 12.2V6.1a1.6 1.6 0 1 1 3.2 0v4.4") +
    path("M12.8 10.5V9.2a1.6 1.6 0 1 1 3.2 0v1.7") +
    path("M16 11.3a1.6 1.6 0 1 1 3.2 0v3.4a5.1 5.1 0 0 1-5.1 5.1h-1.5a4.2 4.2 0 0 1-3-1.3l-3.7-3.8a1.7 1.7 0 0 1 2.4-2.4l1.3 1.3"),
  // 形状识别：两端各一个点的直线
  shapeLine: `<circle cx="5.6" cy="18.4" r="2"/><circle cx="18.4" cy="5.6" r="2"/>` + path("M7 17L17 7"),
  // 白板库的边栏和顶栏
  clock: `<circle cx="12" cy="12" r="8.6"/>` + path("M12 7.2V12l3.4 2"),
  list: path("M4.5 6.5h15") + path("M4.5 12h15") + path("M4.5 17.5h15"),
  sidebar: `<rect x="3.2" y="4.6" width="17.6" height="14.8" rx="2.6"/>` + path("M9.2 4.6v14.8"),
  chevronDown: path("M7 10l5 5 5-5"),
  more: `<circle cx="6.5" cy="12" r="1.2" fill="currentColor"/><circle cx="12" cy="12" r="1.2" fill="currentColor"/>` +
    `<circle cx="17.5" cy="12" r="1.2" fill="currentColor"/>`,
  minus: path("M5 12h14"),
  // 连接 iPad：竖着的平板加两道信号
  connect: `<rect x="3.2" y="4.4" width="10" height="15.2" rx="2"/>` + path("M7 16.4h2.4") +
    path("M16.4 9.8a2.8 2.8 0 0 1 0 4.4") + path("M18.6 7.6a6 6 0 0 1 0 8.8"),
  // 设备名单里的三种设备：iPad、Mac（笔记本）、浏览器（显示器）
  "device-ipad": `<rect x="5.4" y="3" width="13.2" height="18" rx="2.2"/>` + path("M10.8 18h2.4"),
  "device-mac": `<rect x="5" y="5.4" width="14" height="9.6" rx="1.4"/>` + path("M2.8 18.6h18.4"),
  "device-browser": `<rect x="3" y="4.4" width="18" height="12.2" rx="1.8"/>` + path("M9 20h6") + path("M12 16.6V20"),
  link: path("M10.5 13.5a3.5 3.5 0 0 0 5 0l2.5-2.5a3.5 3.5 0 0 0-5-5l-1 1") +
    path("M13.5 10.5a3.5 3.5 0 0 0-5 0L6 13a3.5 3.5 0 0 0 5 5l1-1"),
};

// Tabler 的线条图标（https://tabler.io/icons，MIT）：反馈和它的提示用这一套，线比上面的细（docs/backlog/030-feedback-and-logs.md）
const TABLER = {
  "tabler-loader-2": path("M12 3a9 9 0 1 0 9 9"),
  "tabler-alert-circle": path("M3 12a9 9 0 1 0 18 0a9 9 0 1 0 -18 0") + path("M12 8v4") + path("M12 16h.01"),
  "tabler-check": path("M5 12l5 5l10 -10"),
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
  "tabler-file-text": path("M14 3v4a1 1 0 0 0 1 1h4") +
    path("M17 21h-10a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2h7l5 5v11a2 2 0 0 1 -2 2") +
    path("M9 9l1 0") + path("M9 13l6 0") + path("M9 17l6 0"),
};

export function icon(name, size = 24) {
  if (TABLER[name]) {
    return `<svg class="tabler" aria-hidden="true" viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor"
      stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${TABLER[name]}</svg>`;
  }
  return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor"
    stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`;
}
