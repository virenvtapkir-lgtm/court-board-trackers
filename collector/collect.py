"""Snapshot the Bombay HC (all benches) and Delhi HC display boards.

Each run appends one line per board to data/YYYY/MM/DD/<board>.jsonl when the board has changed since the
last saved line. Only public display-board data is stored. Standard library only.
"""
import gzip, html, http.cookiejar, json, os, re, ssl, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
BHC = 'https://bombayhighcourt.gov.in'
DHC = 'https://delhihighcourt.nic.in'
BENCHES = {'B': 'Bombay', 'A': 'Aurangabad', 'N': 'Nagpur', 'G': 'Goa', 'K': 'Kolhapur'}
UA = 'Mozilla/5.0 (court-board-snapshot)'

# the Bombay HC server needs legacy TLS renegotiation
CTX = ssl.create_default_context()
CTX.options |= getattr(ssl, 'OP_LEGACY_SERVER_CONNECT', 0x4)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def opener(follow=True):
    jar = http.cookiejar.CookieJar()
    hs = [urllib.request.HTTPCookieProcessor(jar), urllib.request.HTTPSHandler(context=CTX)]
    op = urllib.request.build_opener(*hs, *([] if follow else [NoRedirect()]))
    op.jar = jar
    return op


def get(op, url, headers=None, tries=3):
    for a in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, **(headers or {})})
            with op.open(req, timeout=40) as r:
                b = r.read()
                if r.headers.get('Content-Encoding') == 'gzip':
                    b = gzip.decompress(b)
                return b.decode('utf-8', 'replace')
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(3 * (a + 1))
    raise err


def clean(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()


def bhc_board(bn):
    # the bench is kept in the session cookie; the switch answers with a redirect, which is not followed
    sw = opener(follow=False)
    try:
        sw.open(urllib.request.Request(f'{BHC}/bhc/bench/change?bench={bn}', headers={'User-Agent': UA}), timeout=40)
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303):
            raise
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(sw.jar), urllib.request.HTTPSHandler(context=CTX))
    page = get(op, f'{BHC}/bhc/displayboard')
    at = re.search(r'Case Listing Positions at\s+([A-Za-z]+)', clean(page))
    if not at or at.group(1)[0].upper() != bn:
        raise RuntimeError(f'bench {bn}: page shows {at.group(1) if at else "no bench"}')
    rows = []
    for card in re.findall(r'<div[^>]*class="[^"]*\bcard1\b[^"]*"[^>]*>(.*?)</div>\s*</div>', page, re.S):
        cells = [clean(c) for c in re.findall(r'<div[^>]*>(.*?)</div>', card, re.S)]
        if len(cells) >= 4 and cells[1].isdigit():
            kb = [int(x) for x in re.findall(r'\d+', cells[4])] if len(cells) > 4 else []
            rows.append({'cr': cells[0], 'sr': int(cells[1]), 'case': cells[2], 'coram': cells[3], 'kb': kb})
    msgs = []
    for li in re.findall(r'<li[^>]*class="[^"]*feed-item[^"]*"[^>]*>(.*?)</li>', page, re.S):
        t = re.search(r'<time[^>]*>(.*?)</time>', li, re.S)
        x = re.search(r'class="[^"]*\btext\b[^"]*"[^>]*>(.*?)</', li, re.S)
        if t and x and clean(x.group(1)):
            msgs.append({'cr': re.sub(r'(?i)cr\.?\s*no\.?', '', clean(t.group(1))).strip(), 'text': clean(x.group(1))})
    return {'rows': rows, 'msgs': msgs}


def dhc_board():
    op = opener()
    j = json.loads(get(op, f'{DHC}/app/physical-display-board?draw=1&start=0&length=500',
                       {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}))
    rows = []
    for d in j.get('data', []):
        rows.append({'cr': clean(str(d.get('disp_court_no') or d.get('court_no'))), 'no': d.get('court_no'),
                     'item': clean(str(d.get('item') or '')), 'case': clean(d.get('case_no')),
                     'judges': clean(str(d.get('judge_name') or '').replace('|', ' & '))})
    return {'rows': rows}


def save(name, snap, now):
    d = os.path.join('data', now.strftime('%Y/%m/%d'))
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name + '.jsonl')
    last = None
    if os.path.exists(path):
        with open(path) as f:
            lines = f.read().splitlines()
        if lines:
            last = json.loads(lines[-1])
    if last and {k: v for k, v in last.items() if k != 't'} == snap:
        return False
    with open(path, 'a') as f:
        f.write(json.dumps({'t': now.strftime('%H:%M'), **snap}, ensure_ascii=False, separators=(',', ':')) + '\n')
    return True


def main():
    now = datetime.now(IST)
    jobs = [(f'bhc-{b}', (lambda b=b: bhc_board(b))) for b in BENCHES] + [('dhc', dhc_board)]
    failed = 0
    for name, fn in jobs:
        try:
            snap = fn()
            print(name, len(snap['rows']), 'rows', 'saved' if save(name, snap, now) else 'unchanged')
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(name, 'FAILED', e, file=sys.stderr)
    sys.exit(1 if failed == len(jobs) else 0)


if __name__ == '__main__':
    main()
