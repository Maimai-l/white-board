"""把内核故意改坏一处，看测试抓不抓得住。在临时目录的副本里改，不动这里的源码。

    python kernel/tests/mutations.py              # 全部，第一次要多编译一遍依赖
    python kernel/tests/mutations.py 没动过的字也删了重打

有一处没有测试失败，退出码就是 1。源码改了、对不上要换的那一句时直接报错。"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KERNEL = Path(__file__).resolve().parent.parent
# 名字: (文件, 原来的, 改坏的)
MUTATIONS = {
    "粗体的位置把一个字切成两半": ("src/item.rs", "        whole.push(start);", "        whole.push(place);"),
    "删除不看见没见过": (
        "src/item.rs",
        "        !self.seen.covers(&self.edits)",
        "        self.seen.is_empty()",
    ),
    "遮罩不认照哪次形状擦的": (
        "src/item.rs",
        "self.mask.as_ref().filter(|mask| mask.value.on == self.shape.at)",
        "self.mask.as_ref()",
    ),
    "接不上也当成接上了": (
        "src/clock.rs",
        "before.upto.get(end.replica) >= from.upto.get(end.replica) && skipped",
        "skipped",
    ),
    "找缺的时候漏掉紧接着的一刻": (
        "src/board.rs",
        "(from.upto.get(*replica) + 1, Box::default())",
        "(from.upto.get(*replica) + 2, Box::default())",
    ),
    "合进来的不接着存": (
        "src/board.rs",
        "        self.unsaved.items.insert(item.id.clone());",
        "        if self.items.contains_key(&item.id) { self.unsaved.items.insert(item.id.clone()); }",
    ),
    "中间坏了当成没写完": (
        "src/disk.rs",
        "if any_part(file, place.length + 1, length).map_err(failed)? {",
        "if false {",
    ),
    "没写完的后面接着写": ("src/disk.rs", "(place.length == length).then_some(place)", "Some(place)"),
    "列白板时不看后面改的名字": (
        "src/disk.rs",
        'if out.is_null() || !part.head["meta"].is_null() {',
        "if out.is_null() {",
    ),
    "一直接着写不整理": ("src/disk.rs", "self.length - self.base > self.base.max(ROOM)", "false"),
    "库顺手清掉空了的粗体标记": ("src/words/doc.rs", "cleanup_formatting = false", "cleanup_formatting = true"),
    "合进来的分组不告诉网页": (
        "src/board.rs",
        "tags.push(Tag::of(&after));",
        "tags.extend(Some(Tag::of(&after)).filter(|_| false));",
    ),
    "撤销删除带回旧的分组": (
        "src/item.rs",
        "        let mut changed = self.color.set(at, draft.color)",
        "        self.mark(at, draft.marks.clone());\n        let mut changed = self.color.set(at, draft.color)",
    ),
    "分组不存": ("src/wire.rs", "if plain && item.group.at == item.n.at", "if true || item.group.at == item.n.at"),
    "单独先到的不记": (
        "src/clock.rs",
        "        logs.for_each(|(id, log)| self.note(id, log));",
        "        drop(logs);",
    ),
    "只比时钟不看谁见过谁": (
        "src/clock.rs",
        "self.last = self.last.max(time);",
        "let _ = time;",
    ),
    "文字后到的盖前面的": (
        "src/words/mod.rs",
        '        doc.import(&other.blob).ok_or("收到的文字读不出来")?;',
        "        let newer = other.heads.latest() > self.heads.latest();\n"
        "        return Ok(newer.then(|| other.clone()));",
    ),
    "重发的新建把删掉的带回来": (
        "src/board.rs",
        "Some(item) if item.alive() || !keep_order => continue",
        "Some(item) if item.alive() => continue",
    ),
    "合并后不告诉网页更新": (
        "src/board.rs",
        "updated.push(after.clone());",
        "",
    ),
    "同序号不按 id 排": (
        "src/item.rs",
        "(self.n.value, &self.id).cmp(&(other.n.value, &other.id))",
        "self.n.value.cmp(&other.n.value)",
    ),
    "新建的字不用从内容算的号": (
        "src/words/mod.rs",
        "let doc = Doc::new(Peer::First(hash))?;",
        "static COUNT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(1);\n"
        "let once = COUNT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);\n"
        "let _ = hash; let doc = Doc::new(Peer::Device(once))?;",
    ),
    "位置跟着大小走": (
        "src/item.rs",
        "| mine.corner.join(&theirs.corner)",
        "| { if theirs.size.at > mine.size.at { mine.corner = theirs.corner.clone(); } mine.corner.join(&theirs.corner) }",
    ),
    "换行不看对不对得上": (
        "src/item.rs",
        "self.auto.value || self.breaks.value.of != self.layout()",
        "self.auto.value",
    ),
    "没动过的字也删了重打": (
        "src/words/diff.rs",
        "let blocks = shortest(from, to).unwrap_or_else(",
        "let blocks = None.unwrap_or_else(",
    ),
    "删板的当成都见过了": (
        "src/board.rs",
        "        self.meta.seen.join(&self.have);",
        "        self.meta.seen = Have::of(self.have.upto.clone()); for item in self.items.values() { self.meta.seen.upto.join(&item.log); }",
    ),
    "删掉的页上有新写的也不回来": (
        "src/board.rs",
        "is_some_and(|page| item.alive() || !page.seen.covers(&item.edits))",
        "is_some_and(|_| false)",
    ),
    "擦完最后一笔页又没了": (
        "src/board.rs",
        "            page.revive(at);\n",
        "            let _ = (&page, at);\n",
    ),
    "插在同一页后面的先插的在前": (
        "src/pages.rs",
        "(b.at, b.id).cmp(&(a.at, a.id))",
        "(a.at, a.id).cmp(&(b.at, b.id))",
    ),
    "接在删掉的页后面的跑到最后": (
        "src/pages.rs",
        "                stack.extend(after.get(one.id).into_iter().flatten().rev());",
        "                if one.visible {\n                    stack.extend(after.get(one.id).into_iter().flatten().rev());\n                }",
    ),
    "没挪过的重新归页": (
        "src/item.rs",
        "            if kept.same_spot(like) {",
        "            if kept.same_spot(like) && false {",
    ),
    "橡皮的位置不换成页内的": (
        "src/board.rs",
        "                        slide(&mut chains, (-x, -y));",
        "                        slide(&mut chains, (x * 0, y * 0));",
    ),
    "旧页面挪过以后不认识的字段没了": (
        "src/board.rs",
        "completed(raw, known.as_ref(), back)",
        "completed(raw, None, back)",
    ),
    "图片的位置和裁剪当成一样": (
        "src/item.rs",
        "mine.corner.join(&theirs.corner) | mine.rest.join(&theirs.rest),",
        "{\n                if theirs.corner.at > mine.corner.at || theirs.rest.at > mine.rest.at {\n"
        "                    *mine = theirs.clone();\n                }\n                true\n            }",
    ),
    "不认识的种类自己的遮罩不跟着页挪": (
        "src/things.rs",
        "    slide(&mut chains, shift);\n",
        "    slide(&mut chains, (0, 0));\n",
    ),
    "半个表情让整批操作作废": (
        "src/things.rs",
        "        Cow::Owned(fixed) => serde_json::from_str(&fixed),",
        "        Cow::Owned(_) => Err(exc),",
    ),
    "文件头里少写后来几段有的改动": (
        "src/disk.rs",
        '        out.have.join(&Have::parse(&part.head["have"])?);',
        '        out.have = Have::parse(&part.head["have"])?;',
    ),
    "对方什么都不缺也读内容": (
        "src/kernel.rs",
        "(!theirs.includes(have)).then(",
        "(!theirs.includes(have) || true).then(",
    ),
    "照旧版面写的当成照现在的": (
        "src/board.rs",
        ".and_then(|name| self.old_layout(name));",
        ".and_then(|name| self.old_layout(name).filter(|_| false));",
    ),
    "删掉的页写回来以后不重排": (
        "src/board.rs",
        "if old.is_some() && self.arrange() {",
        "if false && self.arrange() {",
    ),
    "位置凑巧一样就放回删掉的页": (
        "src/item.rs",
        "like.filter(|like| layout.has(like.page()))",
        "like",
    ),
    "行距不合并": (
        "src/item.rs",
        "mine.spacing.join(&theirs.spacing)",
        "false",
    ),
}


def failing(copy: Path) -> list:
    """改坏之后失败的测试。编译不过也算抓不住：那说明改法过时了。后面的照样跑。"""
    target = os.environ.get("CARGO_TARGET_DIR", copy.parent / "target")
    env = {**os.environ, "CARGO_TARGET_DIR": f"{target}-mutations"}
    command = ["cargo", "test", "-j2", "--no-fail-fast", "--tests"]
    done = subprocess.run(command, cwd=copy, env=env, capture_output=True, text=True)
    if "test result" not in done.stdout:
        print(f"编译不过，改法过时了：\n{done.stderr[-3000:]}")
        return []
    lines = done.stdout.splitlines()
    return [line.split()[1] for line in lines if line.startswith("test ") and line.endswith("FAILED")]


def main() -> int:
    names = sys.argv[1:] or list(MUTATIONS)
    if unknown := [name for name in names if name not in MUTATIONS]:
        sys.exit(f"没有这几处改法（名字里有空格的要加引号）：{unknown}")
    missed = []
    for name in names:
        path, old, new = MUTATIONS[name]
        with tempfile.TemporaryDirectory() as root:
            # 旧文件的测试要读 ../tests/fixtures/compat
            shutil.copytree(KERNEL.parent / "tests/fixtures/compat", Path(root) / "tests/fixtures/compat")
            copy = Path(root) / "kernel"
            shutil.copytree(KERNEL, copy, ignore=shutil.ignore_patterns("target", "build", ".build"))
            source = (copy / path).read_text("utf-8")
            assert source.count(old) == 1, f"{name}：{path} 里要换的那句现在有 {source.count(old)} 处"
            (copy / path).write_text(source.replace(old, new), "utf-8")
            caught = failing(copy)
        print(f"{name}：{'、'.join(caught) or '没抓住'}", flush=True)
        missed += [] if caught else [name]
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
