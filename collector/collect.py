"""Snapshot the Bombay HC (all benches), Delhi HC, Karnataka HC (all benches) and Supreme Court display boards.

Each run appends one line per board to data/YYYY/MM/DD/<board>.jsonl when the board has changed since the
last saved line. Only public display-board data is stored. Standard library only.
"""
import gzip, html, http.cookiejar, json, os, re, ssl, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
BHC = 'https://bombayhighcourt.gov.in'
DHC = 'https://delhihighcourt.nic.in'
BENCHES = {'B': 'Bombay', 'A': 'Aurangabad', 'N': 'Nagpur', 'G': 'Goa', 'K': 'Kolhapur'}
KHC = 'https://judiciary.karnataka.gov.in'
KHC_BENCHES = {'B': 'bengaluru', 'D': 'dharwad', 'K': 'kalaburagi'}
SCI = 'https://cdb.sci.gov.in'
SC_COURTS = list(range(1, 20)) + [21, 22]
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


def get(op, url, headers=None, tries=3, timeout=40):
    for a in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, **(headers or {})})
            with op.open(req, timeout=timeout) as r:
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


def khc_boards():
    """All three Karnataka benches are on one page, one tab each. A row per court hall: state sit / noses (No
    Session) / nosit (No Sitting); when sitting, the cause list number, the serial number on it, case and stage
    (O orders, A admission, H hearing). On days the court does not sit the page keeps the last sitting day's board."""
    page = get(opener(), f'{KHC}/display_board_bench.php', tries=1, timeout=20)
    out = {}
    for b, tab in KHC_BENCHES.items():
        i = page.find(f'id="{tab}"')
        if i < 0:
            raise RuntimeError(f'khc: no {tab} tab')
        nxt = [page.find(f'id="{t}"', i + 1) for t in KHC_BENCHES.values()]
        part = page[i:min([j for j in nxt if j > i] or [len(page)])]
        rows = []
        for cls, tr in re.findall(r"<tr[^>]*class=['\"]display_row\s+(\w+)[^>]*>(.*?)</tr>", part, re.S):
            td = [clean(c) for c in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
            if not td or not td[0]:
                continue
            state = {'sit': 'sit', 'no_ses': 'noses', 'no_sit': 'nosit'}.get(cls, cls)
            r = {'cr': td[0].upper(), 'state': state}
            if state == 'sit' and len(td) >= 5 and td[2].isdigit():
                stage = td[4]
                r.update({'list': int(td[1]) if td[1].isdigit() else 1, 'sl': int(td[2]), 'case': td[3],
                          'stage': 'O' if stage == '0' else stage})
            rows.append(r)
        out[b] = {'rows': rows}
    return out


def sc_board():
    """Supreme Court main display board (cdb.sci.gov.in): each court's item, its status (HEARING, PASSOVER,
    PASSOVER /HEARING = recalled, MENTIONING, OVER), case number and court message, and the board's notices."""
    op = opener()
    try:
        get(op, f'{SCI}/', tries=1, timeout=15)  # session cookie, as a browser would have
    except Exception:  # noqa: BLE001
        pass
    j = json.loads(get(op, f'{SCI}/index.php?courtListCsv={",".join(map(str, SC_COURTS))}&request=display_full&requestType=ajax',
                       {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json', 'Referer': f'{SCI}/'}, tries=1, timeout=20))
    rows = []
    for d in j.get('listedItemDetails') or []:
        name = clean(str(d.get('court_name') or '')).upper().replace(' ', '')
        m = re.match(r'^R\.?C\.?-?([12])$', name)
        cr = 'RC' + m.group(1) if m else re.sub(r'^C', '', name) or str(d.get('court_no') or '')
        reg = clean(d.get('registration_number_display'))
        sitting = not re.search(r'NOT IN SESSION', reg, re.I) and d.get('bg_class') != 'bg-gray'
        r = {'cr': cr, 'item': clean(str(d.get('item_no') or '')) if sitting else '', 'st': clean(d.get('item_status')) if sitting else 'NOT IN SESSION',
             'case': reg if sitting else ''}
        msg = clean(d.get('court_message'))
        if msg:
            r['msg'] = msg
        rows.append(r)
    if not rows:
        raise RuntimeError('sc: board came back without courts')
    return {'rows': rows, 'notify': [clean(x) for x in j.get('notifyList') or [] if clean(x)]}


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


# a board that keeps failing is tried only every 30 minutes, so one unreachable site never holds up the others
# (kept in the working folder for the run, not published)
FAILS = '.board-fails.json'


def main():
    now = datetime.now(IST)
    jobs = [(f'bhc-{b}', (lambda b=b: bhc_board(b))) for b in BENCHES] + [('dhc', dhc_board), ('sc', sc_board)]
    jobs.append(('khc', lambda: {f'khc-{b}': v for b, v in khc_boards().items()}))  # one page, three boards
    try:
        with open(FAILS) as fh:
            fails = json.load(fh)
    except Exception:  # noqa: BLE001
        fails = {}
    due = [(n, fn) for n, fn in jobs if fails.get(n, [0])[0] < 3 or time.time() - fails[n][1] >= 1800]
    for n, _ in jobs:
        if (n, _) not in due:
            print(n, 'skipped: failing, next try within 30 minutes')

    def run(job):
        try:
            return job[0], job[1](), None
        except Exception as e:  # noqa: BLE001
            return job[0], None, e

    # all boards at once: a slow court site doesn't delay the others
    with ThreadPoolExecutor(max_workers=len(due) or 1) as ex:
        results = list(ex.map(run, due))
    failed = 0
    for name, snaps, err in results:
        if err is not None:
            failed += 1
            fails[name] = [fails.get(name, [0])[0] + 1, time.time()]
            print(name, 'FAILED', err, file=sys.stderr)
            continue
        fails.pop(name, None)
        if 'rows' in snaps:
            snaps = {name: snaps}
        for n, snap in snaps.items():
            print(n, len(snap['rows']), 'rows', 'saved' if save(n, snap, now) else 'unchanged')
    try:
        with open(FAILS, 'w') as fh:
            json.dump(fails, fh)
    except Exception:  # noqa: BLE001
        pass
    sys.exit(1 if due and failed == len(due) else 0)


if __name__ == '__main__':
    main()
