BUG = "编辑器里还有没发出去的字，框被别的设备删了，字就没了"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "    else this.onInput();\n  }\n"
NEW = "    else this.closeEditor();\n  }\n"
TESTS = ["tests/e2e/test_offline_text.py::test_words_not_sent_yet_survive_the_box_being_deleted"]
