"""Write progress/bhc-<bench>.json: what each Bombay HC court room has shown on its display board today.

Trackers opened late in the day read this to fill in what happened before they were opened (items taken up,
kept-back items, fixed-time matters). It holds only what the public display board showed: no one's matters.
{"date": "YYYY-MM-DD", "updated": "HH:MM", "courts": {"<court room>": {"coram": "...", "seq": [["HH:MM", item], ...], "kb": [...], "kbNow": [...], "msgs": [["HH:MM", text], ...]}}}
Court messages are kept for the day even after the board drops them (a discharge still holds).
progress/dhc.json (Delhi HC) is written by collect.py from the Delhi board's own day history.

Also progress/khc-<bench>.json (Karnataka HC, Bengaluru B / Dharwad D / Kalaburagi K) and progress/sc.json (Supreme
Court), read by the BoardWatch app and phone alerts:
  khc: {"courts": {"<hall>": {"state": "sit|noses|nosit", "seq": [["HH:MM", list, sl, "case", "stage"], ...]}}}
  sc:  {"courts": {"<court>": {"state": "<status>", "seq": [["HH:MM", "item", "status"], ...], "msgs": [...]}}, "notify": [...]}
"""
import glob, json, os
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def main():
    now = datetime.now(IST)
    day = now.strftime('%Y/%m/%d')
    os.makedirs('progress', exist_ok=True)
    for path in sorted(glob.glob(f'data/{day}/bhc-*.jsonl')):
        bench = os.path.basename(path)[4:-6]
        courts = {}
        with open(path) as fh:
            for line in fh:
                if not line.strip():
                    continue
                snap = json.loads(line)
                for r in snap['rows']:
                    c = courts.setdefault(r['cr'], {'coram': r['coram'], 'seq': [], 'kb': [], 'msgs': []})
                    c['coram'] = r['coram']
                    if not c['seq'] or c['seq'][-1][1] != r['sr']:
                        c['seq'].append([snap['t'], r['sr']])
                    for k in r.get('kb') or []:
                        if k not in c['kb']:
                            c['kb'].append(k)
                    c['kbNow'] = list(r.get('kb') or [])  # the kept-back list on the latest board (kb = every item kept back today)
                for m in snap.get('msgs') or []:
                    c = next((v for k, v in courts.items() if k.upper() == m['cr'].upper()), None)
                    if c is not None and not any(x[1] == m['text'] for x in c['msgs']):
                        c['msgs'].append([snap['t'], m['text']])
        out = {'date': now.strftime('%Y-%m-%d'), 'updated': now.strftime('%H:%M'), 'courts': courts}
        with open(f'progress/bhc-{bench}.json', 'w') as fh:
            json.dump(out, fh, ensure_ascii=False, separators=(',', ':'))
        print('progress', bench, len(courts), 'courts')
    for path in sorted(glob.glob(f'data/{day}/khc-*.jsonl')):
        write(f'progress/{os.path.basename(path)[:-6]}.json', khc(path), now)
    if os.path.exists(f'data/{day}/sc.jsonl'):
        write('progress/sc.json', sc(f'data/{day}/sc.jsonl'), now)


def snaps(path):
    with open(path) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def write(path, out, now):
    out = {'date': now.strftime('%Y-%m-%d'), 'updated': now.strftime('%H:%M'), **out}
    with open(path, 'w') as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(',', ':'))
    print('progress', path, len(out['courts']), 'courts')


def khc(path):
    """The Karnataka board keeps the last sitting day's final state until a court starts, so what the first
    morning snapshot (before 10:15) shows for a hall is left out until that hall's row changes."""
    courts, base = {}, {}
    for i, snap in enumerate(snaps(path)):
        for r in snap['rows']:
            key = (r.get('list'), r.get('sl'), r.get('case'))
            if i == 0 and snap['t'] < '10:15':
                base[r['cr']] = key
            c = courts.setdefault(r['cr'], {'state': r['state'], 'seq': []})
            c['state'] = r['state']
            if r['state'] != 'sit' or not r.get('sl'):
                continue
            if base.get(r['cr']) == key:
                continue
            base.pop(r['cr'], None)
            if not c['seq'] or c['seq'][-1][1:3] != [r['list'], r['sl']]:
                c['seq'].append([snap['t'], r['list'], r['sl'], r.get('case', ''), r.get('stage', '')])
    return {'courts': courts}


def sc(path):
    courts, notify = {}, []
    for snap in snaps(path):
        for r in snap['rows']:
            c = courts.setdefault(r['cr'], {'state': r['st'], 'seq': [], 'msgs': []})
            c['state'] = r['st']
            if r.get('item') and (not c['seq'] or c['seq'][-1][1:] != [r['item'], r['st']]):
                c['seq'].append([snap['t'], r['item'], r['st']])
            if r.get('msg') and not any(x[1] == r['msg'] for x in c['msgs']):
                c['msgs'].append([snap['t'], r['msg']])
        for n in snap.get('notify') or []:
            if n not in notify:
                notify.append(n)
    return {'courts': courts, 'notify': notify[-10:]}


if __name__ == '__main__':
    main()
