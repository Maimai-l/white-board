BUG = "写到一半换了界面，没提交的字没了（045）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "if (this.midway() || !(await macAnswers()) || this.midway()) {"
NEW = "if (!(await macAnswers())) {"
TESTS = ["tests/e2e/test_web_bundle.py::test_words_not_sent_yet_are_kept"]
