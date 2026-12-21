"""Build stats/judges.json from the board snapshots: per judge (or bench of judges), per day and overall.

Per day: first time on the board, last movement, items moved on the main board, kept-back items taken up
(and when), out-of-turn calls, production board (501+) start, supplementary (901+) start.
Overall (median of days): start, rising time, items per hour, kept-back pickup time, out-of-turn calls a day.

Also stats/pace.json, a small file the trackers read: per judge, minutes per matter taken up, matters a day,
usual start and rising time, counted only from days where that part of the day was seen.
"""
import glob, json, os, re, statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
# lunch by board (minutes): the principal seat breaks 2 to 3, the other benches and Delhi 1:30 to 2:30
LUNCH = {'bhc-B': (840, 900)}
LUNCH_OTHER = (810, 870)

def mins(t):
    h, m = t.split(':'); return int(h) * 60 + int(m)

def hhmm(m):
    return None if m is None else f'{int(m) // 60:02d}:{int(m) % 60:02d}'

def norm(s):
    return re.sub(r'\s+', ' ', re.sub(r'[^A-Z0-9 ]', ' ', (s or '').upper())).strip()

def pace_of(pts, board):
    """pts = [(minute, list, number)] in time order, one per snapshot. Counts matters taken up and the court
    minutes they took: each change of the item on the board ends one stretch, and a forward step of a few
    numbers in the same list means the skipped ones were taken up too (snapshots are about 5 minutes apart).
    The stretch before the first change (court not sitting yet), stretches over lunch and gaps of over two
    hours are left out."""
    lf, lt = LUNCH.get(board, LUNCH_OTHER)
    items = busy = 0
    began = None
    prev = None  # (minute of last change, list, number)
    last = None
    for t, ls, n in pts:
        if last is not None and (ls, n) == last[1:]:
            continue
        if last is not None:
            if prev is not None:
                d = t - prev[0]
                over_lunch = max(0, min(t, lt) - max(prev[0], lf))
                if d <= 120 and over_lunch < 20:
                    k = n - last[2] if ls == last[1] and 0 < n - last[2] <= 10 else 1
                    items += k; busy += d
            prev = (t, ls, n)
            began = t if began is None else began
        last = (t, ls, n)
    return items, busy, began


def day_bhc(lines, board):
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
        items, busy, began = pace_of([(t, 'r' if sr < 500 else 'p' if sr < 900 else 's', sr) for t, sr, _ in pts], board)
        out[j] = {'first': first, 'rise': last_move, 'moved': moved, 'span': max(1, last_move - first),
                  'kb_taken': kb_taken, 'oot': oot, 'prod': prod_at, 'supp': supp_at, 'items': items, 'busy': busy, 'began': began}
    return out

def day_dhc(lines, board):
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
        pts2 = []
        for t, it in live:
            m = re.match(r'^([A-Z]*)\s*(\d+)', it)
            if m: pts2.append((t, m.group(1), int(m.group(2))))
        items, busy, began = pace_of(pts2, board)
        out[j] = {'first': live[0][0], 'rise': last_move, 'items': items, 'busy': busy, 'began': began}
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
            st = {k: (mins(x) if k in ('first', 'rise', 'prod', 'supp', 'seen', 'began') and x else x) for k, x in s.items() if k != 'kb1'}
            st['kb_taken'] = [mins(s['kb1'])] if s.get('kb1') else []
            days[key][d] = st


def main():
    days = defaultdict(dict)  # key -> date -> stats
    now = datetime.now(IST)
    today, now_m = now.strftime('%Y-%m-%d'), now.hour * 60 + now.minute
    seed(days)
    sat = defaultdict(dict)  # board -> date -> number of judges/benches seen on the board
    for path in sorted(glob.glob('data/*/*/*/*.jsonl')):
        y, m, d, f = path.split(os.sep)[-4:]
        board = f[:-6]; date = f'{y}-{m}-{d}'
        if not (board.startswith('bhc-') or board == 'dhc'):
            continue  # Karnataka and Supreme Court boards carry no judges' names: no judge stats from them yet
        with open(path) as fh:
            lines = [json.loads(x) for x in fh if x.strip()]
        if not lines: continue
        per = day_bhc(lines, board) if board.startswith('bhc-') else day_dhc(lines, board)
        seen = mins(lines[0]['t'])
        lunch_to = LUNCH.get(board, LUNCH_OTHER)[1]
        for j, st in per.items():
            if not j: continue
            st['seen'] = seen
            # the day's rising time counts once the day is over, or the court has been still for an hour
            # after lunch, and only if the record ran from the morning; a court seen moving only once or
            # twice is not counted
            st['full'] = seen <= 645 and bool(st.get('items', 0) >= 3 or st.get('moved', 0) >= 3) and (
                date < today or (now_m - st['rise'] >= 60 and now_m >= lunch_to + 30))
            days[board + '|' + j][date] = st
        sat[board][date] = sum(1 for j in per if j)
    # a limited sitting (a Saturday or holiday with only a few special benches) says little about a judge's
    # usual day: the court often rises early. A day counts as limited when fewer than a third of the board's
    # usual number of benches sat (the busiest day on record), and is left out of the rising time and pace.
    for board, dd in sat.items():
        top = max(dd.values() or [0])
        for date, n in dd.items():
            if top >= 6 and n * 3 < top:
                for key, kd in days.items():
                    if key.startswith(board + '|') and date in kd:
                        kd[date]['limited'] = True
                        kd[date]['full'] = False
    out = {}
    for key, dd in sorted(days.items()):
        dd = dict(sorted(dd.items())[-30:])
        v = [s for s in dd.values() if not s.get('limited')] or list(dd.values())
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
            'byDay': {d: dict({k: (hhmm(x) if k in ('first', 'rise', 'prod', 'supp', 'seen', 'began') else x) for k, x in s.items() if k != 'kb_taken'},
                              **({'kb1': hhmm(s['kb_taken'][0])} if s.get('kb_taken') else {})) for d, s in sorted(dd.items())[-30:]},
        }
    os.makedirs('stats', exist_ok=True)
    with open('stats/judges.json', 'w') as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    with open('stats/pace.json', 'w') as fh:
        json.dump(pace_summary(days, now), fh, separators=(',', ':'), ensure_ascii=False)
    print(len(out), 'judges/benches')


STOP = re.compile(r'^(J|JJ|JUSTICE|HON|BLE|HONBLE|SHRI|SMT|MS|MR|MRS|DR|AND|THE|ACTING|CHIEF)$')


def tracker_key(key):
    """The trackers match judge names with doubled letters folded (ANNA = ANA). Delhi keys keep only the
    name words (no HON'BLE, MR, JUSTICE), as the Delhi tracker shows names in more than one form."""
    board, _, name = key.partition('|')
    name = re.sub(r'([A-Z])\1+', r'\1', name)
    if board == 'dhc':
        name = ' '.join(w for w in name.split() if len(w) > 1 and not STOP.match(w) and not w.isdigit())
    return board + '|' + name


def pace_summary(days, now):
    """Per judge (or bench): median minutes per matter and matters a day over the days with enough
    movement, and the usual start and rising time over the days where those were seen."""
    out = {}
    for key, dd in days.items():
        v = [s for _, s in sorted(dd.items())[-30:] if not s.get('limited')]
        pv = [s for s in v if s.get('items', 0) >= 5 and s.get('busy', 0) >= 45]
        rv = [s['rise'] for s in v if s.get('full')]
        # start: when the board first moved (the first item is often put up well before the court sits)
        sv = [s['began'] for s in v if s.get('began') is not None and s.get('seen') is not None
              and s['seen'] <= 645 and s.get('items', 0) >= 3]
        if not pv and len(rv) < 2:
            continue
        e = {}
        if pv:
            e['n'] = len(pv)
            e['mpi'] = round(med([s['busy'] / s['items'] for s in pv]), 1)
            e['perDay'] = round(med([s['items'] for s in pv]))
        # one day's rising time is too little to go on (a division bench may rise early so its judges can
        # sit singly): the usual rising time needs at least two full days
        if len(rv) >= 2:
            e['rn'] = len(rv); e['rises'] = hhmm(med(rv)); e['latest'] = hhmm(max(rv))
        if sv:
            e['sn'] = len(sv); e['start'] = hhmm(med(sv))
        out[tracker_key(key)] = e
    return {'updated': now.strftime('%Y-%m-%d %H:%M'), 'judges': dict(sorted(out.items()))}

if __name__ == '__main__':
    main()
