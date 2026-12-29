English | [简体中文](format.zh-CN.md)

# Board File Format (.wbz)

A `.wbz` file stores one board. Its content is zlib-compressed UTF-8 JSON; each stroke's point list is additionally encoded in a compact binary format.

Board content is always vector data. Thumbnails and exported images are separate files and are never read back as content.

This document describes file format 2 (inksync 0.2 and later). Files in format 1 (1.0.x) are still read; see [Reading 1.0.x files](#reading-10x-files).

## Storage directory

A storage directory holds one space (inksync's `FileStorage`). The whiteboard app's storage directory is the user space; the spaces of installed apps are under its `spaces/`.

```
<storage directory>/
├── boards/<board id>.wbz        one file per board: the only source of metadata and strokes
├── index.sqlite                 index: each board's metadata, rebuildable from the board files at any time
├── space.json                   per-space data: folder list, order, current board (not rebuildable)
├── thumbs/<board id>.png        thumbnails for the library (not content)
├── docs/<board id>.<ext>        originals of document boards (PDF or image), never modified
├── docs/picture-<name>.<ext>    pictures on boards; see [Picture files](#picture-files)
├── unused-pictures.json         pictures that no board uses, and for how long
├── spaces/<app name>/           spaces of installed apps, with the same boards/, index.sqlite, space.json
├── apps/<app name>/             static files of installed apps; see embed.md
├── backups/upgrade/<...>/       data copied after a version change; see [Backups](#backups)
├── backups/originals/           originals shared by the backups on disks without hard links
├── backups/locked/<id>-<time>.wbz   read-only board files copied before unlocking
├── recordings/<time>[-<name>].json  input recordings; see recording.md
├── .last-version                version that last opened the directory; see [Backups](#backups)
├── .lock                        process ID and host name of the process that has the directory open
└── index.v1.json                the 1.0.x index, renamed after migration and no longer read or written
```

| Platform | Default storage directory |
| --- | --- |
| macOS | `~/Library/Application Support/Whiteboard/boards-data` |
| Windows | `%APPDATA%\Whiteboard\boards-data` |
| Linux | `$XDG_DATA_HOME/whiteboard/boards-data` (default `~/.local/share/whiteboard/boards-data`) |

The storage directory can be changed in the Mac's board settings, or set for one run with `run.py --data-dir`.

`.wbz` files and `space.json` are written atomically: the data goes to a temporary file in the same directory, is flushed with `fsync`, and then replaces the target.

Temporary files are named `.tmp-<host tag>-<process ID>-<random>`. Opening the storage directory removes those whose process ended during the write. Files still being written are left alone. Files of unknown origin (written by an older version or another computer) are removed only after 24 hours.

### One process at a time

A storage directory is open in one process at a time. The process holds an exclusive `flock` on the directory itself; the operating system releases it when the process ends, including after a crash.

- A second process waits up to 5 s for the first one to finish, then fails to start with `inksync.dirlock.StorageBusyError`. `.lock` contains the holder's process ID and host name; replacing or deleting it does not affect the lock. Only on a disk where directories cannot be locked is `.lock` locked instead.
- The same process may open a directory more than once. Directories are identified by device and inode, not by path.
- If the directory is read-only or its disk does not support locks (some network disks), it is opened without a lock and a warning is logged. If the holder recorded in `.lock` no longer runs on this computer, the directory is opened as well.

### Files changed by other programs

A board file can change while the application runs, for example when a sync service replaces it or a backup is restored. Before replacing a file, `FileStorage` compares it with the version it last read or wrote. Only the content counts; a changed modification time alone is ignored.

- Saving a board: the outside version is first stored as a new board named `<name> 在别处改过的版本 <MM-DD HH:MM>` (“version changed elsewhere”, with the modification time of that file). If it cannot be stored, nothing is written and the save is retried. A version that cannot be parsed is stored byte for byte. Nothing is stored if the outside version is one that the current content continues from and every stroke and image in it is still present. If the file changes again within 10 minutes, the new version is merged into the same board: the strokes of both are kept, and a stroke present in both takes the later form. A separate board is stored instead when that board has been opened or edited, when the metadata differs, or when text would be lost.
- Renaming or filing a board that is not open: only the changed fields are applied to the metadata now in the file. If the file is missing, nothing is changed.
- Deleting a board permanently: the outside version is stored as a new board first. A file that cannot be read is moved to `backups/locked/`. For boards in the trash, the metadata is read again whenever the board list is built, so a board restored on another computer is not deleted when its time is up.
- A board is open without unsaved changes and its file is replaced: this is noticed within seconds, and also checked before the board leaves memory and before the application quits. [Version numbers](#version-numbers), not times, decide which one is newer.
  - The file continues from the content in memory: it is left alone. So is a file whose order cannot be determined but which has every stroke in memory, the same canvas and the same image layers.
  - The file is an older version that the content in memory continues from: the content in memory is written back. If the older version has strokes that are no longer present, it is stored as a new board. This happens at most 3 times while the board stays open, then again at the next change, release or quit.
  - The order cannot be determined: the file is left alone and the content in memory is stored as a new board, named as above. The same applies if the file still cannot be parsed when the application quits.
  - When the file is left alone, devices showing the board keep showing the previous content until it is opened again. If someone writes on it before that, the save follows the first rule.
  - A missing file is not written again; the content stays in memory until the file returns or the application quits.
- A board is open read-only and its file returns or becomes readable: it is read again within seconds, and the devices showing it receive the new content.
- An entry named like a board that is not a regular file, such as a pipe, is skipped and never read.
- `space.json`: the file is read again, and only the key being set is changed. A file that cannot be read (for example, not downloaded yet) is left alone: changes stay in memory and are merged into the file once it can be read; if that never happens before the application quits, they are lost and the log names the keys. A file whose content is damaged is renamed to `space.unreadable-<time>.json` before a new one is written.

### Version numbers

Every write of a board file creates a version number, including changes without an operation ID such as renaming, filing or inserting pages. It consists of `@`, a digest of the content (8 characters) and 4 random characters, all from `A–Z a–z 0–9 - _`. The digest is the BLAKE2b hash (6 bytes, base64url) of the JSON text without `cids`.

Version numbers are stored in `cids` after the operation IDs, oldest first, at most 1000. They name the versions this content continues from; the last one belongs to the file itself. If the last number does not match the digest (version 1.3.1 changed the file; it keeps these numbers as they are), or the file has none, the number of the file is the digest alone, and a file written after it records that number.

When a version from another program or computer has been stored separately, its numbers are added to the newly written file, which marks those versions as handled. If neither file has version numbers, operation IDs decide: a file whose operation IDs are the beginning of the other's, and whose `updated` is not later, is the older version.

## Index (`index.sqlite`)

The index holds each board's metadata, so board lists can be shown without decompressing every `.wbz` file.

| Item | Description |
| --- | --- |
| Tables | `boards(id TEXT PRIMARY KEY, meta TEXT, mtime REAL)`: the metadata as JSON and the board file's modification time. `gone(id, meta, mtime, since)`: boards whose file was missing at startup, and when that was noticed. |
| Reading | Loaded into memory at startup; queries then read memory only. |
| Writing | Row by row (SQLite WAL mode), in order, by one dedicated thread. |
| Check at startup | The set of file names in `boards/` and each file's modification time are compared with the index: new files and files whose time differs are read again, rows whose file is gone move to `gone` and leave the board list. If the file returns, the board is listed again without a restart; until then, opening it by ID gives a read-only board (`missing`), and its ID cannot be used for a new board. After 30 days, or when the board is deleted, the row is removed. A file that cannot be read keeps its place in the list, is not written to the index and is read again later. If the process exits before the index is written, the next start catches up this way. |
| Missing or damaged | Rebuilt from all board files. |
| Cannot be opened | When the directory is read-only or the disk is full, the index is kept in memory for this run and the file is left as it is. |

The index can be deleted at any time; it is rebuilt at the next start without losing any content. Only the memory of missing boards (`gone`) is lost.

## Per-space data (`space.json`)

`space.json` holds small data that cannot be rebuilt from the board files. It is written on every change and is limited to 1 MB. The whiteboard app's user space uses these keys:

| Key | Description |
| --- | --- |
| `folders` | Folder names, including empty folders. |
| `order` | A list of board IDs: the order of the library's manual sort. Boards not in the list come first, newest `created` first. |
| `current` | The ID of the current board. |

### Folders

Folders have one level and cannot be nested. A folder is identified only by its name; there is no separate folder ID.

- A board records its folder's name in `meta.data.folder`. A board outside any folder has no such key.
- `space.json` keeps the folder list in `folders` as well, because an empty folder has no board to record it.
- A name that appears in a board's `data.folder` but not in `folders` is added to `folders` when the storage directory is opened. Boards in the trash do not count.
- Renaming a folder rewrites `data.folder` of every board in it; deleting a folder only removes the name from the list, and its boards move out of the folder. No board is deleted. Boards in the trash keep the deleted folder's name.
- Folder names are trimmed and are at most 64 characters.

### Trash

A deleted board stays in its file and in the index, with the time it was deleted (Unix seconds) in `meta.data.trashed`. A board not in the trash has no such key.

- `current` never names a board in the trash. When the storage directory is opened and it does, the first board in order that is not in the trash becomes current; a new empty board is created if there is none.
- Restoring a board removes `data.trashed`. If its `data.folder` is not in `folders`, the name is added again.
- Boards in the trash for more than 30 days are deleted permanently, with their thumbnail and document original. Pictures on them follow their own rule; see [Picture files](#picture-files).
- A `.wbz` file imported from elsewhere is never in the trash and never in a folder.

## File structure

A `.wbz` file contains the result of `zlib.compress(json_utf8, 6)` applied to the following object.

```jsonc
{
  "v": 2,
  "meta": {
    "id": "49b773c7c7c2",
    "name": "",
    "created": 1758000000.0,
    "updated": 1758000123.4,
    "canvas": {"mode": "infinite"},
    "background": {"pattern": "grid"},
    "layers": [],
    "data": {"folder": "Math"}
  },
  "strokes": [
    {
      "id": "c3f1a2-7k-1f",
      "tool": "pen",
      "color": "#1b1b1f",
      "w": 3.0,
      "n": 42,
      "dev": "ipad",
      "cut": 2,
      "m": [[5, 120, 40, 180, 40]],
      "p": "A6ABwAKABAiZ1QG2ev8="
    }
  ]
}
```

| Field | Type | Description |
| --- | --- | --- |
| `v` | integer | File format version: 3 when the board has text boxes, otherwise 2. See [File version and incomplete reads](#file-version-and-incomplete-reads). |
| `meta` | object | Board metadata. See [meta fields](#meta-fields). |
| `strokes` | array | Strokes. See [Stroke fields](#stroke-fields). |
| `cids` | array of strings | Optional. IDs of the operations most recently accepted on this board, at most 5000, newest last. A batch from a paired iPad has an ID of the form `sync.<source>.<batch>`; the last batch of each source is kept in addition to the 5000. They are followed by version numbers (see [Version numbers](#version-numbers)). The operation IDs identify an operation that is sent again; see [protocol.md](protocol.md#operation-rules). Saved in the same write as `strokes`. Not written for a new board that has accepted no operation, and removed when a board is duplicated, imported or exported as `.wbz`. Version 1.3 and earlier ignore it and leave it out when they save changed content. |

### meta fields

`meta` describes the board itself. The server normalizes it with `inksync.models.sanitize_meta` on every read and write; unknown fields are dropped.

| Field | Type | Values and limits |
| --- | --- | --- |
| `id` | string | `^[A-Za-z0-9_-]{1,64}$`, unique within the space. New boards use 12 hexadecimal characters. The file name is `<id>.wbz`. |
| `name` | string | Trimmed, at most 64 characters. An empty string means “unnamed”; the interface shows a default name. |
| `created` | number | Creation time, Unix seconds. |
| `updated` | number | Time of the last accepted operation, Unix seconds. Renaming and filing do not change it. |
| `canvas` | object | `{"mode":"infinite"}` (extends in four directions); `{"mode":"column","width":W}` (fixed width, extends downward; the whiteboard app's note boards use 1000); `{"mode":"fixed","width":W,"height":H}` (fixed size). W and H are 1 to 10000000. Set at creation and cannot change. Invalid values become `infinite`. |
| `background` | object | `pattern`: `blank`, `grid`, `lines` or `dots` (`grid` if invalid); `paper`: optional paper color `#rrggbb`. |
| `layers` | array | Image layers, at most 1000, drawn in order. Each is `{src, x, y, width, height?, z?, sheet?}`: `src` is a same-origin path (starting with a single `/`, without `..`, `\` or a scheme), at most 512 characters, and may contain `{w}` (replaced by 640, 1024, 1600 or 2400 according to the displayed width); `x`, `y`, `width`, `height` are in board coordinates; without `height` the image's aspect ratio is used; `z: "above"` draws the layer above the ink; `sheet: true` draws it as a page with a shadow, and then `src` may be omitted: a blank sheet showing the board's background pattern. If any item is invalid, the whole array is treated as empty. |
| `data` | object | The host's own fields, at most 16 KB as JSON. The whiteboard app uses `folder` (folder), `doc` (document board original; see [Document boards](#document-boards)) and `trashed` (see [Trash](#trash)); boards created by an app in 1.0.1 also have `app`. |
| `moves` | array | Present only after pages were inserted into or deleted from a document board; the last 40 changes. Each is `{from, to, at, dy}`: ink whose center is below `at` moved by `dy`; `from` and `to` name the layout before and after (random; `"0"` is the original layout). It is used to place ink written offline on its original page; see [protocol.md](protocol.md#moving-the-whole-content). If the entries are invalid or do not form a chain, the whole array is ignored. Versions 1.3 and earlier ignore it and drop it when they write the file. |

### Stroke fields

A stroke is one continuous pen, marker or highlighter line; memory, WebSocket and disk use the same field names.

| Field | Type | Values and limits |
| --- | --- | --- |
| `id` | string | Generated by the client, globally unique. `^[A-Za-z0-9_.:-]{1,64}$`. |
| `tool` | string | `pen`, `marker`, `highlighter`, `text` for a [text box](#text-boxes), or `image` for a [picture](#pictures). For other values see [Unknown kinds](#unknown-kinds). |
| `color` | string | `#rrggbb`. Invalid values become `#1b1b1f`. |
| `w` | number | Width in world units, clamped to 0.5–96. Default 3. |
| `n` | integer | Stacking order, 0 ≤ `n` < 2^40. Strokes are drawn in ascending `n`. Assigned by the server. If missing in a file, the stroke's array index is used. |
| `grp` | string | Optional. Identifier of the group; content with the same value forms one group. Same format as `id`. A group with a single member does not count. When ink joins a picture on its own, the value is the `id` of the picture. Versions from before groups were added do not know the field and drop it when they save the board; the content itself is unaffected, so the file version stays the same. |
| `lock` | integer | Optional. 1 means locked: it cannot be selected or erased. Older versions as above. |
| `dev` | string | Device that drew the stroke, at most 16 characters. |
| `cut` | integer | Optional. Cut ends, 1–3. Omitted when 0. See [Cut ends](#cut-ends-cut). |
| `m` | array | Optional. Eraser mask. Omitted when empty. See [Masks](#masks-m). |
| `p` | string | Points. In the file: base64 of the [point encoding](#point-encoding-p). In memory and on the WebSocket: flat array `[x, y, pressure, ...]`. |

| `p` limit | Value |
| --- | --- |
| Values per point | 3 (`x`, `y`, pressure) |
| Minimum points | 1 |
| Maximum points | 20000 (`models.MAX_POINTS_PER_STROKE`) |
| Allowed values | Finite numbers only (no NaN, no infinity, no booleans) |

A stroke that violates a `p` limit is discarded as a whole; it is not truncated.

## Text boxes

A text box is stored as a stroke with `tool` set to `text`, so stacking order, add, update, remove, undo, sync, the lasso and saving all work the same way as for ink.

| Field | Type | Description |
| --- | --- | --- |
| `id`, `color`, `n`, `dev` | | Same as for strokes. `color` is the text color. |
| `p` | points | Exactly two points: the box's top-left and bottom-right corners `[x0, y0, 0, x1, y1, 0]`. Corners are put in order, and the box is at least 1 unit wide and high. The text never gets clipped: when it needs more room the box is drawn taller than `y1`. |
| `x` | string | The text, at most 200000 characters (counted as Unicode code points). Typing in one box stops at 20000; text merged from several devices can be longer. `\n` is a line break; `\r\n` and `\r` become `\n`. An unpaired surrogate (half an emoji) becomes `U+FFFD`. |
| `fs` | number | Font size in world units, clamped to 1–4000. Default 18. |
| `lh` | number | Optional. Line spacing: the distance between the baselines of two rows, in world units, 1–20000. Without it, or when it is smaller than `fs`, the spacing is 1.4 times `fs`; a value smaller than `fs` stays stored and applies again once the font size is reduced. Text typed on a row of answer lines of a PDF uses the spacing of those lines. What a row has beyond 1.4 times `fs` is split evenly above and below. A value that is not a number or out of range is dropped, not clamped. |
| `b` | integer array | Optional. Bold ranges `[start, end, ...]` as [offsets](#text-offsets) into `x`, increasing and not overlapping. An invalid list is dropped as a whole. |
| `br` | integer array | Optional. Where lines wrap automatically, as increasing [offsets](#text-offsets) into `x`, computed by the last device that laid the text out. Export follows these breaks so the page matches the screen. An invalid list is dropped. |
| `aw` | 1 | Optional. Auto width: text started with a click. It wraps only at `\n`, the box is as wide as the longest line, and `br` is not stored. Dragging a side handle turns it into a fixed-width box. So does the web app when the text reaches the right edge of a page: it is stored without `aw`, with that width and `br`, and gets `aw` back once it fits on one line again. |
| `w`, `m`, `cut` | | Not used. `w` is stored as 1. |

```jsonc
{"id":"c3f1-90","tool":"text","color":"#1b1b1f","p":[120,40,0,480,180,0],
 "x":"牛顿第二定律：F = ma","fs":18,"b":[0,6],"br":[10],"n":43,"dev":"mac"}
```

### Text offsets

Offsets in `b` and `br` count UTF-16 code units from 0, like `length` and `slice` in JavaScript: a Chinese character or a letter takes 1, and a character above `U+FFFF`, such as an emoji, takes 2. A language that counts code points, such as Python, has to convert them before slicing `x`:

| `x` | `😀` | `好` | `的` | End |
| --- | --- | --- | --- | --- |
| UTF-16 offset | 0 | 2 | 3 | 4 |
| Code point index | 0 | 1 | 2 | 3 |

An offset inside an emoji counts as the offset before that emoji, both on screen (`emojiStarts` in `text.js`) and in exports (`_emoji_starts` in `textpdf.py`). An emoji made of several characters (skin tone, zero-width joiner `U+200D`, variation selector, keycap, flag) counts as one.

## Kinds of content

Everything on a board is stored as a stroke, and `tool` says which kind it is. Each kind is registered once on the server and once on the page. Checking, saving, sending, selecting, moving, resizing, drawing and exporting all look it up there:

| Kind | `tool` | Its own fields | `v` |
| --- | --- | --- | --- |
| Ink | `pen`, `marker`, `highlighter` | `cut`, `m` | 2 |
| Text box | `text` | `x`, `fs`, `lh`, `b`, `br`, `aw` | 3 |
| [Picture](#pictures) | `image` | `src`, `size`, `crop`, `rot` | 4 |

`v` is the file version of a board that has this kind; with several kinds it is the highest of them. The tables are `inksync/kinds.py` (checking, saving), `whiteboard/contentkinds.py` (exports) and `inksync/web/kinds.js` (the page).

When adding a kind:

- Use a new `tool`, at least one field that ink does not have, and a `v` higher than every existing one.
- `p` is required, as `[x, y, pressure, ...]` like ink. Moving, resizing and inserting pages change only the coordinates in `p`, so position and size must follow from `p`.
- An optional field that any kind may carry (the group `grp` and the lock `lock`) is registered in `COMMON` on both sides, not once per kind. Older content without the field behaves as before; an invalid value drops only that field. `n` is such a field.
- An optional field of a single kind (such as `lh` of text boxes) belongs to the fields of that kind.
- A kind that is always drawn below the ink registers `under` on both sides.
- Fields a kind cannot do without (such as `src` of pictures) are registered on the server as `needs`: when an older page that does not know the kind leaves them out, the server fills them in from what it has, and refuses the stroke if it has nothing.

### Unknown kinds

A stroke whose `tool` is not registered is handled by whether it has a field that ink does not have (fields in `COMMON` do not count):

| Case | Handling |
| --- | --- |
| It has fields of its own | Content of a later version. It is kept as it is |
| It has none | It becomes `pen` and is drawn as usual |

Content that is kept:

- Its own fields are not changed, and empty ones (`null`, `false`, `0`, `[]`) stay. `id`, `color`, `p`, `n` and `dev` are checked as for ink; `w` is not clamped to the range of the pens if it is a number. `m` and `cut` are kept unchanged, because what they mean for that kind is not known. A field whose name starts with `_` is dropped, and only that field: such names are reserved for what the page computes and keeps on a stroke. Later versions must not use them.
- The page does not draw it, and it cannot be clicked, lassoed or erased. Its `m` cuts nothing out of the ink below, on the page or in an export. Clearing the board removes it, and undo brings it back with every field. Moving the board and inserting pages move its `p`, and its `m` if it has the shape of an eraser mask.
- PDF and PNG exports leave it out, and the log says how many were left out.
- A board that has it is written with `v` one above the highest version this release reads. Versions 1.3.3 and earlier therefore open it read-only instead of saving it as pen ink. This release opens it read-only too, once per run of the app (see [Unlocking](#unlocking)), and keeps the content when the user chooses to edit anyway.
- It is refused like an invalid stroke if `id` or `p` is invalid, or if a field of its own cannot be saved (NaN, infinity, an integer too large for a double, more than 32 levels of nesting).
- When it is received, its own fields may take at most 5000000 bytes as JSON (`models.MAX_OWN_BYTES`); otherwise the message that brings it back could exceed the 8 MB limit. One already in a file is read and saved at any size. A page sends one whose fields take more than 3900000 bytes without them, and the server fills them in from the copy it has.
- An `update` or `restore` that arrives with fields missing does not remove them: the server fills in each missing field from the copy it has, so this version cannot remove a field. Pages of 1.3.3 and earlier send only the fields that ink and text boxes also have. If none of its own fields arrive, only `p`, `color` and `dev` are taken, and `tool` and `w` stay as they were.
- For `restore` the server remembers what was removed or cleared until the app quits or the file is changed elsewhere. After that, one that arrives with fields of its own is accepted. One without any is refused with `error` (`invalid` if the operation carries others too) and not saved as a pen stroke. The page keeps the complete copy, says so, and tries again when it reconnects.
- `tool` must have the format of an ID (1 to 64 ASCII letters, digits, `_`, `.`, `:` or `-`), also in later versions. Any other value is read as a pen, and the fields of its own are not kept.

An integer of a field beyond 2^53 changes when a page sends the content back: JavaScript stores every number as a double and rounds it to one it can hold. A later version that needs such a value should store it as a string. The same content is unchanged while it only goes between the file and the server.

Extra fields of a registered kind (such as `lh` of a text box read by 1.3.3) are not kept.

## Pictures

A picture on a board is a stroke whose `tool` is `image`:

| Field | Content |
| --- | --- |
| `p` | Top left and bottom right corner of the visible part (the frame): `[x0, y0, 0, x1, y1, 0]`, the second larger than the first |
| `src` | Name of the picture file: the first 40 hexadecimal characters of the SHA-256 of its content |
| `size` | The original's `[width, height]` in pixels, after applying the rotation stored in a photo (EXIF). At most 50000 per side and 120 million in total |
| `crop` | Optional. What is cut off, `[left, top, right, bottom]`, in pixels of the original before turning; at least 1 × 1 pixel remains |
| `rot` | Optional. Number of clockwise quarter turns, 1 to 3 |

`color` and `w` have no meaning and are always `#000000` and `1`.

- The original is cropped, then turned, then scaled into the frame. The original and its file never change; removing `crop` and `rot` restores the picture.
- The frame must have the same proportions as the visible part of the original (after turning), with half a unit of tolerance per side, so a picture is never distorted. The frame is at least 0.5 units on each side. Anything else is discarded as a whole.
- Pictures are always drawn above the page and below ink and text, whatever was added first; among pictures, `n` decides and later ones are on top. Erasers do not touch pictures; erasing ink written on a picture shows the picture again. Full redraws, partial redraws, thumbnails and exports use the same order (`web/underlay.js`, `contentkinds.layered`).
- On a document board, a picture is drawn only on its own page: the page that contains its center, or the nearest one if the center is in a gap. What reaches past the edge of the page is not shown or exported but stays in the data.
- If the file is missing or unreadable, a grey box `#d9d9de` of the same size is drawn, in exports too.
- Pages of 1.3.3 and earlier do not know pictures and send `update` and `restore` without `src` and `size`. The server takes only `p`, `color` and `dev` from them and keeps the rest; if it has nothing to compare with, it refuses the stroke, as for [unknown kinds](#unknown-kinds). A board with pictures has `v` 4, and those versions open it read-only.

Groups and locks, planned for later, apply to every kind of content. They belong in `COMMON` and are not fields of pictures.

### Picture files

A picture file is stored unchanged as `docs/picture-<src>.<ext>`. The same content is stored once, several boards can share it, and it never changes afterwards. It sits beside the originals of document boards, so [backups](#backups), [restoring a backup](#restoring-a-backup) and changing the storage directory include it, and so do the backups that 1.3.3 makes after a version change.

- JPEG, PNG, GIF, WebP, BMP and TIFF are accepted, judged by the first bytes and not by the file name. Only the first frame of an animation is used. A file is at most 64 MB.
- On macOS, HEIC is converted to JPEG (quality 95) with the system's `sips` before it is stored, and `src` is the name of the converted file. Other systems have no `sips`; HEIC is refused there with the advice to convert it to JPEG first.
- Pictures are decoded only in the worker process (`whiteboard/pictureworker.py`, the same process as pdfium). A file that is damaged or too large once decoded is refused and does not affect the app. Every file is decoded completely and its colors are converted before it is accepted, as for the screen and for exports. If one picture fails in an export, only that picture becomes a grey box.
- When the same picture arrives again, it is compared with the stored file, which is rewritten if it differs (damaged on disk).
- Pages never fetch the original. They fetch a version whose longer side is 640, 1280, 2560 or 4096 pixels, depending on its size on the screen. A picture longer than 4:3 gets as many pixels as a 4:3 picture of that size, up to 16,384 pixels on the longer side.

An exported `.wbz` (`"format": "wbz"`) carries the pictures it uses in an extra entry `"pictures": {"<src>": "<base64>"}`. Board files in the storage directory do not have it: when a file with this entry is opened or imported, the pictures are stored first and the entry is removed. If they cannot be stored, the board opens read-only or the import fails, and the file stays as it is. When `boards/<id>.wbz` is imported straight from a backup, its pictures are looked up in a `docs/` folder up to four levels above the file; for a backup that has `originals.json` instead of `docs/`, they are looked up in `backups/originals/` through that list. Pictures that are still missing become grey boxes, and the Mac window says how many.

A picture file that no board uses is deleted after 30 days at the earliest (`whiteboard/picturekeep.py`):

- In use means: used in `boards/` of any space (the trash included), in `backups/locked/`, or in an open board, including pictures deleted there that can still be brought back by undo. Deleting a board permanently does not delete its pictures at once.
- The server checks once an hour. `unused-pictures.json` records the time of the last check (`at`) and for how many seconds each picture has been unused (`unused`). Each check adds the time since the last one, at least 0 and at most 2 hours: a clock that is wrong once cannot cause a loss, and time during which the app was closed hardly counts. An old file without `at` is ignored and counting starts from zero.
- Pictures needed by a board that is being imported are held before the import, so a check already under way does not delete them.
- While any board cannot be read, is missing or has not been downloaded from iCloud, nothing is deleted.

## Stroke outline

Each stroke is a filled shape computed from its points, width and pressure. The round nib is drawn by [perfect-freehand](https://github.com/steveruizok/perfect-freehand). The highlighter follows Apple's PencilKit marker; `tools/pencilkit` draws both side by side.

| Tool | Nib | Shape |
| --- | --- | --- |
| `pen`, `marker` | Round | One closed outline (`strokeOutline`) |
| `highlighter` | Flat and upright, `w` tall and 0.26 `w` wide | The area the nib sweeps, as convex polygons (`strokeSweep`) |

| Target | Implementation |
| --- | --- |
| Screen | `packages/inksync/inksync/web/stroke.js`, which calls `web/vendor/perfect-freehand.js` (1.2.3 with seven changes, listed at the top of the file) |
| Export | `whiteboard/inkpdf.py`, which calls `whiteboard/freehand.py`, a Python port of the same code; used by `/api/export/{board_id}` on the server |

Both implementations must produce identical points. `tests/test_outline_parity.py` compares them with each other and with the samples in `tests/fixtures/outlines/samples.json`.

> **Warning**
> Run `tests/test_outline_parity.py` after any change to the outline code in `stroke.js`, `inkpdf.py`, or either copy of perfect-freehand. Correct a fault in the outline inside the library, in both copies, and compare the result with the previous release on strokes with few points (iPad Safari) and with many (iPad app).

### Tool properties

| Tool | Opacity | Width multiplier | Width follows pressure |
| --- | --- | --- | --- |
| `pen` | 1 | 1 | Yes |
| `marker` | 1 | 2.6 | No |
| `highlighter` | 0.3–0.8 | 6 | No |

The width multiplier is applied when the stroke starts; the stored `w` already includes it.

The opacity of the highlighter depends on its colour: 0.8 for light colours, less for dark ones, 0.3 for black (`inkAlpha`, `ink_alpha`). The highlighter is mixed with what is under it by taking the darker colour of the two in each channel (`darken`, PDF `/Darken`), so black writing stays black. On dark paper it takes the lighter one (`lighten`, `/Lighten`). In a board with a PDF each page is treated by its own paper; PDF pages count as light.

### Pressure and width

The radius at each point comes from a pressure curve.

```text
half   = max(0.3, w / 2)
force  = p · (1 + KNEE) / (p + KNEE)                        p clamped to 0–1
radius = half · (FLOOR + (1 − FLOOR) · force^GAMMA)          pen
radius = half                                                marker
```

| Constant | Value | Defined in |
| --- | --- | --- |
| `PEN_KNEE` | 0.05 | `stroke.js`, `inkpdf.py` |
| `PEN_FLOOR` | 0.2 | `stroke.js`, `inkpdf.py` |
| `PEN_GAMMA` | 1.2 | `stroke.js`, `inkpdf.py` |
| `WIDTH_HOLD` | 40 | `stroke.js`, `inkpdf.py` |
| `LIFTED` | 0.75 | `stroke.js`, `inkpdf.py` |
| `LIFT_REACH` | 0.5 | `stroke.js`, `inkpdf.py` |

Pressure falls to zero while the pen lifts, and that fall should not change the width. The radius drawn therefore differs from the curve (`heldRadii`, `held_radii`):

```text
drawn[i] = radius[i]                                                                  radius[i] ≥ drawn[i-1]
drawn[i] = radius[i] + (drawn[i-1] − radius[i]) · exp(−distance / WIDTH_HOLD)          otherwise
```

`distance` is the distance to the previous point in world units. Points at the end whose radius is below `LIFTED` times `drawn` are not drawn when all of them lie within `LIFT_REACH` radii (`pressedCount`, `_pressed_count`); this does not apply to a flat end. The pressure stored in the file does not change. When the eraser cuts a stroke, the first point of the later piece stores the pressure that corresponds to `drawn`, so the width continues.

The curve is shaped for iPad Safari, which reports pressure in roughly 0.003–0.13 rather than the full 0–1 range. Mouse and finger input have no pressure reading; the input layer converts speed into a pressure value (`input.js` `pressureFor`, `stroke.js` `pressureForFactor`).

### Round nib

perfect-freehand smooths the path and offsets it to both sides.

| Constant | Value | Description |
| --- | --- | --- |
| `START_NOISE` | 1 world unit | Length discarded at the start of the stroke. The library uses the pen width for this. |
| `OUTLINE_STREAMLINE` | 0.5 | How closely the path follows the points (`streamline`). |
| `OUTLINE_SMOOTHING` | 0.15 | Smallest distance between outline points, as a part of the width (`smoothing`). At the library's 0.5 the outer side of tight bends loses ink. |
| `INK_SCALE` | 10 | Coordinates are multiplied by this before the call and divided afterwards, because the library ignores outline points within 3 units of the end. |

Shapes drawn by shape recognition are passed with `streamline` 0 and a round join at every bend sharper than about 45° (`DRAWN_CORNER`, 0.7), so their corners stay sharp.

`thinning` is 1, and the pressure passed in is the radius divided by the width, so that the library draws exactly the radius `drawn`.

The ends are half circles, or flat where `cut` says so. See [Cut ends](#cut-ends-cut).

### Flat nib

The highlighter's nib is an upright rounded rectangle that does not turn with the pencil. Its path is built from the stored points (`pathOf`, `_path_of`):

1. Points less than `START_NOISE` from the first point are dropped at the start of the stroke.
2. Every point except the first and the last becomes the weighted average (1:2:1) of itself and its two neighbours, moved by at most `MAX_NUDGE`.

| Constant | Value | Description |
| --- | --- | --- |
| `MAX_NUDGE` | 0.5 world units | Farthest a point moves when smoothed. |
| `NIB_THICKNESS` | 0.26 | Width of the nib, as a part of `w`. |
| `NIB_CORNER` | 0.07 | Radius of its corners, as a part of `w`. |
| `SWEEP_TOLERANCE` | 1/250 | How far the thinned path may be from the full one, as a part of `w`. |
| `EVEN_NIB` | 0.25 | Radius of the round nib used for closed shapes, as a part of `w` (see below). |
| `EVEN_TOLERANCE` | 1/1000 | The same as `SWEEP_TOLERANCE`, for closed shapes. |

Each segment of the path adds the convex hull of the nib at both ends. Where the stroke turns back horizontally a new layer starts and is filled separately, so going over the same place twice is darker, as with a real highlighter.

Shapes made by shape recognition are ordinary strokes, recognized by their points (`drawnShape`, `drawn_shape`): every pressure is the same and some points are repeated, which never happens in handwriting because samples closer than a minimum distance are dropped.

| Points | Drawn as |
| --- | --- |
| A point three times in a row (a corner) | One layer, so corners, joints and arrow tips are not darker |
| Every point except the first and the last at least twice in a row (a closed shape) | One layer, with a round nib of radius 0.25 `w` (`EVEN_NIB`), so that all sides are equally thick |

The rules look at points instead of at whether the ends meet, so a shape that is partly erased keeps its appearance. Pen and marker strokes are not affected.

> **Note**
> The constants above must have the same values in `stroke.js` and `inkpdf.py`. `tests/test_docs.py` checks it.

### Input filtering

The input layer drops samples that only carry jitter before the points reach the outline.

| Rule | Value | Code |
| --- | --- | --- |
| Minimum distance between samples | 1.2 screen pixels | `input.js` `MIN_STEP_PX` |
| Trailing samples removed at pen lift | Samples within 30 % of the half-width from the last point, at most 1.5 screen pixels | `input.js` `TAIL_SETTLE`, `TAIL_SETTLE_PX`, `trimSettledTail` |

### Path construction

The outline points of a round nib form one closed path of quadratic Bézier curves through the midpoints of adjacent points, with each point as the control point.

Segment *i* uses outline point *i* as its control point (`quadPath`).

PDF has no quadratic curves. `inkpdf.py` converts each one to an exact cubic:

```text
C1 = P0 + 2/3 · (Q − P0)
C2 = P2 + 2/3 · (Q − P2)
```

Pen and marker strokes are filled once with the nonzero rule. A highlighter stroke is filled once per layer.

## Cut ends (`cut`)

`cut` marks which ends of a stroke were produced by cutting, so those ends are drawn flat instead of with a round cap.

| `cut` | Start | End |
| --- | --- | --- |
| absent / 0 | round | round |
| 1 | flat | round |
| 2 | round | flat |
| 3 | flat | flat |

A round cap at a cut end would refill part of the erased gap.

| Renderer | Honors `cut` |
| --- | --- |
| Screen (`stroke.js` `strokeOutline`) | Yes |
| PDF export (`inkpdf.py` `outline_path`) | Yes |
| Image export (`docs.py` `export_image`) | No, always round caps |

Strokes split by `splitLongStroke` (see [protocol.md](protocol.md#operation-rules)) do not set `cut`.

## Masks (`m`)

A mask records the capsules swept by the pixel eraser over a stroke; renderers clip them out of the outline and the stroke's points stay unchanged.

### Mask format

```jsonc
"m": [
  [r, x0, y0, x1, y1, ...],   // one chain: radius, then two or more points
  ...
]
```

| Element | Description |
| --- | --- |
| chain | One eraser sweep: a polyline of capsules with radius `r`. |
| `r` | Capsule radius in world units, > 0. |
| `x0, y0, x1, y1, ...` | Polyline points, at least 2. |
| segments in a chain | `max(1, (len − 3) / 2)` |

Validation (`models.sanitize_mask`):

- A chain must be an array of odd length ≥ 5 with `r` > 0.
- A chain with a non-number value is dropped.
- Chains past the segment limit are dropped, and the chain that crosses the limit is truncated.

### Recording sweeps

The pixel eraser always adds to the mask; it never cuts strokes directly (`stroke.js` `eraseKind` returns only `"bite"` or `null`).

- Consecutive segments of one drag are appended to the same chain when the radius matches within 1 % and the new segment starts at the chain's last point (`addMask`).
- A chain that lies entirely inside the new capsule is removed.
- A stroke appears broken when the mask covers its full width; the data is still one stroke with one ID.

### Mask rendering

Renderers do not subtract capsules from the ink, because even-odd subtraction of overlapping capsules cancels in the overlap.

| Target | Method |
| --- | --- |
| Screen | Redraws the background inside the union of the capsules. |
| PDF | Splits the capsules into groups with no overlap inside a group, then applies one `W* n` clip per group. The masked gap stays vector. |

Details: [eraser.md](eraser.md).

### Mask size limit

The number of capsule segments per stroke is limited because clipping cost grows with it.

| Limit | Value | Where | Action when exceeded |
| --- | --- | --- | --- |
| `MASK_LIMIT` | 400 segments | `stroke.js` | Simplify the mask (RDP, tolerance `r / 6`). If still over the limit, convert the mask into cuts (`app-eraser.js` `bakeMask`). |
| `MAX_MASK_SEGMENTS` | 1024 segments | `models.py` | Server drops or truncates chains past the limit. |

Measured full-screen redraw time for one stroke: 2.9 ms with 400 segments, 15 ms with 1000, 57 ms with 2000.

`bakeMask` replaces the stroke with the pieces left after cutting along every capsule, clears the mask and sends a `remove` plus a `restore`. The pieces keep the original `n`. Cuts cannot represent a partly removed edge, so thin slivers along the edge are removed in this step.

> **Warning**
> `MAX_MASK_SEGMENTS` must be at least `MASK_LIMIT`, and both count total segments per stroke. If the server truncates a mask the client considers valid, erased ink reappears on other devices. `tests/test_models.py` checks this.

### Mask synchronization

The `mask` operation carries each stroke's complete current mask, not a delta. A full mask is correct regardless of reconnection or delivery order. See [protocol.md](protocol.md#operations).

## Point encoding (`p`)

On disk, the flat point array `[x, y, pressure, ...]` is encoded as bytes and stored as a base64 string.

| Step | Rule |
| --- | --- |
| 1. Quantize coordinates | `round(value × 8)` (1/8 world unit, `QUANT = 8`) |
| 2. Delta | Each point stores `x − prev_x` and `y − prev_y`. The first point's previous value is (0, 0). |
| 3. Zigzag varint | Each delta is zigzag-mapped `(v << 1) ^ (v >> 63)` and written as an unsigned LEB128 varint (7 bits per byte, high bit = continuation). |
| 4. Pressure | Clamped to 0–1, stored as one byte `round(p × 255)`. |
| 5. base64 | The byte string is base64-encoded into the JSON `p` field. |
| 6. zlib | The whole JSON document is zlib-compressed (level 6). |

Byte layout:

```text
uvarint  count
repeat count times:
  svarint  dx      (quantized)
  svarint  dy      (quantized)
  uint8    pressure
```

Decoding reverses the steps: `x = Σdx / 8`, `y = Σdy / 8`, `pressure = byte / 255`. A varint longer than 63 bits, a read past the end, or a missing pressure byte is an error.

A stroke of 500 points is usually under 2 KB. The code is in `packages/inksync/inksync/codec.py`; `encode_points` / `decode_points` (and the `_b64` variants) are inverse functions covered by round-trip tests.

## File version and incomplete reads

`v` is the file format version. The highest version this release reads is 4 (`whiteboard.store.FILE_VERSION`; inksync by itself reads up to 3). A board with [pictures](#pictures) is written as 4, and one with text boxes but no pictures as 3; any other board is still written as 2 (`BASE_FILE_VERSION`), so older releases keep opening it normally. A board with an [unknown kind](#unknown-kinds) is written as 5. A release opens a board of a higher version than it reads (3 for 1.3.3) read-only instead of saving its pictures or text boxes as ink. It changes only when the file format changes, not when the application version changes. A file without `v` is read as version 1.

`lh` (line spacing) of text boxes is a later, optional field; `v` stays 3. Measured with the code of 1.3.2:

| Case | Result |
| --- | --- |
| 1.3.2 opens a board with `lh` | It opens normally and can be edited. No text is missing, but rows are 1.4 times the font size apart, so on answer lines they are off from the second row on |
| Only viewed in 1.3.2, then opened in the new version | `lh` is still there |
| 1.3.2 changes the board and saves it | Every `lh` on that board is lost and all text stays; the new version then also uses 1.4 times |
| A 1.3.2 page connected to a server of the new version | The page shows 1.4 times. After it edits a box, the server still has its `lh`, and new pages show it as before |

`FileStorage.read_file` reports a board as not fully readable in the following cases:

| `reason` | Condition | Extra field |
| --- | --- | --- |
| `missing` | The board has been saved before, but its file is gone (moved, or not downloaded yet by a sync service). May be temporary. | `detail`: error text |
| `unreadable` | The file cannot be opened (permissions, external disk not mounted). May be temporary. | `detail`: error text, without the path |
| `corrupt` | The file opens, but decompression or JSON parsing fails, or the top level is not an object. No stroke is read. | `detail`: error text |
| `partial` | Most of the file is read, but some strokes cannot be decoded or are invalid. | `dropped`: number of strokes |
| `newer` | `v` is greater than `FILE_VERSION` or is not an integer. The file was written by a newer version. | `version`: the value of `v` |

When `newer` applies, `partial` is not reported. A board that was never saved opens empty. For `missing`, `unreadable` and `corrupt`, the metadata is the last one known to the index.

### Read-only boards

A board that is not fully readable opens as a read-only board.

- Readable content is shown.
- The server rejects all operations on it, including `meta` (see [protocol.md](protocol.md#read-only-boards)).
- Autosave does not write the file, so the partial content never overwrites the original.
- Renaming and moving to a folder rewrite only `meta` in the file; the rest of the file, including fields this version does not recognize, is kept. If the file cannot be read, the change fails.
- 1.0.x reads a file with `v` = 2 as `newer` and opens it read-only, but 1.0.x renaming and filing rewrite `meta` in such files and lose `canvas`, `layers` and `data`. Downgrading from 1.1 to 1.0.x is therefore not supported; restore from `backups/upgrade/` if needed.
- Version 1.3 treats a text box of more than 20000 characters as an invalid stroke: the board is `partial` and opens read-only, its other content is shown and the file is not changed. If the user chooses to edit it in 1.3 anyway and it is saved, that text box is missing from the new file; the earlier file is in `backups/locked/`. Versions 1.1 and 1.2 treat every board with a text box as `newer`.
- Selecting the board again reads the file again.
- A board in the index whose file cannot be read stays in the board list and opens read-only.

### Unlocking

A device with the “管理白板” (Manage boards) permission can choose to edit a read-only board anyway.

1. The server copies the file to `backups/locked/<id>-<YYYYmmdd-HHMMSS>.wbz` (with `-1`, `-2`, … appended if that name exists).
2. If the copy fails, or no content has been read yet (`missing`, `unreadable`), the board stays read-only. Opening the board again after the file has returned makes it editable.
3. Otherwise the board becomes editable and is saved normally. Strokes that could not be read and fields this version does not recognize are lost at the next save; [unknown kinds](#unknown-kinds) are kept with their fields.
4. The board stays editable until the app quits, also after nobody had it open for a while, as long as the file is not changed elsewhere. After a restart a board that still has unknown kinds opens read-only again.

No second copy is written when `backups/locked/` already has one of this board with the same content.

## Backups

The application writes two kinds of backups inside the storage directory.

| Directory | When | Content | Retention |
| --- | --- | --- | --- |
| `backups/upgrade/<time>.<ns>_<old>_to_<new>/` | First start after a version change (upgrade or downgrade), before any board is opened | `boards/`, `docs/`, `index.json`, `index.sqlite`, `space.json` and `spaces/` (whichever exist) | Latest 5, plus the first one of each of the last 7 days and the last 8 weeks that have backups |
| `backups/locked/` | Before a read-only board is unlocked; when a board whose file cannot be read is deleted permanently | The original `.wbz` file | Not pruned |

- `thumbs/` and `apps/` are not backed up: thumbnails are regenerated, apps are installed again. `docs/staging/` is not backed up either.
- `.wbz` files and originals whose size and modification time match the previous backup are shared with it through hard links. Other files are cloned on APFS. Where cloning is not possible, originals are hard-linked to the files in the storage directory and board files are copied.
- On a disk without hard links and clones (for example exFAT), every backup holds a full copy of `boards/`, so only the latest 5 are kept, plus the first one of each of the last 3 weeks: 8 at most. Originals are stored once in `backups/originals/`, which all backups share, and each backup lists the ones it uses in `originals.json` (name in `docs/` → name in `backups/originals/`). Files in `backups/originals/` never change: an original with the same name and other content is stored beside it as `<id>~2.<ext>`. A file is deleted when no remaining backup lists it.
- A finished backup is never changed, only deleted as a whole. The following are always kept: the latest backup with all originals; the one with the most boards (if several have as many, one that lacks no board is preferred, then the latest); and the latest one with at least half as many boards as that. Normally the last two are simply the latest backup. After boards have been deleted, or when the latest backups contain almost no boards, one or two more backups than stated above may remain. Files of 0 bytes do not count as boards.
- Only size and modification time decide whether a file has changed, not its content. If a file in an earlier backup is damaged but has kept both, later backups share it through a hard link and contain the damaged content. The file in the storage directory is not affected.
- No upgrade backup is taken when `boards/` is empty.
- `.last-version` in the storage directory holds the version that last opened it. When it is missing (before 1.3.1), `last_version` in the app's configuration is used for the configured directory.
- When several computers take turns opening one directory with different versions (for example in a synced folder), each version makes one backup: none is made if `last_version` in the app's configuration is already this version and a backup whose name ends in `_to_<this version>` exists.
- An upgrade backup is first written to `.partial-<name>` and renamed after checking that every file is there. An old backup is renamed to `.deleting-<name>` before it is deleted. Neither is a usable backup. A `.partial-` directory is removed at the next backup if the process that wrote it has ended, or if nothing has changed in it for a day. Directories whose name does not start with a time are never removed.
- The backup does not count towards the startup time limit; if it takes long, the Mac app first shows a window that says so. Boards come first: `boards/` and the other files are copied if 20 MB remain free afterwards, originals if 200 MB remain. On a disk without hard links, originals also leave room for the boards of all later backups, up to 8. Sizes are rounded up to the allocation unit of the disk (on large exFAT disks a file takes at least 128 KB); a unit above 256 KB reported by the disk is taken as 256 KB. When space is short, old backups that are due are deleted first. If the boards still do not fit, more backups are deleted, oldest first, until they do. None of these extra ones is deleted if that would not be enough, and deletion stops when removing a backup does not noticeably increase the free space. Backups that cannot be deleted, for example because they are locked in Finder, are skipped. Besides the ones listed above, the latest two backups that contain boards and lack none always stay and, on a disk with hard links, the previous one. A disk without hard links therefore needs room for at least three copies of the boards to make a backup at every upgrade, and for one or two more when the additional backups mentioned above are kept. Otherwise nothing is copied and a message states how much free space is needed; with that much free, the next backup succeeds. Originals of a backup that failed do not stay in `backups/originals/`.
- If the upgrade backup fails, startup continues with a message and the backup is retried at the next start. If only the originals do not fit, the backup is kept without them and a message is shown; the same happens if none of the originals can be read. If single files cannot be read, the others are backed up, a message is shown, and `missing.json` in the backup lists the missing ones. Pipes, sockets and other special files are skipped with a message and are not listed in `missing.json`. Exception: a storage directory still in the 1.0.x format (with `index.json` and without `index.sqlite`) must be converted first; then all boards must be in the backup, otherwise the app does not start and shows the reason.

### Restoring a backup

1. Copy the whole content of the backup into an empty directory.
2. The document boards need their originals in `docs/`:
   - The backup has `docs/`: nothing to do, it contains all originals of that time.
   - The backup has `originals.json`: create `docs/` in the new directory. For each entry `"<name>": "<stored name>"`, copy `backups/originals/<stored name>` from the original storage directory to `docs/<name>`. The two names are the same except for originals that were stored a second time.
   - The backup has neither: it was written before 1.3.1, or the originals did not fit on the disk or could not be read. Copy `docs/` from the original storage directory or take the originals from another backup; otherwise document boards have no pages.
3. If the backup has `missing.json`, the files listed there are not in it. Look for them in an earlier backup.
4. Select the directory as the storage directory in the board settings, or open it with `run.py --data-dir`.

## Reading 1.0.x files

When 1.1 reads a file with `v` = 1, it converts the metadata to the new fields in memory; the file is written back with `v: 2` at the next save or metadata change. Strokes are unchanged.

| 1.0.x field | 1.1 |
| --- | --- |
| `kind: "board"` | `canvas: {"mode": "infinite"}` |
| `kind: "note"` | `canvas: {"mode": "column", "width": 1000}` |
| `kind: "doc"` | `canvas: {"mode": "fixed", …}` sized to the pages laid out, and one `sheet` image layer per page |
| `background: "grid"` etc. | `background: {"pattern": "grid"}` |
| `underlay: {src, width}` | the first item of `layers` |
| `folder`, `app`, `doc` | moved into `data` |

The first time 1.1 opens a 1.0.x storage directory, it backs up the data (see [Backups](#backups)), creates `index.sqlite`, moves the folder list, order and current board from `index.json` into `space.json`, moves boards with `app` into `spaces/<app name>/boards/`, and finally renames `index.json` to `index.v1.json`. As long as `index.json` exists, the migration is not finished and is continued at the next start; values already in `space.json` are kept.

## Reading a file

A `.wbz` file can be read with the Python standard library and `inksync.codec`.

```python
import json, zlib
from inksync.codec import decode_points_b64

payload = json.loads(zlib.decompress(open("boards/xxx.wbz", "rb").read()))
for stroke in payload["strokes"]:
    points = decode_points_b64(stroke["p"])  # [x, y, pressure, ...]
    print(stroke["tool"], stroke["color"], len(points) // 3, "points")
```

PDF and PNG files from 导出 (Export) in the interface are generated by the server (see [protocol.md](protocol.md)). A `.wbz` file contains only vector data.

## Document boards

A document board (beta) is created from a PDF or image; the ink is stored in the `.wbz` file and the original is kept unchanged in `docs/`. A document board's metadata:

- `canvas` is `fixed`, sized to the pages laid out;
- one `sheet` image layer per page, with `src` `/api/doc/<board id>/<original page>?w={w}`; a blank page's layer has no `src`. The version that pages see in the address is added when the board is sent (see [protocol.md](protocol.md)) and is never saved;
- the original's information in `data.doc` (below), and `background.pattern` `blank` (the pattern drawn on blank pages, which board settings can change).

### data.doc fields

```jsonc
"doc": {
  "type": "pdf",
  "name": "讲义.pdf",
  "ext": ".pdf",
  "pages": [[595.28, 841.89], [595.28, 841.89]]
}
```

| Field | Type | Values and limits |
| --- | --- | --- |
| `type` | string | `pdf` or `image` |
| `name` | string | Original file name, at most 128 characters. Used only for the export file name. |
| `ext` | string | Original extension, lowercase, `^\.[a-z0-9]{1,7}$`. |
| `pages` | array | `[width, height]` per board page, rounded to 0.01. Each value 0 < v < 10^6. At most 400 pages, blank pages included. PDF in pt, images in pixels. Sizes already include `/Rotate`. |
| `src` | array, optional | Which page of the original each board page shows: an original page index (from 0, below 5000) or `null` for a blank page. Same length as `pages`, with at least one non-`null` entry. When omitted, board page i is original page i; it is written only when import chose some pages or blank pages were added. |

| Supported original | Extensions |
| --- | --- |
| PDF | `.pdf` |
| Image | `.png`, `.jpg`, `.jpeg`, `.gif`, `.bmp`, `.webp`, `.tif`, `.tiff`; `.heic` and `.heif` are converted to JPEG (quality 95) on macOS and stored as `.jpg` |

A new document board uses the file name without extension as `name`, `background` = `blank`, and stores the original as `docs/<board id><ext>`. When a version of a document board changed elsewhere is stored as a new board, the new board's original is a hard link to the first one, or a copy if the disk does not support hard links.

### Page layout

Pages are placed top to bottom in world coordinates, each centered on the widest page, with a gap of 24 world units.

| Constant | Value | Code |
| --- | --- | --- |
| `PAGE_GAP` | 24 | `whiteboard/docs.py` (export), `doc_layers` in `whiteboard/models.py` (page image layers) |

> **Warning**
> The two gaps must match. If they differ, exported ink lands on the wrong page. The front end no longer lays out pages itself; it draws the image layers where they are.

### PDF export

PDF export appends the ink to each page as a new content stream and leaves the original content stream objects unchanged.

| Step | Rule |
| --- | --- |
| Page assignment | By the center of the stroke's bounding box. Strokes in the gap between pages go to the nearest page. |
| Outline | Same outline as the screen, built from every sampled point (no simplification, which would move the outline off the screen's), with `cut` and masks. One nonzero fill per stroke. |
| Coordinates | Rounded to 1/4 pt integers and scaled back with `cm`. |
| Opacity and blending | `/ExtGState` entries with `ca`, `CA` and `BM`: `/WBn<percent>` paints over what is below (`Normal`); the highlighter uses `/WBd<percent>` (`Darken`), or `/WBl<percent>` (`Lighten`) on dark paper. Versions up to 1.3.2 wrote `/WBa<percent>` with only `ca` and `CA`. |
| Page contents | `/Contents` becomes an array: `q`, original streams, `Q`, ink stream. |
| Unfinished original content | Whatever the original content leaves open is closed before the ink: `Q`, `ET`, `EMC`, and `n` for a path that is never painted. A surplus `Q` gets a matching `q` in front if nothing is drawn after it. If the end state is uncertain (a surplus `Q` followed by more drawing, an unterminated string, an inline image without a recognizable end, damaged compressed data), the original content is wrapped in a form XObject (`/WBpage`), the page keeps its resources, and the ink follows. Accessibility tags of a wrapped page no longer reach its text. Code: `whiteboard/pagecontent.py`. |
| Annotations and form fields under the ink | Readers draw annotations above the page contents, so ink in the page contents would be covered. The appearance of each visible annotation that the ink touches (by its rendered shape, not its bounding box) is drawn into the page (`/WBan<object number>`, with `_` added when the page already uses the name) before the ink. Annotations that lie below such an annotation and overlap it by more than 1 pt are drawn too, in the original order; otherwise they would cover it. The annotation stays in the file with an empty appearance and the Hidden flag; one with a note (`/Contents`) or a reply is not hidden. Field values are kept. A form field without an appearance, or in a file with `/NeedAppearances`, gets the appearance that pdfium generates from its value. A form field that the screen does not show (Invisible flag, no AcroForm in the file, no field type, a check box or radio button without a valid `/AS`) is not drawn, only hidden, when the ink touches it. Links, sticky notes, attachments, other annotations without an appearance and all other annotations are unchanged; a reader that draws them itself still draws them above the ink. Code: `whiteboard/annots.py`. |
| Form fields when only some pages are exported | Pages are copied one by one when some are chosen, or when the board has blank pages or only some pages of the original. The fields on the copied pages are connected again (`whiteboard/formfields.py`): their parents with name, value and font, and the AcroForm with its settings. The fields of other pages, the calculation order (`/CO`) and XFA are left out, because they describe the whole form. |
| Other pages when only some pages are exported | The file contains nothing from the pages that were not selected, with the exceptions at the end of this row (`whiteboard/pdfpages.py`, `whiteboard/pdfresources.py`). A link to such a page keeps its look and loses its target; a link to a selected page points to the new page; web links do not change. Bookmarks, article threads, the structure tree, attachments of the whole file and private application data are left out. Resources that pages share are reduced to what the selected pages use, also inside form XObjects, patterns, annotation appearances, button icons and the default resources of the form. The on/off state of the layers on the selected pages is kept. Anything that a selected page may use stays, so four cases can leave something of other pages in the file: (1) if a content stream of a selected page cannot be decoded, the shared resources are kept whole, with the images and text of other pages, and the log has a warning; (2) a font that a selected page uses is kept whole, with its characters from other pages; (3) an unused entry stays if no other page lists it, for example an image of a page that was deleted earlier; (4) entries whose resource name contains the bytes 0x80 or 0xFF are always kept, because readers do not agree on where such a name ends. |
| Compression | Ink stream compressed with Flate (zlib level 6). |
| Rewrite | Each export writes a new file from the original with `PdfWriter(clone_from=...)`, which keeps only reachable objects. |

Measured size: about 1,000 bytes per stroke (a board of 106 marker strokes: 970). Exporting the same board repeatedly gives the same size, because the original is never modified. Code: `whiteboard/inkpdf.py`, `whiteboard/docs.py`.

`inkpdf.page_matrix` returns the `cm` matrix from display coordinates (top-left origin, y down) to PDF user space for each `/Rotate` value (0, 90, 180, 270), including the CropBox offset; `page_geometry` reads the inherited `/Rotate` and page box.

### Image export

Image export draws the ink onto the original at full resolution.

| Rule | Value |
| --- | --- |
| Rasterization | The ink is written as the same content stream as PDF export, on a one-page PDF covering the ink's bounding box, and rendered with pdfium onto a transparent bitmap that is composited onto the image. The PNG therefore shows exactly the PDF's ink, filled nonzero like the screen. Areas above 16,000,000 pixels are rendered in horizontal bands (`MAX_TILE_PIXELS`). |
| JPEG output | Reuses the original quantization tables and chroma subsampling. Without tables, quality 90. |
| Other formats | `.png` stays PNG. `.gif`, `.bmp`, `.webp`, `.tif`, `.tiff` export as PNG. |
| `cut` and masks | Applied as in PDF export: `cut` ends are flat, and each stroke's mask capsules are removed from that stroke only. |

The export file name is `<original name without extension>-批注<ext>`.
