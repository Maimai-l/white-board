BUG = "035：断线时放的图片，关掉页面再打开，别的设备上永远是灰框"
FILE = "packages/inksync/inksync/web/picture-upload.js"
OLD = "const kept = await this.cache.keep(KEY + src, { type: blob.type, data, at: Date.now() });"
NEW = "const kept = true;"
TESTS = ["tests/e2e/test_pictures.py::test_a_picture_put_down_offline_survives_closing_the_page"]
