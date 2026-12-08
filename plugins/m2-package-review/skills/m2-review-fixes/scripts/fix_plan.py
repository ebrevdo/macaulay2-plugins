#!/usr/bin/env python3
"""Map a finished Macaulay2 package review onto the package's code, and find the packages that use it.

Run it before splitting the review's findings into fix rounds:

    python3 -I fix_plan.py review.json --root <dir> [--packages <dir>] [--json] [--max N]

--root is the directory the review's evidence paths are relative to, the one that holds Package.m2
(the same --root that render_report.py takes). --packages is the directory searched for packages that
load the reviewed one. It defaults to --root, which inside the Macaulay2 source tree is
M2/Macaulay2/packages.

It needs the m2-package-review skill, which ships in the same plugin; it finds that skill beside this one,
in the usual skill folders or in a plugin cache, or through M2REVIEW_SCRIPTS, and prints where.

The output has three parts:

1. Findings: every cited location (evidence and also_at), placed in the top-level definition,
   documentation node or TEST block that contains it. A TEST is numbered as `check(i, "Package")`
   numbers it.
2. Places: each definition, documentation page or test, with the findings that touch it. Overloads
   of one function share an entry. Findings that share a place usually belong in the same round.
3. Dependents: each package that loads the reviewed one, where it loads it, and the lines of its
   loaded code that use the reviewed package's exported symbols. A load inside a function body runs
   only when that function is called, so it is marked as deferred. Uses in documentation, in tests and
   after `end` are counted separately: a fix cannot break code that Macaulay2 never loads.

Parsing is shared with the m2-package-review scanner, so "loaded", "documentation" and "test" mean the
same thing in both skills. Only the Python standard library is used.
"""
import argparse
import glob
import json
import os
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))


def find_review_scripts():
    """The m2-package-review skill's scripts directory: M2REVIEW_SCRIPTS, the plugin folder this skill
    ships in, the usual skill folders, or the newest copy in a Claude Code or Codex plugin cache."""
    home = os.path.expanduser('~')
    version = lambda p: [int(x) for x in re.findall(r'\d+', p.split('m2-package-review')[1])]
    cands = [os.environ.get('M2REVIEW_SCRIPTS', ''), os.path.join(HERE, '..', '..', 'm2-package-review', 'scripts')]
    cands += [os.path.join(home, d, 'm2-package-review', 'scripts') for d in ('.claude/skills', '.agents/skills', '.codex/skills')]
    for cache in ('.claude/plugins/cache', '.codex/plugins/cache'):
        found = glob.glob(os.path.join(home, cache, '*', 'm2-package-review', '*', 'skills', 'm2-package-review', 'scripts'))
        cands += sorted(found, key=version, reverse=True)
    for c in cands:
        if c and os.path.isfile(os.path.join(c, 'm2_package_scan.py')):
            return os.path.normpath(c)
    sys.exit('fix_plan: cannot find the m2-package-review skill, whose parser this script shares. Install the '
             'm2-package-review plugin, which ships both skills, or set M2REVIEW_SCRIPTS to its scripts directory.')


REVIEW_SCRIPTS = find_review_scripts()
REVIEW_SKILL = os.path.join(os.path.dirname(REVIEW_SCRIPTS), 'SKILL.md')
sys.path.insert(0, REVIEW_SCRIPTS)
import m2_package_scan as scan  # noqa: E402  (the review skill's parser)

SEVERITY = {1: 'Critical', 2: 'Major', 3: 'Moderate', 4: 'Minor'}
ASSIGN_RE = re.compile(r'^\s*([A-Za-z][^=:"]*?)\s*:?=(?!=)')
NAME_RE = re.compile(r"[A-Za-z][\w']*")
EXPORT_RE = re.compile(r'\bexport(?:Mutable)?\s*\{(.*?)\}', re.S)
ALSO_AT_RE = re.compile(r'(.+?):(\d+)(?:-(\d+))?$')


def statement_label(stmt):
    """Name a top-level statement by what it assigns or installs: `f(ZZ,List)`, `f ZZ`, `x`."""
    first = next((l.code for l in stmt if l.code.strip()), '')
    if not first:
        return None
    m = ASSIGN_RE.match(first)
    text = m.group(1) if m else first.strip()[:50]
    return re.sub(r'\s*,\s*', ',', re.sub(r'\s+', ' ', text)).strip()


def base_name(label):
    """Index key: the function a definition or page is about, so overloads share an entry.
    A page keyed by a string (a tutorial or overview title) keeps its whole title."""
    if label.startswith('"'):
        return label.strip('"')
    m = NAME_RE.search(label)
    return m.group(0) if m else label


def doc_label(node):
    """The first key of a documentation node, as written: `f`, `(f, ZZ)`, `[f, Opt]` or a quoted title."""
    if not node['keys']:
        return node['line'].raw.strip()[:60]
    parts = scan.split_top(node['keys'][0].strip().rstrip(','))
    first = (parts[0] if parts else node['keys'][0]).strip()
    return first if len(first) <= 60 else first[:57] + '...'


def package_places(entry):
    """Map each loaded (file, line) of a package to (kind, label): code, doc or test."""
    _, raw, _, post_end, _, _ = scan.load_package(entry)
    lines = scan.classify(raw)
    where = {}
    for stmt in scan.statements([l for l in lines if l.region == 'impl']):
        label = statement_label(stmt)
        if label:
            for l in stmt:
                where[(l.file, l.no)] = ('code', label)
    for node in scan.parse_doc_nodes([l for l in lines if l.region == 'doc']):
        key = doc_label(node)
        for l in node['lines'] + [node['line']]:
            where[(l.file, l.no)] = ('doc', key)
    first = {}
    for l in lines:
        if l.region == 'test':
            f = first.setdefault(l.test_id, l)
            where[(l.file, l.no)] = ('test', f'{l.test_id - 1} ({f.file}:{f.no})')
    ends = {p['file']: p['line'] for p in post_end}
    return where, ends


def locations(finding):
    """(file, start, end, how) for each evidence and also_at entry; also_at may be dicts or 'file:a-b'."""
    out = []
    for e in finding.get('evidence') or []:
        loc = (e['file'], e['start_line'], e.get('end_line', e['start_line']), 'evidence')
        if loc not in out:  # one range may be cited twice, with different quoted lines
            out.append(loc)
    for a in finding.get('also_at') or []:
        if isinstance(a, dict):
            out.append((a['file'], a['start_line'], a.get('end_line', a['start_line']), 'also_at'))
        else:
            m = ALSO_AT_RE.match(str(a).strip())
            if m:
                out.append((m.group(1), int(m.group(2)), int(m.group(3) or m.group(2)), 'also_at'))
    return out


def place_findings(review, where, ends):
    findings, index = [], defaultdict(list)
    for f in review.get('findings', []):
        locs = []
        for file, a, b, how in locations(f):
            labels = []
            for no in range(a, b + 1):
                if file in ends and no > ends[file]:
                    p = ('unloaded', 'after end')
                else:
                    p = where.get((file, no))
                if p and p not in labels:
                    labels.append(p)
            locs.append(dict(loc=f'{file}:{a}' + (f'-{b}' if b != a else ''), how=how,
                             places=[dict(kind=k, label=v) for k, v in labels]))
            for k, v in labels:
                key = (k, base_name(v) if k in ('code', 'doc') else v)
                if f['id'] not in index[key]:
                    index[key].append(f['id'])
        findings.append(dict(id=f['id'], severity=SEVERITY.get(f.get('severity'), str(f.get('severity'))),
                             kind=f.get('kind', ''), title=f.get('title', ''), locations=locs))
    places = [dict(kind=k, name=n, findings=ids) for (k, n), ids in index.items()]
    places.sort(key=lambda p: (-len(p['findings']), p['kind'], p['name']))
    return findings, places


def exported_symbols(entry):
    _, raw, *_ = scan.load_package(entry)
    code = '\n'.join(scan.strip_comment(ln) for _, _, ln in raw)
    names = set()
    for m in EXPORT_RE.finditer(code):
        names |= {a or b for a, b in re.findall(r'"([^"]+)"|\b([A-Za-z][A-Za-z0-9\']*)\b', m.group(1))}
    names.discard('symbol')
    return sorted(n for n in names if NAME_RE.fullmatch(n))


def package_files(entry):
    """The entry file and every .m2 file in its auxiliary directory."""
    files = [entry]
    aux = entry[:-3]
    if os.path.isdir(aux):
        for d, _, fs in os.walk(aux):
            files += [os.path.join(d, f) for f in fs if f.endswith('.m2')]
    return files


def dependents(pkg, pkg_entry, packages_dir):
    symbols = exported_symbols(pkg_entry)
    sym_re = re.compile(r"(?<![\w'$])(?:%s\$)?(%s)(?![\w'])" % (re.escape(pkg), '|'.join(map(re.escape, symbols)))) \
        if symbols else None
    mention = re.compile(r'"%s"|\b%s\$' % (re.escape(pkg), re.escape(pkg)))
    out = []
    for name in sorted(os.listdir(packages_dir)):
        entry = os.path.join(packages_dir, name)
        if not name.endswith('.m2') or not os.path.isfile(entry) or os.path.samefile(entry, pkg_entry):
            continue
        texts = []
        for fn in package_files(entry):
            try:
                with open(fn, errors='replace') as fh:
                    texts.append(fh.read())
            except OSError:
                pass
        if not any(mention.search(t) for t in texts):
            continue
        _, raw, _, post_end, _, _ = scan.load_package(entry)
        lines = scan.classify(raw)
        impl = [l for l in lines if l.region == 'impl']
        frames = dict(zip([(l.file, l.no) for l in impl], scan.paren_frames(impl)))
        loads, calls, docs_tests = [], [], 0
        for l in lines:
            if l.region == 'impl':
                if mention.search(l.code) and re.search(r'"%s"' % re.escape(pkg), l.code):
                    deferred = any(re.search(r'->\s*$', fr) for fr in frames.get((l.file, l.no), []))
                    loads.append(dict(loc=l.loc(), deferred=deferred))
                if sym_re:
                    used = sorted(set(sym_re.findall(scan.no_strings(l.code))))
                    if used:
                        calls.append(dict(loc=l.loc(), symbols=used))
            elif sym_re and sym_re.search(scan.strip_comment(l.raw) if l.region == 'doc' else l.code):
                docs_tests += 1
        after_end = 0
        for p in post_end:
            try:
                with open(os.path.join(os.path.dirname(entry), p['file']), errors='replace') as fh:
                    rest = fh.read().splitlines()[p['line']:]
            except OSError:
                continue
            if sym_re:
                after_end += sum(1 for ln in rest if sym_re.search(scan.strip_comment(ln)))
        if not loads and not calls:
            status = 'mentions only'  # e.g. in docs, a string, or code after `end`
        elif loads and all(x['deferred'] for x in loads):
            status = 'loads on demand'
        else:
            status = 'loads'
        out.append(dict(package=name[:-3], status=status, loads=loads, calls=calls,
                        docs_and_tests=docs_tests, after_end=after_end))
    order = {'loads': 0, 'loads on demand': 1, 'mentions only': 2}
    out.sort(key=lambda d: (order[d['status']], -len(d['calls']), d['package']))
    return symbols, out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('review')
    ap.add_argument('--root', required=True, help='directory the evidence paths are relative to')
    ap.add_argument('--packages', help='directory searched for packages that load this one (default: --root)')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--max', type=int, default=12, help='call sites shown per dependent in text mode')
    a = ap.parse_args()
    with open(a.review) as fh:
        review = json.load(fh)
    pkg = review['package']
    entry = os.path.join(a.root, pkg + '.m2')
    if not os.path.isfile(entry):
        sys.exit(f'fix_plan: {entry} not found; --root must hold {pkg}.m2')
    where, ends = package_places(entry)
    findings, places = place_findings(review, where, ends)
    symbols, deps = dependents(pkg, entry, a.packages or a.root)
    if a.json:
        json.dump(dict(package=pkg, review_skill=REVIEW_SKILL, findings=findings, places=places,
                       exported=symbols, dependents=deps),
                  sys.stdout, indent=1)
        print()
        return
    print(f'# {pkg}: {len(findings)} findings\n# review skill (for the briefs): {REVIEW_SKILL}')
    for f in findings:
        print(f"\n{f['id']} {f['severity']} {f['kind']}: {f['title']}")
        for loc in f['locations']:
            ps = '; '.join(f"{p['kind']} {p['label']}" for p in loc['places']) or 'not mapped'
            print(f"    {loc['loc']}{' (also at)' if loc['how'] == 'also_at' else ''}  ->  {ps}")
    print('\n# Places touched by more than one finding')
    shared = [p for p in places if len(p['findings']) > 1]
    for p in shared:
        print(f"  {p['kind']:8} {p['name']}: {', '.join(p['findings'])}")
    if not shared:
        print('  none')
    print(f'\n# Packages in {a.packages or a.root} that use {pkg}')
    for d in deps:
        loads = ', '.join(x['loc'] + (' (deferred)' if x['deferred'] else '') for x in d['loads']) or 'no load in loaded code'
        print(f"\n{d['package']}: {d['status']}; {loads}")
        for c in d['calls'][:a.max]:
            print(f"    {c['loc']}  {', '.join(c['symbols'])}")
        if len(d['calls']) > a.max:
            print(f"    ... {len(d['calls']) - a.max} more")
        extra = []
        if d['docs_and_tests']:
            extra.append(f"{d['docs_and_tests']} line{'s' * (d['docs_and_tests'] != 1)} in docs and tests")
        if d['after_end']:
            extra.append(f"{d['after_end']} line{'s' * (d['after_end'] != 1)} after `end` (never loaded)")
        if extra:
            print('    ' + '; '.join(extra))
    if not deps:
        print('  none')


if __name__ == '__main__':
    main()
