import sqlite3
from pathlib import Path
from .values import encode, decode, require

SCHEMA = '''
CREATE TABLE IF NOT EXISTS scene (
 id TEXT PRIMARY KEY, mode TEXT NOT NULL, version INTEGER NOT NULL,
 next_tick INTEGER NOT NULL, seed TEXT NOT NULL, initial TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entity (
 scene TEXT REFERENCES scene(id), kind TEXT, unit TEXT, body TEXT NOT NULL,
 PRIMARY KEY(scene,kind,unit)
);
CREATE TABLE IF NOT EXISTS event (
 scene TEXT REFERENCES scene(id), version INTEGER, command TEXT NOT NULL, input TEXT NOT NULL,
 PRIMARY KEY(scene,version)
);
CREATE TABLE IF NOT EXISTS receipt (
 scene TEXT, request TEXT, command TEXT NOT NULL,
 input TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(scene,request)
);
CREATE TABLE IF NOT EXISTS ledger (
 scene TEXT, version INTEGER, tick INTEGER, kind TEXT, unit TEXT, body TEXT NOT NULL,
 PRIMARY KEY(scene,version,kind,unit), FOREIGN KEY(scene,version) REFERENCES event(scene,version)
);
CREATE TABLE IF NOT EXISTS frame (
 scene TEXT, tick INTEGER, version INTEGER NOT NULL, body TEXT NOT NULL,
 PRIMARY KEY(scene,tick), UNIQUE(scene,version),
 FOREIGN KEY(scene,version) REFERENCES event(scene,version)
);
CREATE TABLE IF NOT EXISTS evidence (
 scene TEXT, id TEXT, version INTEGER NOT NULL, kind TEXT NOT NULL, unit TEXT NOT NULL,
 PRIMARY KEY(scene,id), FOREIGN KEY(scene,version) REFERENCES event(scene,version)
);
'''


def connect(path, readonly=False):
    target = Path(path).resolve().as_uri() + '?mode=ro' if readonly else path
    db = sqlite3.connect(target, uri=readonly, isolation_level=None, timeout=0.15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def initialize(db):
    version = db.execute('PRAGMA user_version').fetchone()[0]
    require(version in (0, 1), 'SCHEMA_VERSION')
    db.executescript('BEGIN IMMEDIATE;\n' + SCHEMA + '\nPRAGMA user_version=1;\nCOMMIT;')


def state(db, scene):
    result = {}
    for row in db.execute('SELECT kind,unit,body FROM entity WHERE scene=?', (scene,)):
        unit = result.setdefault(row['unit'], {})
        kind, value = row['kind'], decode(row['body'])
        if kind in ('BL', 'BR'):
            unit.setdefault('ballast', {})[kind] = value
        else:
            unit[kind] = value
    return result


def persist(db, scene, entities):
    rows = []
    for unit, kinds in entities.items():
        for kind, value in kinds.items():
            entries = value.items() if kind == 'ballast' else ((kind, value),)
            rows.extend((scene, key, unit, encode(balance)) for key, balance in entries)
    db.executemany('INSERT INTO entity VALUES(?,?,?,?) ON CONFLICT DO UPDATE SET body=excluded.body', rows)
