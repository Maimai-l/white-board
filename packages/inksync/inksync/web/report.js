// 页面报错上报：iPad 上没有控制台，页面里的报错送到服务端的日志里（限量，避免刷屏）。
//
// 上报地址由宿主设置（createInkPad 的 ``report`` 选项；白板应用是 /api/debug）；
// 没有设置时不上报。

let reportedErrors = 0;
let reportedNotes = 0;
let reportURL = null;

/** 设置上报地址；null 表示不上报。 */
export function setReportURL(url) {
  reportURL = typeof url === "string" && url ? url : null;
}

export function getReportURL() {
  return reportURL;
}

export function reportError(kind, detail) {
  if (!reportURL || reportedErrors >= 5) return;
  reportedErrors += 1;
  try {
    fetch(reportURL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, ...detail }),
      keepalive: true,
    }).catch(() => {}); // 忽略：上报本身失败了没有别处可报，再报只会绕圈
  } catch (err) {
    /* 忽略：同上 */
  }
}

/**
 * 不是报错、但在真机上排查要用的记录（例如载入白板后有几个文字框没画出来）。和报错分开限量，
 * 免得一页上的记录把真正的报错挤掉。
 */
export function reportNote(kind, detail) {
  if (!reportURL || reportedNotes >= 10) return;
  reportedNotes += 1;
  try {
    fetch(reportURL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, ...detail }),
      keepalive: true,
    }).catch(() => {}); // 忽略：上报本身失败了没有别处可报，再报只会绕圈
  } catch (err) {
    /* 忽略：同上 */
  }
}

/** 把页面上没有被捕获的报错也送去上报。整个页面装一次。 */
export function reportUncaughtErrors() {
  addEventListener("error", (event) => {
    reportError("脚本报错", {
      message: String(event.message || ""),
      source: `${event.filename || ""}:${event.lineno || 0}`,
      stack: event.error && event.error.stack ? String(event.error.stack).slice(0, 400) : "",
    });
  });
  addEventListener("unhandledrejection", (event) => {
    reportError("未处理的 Promise", { message: String(event.reason).slice(0, 400) });
  });
}
