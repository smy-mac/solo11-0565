import json
import os
import subprocess
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from floatgap import audit, chamber, hull, moor, service, store
from floatgap.demo import Exercise, run
from floatgap.values import Reject, decode, encode

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable or os.readlink('/proc/self/exe')
ZERO = {u: dict(H=0, p=0) for u in 'AB'}


class FloatgapTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix='floatgap-test-')
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name)/'test.sqlite')

    def exercise(self, mode='joint', waves=None):
        seed = dict(mode=mode)
        if mode == 'joint':
            seed['waves'] = ZERO if waves is None else waves
        return Exercise(self.path, 'example', seed)

    def cli(self, *args):
        result = subprocess.run([PYTHON, '-B', '-m', 'floatgap', '--db', self.path, *args],
                                cwd=ROOT, text=True, capture_output=True)
        return result.returncode, json.loads(result.stdout)

    def test_import_from_workspace(self):
        for module in (audit, chamber, hull, moor, service, store):
            print(f'{module.__name__}.__file__={module.__file__}')
            self.assertEqual(Path(module.__file__).resolve().parent, ROOT/'floatgap')

    def test_demo_numeric_paths_and_reopened_audit(self):
        result = run()
        self.assertEqual(len(result['cases']), 12)
        for name in ('alpha-recovery', 'beta-recovery', 'gamma-recovery'):
            case = result['cases'][name]
            self.assertEqual(case['snapshot']['shielding'], 'SHIELDED')
            self.assertTrue(case['audit']['ok'])
            self.assertTrue(any(not item['receipt']['ok'] for item in case['trace']))
        recomputed = subprocess.check_output([PYTHON, '-B', str(ROOT/'scripts/recalculate.py')], cwd=ROOT)
        self.assertEqual(json.loads(recomputed), dict(ok=True, cases=12, frames=21))

    def test_chamber_exact_capacity_roll_equality_and_rational_bounds(self):
        e = self.exercise('chamber')
        first = e.step('chamber', h=1, z=0, r=2)
        self.assertEqual(first['chamber']['A']['v'], 1)
        self.assertEqual(first['chamber']['A']['O'], 0)
        self.assertEqual(first['sections']['A']['Q'], '3/2')
        self.assertEqual(first['sections']['A']['reasons'], ['ROLL_LIMIT'])
        next_frame = e.step('chamber', h=0, z='-3/2', r=0)
        self.assertEqual(next_frame['chamber']['A']['v'], -2)
        self.assertEqual(next_frame['chamber']['A']['E'], 0)
        clipped = e.step('chamber', h=-2, z=-1, r=0)
        self.assertEqual(clipped['chamber']['A']['E'], 3)
        self.assertEqual(clipped['chamber']['A']['v'], 0)
        e.call('chamber step', tick=e.tick, h=0, z='1/257', r=0, code='INVALID_QUANTITY')
        e.call('chamber step', tick=e.tick, h=0, z='4097/256', r=0, code='INVALID_QUANTITY')
        e.step('chamber', h=0, z='1/256', r=-6)
        e.finish()

    def test_moor_threshold_old_feedback_and_simultaneous_failure(self):
        e = self.exercise('moor')
        def positions(x, y):
            return e.step('moor', A=dict(x=x, h=0), B=dict(x=y, h=0))
        first = positions(1, -1)
        self.assertEqual(first['connection']['status'], 'LINKED')
        self.assertEqual(first['moor']['A']['status'], 'SLACK')
        self.assertEqual(first['moor']['A']['T'], 0)
        positions(2, 2)
        failed = positions(4, 4)
        self.assertEqual(failed['moor']['A']['causes'], ['WEAR_LIMIT', 'ANCHOR_LOST'])
        self.assertEqual(failed['moor']['A']['F'], 1)
        self.assertEqual(failed['moor']['A']['T'], 4)
        later = positions(0, 0)
        self.assertEqual(later['moor']['A']['F'], 0)
        self.assertEqual(later['moor']['A']['a'], 2)
        self.assertEqual(later['moor']['A']['T'], 0)
        e.call('moor remoor', unit='A', generation=0, evidence='a', frame=later['version'])
        e.call('moor remoor', unit='B', generation=0, evidence='a', frame=later['version'], code='EVIDENCE_USED')
        e.call('moor remoor', unit='B', generation=0, evidence='b', frame=later['version'])
        e.finish()

    def test_ballast_conservation_and_breach_generations(self):
        e = self.exercise('hull')
        move = e.call('hull transfer', unit='A', source='BL', amount=1)['change']
        self.assertEqual(move['after'], dict(BL=0, BR=2))
        e.call('hull transfer', unit='A', source='BL', amount='1/4', code='BALLAST_CAPACITY')
        e.call('hull breach', unit='A')
        first = e.step('hull', h=2)['hull']['A']
        self.assertEqual(first['I'], 2)
        self.assertEqual(first['r'], 6)
        self.assertEqual(e.step('hull', h=2)['hull']['A']['I'], 0)
        e.call('hull transfer', unit='A', source='BR', amount=1, code='TRANSFER_BLOCKED')
        e.call('hull seal', unit='A', generation=1, evidence='patch')
        e.call('hull drain', unit='A', generation=1, evidence='first', amount='1/2')
        e.call('hull breach', unit='A', code='BREACH_BLOCKED')
        paid = e.call('hull drain', unit='A', generation=1, evidence='second', amount='3/2')['change']
        self.assertEqual(paid['L'], 0)
        self.assertEqual(e.call('hull breach', unit='A')['change']['generation'], 2)
        e.finish()

    def test_wave_revision_same_tick_absolute_phase_and_historical_refs(self):
        e = self.exercise()
        first = e.step()
        e.call('wave revise', waves={u: dict(H=2, p=1) for u in 'AB'})
        effective = e.call('wave revise', waves={u: dict(H=1, p=3) for u in 'AB'})
        self.assertEqual(e.snapshot()['shielding'], 'PENDING')
        second = e.step()
        self.assertEqual(second['waves'], dict(A=1, B=1))
        self.assertEqual(second['wave_ref'], effective['ref'])
        self.assertEqual(first['wave_ref']['version'], 1)
        status, historical = self.cli('show', '--scene', e.name, '--version', str(first['version']))
        self.assertEqual((status, historical['frame']), (0, first))
        _, journal = self.cli('show', '--scene', e.name, '--ledger')
        self.assertEqual([entry['version'] for entry in journal['ledger'] if entry['kind'] == 'wave'], [1, 3, 4])
        e.finish()

    def test_idempotency_precedes_conflicts_and_audits_success_only(self):
        e = self.exercise()
        e.call('hull step', h=1, tick=0, code='MODE_FORBIDDEN')
        invalid = e.trace[-1]
        e.step()
        self.assertEqual(e.send(invalid['command'], dict(reversed(list(invalid['input'].items())))), invalid['receipt'])
        with self.assertRaisesRegex(Reject, 'REQUEST_CONFLICT'):
            e.send(invalid['command'], dict(invalid['input'], h=0))
        e.call('joint step', tick=0, version=1, code='TICK_CONFLICT')
        e.call('joint step', tick=1, version=1, code='VERSION_CONFLICT')
        self.assertEqual(e.finish()['audit']['events'], 2)

    def test_transaction_interruption_retry_and_lost_ack(self):
        e = self.exercise()
        payload = dict(scene=e.name, request='retry', tick=0, version=1)
        before = Path(self.path).read_bytes()
        with self.assertRaisesRegex(service.Interrupted, 'mid_step'):
            e.send('joint step', payload, 'mid_step')
        self.assertEqual(Path(self.path).read_bytes(), before)
        with self.assertRaisesRegex(service.Interrupted, 'after_commit'):
            e.send('joint step', payload, 'after_commit')
        durable = Path(self.path).read_bytes()
        reply = e.send('joint step', payload)
        self.assertTrue(reply['ok'])
        self.assertEqual(reply['frame']['tick'], 0)
        self.assertEqual(Path(self.path).read_bytes(), durable)
        with closing(store.connect(self.path, True)) as db:
            self.assertEqual(audit.audit(db, e.name)['frames'], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM frame').fetchone()[0], 1)

    def test_two_connections_race_and_busy_recovery(self):
        e = self.exercise()
        barrier = threading.Barrier(2)
        payloads = [dict(scene=e.name, request=request, tick=0, version=1) for request in ('a', 'b')]

        def contend(payload):
            with closing(store.connect(self.path)) as db:
                barrier.wait(5)
                return service.write(db, 'joint step', payload)

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(contend, payloads))
        self.assertEqual(sum(reply['ok'] for reply in replies), 1)
        loser = next(index for index, reply in enumerate(replies) if not reply['ok'])
        self.assertEqual(e.send('joint step', payloads[loser])['code'], 'TICK_CONFLICT')
        third = dict(scene=e.name, request='c', tick=1, version=2)
        with closing(store.connect(self.path)) as holding:
            holding.execute('BEGIN IMMEDIATE')
            self.assertEqual(e.send('joint step', third), dict(ok=False, code='BUSY', retryable=True))
            holding.rollback()
        self.assertTrue(e.send('joint step', third)['ok'])
        with closing(store.connect(self.path, True)) as db:
            self.assertEqual(audit.audit(db, e.name)['frames'], 2)

    def test_commit_busy_while_reader_holds_snapshot(self):
        e = self.exercise()
        data = dict(scene=e.name, request='blocked', version=1, tick=0)
        with closing(store.connect(self.path, True)) as reader:
            reader.execute('BEGIN')
            self.assertEqual(service.show(reader, e.name)['version'], 1)
            self.assertEqual(e.send('joint step', data), dict(ok=False, code='BUSY', retryable=True))
            reader.rollback()
        reply = e.send('joint step', data)
        self.assertTrue(reply['ok'])
        self.assertEqual(reply['next_tick'], 1)

    def test_independent_rejoin_proofs_and_nonzero_remoor_proof(self):
        e = self.exercise('moor')
        first = e.step('moor', A=dict(x='-5/2', h=0), B=dict(x=1, h=0))
        e.call('moor rejoin', generation=0, evidence='rejoin', frame=first['version'], code='REJOIN_GEOMETRY')
        second = e.step('moor', A=dict(x='-3/2', h=0), B=dict(x='1/2', h=1))
        e.call('moor rejoin', generation=0, evidence='rejoin', frame=second['version'], code='NONZERO_WAVE')
        third = e.step('moor', A=dict(x='-3/2', h=0), B=dict(x='1/2', h=0))
        repaired = e.call('moor remoor', unit='A', generation=0, evidence='remoor', frame=third['version'])['change']
        self.assertEqual((repaired['Tproof'], repaired['f'], repaired['status']), (1, -1, 'TAUT'))
        linked = e.call('moor rejoin', generation=0, evidence='rejoin', frame=third['version'])['change']
        self.assertEqual((linked['J'], linked['generation']), (2, 1))
        e.finish()

    def test_audit_reports_first_changed_source_reference(self):
        e = self.exercise()
        frame = e.step()
        with closing(store.connect(self.path)) as db:
            match = (e.name, frame['version'], 'section', 'A')
            clause = ' WHERE scene=? AND version=? AND kind=? AND unit=?'
            row = decode(db.execute('SELECT body FROM ledger'+clause, match).fetchone()[0])
            row['water_ref']['version'] = 1
            db.execute('UPDATE ledger SET body=?'+clause, (encode(row), *match))
        before = Path(self.path).read_bytes()
        status, result = self.cli('audit', '--scene', e.name)
        self.assertEqual(status, 1)
        self.assertEqual((result['event'], result['entity'], result['field']), (2, 'ledger/section/A', 'body.water_ref.version'))
        self.assertEqual(Path(self.path).read_bytes(), before)

    def test_cli_validation_and_unknown_field_leave_no_frame(self):
        e = self.exercise('chamber')
        payload = e.trace[0]['input'] | dict(request='bad', version=1, tick=0, h=0, z=0, r=0)
        del payload['mode']
        file = Path(self.path).with_name('input.json')
        invalid = [({'z': 0.5}, 'INVALID_NUMBER'), ({'h': True}, 'INVALID_INTEGER'),
                   ({'extra': 1}, 'INVALID_FIELDS'), ({}, 'DUPLICATE_KEY'), ({'scene': '戏'}, 'INVALID_ID')]
        for index, (patch, code) in enumerate(invalid):
            text = encode(payload | {'request': f'bad-{index}'} | patch)
            if code == 'DUPLICATE_KEY':
                text = text[:-1]+',"h":1}'
            file.write_text(text, encoding='utf-8')
            status, reply = self.cli('chamber', 'step', '--input', str(file))
            self.assertEqual((status, reply['code']), (1, code))
        self.assertEqual(e.snapshot()['next_tick'], 0)
        self.assertEqual(self.cli('moor', 'show', '--scene', e.name)[1]['code'], 'MODE_FORBIDDEN')

    def test_tick_and_receipt_limits_still_permit_reads_and_replay(self):
        e = self.exercise('hull')
        for _ in range(256):
            e.step('hull', h=0)
        e.call('hull step', h=0, tick=255, code='TICK_CONFLICT')
        e.call('hull step', h=0, tick=256, code='INVALID_INTEGER')
        with closing(store.connect(self.path)) as db:
            db.execute('BEGIN')
            db.executemany('INSERT INTO receipt VALUES(?,?,?,?,?)',
                           ((e.name, f'fixture-{i}', 'hull step', '{}', '{"ok":false}')
                            for i in range(4096-len(e.trace))))
            db.commit()
        last = e.trace[-1]
        self.assertEqual(e.send(last['command'], last['input']), last['receipt'])
        with self.assertRaisesRegex(Reject, 'RECEIPT_LIMIT'):
            e.send('hull breach', dict(scene=e.name, request='overflow', version=e.version, unit='A'))
        self.assertEqual(e.finish()['snapshot']['next_tick'], 256)
