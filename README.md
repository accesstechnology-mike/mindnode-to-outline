# mindnode-to-outline

Convert [MindNode](https://mindnode.com) (2026+) native `.mindnode` exports to Markdown, OPML and JSON trees.

The current MindNode app stores maps in its own document database. A Shortcuts (or manual) export produces a `.mindnode` zip whose `Contents.data` is undocumented protobuf. This tool reads that file and rebuilds the node tree: nesting, sibling order, task checkboxes, tags and cross-connections.

Python 3, standard library only. No third-party packages.

Tested with **MindNode 2026.7.2**, export `fileFormatVersion` 1.

## Usage

```bash
python3 mindnode2outline.py path/to/map.mindnode --out out/
python3 mindnode2outline.py path/to/exports/ -o out/
python3 mindnode2outline.py a.mindnode b.mindnode -o out/ --include-deleted
```

`--out` / `-o` is required. A directory argument is scanned for `*.mindnode` files (non-recursive).

Each input writes three files into the output directory, named after the input file:

- `<name>.md` — indented Markdown outline
- `<name>.opml` — OPML 2.0, with task status, tags and node ids as attributes
- `<name>.json` — the same tree as JSON, plus export metadata and per-map counts

`--include-deleted` also emits tombstoned nodes, marked `(deleted)` in Markdown. By default they are omitted, matching what MindNode draws.

The command prints a one-line count summary per map and writes `_report.json`. It exits with status 1 if any map's reconstructed tree does not account for every live node.

```bash
python3 tests/test_convert.py
```

builds a tiny synthetic `.mindnode` in a temporary directory (no bundled map files) and checks Markdown, OPML, JSON, deleted-node handling and the command-line interface.

## Format notes (reverse-engineered)

A `.mindnode` file is a zip containing at least `Metadata.json` and `Contents.data`. Preview JPEGs may also be present; this tool does not use them.

`Metadata.json` fields used here: `originalDocumentID`, `exportDate`, `exportAppVersion`. The export also carries `fileFormatVersion`, `minFileFormatVersionForReading` and `exportingPeerID`.

`Contents.data` is protobuf. Field paths below use `>` for nesting and are 1-based protobuf field numbers.

### Graph

The graph message lives at **`1>2>1`**.

| Path | Role | Status |
| --- | --- | --- |
| `graph>2` | Repeated node: field 1 = node id (16-byte UUID), field 2 = node data | Verified |
| `graph>3` | Tree (see below), with a hidden document root | Verified |
| `graph>5>3` | Tag definition: field 1 = tag UUID, field 2 = name, field 3 = RGBA | Name and id verified; RGBA layout not used (unverified) |
| `graph>5>4` | Cross-connection: `3>1` from UUID, `4>1` to UUID, field 2 = label as rich text, field 1 = connection id | From, to, label and id verified; other subfields unused (unverified) |
| `graph>1` | Extra entries seen on some maps with several canvas roots | Unverified; the tree under `graph>3` already lists those roots as children of the hidden document root |
| `graph>4` | Varint present on tested exports | Unverified; ignored |

### Node data (`graph>2>2`)

| Path | Role | Status |
| --- | --- | --- |
| `node>11>1>4>1` | Title text. Rich text: field 1 = paragraph, paragraph field 4 = run, run field 1 = UTF-8 string. Paragraphs are joined with newlines | Verified |
| `node>2>1` | Task state: `1` = open, `2` = done | Verified against MindNode preview images |
| `node>2>2` | Integer next to the task state | Unverified; ignored |
| `node>14` | Repeated tag UUID, looked up in `graph>5>3` | Verified |
| `node>7` | Branch colour index | Appears to match preview colours; not emitted |
| `node>12` | Empty in every tested export | Unverified; possibly a note slot. **No notes were found** on any node |
| `node>5`, `node>6`, `node>9`, `node>10`, `node>13`, `node>15` | Present on some or all nodes (position and other styling are likely) | Unverified; ignored |

### Tree (`graph>3`)

The tree has a hidden root. Field `graph>3>1` is the document UUID; it is not a visible node. Visible top-level branches are its children.

Each `graph>3>2` entry is:

- field 1 — node id
- field 2 — parent id
- field 3 — child ids (an unordered set)
- field 4 — sibling sort key

**Sort key.** `4>1` is repeated. Each item is a pair: field 1 = peer UUID, field 2 = integer. Entries are ordered by this sequence (then by node id as a tie-break). Ascending order is top to bottom on the canvas. This matches a sequence-CRDT style position; the interpretation of the peer UUID itself is unverified.

**Deleted ids.** `graph>3>3` is a repeated UUID of tombstoned nodes. Verified: those nodes are not drawn in previews, and every child of a tombstone is also in the set.

`graph>3>4` is a repeated entry whose field 1 is a UUID. In tested exports it was a superset of the level-1 branches. Unverified; ignored.

## Limitations

- **Notes.** No node notes were present in tested exports, so note recovery is untested. `node>12` was always empty and might be the slot, but that is unconfirmed.
- **Folders.** The export does not record which MindNode folder a map lived in, so folder structure cannot be reconstructed from these files.
- **Undocumented format.** This is reverse-engineered from MindNode 2026.7.2 / format version 1. A later app version may change the protobuf layout.
- **Images and styling.** Branch colours, node positions and other styling are not written to the outlines.

## License

MIT. Copyright 2026 Mike Thrussell.
