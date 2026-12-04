from fractions import Fraction as F
from .values import UNITS, clamp, sign, fields, integer, require


def initial():
    return {'chain': dict(status='SLACK', generation=0, w=0, f=0),
            'anchor': dict(status='SEATED', a=0)}


def connection():
    return dict(status='LINKED', generation=0, J=0)


def offsets(units, link, waves):
    half_load = F(link['J'])/2
    return {u: waves[u]-F(clamp(F(units[u]['chain']['f']), -2, 2))/2
            + (half_load if u == 'A' else -half_load) for u in UNITS}


def tally(unit, x, h):
    chain, anchor = unit['chain'], unit['anchor']
    a, w = F(anchor['a']), F(chain['w'])
    old = chain['status']
    d = x-a
    e = max(0, abs(d)-1)
    T = 0
    causes = []
    if old != 'FAILED':
        T = 2*e
        shift = sign(d) if T >= 2 else 0
        after = a+shift
        anchor.update(a=after, status='LOST' if abs(after) >= 2 else 'DRIFTED' if after else 'SEATED')
        chain['w'] = w+F(T)/2
        if chain['w'] >= 3:
            causes.append('WEAR_LIMIT')
        if anchor['status'] == 'LOST':
            causes.append('ANCHOR_LOST')
        chain['status'] = 'FAILED' if causes else 'TAUT' if T else 'SLACK'
    chain['f'] = 0 if chain['status'] == 'FAILED' else sign(d)*T
    return dict(x=x, h=h, T=T, d=d, e=e, a_before=a, w_before=w, chain_before=old,
                **chain, a=anchor['a'], anchor=anchor['status'], shift=F(anchor['a'])-a,
                causes=causes, F=int(bool(causes)))


def step(units, link, positions, waves):
    trial = positions['B']-positions['A']
    old = link['status']
    if abs(trial) > 2:
        link['status'] = 'OPEN'
    link['J'] = trial if link['status'] == 'LINKED' else 0
    frame = {u: tally(units[u], positions[u], waves[u]) for u in UNITS}
    return frame, dict(**link, Jtrial=trial, before=old)


def repair(units, link, action, unit, data, frame):
    fields(data, 'generation', 'evidence', 'frame')
    generation = integer(data['generation'])
    if action == 'remoor':
        chain, anchor = units[unit]['chain'], units[unit]['anchor']
        require(generation == chain['generation'], 'GENERATION_CONFLICT')
        require(chain['status'] == 'FAILED' or anchor['status'] == 'DRIFTED', 'REMOOR_INELIGIBLE')
        row = frame[unit]
        require(row['h'] == 0, 'NONZERO_WAVE')
        x = F(row['x'])
        proof = 2*max(0, abs(x)-1)
        require(proof < 2, 'PROOF_TENSION')
        chain.update(generation=generation+1, w=0, f=sign(x)*proof, status='TAUT' if proof else 'SLACK')
        anchor.update(a=0, status='SEATED')
        return dict(**chain, a=0, anchor='SEATED', Tproof=proof)
    require(generation == link['generation'], 'GENERATION_CONFLICT')
    require(link['status'] == 'OPEN', 'NOT_OPEN')
    require(all(frame[u]['h'] == 0 for u in UNITS), 'NONZERO_WAVE')
    require(all(units[u]['chain']['status'] != 'FAILED' for u in UNITS), 'CHAIN_FAILED')
    trial = F(frame['B']['x'])-F(frame['A']['x'])
    require(abs(trial) <= 2, 'REJOIN_GEOMETRY')
    link.update(status='LINKED', J=trial, generation=generation+1)
    return link.copy()
