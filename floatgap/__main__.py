import argparse
import sqlite3
from contextlib import closing
from pathlib import Path
from . import audit, service, store
from .values import Reject, decode, encode


class JsonParser(argparse.ArgumentParser):
    def error(self, message):
        raise Reject(f'ARGUMENT_ERROR: {message}')


def parser():
    root = JsonParser(prog='python -B -m floatgap', description='浮隙离线演练台')
    root.add_argument('--db', default='floatgap.sqlite')
    groups = root.add_subparsers(dest='group', required=True)
    for action in ('init', 'load', 'show', 'audit', 'demo'):
        command = groups.add_parser(action)
        if action == 'load':
            command.add_argument('--input', required=True, type=Path)
        if action in ('show', 'audit'):
            command.add_argument('--scene', required=True)
        if action == 'show':
            command.add_argument('--version', type=int)
            command.add_argument('--ledger', action='store_true')
        if action == 'demo':
            command.add_argument('--case', choices=['all'], required=True)
    for family in ('joint', 'wave', 'hull', 'moor', 'chamber'):
        group = groups.add_parser(family).add_subparsers(dest='action', required=True)
        for name in service.EXTRAS:
            if name.startswith(family+' '):
                group.add_parser(name.split()[1]).add_argument('--input', required=True, type=Path)
        if family in ('hull', 'moor', 'chamber'):
            query = group.add_parser('show')
            query.add_argument('--scene', required=True)
            query.add_argument('--version', type=int)
    return root


def dispatch(args):
    if args.group == 'demo':
        from .demo import run
        return run()
    action = getattr(args, 'action', args.group)
    readonly = action in ('show', 'audit')
    with closing(store.connect(args.db, readonly=readonly)) as db:
        if action == 'init':
            store.initialize(db)
            return dict(ok=True, schema_version=1)
        if readonly:
            db.execute('BEGIN')
            if action == 'audit':
                return audit.audit(db, args.scene)
            return service.show(db, args.scene, None if args.group == 'show' else args.group, args.version, getattr(args, 'ledger', False))
        command = args.group if action == args.group else f'{args.group} {action}'
        return service.write(db, command, decode(args.input.read_text(encoding='utf-8')))


def main(argv=None):
    try:
        args = parser().parse_args(argv)
        result = dispatch(args)
    except (Reject, ValueError, OSError, sqlite3.Error, AssertionError) as error:
        result = dict(ok=False, code=str(error) or type(error).__name__)
    print(encode(result))
    return 0 if result.get('ok', True) else 1


if __name__ == '__main__':
    raise SystemExit(main())
