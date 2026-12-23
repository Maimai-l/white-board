BUG = "只导出几页，藏起来的图层显示出来了（033 的 B22）"
FILE = "whiteboard/pdfpages.py"
OLD = "    left_out.carry_layers()\n"
NEW = ""
TESTS = ["tests/test_export_left_out.py::test_hidden_layers_stay_hidden_and_other_pages_layers_stay_out"]
