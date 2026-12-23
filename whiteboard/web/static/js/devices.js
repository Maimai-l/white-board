// 连着同一台 Mac 的设备：报自己的名字和正在看的地方，点别的设备的「前往」跳到它看的地方。
//
// 每台设备停下平移、缩放一会儿之后，把可见区域（世界坐标的矩形）用 ``view`` 消息报给 Mac；
// 开着白板库时报 null。Mac 把所有设备的名字和视野放进 ``devices`` 名单发给每台设备
// （docs/protocol.md「Connected devices」）。只在内存里，不进白板文件。

// 停下多久之后报一次视野（毫秒）：手势进行中每帧都变，没必要每帧都发
export const VIEW_REPORT_MS = 300;
// 编辑文字框期间每隔这么久再报一次（毫秒）：Mac 10 秒没收到就当这台设备掉线了，放开它占着的框
// （hub.py 的 EDITING_TTL）
export const EDIT_REPORT_MS = 3000;

/**
 * 这台设备在别的设备上显示的名字：Mac 窗口叫 Mac，iPad 叫 iPad，浏览器按系统和浏览器
 * 叫「Windows 上的 Edge」。重名的编号由 Mac 加。
 */
export function deviceName({ native, role, ua }) {
  if (native) return "Mac";
  if (role === "ipad") return "iPad";
  const text = ua || "";
  const system = /iPhone/.test(text)
    ? "iPhone"
    : /Android/.test(text)
      ? "Android"
      : /CrOS/.test(text)
        ? "ChromeOS"
        : /Windows/.test(text)
          ? "Windows"
          : /Macintosh|Mac OS X/.test(text)
            ? "Mac"
            : /Linux/.test(text)
              ? "Linux"
              : "";
  const browser = /Edg(e|A|iOS)?\//.test(text)
    ? "Edge"
    : /OPR\//.test(text)
      ? "Opera"
      : /Firefox\/|FxiOS\//.test(text)
        ? "Firefox"
        : /Chrome\/|CriOS\//.test(text)
          ? "Chrome"
          : /Safari\//.test(text)
            ? "Safari"
            : "";
  if (!system) return browser || "浏览器";
  return `${system} 上的${browser ? ` ${browser}` : "浏览器"}`;
}

/**
 * 名单里的一台设备在哪：同一块文档板上是第几页，同一块无限白板上不说位置；在看别的白板时说是哪一块，
 * 照样能「前往」（先打开那块白板）。开着白板库、没打开白板时不能前往。
 */
export function devicePlace(device, boardId, pageNear, nameOf = () => "") {
  const view = device.view;
  if (!view) return { text: "没有打开白板", reachable: false };
  if (view.board !== boardId) {
    const name = nameOf(view.board);
    return { text: name ? `正在查看 ${name}` : "正在查看另一块白板", reachable: true };
  }
  const page = pageNear([(view.x0 + view.x1) / 2, (view.y0 + view.y1) / 2]);
  return { text: page ? `第 ${page.index + 1} 页` : "", reachable: true };
}

/** 让 ``rect``（世界坐标）整块放进 ``viewW`` × ``viewH`` 的视口、居中，返回视口参数。 */
export function viewForRect(rect, viewW, viewH, minScale, maxScale) {
  const width = Math.max(1, rect.x1 - rect.x0);
  const height = Math.max(1, rect.y1 - rect.y0);
  const scale = Math.min(maxScale, Math.max(minScale, Math.min(viewW / width, viewH / height)));
  return {
    scale,
    x: viewW / 2 - ((rect.x0 + rect.x1) / 2) * scale,
    y: viewH / 2 - ((rect.y0 + rect.y1) / 2) * scale,
  };
}
