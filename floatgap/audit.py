from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from . import service, store
from .values import decode, require, ident, Reject


def difference(expected, actual, path=''):
    if type(expected) is not type(actual):
        return path
    if isinstance(expected, dict):
        for key in sorted(expected.keys() | actual.keys()):
            child = f'{path}.{key}' if path else key
            if key not in expected or key not in actual:
                return child
            found = difference(expected[key], actual[key], child)
            if found is not None:
                return found
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            return path
        for index, (left, right) in enumerate(zip(expected, actual)):
            found = difference(left, right, f'{path}[{index}]')
            if found is not None:
                return found
    elif expected != actual:
        return path
    return None


def rows(db, table, scene, version):
    queries = {
        'ledger': ('SELECT kind,unit,tick,body FROM ledger WHERE scene=? AND version=? ORDER BY kind,unit', ('kind', 'unit')),
        'frame': ('SELECT tick,body FROM frame WHERE scene=? AND version=?', ('tick',)),
        'evidence': ('SELECT id,kind,unit FROM evidence WHERE scene=? AND version=? ORDER BY id', ('id',)),
    }
    sql, keys = queries[table]
    result = {}
    for row in db.execute(sql, (scene, version)):
        value = dict(row)
        if 'body' in value:
            value['body'] = decode(value['body'])
        result['/'.join(str(row[k]) for k in keys)] = value
    return result


def audit(db, scene):
    ident(scene)
    source = db.execute('SELECT * FROM scene WHERE id=?', (scene,)).fetchone()
    require(source is not None, 'SCENE_UNKNOWN')

    def fail(version, entity, field):
        return dict(ok=False, code='AUDIT_DIFFERENCE', scene=scene, event=version, entity=entity, field=field)

    events = db.execute('SELECT * FROM event WHERE scene=? ORDER BY version', (scene,)).fetchall()
    recorded = 0
    with TemporaryDirectory(prefix='floatgap-audit-') as tmp, closing(store.connect(str(Path(tmp)/'audit.sqlite'))) as replay:
        store.initialize(replay)
        for index, event in enumerate(events, 1):
            version = event['version']
            if version != index:
                return fail(index, 'event', 'version')
            try:
                data = decode(event['input'])
                if index == 1 and (event['command'] != 'load' or decode(source['seed']) != data):
                    return fail(1, 'seed', 'input')
                result = service.write(replay, event['command'], data)
            except (ValueError, TypeError, KeyError, Reject):
                return fail(version, 'event', 'input')
            if not result['ok'] or result['version'] != version or result['scene'] != scene:
                return fail(version, 'event', 'replay')
            for table in ('ledger', 'frame', 'evidence'):
                expected = rows(replay, table, scene, version)
                actual = rows(db, table, scene, version)
                for key in sorted(expected.keys() | actual.keys()):
                    field = difference(expected.get(key), actual.get(key))
                    if field is not None:
                        return fail(version, f'{table}/{key}', field or 'presence')
            receipt = db.execute('SELECT command,input,body FROM receipt WHERE scene=? AND request=?',
                                 (scene, data['request'])).fetchone()
            if receipt is None or receipt['command'] != event['command'] or receipt['input'] != event['input']:
                return fail(version, 'receipt', 'identity')
            field = difference(result, decode(receipt['body']))
            if field is not None:
                return fail(version, 'receipt', field)
            recorded = version
        if not recorded:
            return fail(1, 'event', 'presence')
        projected = replay.execute('SELECT * FROM scene WHERE id=?', (scene,)).fetchone()
        field = difference(dict(projected), dict(source))
        if field is not None:
            return fail(recorded, 'scene', field)
        field = difference(store.state(replay, scene), store.state(db, scene))
        if field is not None:
            return fail(recorded, 'entity', field)
    return dict(ok=True, scene=scene, events=recorded, frames=source['next_tick'], version=source['version'])
