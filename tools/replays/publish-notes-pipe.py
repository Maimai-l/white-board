BUG = "一批提交太多时，写更新说明那一步失败，alpha 发不出去"
FILE = ".github/workflows/ci.yml"
OLD = """git log --no-merges -n 60 --format='- %s' "$last..$GITHUB_SHA" > notes.md"""
NEW = """git log --no-merges --format='- %s' "$last..$GITHUB_SHA" | head -n 60 > notes.md"""
TESTS = ["tests/test_appcast.py::test_a_large_batch_of_commits_still_gets_update_notes"]
