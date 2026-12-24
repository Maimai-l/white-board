BUG = "按 Esc 关上白板库，那一下又落到白板上，把选中的取消了（2026-12-22 审校）"
FILE = "whiteboard/web/static/js/overlays.js"
OLD = "  if (!top.through || !top.through(event)) event.stopImmediatePropagation();\n  if (isComposing(event)) return; // 输入法选词时的 Esc 是取消选词\n  if (escape) {\n    event.preventDefault();\n"
NEW = "  if (!escape) event.stopImmediatePropagation();\n  if (isComposing(event)) return; // 输入法选词时的 Esc 是取消选词\n  if (escape) {\n"
TESTS = [
    "tests/e2e/test_keys_behind.py::test_delete_in_the_library_does_not_delete_the_ink_selected_behind_it",
]
