"""Write progress/bhc-<bench>.json: what each Bombay HC court room has shown on its display board today.

Trackers opened late in the day read this to fill in what happened before they were opened (items taken up,
kept-back items, fixed-time matters). It holds only what the public display board showed: no one's matters.
{"date": "YYYY-MM-DD", "updated": "HH:MM", "courts": {"<court room>": {"coram": "...", "seq": [["HH:MM", item], ...], "kb": [...]}}}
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
                    c = courts.setdefault(r['cr'], {'coram': r['coram'], 'seq': [], 'kb': []})
                    c['coram'] = r['coram']
                    if not c['seq'] or c['seq'][-1][1] != r['sr']:
                        c['seq'].append([snap['t'], r['sr']])
                    for k in r.get('kb') or []:
                        if k not in c['kb']:
                            c['kb'].append(k)
        out = {'date': now.strftime('%Y-%m-%d'), 'updated': now.strftime('%H:%M'), 'courts': courts}
        with open(f'progress/bhc-{bench}.json', 'w') as fh:
            json.dump(out, fh, ensure_ascii=False, separators=(',', ':'))
        print('progress', bench, len(courts), 'courts')


if __name__ == '__main__':
    main()
