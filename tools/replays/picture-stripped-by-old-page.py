BUG = "035：1.3.3 的页面不认识图片，挪一下、撤销一下，图片只剩一个外框，再也显示不出来"
FILE = "packages/inksync/inksync/hub.py"
OLD = 'models.with_needed(one, self.strokes.get(one["id"]) or self.gone.get(one["id"]))'
NEW = "one"
TESTS = [
    "tests/test_pictures.py::test_a_page_that_does_not_know_pictures_moves_one_without_losing_it",
    "tests/test_pictures.py::test_undo_on_a_page_that_does_not_know_pictures_brings_the_picture_back",
]
