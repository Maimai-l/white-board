BUG = "编辑时停下来想一会儿，文字框就被别的设备抢走（审校 029 补测试时发现）"
FILE = "whiteboard/web/static/js/app.js"
OLD = """        this.editReport = setInterval(() => {
          this.viewSent = null;
          this.reportView();
        }, EDIT_REPORT_MS);"""
NEW = "        this.editReport = 0;"
TESTS = ["tests/e2e/test_edit_lock.py::test_a_device_that_silently_drops_off_gives_up_the_lock_within_ten_seconds"]
