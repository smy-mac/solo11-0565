from fractions import Fraction as F
from .values import fields, exact, integer, require


def initial():
    return {'float': dict(D=2, z=0, r=0, x=0), 'ballast': dict(BL=1, BR=1),
            'breach': dict(status='INTACT', generation=0, L=0)}


def step(state, h, x):
    old = state['float']
    breach = state['breach']
    L = F(breach['L'])
    I = min(2-L, max(0, h+F(old['z']))) if breach['status'] == 'OPEN' else 0
    after = L + I
    BL, BR = (F(state['ballast'][k]) for k in ('BL', 'BR'))
    D = (2+BL+BR+after)/2
    z = (h-(D-2))/2
    r = (h+BR-BL+after)/(2-after/2)
    breach['L'] = after
    state['float'] = dict(D=D, z=z, r=r, x=x)
    return dict(**state['float'], h=h, BL=BL, BR=BR, I=I, L_before=L, L=after,
                breach=breach['status'], generation=breach['generation'], z_before=old['z'],
                roll_limit=abs(r) >= 2)


def act(state, action, data):
    breach = state['breach']
    L = F(breach['L'])
    if action == 'transfer':
        fields(data, 'source', 'amount')
        source = data['source']
        require(source in ('BL', 'BR'), 'INVALID_TANK')
        dest = 'BR' if source == 'BL' else 'BL'
        amount = exact(data['amount'], 0, 2)
        require(amount > 0, 'ZERO_TRANSFER')
        require(breach['status'] != 'OPEN' and L == 0, 'TRANSFER_BLOCKED')
        tanks = state['ballast']
        before = tanks.copy()
        from_balance, to_balance = F(tanks[source]), F(tanks[dest])
        require(from_balance >= amount and to_balance + amount <= 2, 'BALLAST_CAPACITY')
        tanks.update({source: from_balance-amount, dest: to_balance+amount})
        return dict(before=before, after=tanks, amount=amount, total=tanks['BL']+tanks['BR'])
    if action == 'breach':
        fields(data)
        require(breach['status'] != 'OPEN' and L == 0, 'BREACH_BLOCKED')
        breach.update(status='OPEN', generation=breach['generation']+1)
        return breach.copy()
    fields(data, 'generation', 'evidence', *(['amount'] if action == 'drain' else []))
    require(integer(data['generation']) == breach['generation'], 'GENERATION_CONFLICT')
    if action == 'seal':
        require(breach['status'] == 'OPEN', 'NOT_OPEN')
        breach['status'] = 'SEALED'
        return breach.copy()
    require(breach['status'] == 'SEALED', 'NOT_SEALED')
    amount = exact(data['amount'], 0, 2)
    require(0 < amount <= L, 'DRAIN_RANGE')
    breach['L'] = L-amount
    return dict(**breach, drained=amount, L_before=L)
