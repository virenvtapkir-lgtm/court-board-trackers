"""Build stats/judges.json from the board snapshots: per judge (or bench of judges), per day and overall.

Per day: first time on the board, last movement, items moved on the main board, kept-back items taken up
(and when), out-of-turn calls, production board (501+) start, supplementary (901+) start.
Overall (median of days): start, rising time, items per hour, kept-back pickup time, out-of-turn calls a day.
"""
import glob, json, os, re, statistics
from collections import defaultdict

def mins(t):
    h, m = t.split(':'); return int(h) * 60 + int(m)

def hhmm(m):
    return None if m is None else f'{int(m) // 60:02d}:{int(m) % 60:02d}'

def norm(s):
    return re.sub(r'\s+', ' ', re.sub(r'[^A-Z0-9 ]', ' ', (s or '').upper())).strip()

def day_bhc(lines):
    """lines of one bench-day -> {judge: day stats}"""
    seq = defaultdict(list)  # judge -> [(min, sr, kb)]
    for ln in lines:
        t = mins(ln['t'])
        for r in ln['rows']:
            seq[norm(r['coram'])].append((t, r['sr'], r.get('kb') or []))
    out = {}
    for j, pts in seq.items():
        first, last_move, prev = pts[0][0], pts[0][0], None
        reg = None; moved = 0; kb_seen = set(); kb_taken = []; oot = 0; prod_at = supp_at = None
        for t, sr, kb in pts:
            kb_seen.update(kb)
            if prev is not None and sr != prev:
                last_move = t
            if 500 <= sr < 900:
                prod_at = prod_at or t
            elif sr >= 900:
                supp_at = supp_at or t
            elif sr != prev:
                if reg is None or reg < sr <= reg + 15:
                    if reg is not None: moved += sr - reg
                    reg = sr
                elif sr < reg:
                    if sr in kb_seen: kb_taken.append(t)
                    else: oot += 1
                else:
                    oot += 1
            prev = sr
        out[j] = {'first': first, 'rise': last_move, 'moved': moved, 'span': max(1, last_move - first),
                  'kb_taken': kb_taken, 'oot': oot, 'prod': prod_at, 'supp': supp_at}
    return out

def day_dhc(lines):
    seq = defaultdict(list)
    for ln in lines:
        t = mins(ln['t'])
        for r in ln['rows']:
            seq[norm(r.get('judges'))].append((t, r.get('item')))
    out = {}
    for j, pts in seq.items():
        live = [(t, it) for t, it in pts if it and not re.match(r'^[X*]', it)]
        if not live: continue
        last_move, prev = live[0][0], None
        for t, it in live:
            if prev is not None and it != prev: last_move = t
            prev = it
        out[j] = {'first': live[0][0], 'rise': last_move}
    return out

def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None

def seed(days):
    """Start from the per-day figures already in stats/judges.json, so days whose raw snapshots are no
    longer kept (the public live branch keeps only the last few days) still count."""
    try:
        with open('stats/judges.json') as fh:
            old = json.load(fh)
    except (OSError, ValueError):
        return
    for key, v in old.items():
        for d, s in (v.get('byDay') or {}).items():
            st = {k: (mins(x) if k in ('first', 'rise', 'prod', 'supp') and x else x) for k, x in s.items() if k != 'kb1'}
            st['kb_taken'] = [mins(s['kb1'])] if s.get('kb1') else []
            days[key][d] = st


def main():
    days = defaultdict(dict)  # key -> date -> stats
    seed(days)
    for path in sorted(glob.glob('data/*/*/*/*.jsonl')):
        y, m, d, f = path.split(os.sep)[-4:]
        board = f[:-6]; date = f'{y}-{m}-{d}'
        with open(path) as fh:
            lines = [json.loads(x) for x in fh if x.strip()]
        per = day_bhc(lines) if board.startswith('bhc-') else day_dhc(lines)
        for j, st in per.items():
            if j: days[board + '|' + j][date] = st
    out = {}
    for key, dd in sorted(days.items()):
        dd = dict(sorted(dd.items())[-30:])
        v = list(dd.values())
        rate = [s['moved'] * 60 / s['span'] for s in v if s.get('moved') and s.get('span', 0) >= 60]
        out[key] = {
            'days': len(v),
            'start': hhmm(med([s['first'] for s in v])),
            'rises': hhmm(med([s['rise'] for s in v])),
            'latestRise': hhmm(max(s['rise'] for s in v)),
            'itemsPerHour': round(med(rate), 1) if rate else None,
            'keptBackTakenAt': hhmm(med([s['kb_taken'][0] for s in v if s.get('kb_taken')])),
            'outOfTurnPerDay': round(statistics.mean([s['oot'] for s in v if 'oot' in s]), 1) if any('oot' in s for s in v) else None,
            'productionAt': hhmm(med([s.get('prod') for s in v])),
            'byDay': {d: dict({k: (hhmm(x) if k in ('first', 'rise', 'prod', 'supp') else x) for k, x in s.items() if k != 'kb_taken'},
                              **({'kb1': hhmm(s['kb_taken'][0])} if s.get('kb_taken') else {})) for d, s in sorted(dd.items())[-30:]},
        }
    os.makedirs('stats', exist_ok=True)
    with open('stats/judges.json', 'w') as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    print(len(out), 'judges/benches')

if __name__ == '__main__':
    main()
