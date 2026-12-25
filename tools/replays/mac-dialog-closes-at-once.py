BUG = "Mac 上关掉导出和确认框，暗底淡出了，对话框自己不淡，停一下就没了（test_motion 偶发失败查出来的，2026-12-25）"
FILE = "whiteboard/web/static/css/motion.css"
OLD = ".scrim.leaving > .export-dialog { animation: shrink-out var(--t-leave) var(--ease-in) forwards !important; }"
NEW = ".scrim.leaving > .export-dialog { animation: shrink-out var(--t-leave) var(--ease-in) forwards; }"
TESTS = ["tests/e2e/test_motion.py::test_menus_panels_and_dialogs_fade_out_instead_of_vanishing"]
