BUG = "Mac 上打开白板库马上关掉，没有淡出，停一下整个就没了（test_motion 偶发失败查出来的，2026-12-25）"
FILE = "whiteboard/web/static/css/motion.css"
OLD = ".gallery.leaving { animation: fade-out var(--t-leave) var(--ease-in) forwards !important; }"
NEW = ".gallery.leaving { animation: fade-out var(--t-leave) var(--ease-in) forwards; }"
TESTS = ["tests/e2e/test_motion.py::test_the_library_fades_out_when_closed_right_after_opening"]
