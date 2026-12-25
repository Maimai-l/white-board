BUG = "035 审查：断线时选文件放的图，连上之前文件删了或改了，就一直传不上去"
FILE = "packages/inksync/inksync/web/picture-upload.js"
OLD = "blob: new Blob([data], { type: blob.type }), size, tries: 0 });\n      this.pump();"
NEW = "blob, size, tries: 0 });\n      this.pump();"
TESTS = [
    "tests/e2e/test_pictures.py::test_a_chosen_file_that_is_gone_by_the_time_it_is_sent",
]
