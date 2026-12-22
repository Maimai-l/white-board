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

# iPad 上是 Safari（WebKit）：挑一组覆盖主要流程的用例再用 WebKit 跑一遍
WEBKIT_CASES = test_drawing_syncs_both_ways or test_undo_erase_and_clear \
  or test_touch_pans_by_default_and_only_pencil_draws \
  or test_strokes_survive_a_reload_without_id_collisions \
  or test_board_switch_and_settings_follow \
  or test_offline_drawing_is_flushed_after_server_restart \
  or test_picker_is_only_on_ipad or test_pencilkit_picker_drives_the_board \
  or test_undo_and_redo_round_trip or test_bite_syncs_and_undoes \
  or test_a_board_that_cannot_be_read_opens_read_only_until_unlocked \
  or test_text_fields_can_take_typing_on_the_ipad \
  or test_a_device_that_opens_the_board_later_draws_the_text_already_on_it \
  or test_the_editor_ignores_the_placeholder_break_webkit_puts_inside_a_span \
  or test_drag_a_box_type_and_it_appears_on_the_other_device \
  or test_menus_panels_and_dialogs_fade_out_instead_of_vanishing \
  or test_pan_render \
  or test_a_closing_menu_does_not_get_in_the_way \
  or test_tapping_a_card_opens_that_board \
  or test_a_board_can_be_renamed_by_typing_on_the_ipad \
  or test_ipad_follows_a_sketch_and_returns \
  or test_sketch_page_starts_over_when_the_sketch_is_ended_elsewhere \
  or test_a_board_can_be_filed_and_unfiled_from_the_folder_dialog_on_the_ipad \
  or test_shortcuts_do_not_reach_the_board_while_typing \
  or test_mac_offline or test_devices

.PHONY: backlog changelog deps lock checks unit e2e webkit js inksync fast test plan e2e-durations replay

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

webkit:
	WB_BROWSER=webkit $(PY) -m pytest tests/e2e -q -k "$(WEBKIT_CASES)" --junitxml=$(REPORTS)/webkit.xml $(PYTEST_ARGS)

js:
	node --test tests/js/*.test.mjs

# inksync 单独安装、单独测：确认它不依赖白板应用（CI 里装的是 ./packages/inksync）
inksync:
	cd packages/inksync && $(PY) -m pytest tests -q --junitxml=../../$(REPORTS)/inksync.xml $(PYTEST_ARGS)

fast: checks unit js

# 把用户报过的 bug 放回代码里，测试必须抓住（tools/bug_replay.py）；发正式版前跑，十几分钟
replay:
	$(PY) tools/bug_replay.py $(REPLAY)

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
