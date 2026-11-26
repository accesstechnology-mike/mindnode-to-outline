#!/usr/bin/env python3
"""Build a tiny synthetic MindNode 2026 .mindnode and check the converter.

The fixture is generated at runtime in a temporary directory. It does not
use, and is not derived from, any real MindNode document.
"""
import json, os, sys, tempfile, zipfile, uuid, subprocess, shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import mindnode2outline as mn

# Deterministic UUIDs in a reserved documentation namespace, not from a real map.
_NS = uuid.UUID('12345678-1234-5678-1234-567812345678')

def _uid(name):
    return uuid.uuid5(_NS, 'mindnode-to-outline-fixture:' + name)

def _enc_varint(n):
    out = bytearray()
    while True:
        c = n & 0x7f
        n >>= 7
        if n:
            out.append(c | 0x80)
        else:
            out.append(c)
            return bytes(out)

def _key(f, w):
    return _enc_varint((f << 3) | w)

def _bytes(f, v):
    return _key(f, 2) + _enc_varint(len(v)) + v

def _int(f, v):
    return _key(f, 0) + _enc_varint(v)

def _str(f, s):
    return _bytes(f, s.encode('utf-8'))

def _rich(text):
    paras = []
    for line in text.split('\n'):
        paras.append(_bytes(4, _str(1, line)))
    return b''.join(_bytes(1, p) for p in paras)

def _node(u, text, task=None, tag_ids=None):
    data = _bytes(11, _rich(text))
    if task is not None:
        data += _bytes(2, _int(1, task))
    for tid in tag_ids or []:
        data += _bytes(14, tid)
    return _bytes(1, u.bytes) + _bytes(2, data)

def _entry(u, parent, children, sort_int=None, peer=None):
    e = _bytes(1, u.bytes)
    if parent is not None:
        e += _bytes(2, parent.bytes)
    for c in children:
        e += _bytes(3, c.bytes)
    if sort_int is not None:
        item = _bytes(1, peer.bytes) + _int(2, sort_int)
        e += _bytes(4, _bytes(1, item))
    return e

def write_fixture(path):
    """Write a multi-root map: open task, done+tag, tombstone, cross-link."""
    doc, peer = _uid('doc'), _uid('peer')
    alpha, bravo, charlie = _uid('alpha'), _uid('bravo'), _uid('charlie')
    a1, a2, echo = _uid('a1'), _uid('a2'), _uid('echo')
    tag, xconn = _uid('tag'), _uid('xconn')

    nodes = [
        _node(alpha, 'Alpha'),
        _node(bravo, 'Bravo'),
        _node(charlie, 'Charlie'),
        _node(a1, 'Alpha child 1', task=1),
        _node(a2, 'Alpha child 2', task=2, tag_ids=[tag.bytes]),
        _node(echo, 'Echo'),
    ]
    entries = [
        _entry(doc, None, [alpha, bravo, charlie]),
        _entry(alpha, doc, [a1, a2, echo], 1, peer),
        _entry(bravo, doc, [], 2, peer),
        _entry(charlie, doc, [], 3, peer),
        _entry(a1, alpha, [], 1, peer),
        _entry(a2, alpha, [], 2, peer),
        _entry(echo, alpha, [], 3, peer),
    ]
    tree = _bytes(1, doc.bytes)
    for e in entries:
        tree += _bytes(2, e)
    tree += _bytes(3, echo.bytes)

    aux = _bytes(3, _bytes(1, tag.bytes) + _str(2, 'example-tag'))
    x = (_bytes(1, xconn.bytes)
         + _bytes(2, _rich('cross label'))
         + _bytes(3, _bytes(1, a1.bytes))
         + _bytes(4, _bytes(1, bravo.bytes)))
    aux += _bytes(4, x)

    graph = b''.join(_bytes(2, n) for n in nodes)
    graph += _bytes(3, tree)
    graph += _bytes(5, aux)
    contents = _bytes(1, _bytes(2, _bytes(1, graph)))

    meta = {
        'exportAppVersion': '2026.7.2',
        'exportDate': '2026-01-01T00:00:00Z',
        'exportingPeerID': str(peer),
        'fileFormatVersion': 1,
        'minFileFormatVersionForReading': 1,
        'originalDocumentID': str(doc),
    }
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('Metadata.json', json.dumps(meta, indent=1))
        z.writestr('Contents.data', contents)
    return meta

def _texts(nodes):
    return [n['text'] for n in nodes]

def test_default(fn, outdir):
    name, stats = mn.convert(fn, outdir, include_deleted=False)
    assert name == 'Synthetic Fixture', name
    assert stats['match']
    assert stats['alive_nodes'] == 5
    assert stats['deleted_tombstones'] == 1
    assert stats['output_nodes'] == 5
    assert stats['roots'] == 3
    assert stats['cross_connections'] == 1
    assert stats['tasks'] == 2
    assert stats['max_depth'] == 2

    md = open(os.path.join(outdir, 'Synthetic Fixture.md')).read()
    assert md == (
        '# Synthetic Fixture\n'
        '\n'
        '- Alpha\n'
        '  - [ ] Alpha child 1\n'
        '  - [x] Alpha child 2 #example-tag\n'
        '- Bravo\n'
        '- Charlie\n'
        '\n'
        '## Cross-connections\n'
        '\n'
        '- Alpha child 1 -> Bravo (cross label)\n'
    )
    assert 'Echo' not in md

    data = json.load(open(os.path.join(outdir, 'Synthetic Fixture.json')))
    assert _texts(data['roots']) == ['Alpha', 'Bravo', 'Charlie']
    assert _texts(data['roots'][0]['children']) == ['Alpha child 1', 'Alpha child 2']
    assert data['roots'][0]['children'][0]['task'] == 'open'
    assert data['roots'][0]['children'][1]['task'] == 'done'
    assert data['roots'][0]['children'][1]['tags'] == ['example-tag']
    xc = data['cross_connections'][0]
    assert xc['from'] == 'Alpha child 1' and xc['to'] == 'Bravo' and xc['label'] == 'cross label'

    opml = open(os.path.join(outdir, 'Synthetic Fixture.opml')).read()
    assert '<?xml version="1.0" encoding="UTF-8"?>' in opml
    assert '_status="open"' in opml and '_status="done"' in opml
    assert '_tags="example-tag"' in opml
    assert 'Echo' not in opml

def test_include_deleted(fn, outdir):
    name, stats = mn.convert(fn, outdir, include_deleted=True)
    assert stats['match'] and stats['output_nodes'] == 6
    data = json.load(open(os.path.join(outdir, 'Synthetic Fixture.json')))
    kids = data['roots'][0]['children']
    assert _texts(kids) == ['Alpha child 1', 'Alpha child 2', 'Echo']
    assert kids[2]['deleted'] is True
    md = open(os.path.join(outdir, 'Synthetic Fixture.md')).read()
    assert '- Echo (deleted)' in md

def test_cli(fn, tmp):
    out = os.path.join(tmp, 'cli-out')
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, 'mindnode2outline.py'), fn, '-o', out],
        capture_output=True, text=True, check=True,
    )
    assert 'OK' in r.stdout
    assert os.path.isfile(os.path.join(out, 'Synthetic Fixture.md'))
    r2 = subprocess.run(
        [sys.executable, os.path.join(ROOT, 'mindnode2outline.py'), os.path.dirname(fn), '-o', out],
        capture_output=True, text=True, check=True,
    )
    assert '1 maps, 0 problems' in r2.stdout

def main():
    tmp = tempfile.mkdtemp(prefix='mn-outline-test-')
    try:
        fn = os.path.join(tmp, 'Synthetic Fixture.mindnode')
        write_fixture(fn)
        outdir = os.path.join(tmp, 'out')
        os.makedirs(outdir)
        test_default(fn, outdir)
        test_include_deleted(fn, outdir)
        test_cli(fn, tmp)
    finally:
        shutil.rmtree(tmp)
    print('ok')
    return 0

if __name__ == '__main__':
    sys.exit(main())
