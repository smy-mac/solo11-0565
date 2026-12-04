from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from . import audit, service, store
from .values import decode


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f'{actual!r} != {expected!r}')


def select(row, **expected):
    for field, value in expected.items():
        check(row[field], value)


class Exercise:
    def __init__(self, path, name, seed):
        self.path, self.name = path, name
        self.version, self.tick = 0, 0
        self.trace = []
        with closing(store.connect(path)) as db:
            store.initialize(db)
        self.call('load', **seed)

    def send(self, command, data, fault=None):
        with closing(store.connect(self.path)) as db:
            return service.write(db, command, data, fault)

    def call(self, command, code=None, fault=None, **data):
        payload = dict(scene=self.name, request=f'r{len(self.trace)}', version=self.version)
        payload.update(data)
        result = self.send(command, payload, fault)
        self.trace.append(dict(command=command, input=payload, receipt=result))
        if code:
            select(result, ok=False, code=code)
        else:
            check(result['ok'], True)
            self.version, self.tick = result['version'], result['next_tick']
        return result

    def step(self, mode='joint', **data):
        return self.call(f'{mode} step', tick=self.tick, **data)['frame']

    def snapshot(self):
        with closing(store.connect(self.path, True)) as db:
            return service.show(db, self.name)

    def finish(self):
        snapshot = self.snapshot()
        select(snapshot, version=self.version, next_tick=self.tick)
        frames = [entry['receipt']['frame'] for entry in self.trace if 'frame' in entry['receipt']]
        check(snapshot['recent_frame'], frames[-1] if frames else None)
        with closing(store.connect(self.path, True)) as db:
            replay = audit.audit(db, self.name)
        select(replay, ok=True, events=self.version, frames=self.tick)
        return dict(trace=self.trace, snapshot=snapshot, audit=replay)


def centered(frame):
    for u in ('A', 'B'):
        select(frame['hull'][u], D=2, z='1/2', r='1/2')
        select(frame['moor'][u], T=0)
        select(frame['chamber'][u], C=2, O='1/2', Q='5/4')
    select(frame, shielding='SHIELDED')


def alpha(e):
    e.call('hull transfer', unit='A', source='BL', amount=1)
    before = e.trace[-1]
    check(e.send(before['command'], before['input']), before['receipt'])
    frame = e.step()
    select(frame['hull']['A'], BL=0, BR=2, D=2, r='3/2')
    select(frame['chamber']['A'], O='1/2', Q='7/4')
    select(frame['sections']['A'], reasons=['AMPLITUDE_LIMIT'])
    select(frame['sections']['B'], status='SHIELDED')
    old = e.version
    e.call('hull transfer', unit='A', source='BR', amount=1)
    select(e.snapshot(), shielding='PENDING')
    e.call('joint step', tick=1, version=old, code='VERSION_CONFLICT')
    frame = e.step()
    select(frame['chamber']['A'], C=1, v=-1, Q=0)
    select(frame, shielding='SHIELDED')


def beta(e):
    e.call('hull breach', unit='A')
    first = e.step()
    select(first['hull']['A'], I=1, L=1, D='5/2', z='1/4', r='4/3')
    select(first['chamber']['A'], O='1/4', Q='17/12')
    select(first['sections']['A'], reasons=['BREACH_OPEN', 'FLOOD_WATER'])
    second = e.step()
    select(second['hull']['A'], I='1/4', L='5/4', z='-5/16', r='10/11')
    select(second['chamber']['A'], C='11/16', v='-21/16', Q='5/11')
    e.call('hull drain', code='NOT_SEALED', unit='A', generation=1, evidence='pump', amount='5/4')
    e.call('hull seal', code='GENERATION_CONFLICT', unit='A', generation=0, evidence='seal')
    select(e.call('hull seal', unit='A', generation=1, evidence='seal')['change'], L='5/4')
    select(e.call('hull drain', unit='A', generation=1, evidence='pump', amount='5/4')['change'], L=0, drained='5/4')
    snapshot = e.snapshot()
    try:
        e.call('joint step', tick=2, fault='mid_step')
    except service.Interrupted:
        check(e.snapshot(), snapshot)
    else:
        raise AssertionError('mid_step fault was not raised')
    last = e.step()
    select(last['hull']['A'], r='-1/2', L=0)
    select(last['chamber']['A'], C=0, E='37/32', Q='3/4')
    select(last['chamber']['B'], E=1, Q='3/4')
    select(last, shielding='SHIELDED')


def gamma_normal(e):
    select(e.step()['connection'], Jtrial=0)
    second = e.step()
    select(second['connection'], Jtrial=0)
    for u in ('A', 'B'):
        select(second['moor'][u], x=-1, T=2, w=2, status='TAUT')


def gamma(e):
    frame = e.step()
    select(frame['moor']['A'], x=2, T=2, a=1, w=1)
    select(frame['connection'], Jtrial=-2, status='LINKED')
    frame = e.step()
    select(frame['moor']['A'], x=-2, T=4, a=0, w=3, status='FAILED')
    select(frame['moor']['B'], x=1)
    select(frame['connection'], Jtrial=3, status='OPEN')
    select(frame['chamber']['A'], Q=1, F=1)
    old = frame['version']
    e.call('moor remoor', unit='A', generation=0, evidence='anchor-1', frame=old, code='PROOF_TENSION')
    select(e.step()['connection'], Jtrial=2, status='OPEN')
    frame = e.step()
    select(frame['moor']['A'], x=0, status='FAILED')
    select(frame['moor']['B'], x=0)
    select(frame['chamber']['A'], C=1, v=1)
    current = frame['version']
    e.call('moor remoor', unit='A', generation=0, evidence='anchor-1', frame=old, code='STALE_FRAME')
    e.call('moor rejoin', generation=0, evidence='join-1', frame=current, code='CHAIN_FAILED')
    select(e.call('moor remoor', unit='A', generation=0, evidence='anchor-1', frame=current)['change'], generation=1, Tproof=0)
    e.call('moor remoor', unit='A', generation=0, evidence='anchor-2', frame=current, code='GENERATION_CONFLICT')
    select(e.call('moor rejoin', generation=0, evidence='join-1', frame=current)['change'], generation=1, status='LINKED')
    e.call('wave revise', waves={u: dict(H=0, p=0) for u in ('A', 'B')})
    frame = e.step()
    select(frame['chamber']['A'], C='3/2', Q=0)
    select(frame['chamber']['B'], Q=0)
    select(frame, shielding='SHIELDED')


def hull_centered(e):
    select(e.step('hull', h=1)['hull']['A'], D=2, r='1/2')


def hull_biased(e):
    e.call('hull transfer', unit='A', source='BL', amount=1)
    select(e.step('hull', h=1)['hull']['A'], D=2, r='3/2', BL=0, BR=2)
    e.call('hull breach', unit='A')
    e.call('hull drain', unit='A', generation=1, evidence='open-pump', amount=1, code='NOT_SEALED')


def chamber_case(e, r, q, reasons):
    frame = e.step('chamber', h=1, z='1/2', r=r)
    select(frame['chamber']['A'], C=2, O='1/2', Q=q)
    select(frame['sections']['A'], reasons=reasons)
    check('shielding' in frame, False)


def moor_loss(e):
    for x, a, state in ((2, 1, 'TAUT'), (3, 2, 'FAILED')):
        frame = e.step('moor', **{u: dict(x=x, h=0) for u in ('A', 'B')})
        select(frame['connection'], Jtrial=0)
        for u in ('A', 'B'):
            select(frame['moor'][u], T=2, a=a, w=a, status=state)


def run():
    cases = {
        'alpha-normal': lambda e: centered(e.step()), 'alpha-recovery': alpha,
        'beta-normal': lambda e: centered(e.step()), 'beta-recovery': beta,
        'gamma-normal': gamma_normal, 'gamma-recovery': gamma,
        'phase': lambda e: select(e.step()['hull']['A'], h=-1, z='-1/2'),
        'hull-centered': hull_centered, 'hull-biased': hull_biased,
        'chamber-normal': lambda e: chamber_case(e, '1/2', '5/4', []),
        'chamber-limit': lambda e: chamber_case(e, '3/2', '7/4', ['AMPLITUDE_LIMIT']),
        'moor-loss': moor_loss,
    }
    seeds = decode((Path(__file__).resolve().parents[1]/'fixtures'/'cases.json').read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='floatgap-demo-') as tmp:
        reports = {}
        for name, exercise in cases.items():
            case = Exercise(str(Path(tmp)/f'{name}.sqlite'), name, seeds[name])
            exercise(case)
            reports[name] = case.finish()
        return dict(ok=True, cases=reports)
