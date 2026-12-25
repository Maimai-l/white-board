BUG = "Mac 深色外观下调整页框时，顶栏被蒙成灰白色（025 第四步）"
FILE = "whiteboard/web/static/css/mac-library.css"
OLD = ':root[data-chrome="bar"] .export-veil { clip-path: inset(var(--top-inset) 0 0 0); }'
NEW = ""
TESTS = ["tests/e2e/test_mac_export.py::test_adjusting_the_pages_leaves_the_title_bar_as_it_is"]
