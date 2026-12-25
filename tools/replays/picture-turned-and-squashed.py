BUG = "035 审查 A1：方向写在 XMP 里或者写在 PNG、WebP 里的图，放上去转了 90 度又压扁"
FILE = "packages/inksync/inksync/web/picture-upload.js"
OLD = "(!this.local && unsureOfTurn(bytes))"
NEW = "(!this.local && !bytes)"
TESTS = [
    "tests/e2e/test_pictures.py::test_a_picture_with_its_turn_written_beside_it_is_upright_everywhere",
]
