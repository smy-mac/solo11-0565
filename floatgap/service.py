import sqlite3
from fractions import Fraction as F
from . import hull, moor, chamber, store
from .values import UNITS, Reject, decode, encode, exact, fields, ident, integer, require

COMMON = ('scene', 'request', 'version')
EXTRAS = {
    'load': ('mode',), 'wave revise': ('waves',), 'joint step': ('tick',),
    'hull step': ('tick', 'h'), 'moor step': ('tick', 'A', 'B'),
    'chamber step': ('tick', 'h', 'z', 'r'), 'hull transfer': ('source', 'amount'),
    'hull breach': (), 'hull seal': ('generation', 'evidence'),
    'hull drain': ('generation', 'evidence', 'amount'),
    'moor remoor': ('generation', 'evidence', 'frame'), 'moor rejoin': ('generation', 'evidence', 'frame'),
}


class Interrupted(RuntimeError):
    pass


def wave_parameters(data):
    fields(data, *UNITS)
    for pair in data.values():
        fields(pair, 'H', 'p')
        integer(pair['H'], 0, 2)
        integer(pair['p'], 0, 3)
    return data


def start(seed, version):
    mode = seed['mode']
    require(mode in ('joint', 'hull', 'moor', 'chamber'), 'INVALID_MODE')
    entities = {u: {} for u in (UNITS if mode in ('joint', 'moor') else ('A',))}
    for unit in entities.values():
        if mode in ('joint', 'hull'):
            unit.update(hull.initial())
        if mode in ('joint', 'moor'):
            unit.update(moor.initial())
        if mode in ('joint', 'chamber'):
            unit['chamber'] = chamber.initial()
    if mode in ('joint', 'moor'):
        entities['shared'] = {'connection': moor.connection()}
    if mode == 'joint':
        entities['shared']['wave'] = dict(parameters=wave_parameters(seed['waves']), effective_tick=0, version=version)
    return entities


def latest(db, scene, version=None):
    if version is None:
        row = db.execute('SELECT body FROM frame WHERE scene=? ORDER BY tick DESC LIMIT 1', (scene,)).fetchone()
    else:
        row = db.execute('SELECT body FROM frame WHERE scene=? AND version=?', (scene, version)).fetchone()
    return decode(row[0]) if row else None


def ledger(db, scene, version, tick, kind, unit, body):
    db.execute('INSERT INTO ledger VALUES(?,?,?,?,?,?)', (scene, version, tick, kind, unit, encode(body)))
    return dict(scene=scene, version=version, tick=tick, kind=kind, unit=unit)


def physical(db, scene, version, tick, mode, entities, data, fault):
    def record(kind, unit, body):
        return ledger(db, scene, version, tick, kind, unit, body)

    result = dict(tick=tick, version=version, scene=scene)
    hull_rows, moor_rows, hull_refs, load_refs = {}, {}, {}, {}
    if mode == 'joint':
        result['feedback_before'] = dict(J=entities['shared']['connection']['J'],
                                         **{u: entities[u]['chain']['f'] for u in UNITS})
        wave = entities['shared']['wave']
        waves = {u: p['H']*(1, 0, -1, 0)[(tick+p['p']) % 4] for u, p in wave['parameters'].items()}
        wave_ref = dict(scene=scene, version=wave['version'], tick=wave['effective_tick'], kind='wave', unit='shared')
        result.update(waves=waves, wave_ref=wave_ref)
        positions = moor.offsets(entities, entities['shared']['connection'], waves)
    elif mode == 'moor':
        for u in UNITS:
            fields(data[u], 'x', 'h')
        positions = {u: exact(data[u]['x'], -4, 4) for u in UNITS}
        waves = {u: integer(data[u]['h'], -2, 2) for u in UNITS}
    else:
        waves = {'A': integer(data['h'], -2, 2)}
        positions = {'A': waves['A']}
    if mode in ('joint', 'hull'):
        for u, h in waves.items():
            row = hull.step(entities[u], h, positions[u])
            if mode == 'joint':
                row['wave_ref'] = wave_ref
            hull_rows[u] = row
            hull_refs[u] = record('float_water', u, row)
        result['hull'] = hull_rows
    if mode in ('joint', 'moor'):
        moor_rows, link = moor.step(entities, entities['shared']['connection'], positions, waves)
        for u, row in moor_rows.items():
            if mode == 'joint':
                row['float_ref'] = hull_refs[u]
            load_refs[u] = record('chain_anchor_load', u, row)
        link['load_refs'] = load_refs
        link_ref = record('connection_load', 'shared', link)
        result.update(moor=moor_rows, connection=link)
    store.persist(db, scene, entities)
    if mode == 'joint' and fault == 'mid_step':
        raise Interrupted('mid_step')
    if mode in ('joint', 'chamber'):
        water, sections = {}, {}
        for u, h in waves.items():
            if mode == 'joint':
                afloat = hull_rows[u]
                z, r, pulse = afloat['z'], afloat['r'], moor_rows[u]['F']
            else:
                z, r, pulse = exact(data['z'], F(-3, 2), 1), exact(data['r'], -6, 6), 0
            water[u] = chamber.step(entities[u]['chamber'], h, z, r, pulse)
            section = chamber.assess(u, water[u], hull_rows.get(u), moor_rows.get(u))
            if mode == 'joint':
                water[u].update(float_ref=hull_refs[u], load_ref=load_refs[u], wave_ref=wave_ref)
                section.update(float_ref=hull_refs[u], load_ref=load_refs[u], wave_ref=wave_ref,
                               connection_ref=link_ref)
            section['water_ref'] = record('chamber_water', u, water[u])
            sections[u] = section
            record('section', u, section)
        result.update(chamber=water, sections=sections)
    if mode == 'joint':
        reasons = [dict(unit=u, code=code) for u in UNITS for code in sections[u]['reasons']]
        if link['status'] == 'OPEN':
            reasons.append(dict(unit='shared', code='CONNECTION_OPEN'))
        result.update(reasons=reasons, shielding='UNSHIELDED' if reasons else 'SHIELDED')
        record('shielding', 'shared', dict(status=result['shielding'], reasons=reasons, connection_ref=link_ref))
    db.execute('INSERT INTO frame VALUES(?,?,?,?)', (scene, tick, version, encode(result)))
    return result


def apply(db, command, payload, row, fault):
    scene = payload['scene']
    family, _, action = command.partition(' ')
    extras = EXTRAS[command]
    if command == 'load':
        if payload.get('mode') == 'joint':
            extras += ('waves',)
        fields(payload, *COMMON, *extras)
        require(row is None, 'SCENE_EXISTS')
        require(integer(payload['version']) == 0, 'VERSION_CONFLICT')
        entities = start(payload, 1)
        db.execute('INSERT INTO scene VALUES(?,?,?,?,?,?)', (scene, payload['mode'], 1, 0, encode(payload), encode(entities)))
        db.execute('INSERT INTO event VALUES(?,?,?,?)', (scene, 1, command, encode(payload)))
        if payload['mode'] == 'joint':
            ledger(db, scene, 1, 0, 'wave', 'shared', entities['shared']['wave'])
        store.persist(db, scene, entities)
        return dict(mode=payload['mode'], version=1, next_tick=0)
    require(row is not None, 'SCENE_UNKNOWN')
    mode, tick, version = row['mode'], row['next_tick'], row['version']+1
    with_unit = command in ('hull transfer', 'hull breach', 'hull seal', 'hull drain', 'moor remoor')
    fields(payload, *COMMON, *extras, *(('unit',) if with_unit else ()))
    allowed = ((family == mode) if action == 'step' else
               (mode == 'joint' or family == mode) and family != 'joint')
    require(allowed, 'MODE_FORBIDDEN')
    expected = integer(payload['version'])
    if action == 'step':
        require(integer(payload['tick'], 0, 255) == tick, 'TICK_CONFLICT')
    require(expected == version-1, 'VERSION_CONFLICT')
    unit = payload.get('unit', 'shared')
    if with_unit:
        require(unit in (('A',) if mode == 'hull' else UNITS), 'INVALID_UNIT')
    entities = store.state(db, scene)
    data = {key: payload[key] for key in extras}
    db.execute('INSERT INTO event VALUES(?,?,?,?)', (scene, version, command, encode(payload)))
    evidence = None
    if 'evidence' in data:
        evidence = ident(data['evidence'])
        require(db.execute('SELECT 1 FROM evidence WHERE scene=? AND id=?', (scene, evidence)).fetchone() is None,
                'EVIDENCE_USED')
    if action == 'step':
        result = {'frame': physical(db, scene, version, tick, mode, entities, data, fault)}
        tick += 1
    else:
        if family == 'wave':
            change = dict(parameters=wave_parameters(data['waves']), effective_tick=tick, version=version)
            entities['shared']['wave'] = change
        elif family == 'hull':
            change = hull.act(entities[unit], action, data)
        else:
            frame = latest(db, scene)
            require(integer(data['frame'], 1) == (frame or {}).get('version'), 'STALE_FRAME')
            change = moor.repair(entities, entities['shared']['connection'], action, unit, data, frame['moor'])
            change['frame_ref'] = dict(scene=scene, version=frame['version'], tick=frame['tick'])
        if evidence:
            db.execute('INSERT INTO evidence VALUES(?,?,?,?,?)', (scene, evidence, version, command, unit))
            change['evidence'] = evidence
        ref = ledger(db, scene, version, tick, 'wave' if family == 'wave' else command, unit, change)
        result = dict(change=change, ref=ref)
    store.persist(db, scene, entities)
    db.execute('UPDATE scene SET version=?,next_tick=? WHERE id=?', (version, tick, scene))
    return dict(**result, version=version, next_tick=tick)


def is_busy(error):
    return (error.sqlite_errorcode & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def write(db, command, payload, fault=None):
    require(type(payload) is dict, 'INVALID_FIELDS')
    scene, request = ident(payload.get('scene')), ident(payload.get('request'))
    text = encode(payload)
    try:
        db.execute('BEGIN IMMEDIATE')
    except sqlite3.OperationalError as error:
        if is_busy(error):
            return dict(ok=False, code='BUSY', retryable=True)
        raise
    try:
        prior = db.execute('SELECT command,input,body FROM receipt WHERE scene=? AND request=?', (scene, request)).fetchone()
        row = db.execute('SELECT * FROM scene WHERE id=?', (scene,)).fetchone()
        if prior:
            require((prior['command'], prior['input']) == (command, text), 'REQUEST_CONFLICT')
            db.commit()
            return decode(prior['body'])
        count = db.execute('SELECT count(*) FROM receipt WHERE scene=?', (scene,)).fetchone()[0]
        require(count < 4096, 'RECEIPT_LIMIT')
        db.execute('SAVEPOINT business')
        try:
            receipt = dict(ok=True, scene=scene, request=request, **apply(db, command, payload, row, fault))
        except Reject as error:
            db.execute('ROLLBACK TO business')
            receipt = dict(ok=False, scene=scene, request=request, code=str(error))
            if row:
                receipt.update(version=row['version'], next_tick=row['next_tick'])
        db.execute('RELEASE business')
        db.execute('INSERT INTO receipt VALUES(?,?,?,?,?)', (scene, request, command, text, encode(receipt)))
        db.commit()
    except sqlite3.OperationalError as error:
        db.rollback()
        if is_busy(error):
            return dict(ok=False, code='BUSY', retryable=True)
        raise
    except BaseException:
        db.rollback()
        raise
    if fault == 'after_commit':
        raise Interrupted('after_commit')
    return decode(encode(receipt))


def show(db, scene, family=None, version=None, journal=False):
    ident(scene)
    row = db.execute('SELECT * FROM scene WHERE id=?', (scene,)).fetchone()
    require(row is not None, 'SCENE_UNKNOWN')
    mode = row['mode']
    require(family is None or mode in (family, 'joint'), 'MODE_FORBIDDEN')
    if journal:
        require(family is None, 'MODE_FORBIDDEN')
        records = db.execute('SELECT version,tick,kind,unit,body FROM ledger WHERE scene=? '
                             'AND (? IS NULL OR version=?) ORDER BY version,kind,unit', (scene, version, version))
        return dict(scene=scene, ledger=[dict(r) | {'body': decode(r['body'])} for r in records])
    frame = latest(db, scene)
    if version is not None:
        frame = latest(db, scene, version)
        require(frame is not None, 'FRAME_UNKNOWN')
        return dict(scene=scene, mode=mode, frame=frame)
    entities = store.state(db, scene)
    if family:
        kinds = {'hull': {'float', 'ballast', 'breach'}, 'moor': {'chain', 'anchor', 'connection'},
                 'chamber': {'chamber'}}[family]
        entities = {u: {k: v for k, v in group.items() if k in kinds} for u, group in entities.items()
                    if group.keys() & kinds}
    sections = None
    shielding = None
    if mode in ('joint', 'chamber'):
        fresh = frame and frame['version'] == row['version']
        sections = frame['sections'] if fresh else {u: dict(section=f'{u}-lee', status='PENDING')
                                                    for u in (UNITS if mode == 'joint' else ('A',))}
        if mode == 'joint':
            shielding = frame['shielding'] if fresh else 'PENDING'
    return dict(scene=scene, mode=mode, version=row['version'], next_tick=row['next_tick'],
                entities=entities, initial=decode(row['initial']) if family is None else None, recent_frame=frame, sections=sections, shielding=shielding)
