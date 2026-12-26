# 本地和 CI 跑同一套命令：CI 的每个 job 调用这里同名的目标
# （docs/design/ci-and-updates.zh-CN.md 第 2.5 节）。
#
#   make deps    装测试依赖（从锁文件 requirements-test.lock）和 Chromium
#   make lock    改了 requirements*.txt 之后重新生成锁文件（要有 uv）
#   make fast    不开浏览器的检查（checks + unit + js），一分钟以内
#   make test    全部测试（不含 webkit 和 iPad 外壳）
#   make backlog 没做完的需求和状态
#   make e2e PYTEST_ARGS="-k sync -x"   给 pytest 加参数

PY ?= python3
PYTEST_ARGS ?=
LOCK_ARGS ?=
REPORTS ?= reports

.PHONY: backlog changelog deps lock checks unit e2e webkit js inksync fast test plan e2e-durations replay explore

deps:
	$(PY) -m pip install --require-hashes -r requirements-test.lock
	$(PY) -m playwright install chromium

# 输入是 requirements.txt、requirements-package.txt、requirements-test.txt；生成的锁文件不要手改。
# 已锁的版本尽量不动；升级用 make lock LOCK_ARGS="--upgrade-package aiohttp" 或 LOCK_ARGS=--upgrade
lock:
	$(PY) tools/lock_deps.py $(LOCK_ARGS)

# ruff 的规则和行宽在 ruff.toml 里；格式不对时跑 make format。ruff 管不到的 except / catch 由
# tests/test_no_silent_catch.py 检查（docs/backlog/008-swallowed-errors.md）
format:
	$(PY) -m ruff format .

checks:
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .
	$(PY) -m pytest tests/test_release_notes.py tests/test_ci_plan.py tests/test_dependency_lock.py -q $(PYTEST_ARGS)

unit:
	$(PY) -m pytest tests --ignore=tests/e2e -q --junitxml=$(REPORTS)/unit.xml $(PYTEST_ARGS)

# SHARD=2/3：只跑三份里的第二份（CI 分三台机器并行），报告叫 e2e-2.xml
e2e:
	$(PY) -m pytest tests/e2e -q $(if $(SHARD),--shard=$(SHARD)) --junitxml=$(REPORTS)/e2e$(if $(SHARD),-$(firstword $(subst /, ,$(SHARD)))).xml $(PYTEST_ARGS)

# 按 reports/e2e*.xml 重新算各个测试文件的时长（分片用），写进 tests/e2e/durations.json
e2e-durations:
	$(PY) tools/e2e_durations.py $(REPORTS)/e2e*.xml > tests/e2e/durations.json

# iPad 上的 Safari 和 Mac 应用的窗口（WKWebView）都是 WebKit：带 @pytest.mark.webkit 的用例用它再跑一遍。
# 要多跑一条，就在那个用例上面加这个标记；标记拼错了 --strict-markers 会报错，不会悄悄不跑
webkit:
	WB_BROWSER=webkit $(PY) -m pytest tests/e2e -q -m webkit --strict-markers --junitxml=$(REPORTS)/webkit.xml $(PYTEST_ARGS)

js:
	node --test tests/js/*.test.mjs

# inksync 单独安装、单独测：确认它不依赖白板应用（CI 里装的是 ./packages/inksync）
inksync:
	cd packages/inksync && $(PY) -m pytest tests -q --junitxml=../../$(REPORTS)/inksync.xml $(PYTEST_ARGS)

fast: checks unit js

# 把用户报过的 bug 放回代码里，测试必须抓住（tools/replays/，一条一个文件）；发正式版前跑，全部跑一遍要一小时左右，
# 所以平时在 CI 上分四台机器跑（test-audit.yml）。只跑几条：make replay REPLAY=<id 里的一段>；只跑一份：SHARD=2/4
replay:
	$(PY) tools/bug_replay.py $(if $(SHARD),--shard $(SHARD)) $(REPLAY)

# 不按写好的步骤走：随机操作界面、发异常请求、把同步消息改坏，看会不会出没想到的错。每样跑 SECONDS 秒，约十分钟
SECONDS ?= 60
explore:
	$(PY) tools/explore/messages.py $(SECONDS)
	$(PY) tools/explore/api.py $(SECONDS)
	for role in mac ipad; do for board in note doc; do \
	  $(PY) tools/explore/browser.py $(SECONDS) --role $$role --board $$board || exit 1; done; done

test: checks unit js inksync e2e

# 没做完的需求（docs/backlog/）；连完成的一起看：make backlog ALL=--all
backlog:
	@$(PY) tools/backlog.py $(ALL)

# 发正式版前：把 changelog.d/ 里的条目收进 CHANGELOG.md
changelog:
	$(PY) tools/changelog.py collect

# 看某些改动在 CI 里会跑哪些 job：make plan FILES="whiteboard/app.py docs/a.md"
plan:
	$(PY) tools/ci_plan.py --dry-run --changed $(FILES)
