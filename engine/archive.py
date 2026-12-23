"""Offline original-file handoff. No URL fetching, no edits to evidence or corrections in place.

Inventory is derived from actual dependencies, not the broader historical manifest.
The CLI is for the authorised local archivist, not a substitute for reading the PDFs.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

from . import records


def references(root: Path, *, diagnostic=False):
    for kind in ('report', 'reading', 'statement', 'event'):
        for path in sorted((root / (kind + 's')).glob('*.json')):
            try:
                doc = records.read(path)
                records.validate(kind, doc)
            except (OSError, ValueError):
                if not diagnostic:
                    raise
                continue  # malformed inputs are separately reported as rejected
            for source in doc['evidence'] if kind == 'report' else [doc['source']]:
                if source:
                    yield (
                        source,
                        {
                            'input_id': path.stem,
                            'path': str(path.relative_to(root)),
                            'issuer_id': source.get('issuer_id') or doc['issuer_id'],
                            'task_id': doc.get('task_id'),
                            'research_id': doc.get('research_id'),
                        },
                    )


def inventory(root: Path, *, diagnostic=False):
    files = {}
    for source, ref in references(root, diagnostic=diagnostic):
        sha = source['sha256']
        if sha not in files:
            path = root / 'sources' / f'{sha}.pdf'
            status = 'MISSING'
            if path.is_file():
                with path.open('rb') as stream:
                    header = stream.read(5)
                status = 'OK' if header == b'%PDF-' and records.digest(path) == sha else 'MISMATCH'
            files[sha] = {
                'sha256': sha,
                'title': source['title'],
                'url': source['url'],
                'disclosed_on': source['disclosed_on'],
                'status': status,
                'bytes': path.stat().st_size if status == 'OK' else None,
                'references': [],
            }
        files[sha]['references'].append(ref)
    return list(files.values())


def gaps(root: Path):
    return [
        dict(sha256=d['sha256'], title=d['title'], **d['references'][0])
        for d in inventory(root, diagnostic=True)
        if d['status'] != 'OK'
    ]


def checked(path: Path, sha: str) -> bytes:
    records.require(re.fullmatch(r'[0-9a-f]{64}', sha), '必须提供完整 SHA-256')
    content = path.read_bytes()
    records.require(
        content.startswith(b'%PDF-') and hashlib.sha256(content).hexdigest() == sha,
        f'{path}: 不是预期原件，需要 {sha}.pdf',
    )
    return content


def deposit(root: Path, path: Path, sha: str):
    with records.locked(root):
        content = checked(path, sha)
        dest = root / 'sources' / f'{sha}.pdf'
        records.save(dest, content, append=True)
        return dest


def restore(root: Path, directories: list[Path]):
    """Check *all* missing bytes before appending. Never delete a mismatched existing file."""
    with records.locked(root):
        pending = {}
        for doc in inventory(root):
            sha = doc['sha256']
            if doc['status'] == 'OK':
                continue
            records.require(doc['status'] == 'MISSING', f'{sha}.pdf 在库但不匹配，须由归档方核查')
            paths = (base / f'{sha}.pdf' for base in directories)
            path = next((p for p in paths if p.is_file()), None)
            records.require(path, f"{doc['title']} 缺少原件 {sha}.pdf")
            checked(path, sha)
            pending[sha] = path
        for sha, path in pending.items():
            records.save(root / 'sources' / f'{sha}.pdf', checked(path, sha), append=True)
        return len(pending)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=records.DATA)
    commands = parser.add_subparsers(dest='action', required=True)
    listing = commands.add_parser('inventory', help='只读：从引用反查原件、URL、SHA-256 和缺口')
    listing.add_argument('--gaps', action='store_true', help='仅列出缺失或不匹配的原件')
    recovery = commands.add_parser('restore', help='仅从授权本地目录追加缺失的 <SHA-256>.pdf')
    recovery.add_argument('directories', type=Path, nargs='+')
    add = commands.add_parser('add', help='授权归档方：校验并追加一份新原件，不产生阅读记录')
    add.add_argument('path', type=Path)
    add.add_argument('--sha256', required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == 'inventory':
            with records.locked(args.data_dir):
                rows = inventory(args.data_dir)
            if args.gaps:
                rows = [d for d in rows if d['status'] != 'OK']
            print(records.encode(rows).decode(), end='')
        elif args.action == 'restore':
            n = restore(args.data_dir, args.directories)
            print(f'已恢复 {n} 份原件。请重新执行 records check 和 publish --check。')
        else:
            print(deposit(args.data_dir, args.path, args.sha256))
        return 0
    except (OSError, ValueError) as e:
        print(f'归档失败：{e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
