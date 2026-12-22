# 更新日志的条目

每个分支加一个 `<分支短名>.md`，只有小节和条目，英文，写法见 [docs/changelog-style.md](../docs/changelog-style.md)：

```markdown
### Fixed

- Export: Text in exported PNG files showed the wrong letters.
```

发正式版时 `make changelog` 把它们收进 `CHANGELOG.md`。
