BUG = "细笔写的字导出成 PDF，放大看边缘一节一节的（043 查笔迹时发现）"
FILE = "whiteboard/inkpdf.py"
OLD = "QUANT = 16  # 坐标网格：1/16 pt"
NEW = "QUANT = 4"
TESTS = ["tests/test_docs.py::test_thin_ink_in_the_pdf_has_smooth_edges"]
