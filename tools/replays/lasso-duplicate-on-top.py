BUG = "套索复制的那份和原来叠在一起，看不出来（审校 13）"
FILE = "whiteboard/web/static/js/lasso.js"
OLD = "const DUPLICATE_PX = 24;"
NEW = "const DUPLICATE_PX = 0;"
TESTS = ["tests/e2e/test_lasso_on_screen.py::test_a_duplicate_is_drawn_beside_the_original_not_on_top_of_it"]
