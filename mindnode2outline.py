#!/usr/bin/env python3
"""Convert new-MindNode (2026.x, fileFormatVersion 1) .mindnode exports to
Markdown outline, OPML and JSON tree. Stdlib only.

See README.md for reverse-engineered format notes. Tested with MindNode
2026.7.2 export format version 1.
"""
import sys, os, json, zipfile, struct, re, glob
from xml.sax.saxutils import quoteattr, escape

# ---------- protobuf ----------
def _varint(b, i):
    r = s = 0
    while True:
        c = b[i]; i += 1; r |= (c & 0x7f) << s; s += 7
        if c < 0x80: return r, i

def parse(b):
    i = 0; out = []
    while i < len(b):
        k, i = _varint(b, i); f, w = k >> 3, k & 7
        if f == 0: raise ValueError('field 0')
        if w == 0: v, i = _varint(b, i)
        elif w == 1: v = b[i:i+8]; i += 8
        elif w == 5: v = b[i:i+4]; i += 4
        elif w == 2:
            l, i = _varint(b, i); v = b[i:i+l]; i += l
            if i > len(b): raise ValueError('truncated')
        else: raise ValueError('wire type %d' % w)
        out.append((f, w, v))
    return out

def fields(b, f): return [v for ff, w, v in parse(b) if ff == f] if b else []
def one(b, f, d=None):
    x = fields(b, f); return x[0] if x else d
def path(b, *fs):
    cur = [b]
    for f in fs: cur = [v for c in cur for v in fields(c, f)]
    return cur
def dbl(v): return struct.unpack('<d', v)[0]
def uid(b): return b.hex() if b else None

def rich_text(rt):
    """rt = rich-text message: 1=paragraph (4=run, 1=string). Concatenate runs;
    paragraphs joined with newline."""
    paras = []
    for p in fields(rt, 1):
        paras.append(''.join(s.decode('utf-8', 'replace') for run in fields(p, 4) for s in fields(run, 1)))
    return '\n'.join(paras)

# ---------- model ----------
def load_map(fn):
    z = zipfile.ZipFile(fn)
    meta = json.loads(z.read('Metadata.json'))
    c = z.read('Contents.data')
    g = path(c, 1, 2, 1)[0]
    tags = {}
    for t in path(g, 5, 3):
        tags[one(t, 1)] = (one(t, 2) or b'').decode('utf-8', 'replace')
    nodes = {}
    proto_texts = 0
    for n in fields(g, 2):
        u = one(n, 1); d = one(n, 2, b'')
        rt = one(d, 11)
        paras = fields(rt, 1) if rt else []
        proto_texts += 1
        task = one(d, 2)
        state = one(task, 1) if task else None
        nodes[u] = {
            'id': uid(u),
            'text': rich_text(rt) if rt else '',
            'task': {1: 'open', 2: 'done'}.get(state, ('unknown:%s' % state) if task else None),
            'tags': [tags.get(t, 'tag:' + uid(t)) for t in fields(d, 14)],
        }
    tree = one(g, 3)
    doc = one(tree, 1)
    entries = {}
    for e in fields(tree, 2):
        u = one(e, 1)
        key = tuple((one(x, 2, 0), one(x, 1, b'')) for x in fields(one(e, 4, b''), 1))
        entries[u] = {'parent': one(e, 2), 'children': fields(e, 3), 'key': key}
    deleted = set(fields(tree, 3))
    xconns = []
    for x in path(g, 5, 4):
        a = one(one(x, 3, b''), 1); b = one(one(x, 4, b''), 1)
        lab = one(x, 2)
        xconns.append({'id': uid(one(x, 1)), 'from': a, 'to': b,
                       'label': rich_text(lab) if lab else ''})
    return {'meta': meta, 'doc': doc, 'nodes': nodes, 'entries': entries,
            'deleted': deleted, 'xconns': xconns, 'tags': tags, 'proto_texts': proto_texts}

def build(m, include_deleted=False):
    nodes, entries, deleted = m['nodes'], m['entries'], m['deleted']
    seen = set()
    def kids(u):
        e = entries.get(u)
        if not e: return []
        ch = [c for c in e['children'] if include_deleted or c not in deleted]
        return sorted(ch, key=lambda c: (entries.get(c, {}).get('key', ()), c))
    def mk(u, depth):
        if u in seen: return {'id': uid(u), 'text': '[cycle]', 'children': []}
        seen.add(u)
        n = dict(nodes.get(u) or {'id': uid(u), 'text': '[missing node data]', 'task': None, 'tags': []})
        if u in deleted: n['deleted'] = True
        n['children'] = [mk(c, depth + 1) for c in kids(u)]
        return n
    roots = [mk(r, 1) for r in kids(m['doc'])]
    alive = {u for u in nodes if u not in deleted}
    reach = {u for u in seen if u in nodes}
    titles = {u: nodes[u]['text'] for u in nodes}
    xc = []
    for x in m['xconns']:
        hidden = x['from'] in deleted or x['to'] in deleted
        if hidden and not include_deleted: continue
        xc.append({'from_id': uid(x['from']), 'to_id': uid(x['to']),
                   'from': titles.get(x['from'], '[missing]'), 'to': titles.get(x['to'], '[missing]'),
                   'label': x['label'], **({'endpoint_deleted': True} if hidden else {})})
    def depth(n): return 1 + max((depth(c) for c in n['children']), default=0)
    stats = {
        'proto_node_entries': m['proto_texts'],
        'deleted_tombstones': len(deleted & set(nodes)),
        'alive_nodes': len(alive),
        'output_nodes': len(reach) if include_deleted else len(reach & alive),
        'orphans_alive_unreachable': sorted(uid(u) for u in alive - reach),
        'tree_entries_without_node_data': sorted(uid(u) for u in entries if u not in nodes and u != m['doc']),
        'nodes_without_tree_entry': sorted(uid(u) for u in nodes if u not in entries),
        'roots': len(roots),
        'max_depth': max((depth(r) for r in roots), default=0),
        'cross_connections': len(xc),
        'tasks': sum(1 for u in alive if nodes[u]['task']),
    }
    expected = len(nodes) if include_deleted else stats['alive_nodes']
    stats['match'] = (stats['output_nodes'] == expected and not stats['orphans_alive_unreachable']
                      and not stats['tree_entries_without_node_data'] and not stats['nodes_without_tree_entry'])
    return roots, xc, stats

# ---------- writers ----------
def label(n, md=True):
    t = n['text'] if n['text'] else '(empty)'
    t = t.replace('\r', '')
    pre = ''
    if n.get('task') == 'open': pre = '[ ] '
    elif n.get('task') == 'done': pre = '[x] '
    suf = ''.join(' #' + re.sub(r'\s+', '_', t_) for t_ in n.get('tags', []))
    if n.get('deleted'): suf += ' (deleted)'
    return pre + t + suf

def to_md(name, roots, xc):
    out = ['# ' + name, '']
    def rec(n, d):
        lines = label(n).split('\n')
        out.append('  ' * d + '- ' + lines[0])
        for l in lines[1:]: out.append('  ' * d + '  ' + l)
        for c in n['children']: rec(c, d + 1)
    for r in roots: rec(r, 0)
    if xc:
        out += ['', '## Cross-connections', '']
        for x in xc:
            out.append('- %s -> %s%s' % (x['from'].replace('\n', ' ') or '(empty)', x['to'].replace('\n', ' ') or '(empty)',
                                          (' (%s)' % x['label']) if x['label'] else ''))
    return '\n'.join(out) + '\n'

def to_opml(name, roots, xc):
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<opml version="2.0">',
           '<head><title>%s</title></head>' % escape(name), '<body>']
    def rec(n, d):
        a = 'text=%s' % quoteattr(n['text'] or '')
        if n.get('task'): a += ' _status=%s' % quoteattr(n['task'])
        if n.get('tags'): a += ' _tags=%s' % quoteattr(','.join(n['tags']))
        a += ' _id=%s' % quoteattr(n['id'])
        if n['children']:
            out.append('  ' * d + '<outline %s>' % a)
            for c in n['children']: rec(c, d + 1)
            out.append('  ' * d + '</outline>')
        else:
            out.append('  ' * d + '<outline %s/>' % a)
    for r in roots: rec(r, 1)
    if xc:
        out.append('  <outline text="Cross-connections" _type="cross-connections">')
        for x in xc:
            out.append('    <outline text=%s _from=%s _to=%s/>' % (
                quoteattr('%s -> %s%s' % (x['from'], x['to'], (' (%s)' % x['label']) if x['label'] else '')),
                quoteattr(x['from_id']), quoteattr(x['to_id'])))
        out.append('  </outline>')
    out += ['</body>', '</opml>']
    return '\n'.join(out) + '\n'

def safe(name): return re.sub(r'[/\\:\x00]', '_', name).strip() or 'untitled'

def convert(fn, outdir, include_deleted=False):
    m = load_map(fn)
    name = os.path.splitext(os.path.basename(fn))[0]
    roots, xc, stats = build(m, include_deleted)
    base = os.path.join(outdir, safe(name))
    open(base + '.md', 'w').write(to_md(name, roots, xc))
    open(base + '.opml', 'w').write(to_opml(name, roots, xc))
    json.dump({'name': name, 'document_id': m['meta'].get('originalDocumentID'),
               'export_date': m['meta'].get('exportDate'), 'app_version': m['meta'].get('exportAppVersion'),
               'roots': roots, 'cross_connections': xc, 'stats': stats},
              open(base + '.json', 'w'), ensure_ascii=False, indent=1)
    return name, stats

def _collect_inputs(inputs):
    files = []
    for p in inputs:
        if os.path.isdir(p):
            found = sorted(glob.glob(os.path.join(p, '*.mindnode')))
            if not found:
                raise SystemExit('no .mindnode files in directory: %s' % p)
            files.extend(found)
        else:
            files.append(p)
    return files

def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('inputs', nargs='+', help='.mindnode file(s) or a directory of them')
    ap.add_argument('-o', '--out', required=True, help='output directory')
    ap.add_argument('--include-deleted', action='store_true', help='also emit tombstoned nodes, marked (deleted)')
    a = ap.parse_args(argv)
    files = _collect_inputs(a.inputs)
    os.makedirs(a.out, exist_ok=True)
    report = {}; bad = 0
    print('%-26s %6s %6s %6s %6s %5s %5s %4s %s' % ('map', 'proto', 'del', 'alive', 'out', 'roots', 'depth', 'xc', 'ok'))
    for fn in files:
        try:
            name, s = convert(fn, a.out, a.include_deleted)
        except Exception as e:
            print('ERROR', fn, e); bad += 1; continue
        report[name] = s
        bad += not s['match']
        print('%-26s %6d %6d %6d %6d %5d %5d %4d %s' % (name[:26], s['proto_node_entries'], s['deleted_tombstones'],
              s['alive_nodes'], s['output_nodes'], s['roots'], s['max_depth'], s['cross_connections'],
              'OK' if s['match'] else 'MISMATCH'))
    json.dump(report, open(os.path.join(a.out, '_report.json'), 'w'), indent=1)
    print('%d maps, %d problems' % (len(report), bad))
    return 1 if bad else 0

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
