#!/usr/bin/env python3
"""Compare the public demo with an independent exact model of its inputs."""
import json
import os
import subprocess
import sys
from fractions import Fraction as F
from pathlib import Path

UNITS = 'AB'


def magnitude(x):
    return (x > 0) - (x < 0)


def compare(actual, **expected):
    for key, value in expected.items():
        observed = actual[key]
        if isinstance(value, F):
            observed = F(observed)
        if observed != value:
            raise AssertionError(f'{key}: {observed!r} != {value!r}')


def verify(case):
    mode = None
    left, water, z_old, anchor, wear, feedback = ({u: value for u in UNITS} for value in
                                                  (F(1), F(0), F(0), F(0), F(0), F(0)))
    basin = {u: (F(1), F(0)) for u in UNITS}
    open_breach = {u: False for u in UNITS}
    broken = {u: False for u in UNITS}
    coupling, linked = F(0), True
    count = 0
    for item in case['trace']:
        command, data, receipt = (item[k] for k in ('command', 'input', 'receipt'))
        if not receipt['ok']:
            if receipt['code'] == 'PROOF_TENSION':
                assert 2*max(0, abs(x[data['unit']])-1) == 2
            continue
        unit = data.get('unit')
        if command == 'load':
            mode, waves = data['mode'], data.get('waves')
        elif command == 'wave revise':
            waves = data['waves']
        elif command == 'hull transfer':
            left[unit] += (1 if data['source'] == 'BR' else -1)*F(data['amount'])
            compare(receipt['change']['after'], BL=left[unit], BR=2-left[unit])
            compare(receipt['change'], total=2)
        elif command == 'hull breach':
            open_breach[unit] = True
        elif command == 'hull seal':
            open_breach[unit] = False
            compare(receipt['change'], L=water[unit])
        elif command == 'hull drain':
            water[unit] -= F(data['amount'])
            compare(receipt['change'], L=water[unit], drained=F(data['amount']))
        elif command == 'moor remoor':
            proof = 2*max(F(0), abs(x[unit])-1)
            compare(receipt['change'], Tproof=proof, a=0, w=0, generation=data['generation']+1)
            anchor[unit] = wear[unit] = F(0)
            broken[unit] = False
            feedback[unit] = magnitude(x[unit])*proof
        elif command == 'moor rejoin':
            linked, coupling = True, x['B']-x['A']
            compare(receipt['change'], J=coupling, generation=data['generation']+1)
        elif command.endswith(' step'):
            count += 1
            frame = receipt['frame']
            units = UNITS if mode in ('joint', 'moor') else 'A'
            if mode == 'joint':
                h = {u: F(waves[u]['H'])*(1, 0, -1, 0)[(data['tick']+waves[u]['p']) % 4] for u in units}
                x = {u: h[u]-F(sorted((-2, feedback[u], 2))[1])/2
                     + (coupling/2 if u == 'A' else -coupling/2) for u in units}
            elif mode == 'moor':
                h = {u: F(data[u]['h']) for u in units}
                x = {u: F(data[u]['x']) for u in units}
            else:
                h = x = {'A': F(data['h'])}
            if mode in ('joint', 'moor'):
                preload = x['B']-x['A']
                linked = linked and abs(preload) <= 2
                coupling = preload if linked else F(0)
                compare(frame['connection'], Jtrial=preload, J=coupling, status='LINKED' if linked else 'OPEN')
            all_reasons = []
            for u in units:
                pulse = 0
                if mode in ('joint', 'hull'):
                    inflow = min(2-water[u], max(0, h[u]+z_old[u])) if open_breach[u] else F(0)
                    water[u] += inflow
                    draft = 2+water[u]/2
                    z = z_old[u] = (h[u]+2-draft)/2
                    roll = (h[u]+2-2*left[u]+water[u])/(2-water[u]/2)
                    compare(frame['hull'][u], h=h[u], x=x[u], D=draft, z=z, r=roll, I=inflow, L=water[u],
                            BL=left[u], BR=2-left[u])
                if mode in ('joint', 'moor'):
                    offset = x[u]-anchor[u]
                    tension, causes = F(0), []
                    if not broken[u]:
                        tension = 2*max(F(0), abs(offset)-1)
                        wear[u] += tension/2
                        if tension >= 2:
                            anchor[u] += magnitude(offset)
                        if wear[u] >= 3:
                            causes.append('WEAR_LIMIT')
                        if abs(anchor[u]) >= 2:
                            causes.append('ANCHOR_LOST')
                        pulse = int(bool(causes))
                        broken[u] = bool(pulse)
                    feedback[u] = 0 if broken[u] else magnitude(offset)*tension
                    compare(frame['moor'][u], h=h[u], x=x[u], a=anchor[u], w=wear[u], T=tension, F=pulse,
                            f=feedback[u], causes=causes, status='FAILED' if broken[u] else 'TAUT' if tension else 'SLACK')
                if mode in ('joint', 'chamber'):
                    if mode == 'chamber':
                        z, roll = F(data['z']), F(data['r'])
                    old, speed = basin[u]
                    candidate = speed/2+h[u]+z+1-old
                    unclipped = old+candidate
                    volume = F(sorted((0, unclipped, 2))[1])
                    spill, shortage = max(0, unclipped-2), max(0, -unclipped)
                    assert volume-old == candidate-spill+shortage
                    speed = F(0) if volume != unclipped else candidate
                    basin[u] = volume, speed
                    amplitude = max(0, abs(h[u])-abs(volume-1)/2)+spill+abs(roll)/2+pulse
                    compare(frame['chamber'][u], C=volume, v=speed, O=spill, E=shortage, Q=amplitude, V=candidate)
                    checks = [(amplitude > F(3, 2), 'AMPLITUDE_LIMIT'), (abs(roll) >= 2, 'ROLL_LIMIT')]
                    if mode == 'joint':
                        checks += [(open_breach[u], 'BREACH_OPEN'), (water[u] > 0, 'FLOOD_WATER'), (broken[u], 'CHAIN_FAILED')]
                    reasons = [code for failed, code in checks if failed]
                    compare(frame['sections'][u], reasons=reasons, Q=amplitude)
                    all_reasons += [dict(unit=u, code=code) for code in reasons]
            if mode == 'joint':
                if not linked:
                    all_reasons.append(dict(unit='shared', code='CONNECTION_OPEN'))
                compare(frame, reasons=all_reasons, shielding='UNSHIELDED' if all_reasons else 'SHIELDED')
    return count


def main():
    root = Path(__file__).resolve().parents[1]
    raw = subprocess.check_output([sys.executable or os.readlink("/proc/self/exe"), '-B', '-m', 'floatgap', 'demo', '--case', 'all'], cwd=root)
    cases = json.loads(raw)['cases']
    frames = sum(map(verify, cases.values()))
    print(json.dumps(dict(ok=True, cases=len(cases), frames=frames)))


if __name__ == '__main__':
    main()
