BUG = "不认识的内容旁边打字，字号按它的外框算，大得离谱（034 第 12 条）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "if (!kindOf(stroke).traced ||"
NEW = "if (isText(stroke) ||"
TESTS = ["tests/e2e/test_content_kinds.py::test_text_typed_beside_unknown_content_does_not_take_its_height"]
