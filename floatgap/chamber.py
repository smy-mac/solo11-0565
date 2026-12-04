from fractions import Fraction as F
from .values import clamp


def initial():
    return dict(C=1, v=0)


def step(state, h, z, r, pulse):
    C, v = F(state['C']), F(state['v'])
    V = v/2+h+z-(C-1)
    raw = C+V
    O, E = max(0, raw-2), max(0, -raw)
    after = F(clamp(raw, 0, 2))
    state.update(C=after, v=0 if O or E else V)
    Q = max(0, abs(h)-abs(after-1)/2)+O+abs(r)/2+pulse
    return dict(**state, C_before=C, v_before=v, h=h, z=z, r=r, V=V, raw=raw, O=O, E=E, F=pulse, Q=Q)


def assess(unit, water, afloat=None, load=None):
    checks = [(water['Q'] > F(3, 2), 'AMPLITUDE_LIMIT'), (abs(water['r']) >= 2, 'ROLL_LIMIT')]
    if afloat is not None:
        checks.extend([(afloat['breach'] == 'OPEN', 'BREACH_OPEN'), (afloat['L'] != 0, 'FLOOD_WATER'),
                       (load['status'] == 'FAILED', 'CHAIN_FAILED')])
    reasons = [code for failed, code in checks if failed]
    return dict(section=f'{unit}-lee', Q=water['Q'], reasons=reasons,
                status='UNSHIELDED' if reasons else 'SHIELDED')
