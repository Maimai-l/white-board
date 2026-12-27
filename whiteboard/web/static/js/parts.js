// 附属模块：白板库、设置、导出、套索这些。哪一个载入失败，或者建的时候抛错，别的都照常：
// 打开、书写、同步、保存不靠它们（docs/backlog/033-silent-data-loss.md 的 B3）。
//
// - 它们只从这里载入（import()），核心的文件不写 import 它们：ES 模块里有一个取不到或者跑不起来，
//   import 它的也全都起不来，整个页面是空的。tests/test_parts.py 会检查。
// - 用到的地方：part(名字) 取模块，build(名字, 建它的函数) 建一个；没有就是 null，调用的地方用下面的替身，
//   或者给出提示。坏掉的入口点了要有提示，不能没反应（docs/ui-text.md）。
//
// 这个文件自己不 import 任何东西：index.html 里先载入它，附属模块和 app.js 的那些文件同时下载，不用排在后面。

// ``name`` 是出问题时界面上的叫法，没有的只记日志；``on`` 是只有哪种外框才用（Mac 顶栏 bar、触摸设备 touch）
const PARTS = {
  library: { name: "白板库", load: () => import("./ui-boards.js") },
  settings: { name: "设置", load: () => import("./ui-settings.js") },
  touch: { name: "更多选项", on: "touch", load: () => import("./ui-touch.js") },
  picker: { load: () => import("./pkpicker.js") }, // 提示由 ui.js 的 mountPicker 给：退回普通工具栏
  strip: { name: "文字选项", on: "bar", load: () => import("./mac-strip.js") },
  lasso: { name: "选择和套索", load: () => import("./lasso.js") },
  pictures: { name: "图片", load: () => import("./picture-tool.js") },
  groups: { name: "分组和锁定", load: () => import("./groups.js") },
  text: { name: "文字工具", load: () => import("./text-tool.js") },
  hover: { load: () => import("./mac-hover.js") },
  scrubber: { name: "页码滑条", load: () => import("./page-scrubber.js") },
  ruler: { name: "尺子", on: "touch", load: () => import("./ruler-view.js") },
  export: { name: "导出", load: () => import("./ui-export.js") },
  import: { name: "导入", load: () => import("./ui-import.js") },
  feedback: { name: "反馈", load: () => import("./ui-feedback.js") },
  recorder: { load: () => import("./recorder.js") },
};

const modules = {};
const broken = new Map();
let listener = null;

function markBroken(key, step, err) {
  const detail = { message: `${key} ${step} ${err}`, stack: String((err && err.stack) || "").slice(0, 300) };
  broken.set(key, detail);
  if (listener) listener(detail);
}

/** 附属模块都有了结果（载入了或者失败了）。值是有没有失败的。 */
export const partsSettled = Promise.all(
  Object.entries(PARTS).map(async ([key, { load }]) => {
    try {
      modules[key] = await load();
    } catch (err) {
      console.error(`parts ${key} 载入失败，别的照常`, err);
      markBroken(key, "载入失败", err);
    }
  })
).then(() => broken.size > 0);

/** 附属模块，没载入是 null。 */
export function part(key) {
  return modules[key] || null;
}

/** 用附属模块建一样东西：``make(模块)`` 的返回值。没载入，或者建的时候抛错，返回 null。 */
export function build(key, make) {
  if (!modules[key]) return null;
  try {
    return make(modules[key]);
  } catch (err) {
    console.error(`parts ${key} 建的时候出错，别的照常`, err);
    markBroken(key, "建的时候出错", err);
    return null;
  }
}

/**
 * 载入时好好的，点开时才抛错：``ui`` 上这几个入口接住，记下来，改用没载入时的那个（UI_WITHOUT），
 * 说一句打不开（B36）。
 */
export function guard(key, ui, ...names) {
  for (const name of names) {
    const open = ui[name];
    ui[name] = function guarded(...args) {
      const where = `parts ${key} ${name} 出错`;
      const without = (err) => {
        markBroken(key, `${name} 出错`, err);
        return UI_WITHOUT[key][name].apply(this, args);
      };
      try {
        const opened = open.apply(this, args);
        return opened instanceof Promise ? opened.catch((err) => (console.error(where, err), without(err))) : opened;
      } catch (err) {
        console.error(where, err);
        return without(err);
      }
    };
  }
}

/** 到现在为止坏了哪些：``{ keys, names, details }``，names 是界面上的叫法，只算 ``chrome`` 这种外框用得到的。 */
export function brokenParts(chrome) {
  const names = [];
  for (const key of broken.keys()) {
    const { name, on } = PARTS[key];
    if (name && (!on || on === chrome)) names.push(name);
  }
  return { keys: [...broken.keys()], names, details: [...broken.values()] };
}

/** 之后再有坏的就调用 ``report({ message, stack })``。 */
export function onBrokenPart(report) {
  listener = report;
}

// ------------------------------------------------------------ 替身
//
// 顶替没建成的部件：什么都没选中、什么都不接，调用的地方不用处处判断有没有。别的文件用到的每一项这里都要有，
// tests/test_parts.py 会对。

const nothing = () => {};
const none = () => null;
const no = () => false;

export const NO_LASSO = {
  missing: true,
  active: false,
  selection: null,
  drag: null,
  aim: nothing,
  choose: nothing,
  canEdit: no,
  cancelDrag: nothing,
  claim: none,
  clear: nothing,
  contextItems: none,
  handler: null,
  handOver: no,
  hits: no,
  menuItems: () => [],
  onDevices: nothing,
  onKey: no,
  run: nothing,
  select: nothing,
  setActive: nothing,
  withoutLocked: (ids) => ids,
};

export const NO_GROUPS = {
  missing: true,
  act: nothing,
  choose: nothing,
  contextItems: none,
  grouping: () => "",
  hit: none,
  inside: none,
  lead: none,
  menuItems: () => [],
  onKey: no,
  takes: no,
  tap: no,
  unlockItems: () => [],
  whole: none,
  wrote: nothing,
};

export const NO_PICTURES = {
  missing: true,
  crop: null,
  drag: null,
  selected: null,
  accepts: no,
  act: nothing,
  at: none,
  awaitPaste: nothing,
  cancelCrop: no,
  cancelDrag: nothing,
  canEdit: no,
  claimOver: (inner) => inner,
  contextItems: none,
  copied: nothing,
  cursorAt: () => "",
  finishCrop: nothing,
  forget: nothing,
  grabWhole: nothing,
  hits: no,
  ids: () => [],
  kept: (stroke) => stroke,
  onEnd: nothing,
  onKey: no,
  onMove: nothing,
  onPaste: nothing,
  pages: () => [],
  place: nothing,
  placeItems: () => [],
  press: none,
  sees: () => true,
  select: nothing,
  show: nothing,
  spotFor: (_stroke, at) => at,
  systemIsNewer: no,
};

export const NO_TEXT = {
  missing: true,
  active: false,
  enabled: false,
  drag: null,
  selected: null,
  session: null,
  cancelDrag: nothing,
  claim: none,
  contextItems: none,
  editingId: none,
  finish: nothing,
  flush: nothing,
  handleAt: none,
  lockedBy: none,
  onDevices: nothing,
  onEnd: nothing,
  onKey: no,
  onMove: nothing,
  press: none,
  select: nothing,
  setActive: nothing,
  setEnabled: nothing,
  tap: nothing,
  textAt: none,
};

export const NO_SCRUBBER = {
  missing: true,
  onView: nothing,
  place: nothing,
  setBoard: nothing,
  setEnabled: nothing,
};

export const NO_FEEDBACK = {
  missing: true,
  followCopy: nothing,
  onMessage: nothing,
  setOnline: nothing,
};

/** 本来是内容的地方写一句。 */
function sorry(text, cls) {
  const node = document.createElement("p");
  node.className = cls;
  node.textContent = text;
  return node;
}

const PANELS = {
  settings: "无法打开白板设置",
  connect: "无法连接其他设备",
  status: "无法显示连接状态",
  more: "无法显示更多选项",
};

/** 三个装在 UI 上的模块（ui.js 的 installParts）没载入时，UI 上这几个别处要用的方法。``this`` 是那个 UI。 */
export const UI_WITHOUT = {
  library: {
    setBoards(boards, currentId, folders) {
      this.boards = boards;
      if (folders) this.folders = folders;
      this.currentBoardId = currentId;
    },
    openBoards() {
      if (this.gallery) this.closeGallery(); // 打开到一半的
      this.message("无法打开白板库", "close");
    },
    openBoard(id) {
      this.actions.onSelectBoard(id);
    },
    dropFolder: () => "",
    boardArrived: nothing,
    closeGallery: nothing,
    renderMain: nothing,
    showDrop: nothing,
    syncFirstSync: nothing,
  },
  settings: {
    togglePanel(kind) {
      if (this.panel) {
        this.panel.node.remove(); // 打开到一半的，还没登记到 overlays.js
        this.panel = null;
      }
      this.message(PANELS[kind], "close");
    },
    librarySettings: () => sorry("无法显示设置", "gallery-empty"),
    backgroundOptions: none,
    closePanel: nothing,
    pairingMessage: nothing,
    placePanel: nothing,
    refreshPanel: nothing,
  },
  touch: {
    closeMore() {
      if (this.pk) this.pk.closePop();
    },
    moreContent: () => sorry("无法显示更多选项", "more-title"),
    placeTouchPanel({ node }) {
      node.style.left = "12px";
      node.style.bottom = `${innerHeight - this.toolbar.getBoundingClientRect().top + 8}px`;
    },
    shellRelease: async () => null,
    buildCorner: nothing,
    connectionContent: none,
    fitCornerName: nothing,
    refreshMore: nothing,
  },
};
