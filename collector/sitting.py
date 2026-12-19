"""Write sitting.json: which courts sit on each of the next few weeks' days, and why.

Courts: Bombay HC by bench (bhc-B Bombay, bhc-N Nagpur, bhc-A Aurangabad, bhc-K Kolhapur, bhc-G Goa), Delhi HC (dhc)
and the Supreme Court (sc). Each day is one of
    open      regular sitting day
    special   a day the calendar shows closed, but judges' cause lists are out (special sitting, often a few benches)
    vacation  vacation (or partial working days): only vacation benches sit
    closed    Sunday, holiday, or a Saturday that is not a court working day
Layers, each overriding the one before:
  1. calendar.json, typed in from the official calendars (weekends, holidays, vacations, working Saturdays, bench swaps)
  2. the official calendars read live: BHC calendar PDF (vacations, court working Saturdays, bench swaps),
     SC Calendar page (holiday table)
  3. court notices and circulars that declare a holiday or a working day (BHC notifications, DHC general notices,
     SC notices and circulars); every notice read is listed in the file with the dates found, so it can be checked
  4. cause lists: judges' lists published for a day mean the court sits (or, in vacation, a vacation court sits);
     no judges' list by 10:30 AM on a working day means it does not
  5. today's display board: a moving board means the court is sitting
Each court also gets its usual sitting hours (calendar.json "hours") and, for Bombay HC benches, the time printed on
each court room's cause lists for today and the next sitting day ("rooms": {date: {room: {coram, lists}}}).
Trackers, the app and the alert sender read sitting.json from the live branch.
Run from the live checkout (same folder as data/); keeps what it has read in sitting/ so each notice is read once.
Standard library only; reads PDFs with pdftotext when it is installed.
"""
import hashlib, html, json, os, re, shutil, subprocess, sys, tempfile, time
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect  # noqa: E402  (same fetch helpers and TLS settings as the board collector)

IST = timezone(timedelta(hours=5, minutes=30))
HERE = os.path.dirname(os.path.abspath(__file__))
BHC, DHC, SC = collect.BHC, collect.DHC, 'https://www.sci.gov.in'
KHC = 'https://judiciary.karnataka.gov.in/'
BENCHES = collect.BENCHES
KHC_BENCHES = {'B': 'Bengaluru', 'D': 'Dharwad', 'K': 'Kalaburagi'}
COURTS = {**{f'bhc-{b}': f'Bombay HC, {n}' for b, n in BENCHES.items()}, 'dhc': 'Delhi HC', 'sc': 'Supreme Court',
          **{f'khc-{b}': f'Karnataka HC, {n}' for b, n in KHC_BENCHES.items()}}
AHEAD = 30
MONTHS = {m: i + 1 for i, m in enumerate(['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
                                           'september', 'october', 'november', 'december'])}
MON = '|'.join(list(MONTHS) + [m[:3] for m in MONTHS] + ['sept'])
WD = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
STATE = 'sitting'
TOPIC = re.compile(r'(?i)holiday|working day|working saturday|court working|will work|sitting day|full[- ]?fledged working|'
                   r'shall (?:not )?sit|will (?:not )?sit|closed|vacation')


def log(*a):
    print('sitting:', *a, file=sys.stderr)


def iso(d):
    return d.strftime('%Y-%m-%d')


def span(key):
    """'2026-12-25' or '2026-12-25..2027-01-03' -> list of dates"""
    a, _, b = key.partition('..')
    d0 = date.fromisoformat(a)
    d1 = date.fromisoformat(b) if b else d0
    return [d0 + timedelta(n) for n in range((d1 - d0).days + 1)]


def expand(m):
    out = {}
    for k, v in (m or {}).items():
        for d in span(k):
            out[iso(d)] = v
    return out


def nth_saturday(d):
    return (d.day - 1) // 7 + 1


# ---------------------------------------------------------------- layer 1 and 2: calendars
def load_calendar(auto):
    with open(os.path.join(HERE, 'calendar.json')) as fh:
        cal = json.load(fh)
    c = {}
    for court in ('bhc', 'dhc', 'sc', 'khc'):
        x = cal[court]
        c[court] = {'holidays': expand(x.get('holidays')), 'vacations': expand(x.get('vacations')),
                    'work': expand(x.get('working_saturdays')), 'reserve': expand(x.get('reserve_saturdays')),
                    'benches': {b: {'work': expand(v.get('work')), 'holidays': expand(v.get('holidays'))}
                                for b, v in (x.get('benches') or {}).items()}}
    # what was read live from the official calendars fills in and corrects the typed-in calendar
    for court, a in (auto or {}).items():
        for k in ('holidays', 'vacations', 'work'):
            c[court][k].update(a.get(k) or {})
        for b, v in (a.get('benches') or {}).items():
            bb = c[court]['benches'].setdefault(b, {'work': {}, 'holidays': {}})
            bb['work'].update(v.get('work') or {})
            bb['holidays'].update(v.get('holidays') or {})
    return c


def base_day(cal, key, d):
    """(status, why) from the calendar alone"""
    court, _, bench = key.partition('-')
    c = cal[court]
    k = iso(d)
    b = c['benches'].get(bench, {'work': {}, 'holidays': {}})
    if k in b['holidays']:
        return 'closed', b['holidays'][k]
    if k in b['work']:
        return 'open', b['work'][k]
    if k in c['holidays']:
        return 'closed', c['holidays'][k]
    if d.weekday() == 6:
        return 'closed', 'Sunday'
    if d.weekday() == 5:
        if k in c['work']:
            return ('vacation', c['vacations'][k]) if k in c['vacations'] else ('open', c['work'][k])
        n = nth_saturday(d)
        if k in c['reserve']:
            return 'closed', 'Saturday (' + c['reserve'][k] + ')'
        if court in ('bhc', 'dhc', 'khc') and (n == 2 or (court == 'bhc' and n == 4)):
            return 'closed', f'{"2nd" if n == 2 else "4th"} Saturday (holiday)'
        return 'closed', 'Saturday (not a court working day)'
    if k in c['vacations']:
        return 'vacation', c['vacations'][k]
    return 'open', ''


def pdf_text(data, layout=False):
    if not shutil.which('pdftotext') or not data or data[:5] != b'%PDF-':
        return ''
    with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
        f.write(data)
        f.flush()
        try:
            r = subprocess.run(['pdftotext'] + (['-layout'] if layout else []) + [f.name, '-'],
                               capture_output=True, timeout=60)
            return r.stdout.decode('utf-8', 'replace')
        except Exception as e:  # noqa: BLE001
            log('pdftotext failed', e)
            return ''


def get_bytes(url, tries=3):
    import urllib.request
    op = collect.opener()
    for a in range(tries):
        try:
            with op.open(urllib.request.Request(url, headers={'User-Agent': collect.UA}), timeout=60) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(3 * (a + 1))
    raise err


def get_text(url):
    return collect.get(collect.opener(), url)


def find_dates(text, year_hint=None):
    """[(pos, end, date)] for '19 December, 2026', '19th Dec 2026', 'December 19, 2026', '19.12.2026', '19/12/2026', '19-12-2026'"""
    out = []
    for m in re.finditer(rf'(?i)\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?({MON})\.?,?\s+(\d{{4}})\b', text):
        out.append((m.start(), m.end(), m.group(1), m.group(2), m.group(3)))
    for m in re.finditer(rf'(?i)\b({MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b', text):
        out.append((m.start(), m.end(), m.group(2), m.group(1), m.group(3)))
    res = []
    for p, e, dd, mm, yy in out:
        mm = mm.lower().rstrip('.')
        mo = MONTHS.get(mm) or next((v for k, v in MONTHS.items() if k.startswith(mm[:3])), None)
        try:
            res.append((p, e, date(int(yy), mo, int(dd))))
        except (TypeError, ValueError):
            pass
    for m in re.finditer(r'\b(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d{2})\b', text):
        y = int(m.group(3))
        y = y + 2000 if y < 100 else y
        try:
            res.append((m.start(), m.end(), date(y, int(m.group(2)), int(m.group(1)))))
        except ValueError:
            pass
    res.sort()
    # drop a date found twice in the same place by two patterns
    keep = []
    for r in res:
        if keep and r[0] < keep[-1][1]:
            continue
        keep.append(r)
    return keep


def bhc_calendar(year):
    """Vacations, court working Saturdays and bench swap days from the BHC calendar PDF for a year."""
    page = get_text(f'{BHC}/bhc/front/calendar')
    i = page.find(f'Calendar - {year}</b>')
    if i < 0:
        return None
    m = re.search(r'href="([^"]+)"[^>]*>\s*View', page[i:i + 20000])
    if not m:
        return None
    url = html.unescape(m.group(1))
    lay = pdf_text(get_bytes(url), layout=True)
    if not lay:
        return None
    out = {'vacations': {}, 'work': {}, 'benches': {}, 'source': f'{BHC}/bhc/front/calendar'}
    flat = re.sub(r'\s+', ' ', lay)
    for m in re.finditer(r'([A-Z][A-Za-z ]+?Vacation)\s*:\s*From\s+(.{8,40}?\d{4})\s+to\s+(.{8,40}?\d{4})', flat):
        a, b = find_dates(m.group(2)), find_dates(m.group(3))
        if a and b:
            d = a[0][2]
            while d <= b[0][2]:
                out['vacations'][iso(d)] = m.group(1).strip()
                d += timedelta(1)
    m = re.search(r'Court working Saturdays.*?:-(.*?)(?:\s\d\.\s|$)', flat)
    if m:
        for _, _, d in find_dates(m.group(1)):
            if d.weekday() == 5:
                out['work'][iso(d)] = 'Court working Saturday'
    # bench notes: "The High Court of Judicature at Bombay, Nagpur Bench ... Will work on | Observe holiday on" in two columns
    names = {'Nagpur': 'N', 'Aurangabad': 'A', 'Kolhapur': 'K', 'Goa': 'G'}
    lines = lay.splitlines()
    cur, mid = None, None
    for ln in lines:
        h = re.search(r'(?i)High Court of (?:Judicature at )?Bombay(?:,| at)\s+(?:Circuit )?(?:Bench at )?(\w+)', ln)
        if h and h.group(1) in list(names) + ['Porvorim']:
            cur = names.get(h.group(1), 'G' if h.group(1) == 'Porvorim' else None)
            mid = None
            continue
        if re.search(r'(?i)^\s*Note\s*:', ln) or 'Calendar for' in ln:
            cur = None
        if cur and 'Will work on' in ln and 'Observe holiday' in ln:
            mid = ln.find('Observe holiday') - 8
            continue
        if cur and mid:
            for p, _, d in find_dates(ln):
                bb = out['benches'].setdefault(cur, {'work': {}, 'holidays': {}})
                if p < mid:
                    bb['work'][iso(d)] = f'{BENCHES[cur]} Bench works (calendar)'
                else:
                    bb['holidays'][iso(d)] = f'Holiday at {BENCHES[cur]} Bench (calendar)'
    return out


def sc_calendar():
    """Holidays and vacations from the holiday table on the SC Calendar page (current year)."""
    page = get_text(f'{SC}/calendar/')
    t = collect.clean(re.sub(r'(?s)<script.*?</script>|<style.*?</style>', '', page))
    i, j = t.find('Days of the Week'), t.find('Calendar for the year')
    if i < 0 or j < 0:
        return None
    seg = t[i + len('Days of the Week'):j]
    yr = re.search(r'Calendar for the year (\d{4})', t)
    year = int(yr.group(1)) if yr else datetime.now(IST).year
    mon = '|'.join(m.capitalize() for m in MONTHS)
    rx = re.compile(rf'({mon}) (\d{{1,2}})(?: To ({mon}) (\d{{1,2}}))? ((?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)(?: To \w+day)?)')
    out = {'holidays': {}, 'vacations': {}, 'source': f'{SC}/calendar/'}
    last = 0
    for m in rx.finditer(seg):
        name = re.sub(r'\s*\d{4}\s*$', '', seg[last:m.start()]).strip()
        last = m.end()
        try:
            d0 = date(year, MONTHS[m.group(1).lower()], int(m.group(2)))
            if m.group(3):
                m1 = MONTHS[m.group(3).lower()]
                d1 = date(year + (1 if m1 < d0.month else 0), m1, int(m.group(4)))
            else:
                d1 = d0
        except ValueError:
            continue
        kind = 'vacations' if re.search(r'(?i)partial court|christmas', name) else 'holidays'
        if kind == 'vacations' and 'christmas' in name.lower():
            name += ' (vacation benches may sit)'
        d = d0
        while d <= d1:
            out[kind][iso(d)] = name
            d += timedelta(1)
    return out if out['holidays'] else None


# ---------------------------------------------------------------- layer 3: notices
def classify(text, today):
    """Dates in a notice with what it says about each: 'open' (declared working day), 'closed' (holiday).
    Each date takes the nearest keyword before it in the same sentence; a vacation mention takes no side."""
    flat = re.sub(r'\s+', ' ', text)
    kw = [(m.start(), m.group(0).lower()) for m in re.finditer(
        r'(?i)working day|working saturday|court working|will work|shall work|sitting day|full[- ]?fledged working|'
        r'full working|shall sit|will sit|holiday|closed|shall not sit|will not sit|no court|vacation|in lieu of', flat)]
    found = []
    for p, _, d in find_dates(flat):
        if not (today - timedelta(1) <= d <= today + timedelta(400)):
            continue
        stop = max(flat.rfind('. ', 0, p), flat.rfind(';', 0, p), p - 160)
        prev = [k for k in kw if stop <= k[0] < p]
        if not prev:
            continue
        k = prev[-1][1]
        if k == 'in lieu of':
            kind = 'closed'
        elif 'vacation' in k:
            continue
        elif re.search(r'holiday|closed|not sit|no court', k):
            kind = 'closed'
        else:
            kind = 'open'
        if (iso(d), kind) not in [(x[0], x[1]) for x in found]:
            found.append((iso(d), kind))
    return found


def which_benches(text):
    t = re.sub(r'\s+', ' ', text)
    if re.search(r'(?i)principal seat|bombay and its benches|all the benches', t):
        return '*'
    named = [b for b, n in BENCHES.items() if b != 'B' and re.search(rf'(?i)\b{n}\b', t)]
    if 'G' not in named and re.search(r'(?i)porvorim', t):
        named.append('G')
    return ''.join(named) or '*'


def links_bhc():
    page = get_text(f'{BHC}/bhc/')
    out = []
    for m in re.finditer(r'href="(https://bombayhighcourt\.gov\.in/bhc/view-notification/[^"]+)"[^>]*>(.*?)</a>', page, re.S):
        t = collect.clean(m.group(2))
        rep = re.match(r'(.{10,}?)\s+\1', t)  # the title is shown twice
        t = rep.group(1) if rep else t
        out.append(('bhc', re.sub(r'\s*\d{2}-\d{2}-\d{4}.*$', '', t)[:300], html.unescape(m.group(1))))
    return out


def links_dhc():
    out = []
    for p in (0, 1):
        page = get_text(f'{DHC}/web/public-notice?page={p}')
        for row in re.findall(r'(?s)<tr.*?</tr>', page):
            a = re.search(r'href="([^"]+\.pdf)"', row)
            cells = [collect.clean(c) for c in re.findall(r'(?s)<td[^>]*>(.*?)</td>', row)]
            if a and len(cells) >= 2:
                u = html.unescape(a.group(1))
                out.append(('dhc', cells[1][:300], u if u.startswith('http') else DHC + u))
    return out


def links_sc():
    page = get_text(f'{SC}/notices-and-circulars/')
    out = []
    for row in re.findall(r'(?s)<tr.*?</tr>', page)[:40]:
        a = re.search(r'href="([^"]+\.pdf)"', row)
        cells = [collect.clean(c) for c in re.findall(r'(?s)<td[^>]*>(.*?)</td>', row)]
        if a and cells:
            out.append(('sc', cells[0][:300], html.unescape(a.group(1))))
    return out


def notice_body(court, url):
    """Text of a notice: its PDF, or for BHC the PDF linked from the notification page."""
    if court == 'bhc' and '/view-notification/' in url:
        page = get_text(url)
        texts = []
        for u in dict.fromkeys(re.findall(r'href="(https://bombayhighcourt\.gov\.in/bhc/notification/download/[^"]+)"', page)):
            texts.append(pdf_text(get_bytes(html.unescape(u))))
            break  # the same PDF is usually linked twice
        return '\n'.join(texts) or collect.clean(page)
    return pdf_text(get_bytes(url))


def read_notices(seen, today):
    links = []
    for fn in (links_bhc, links_dhc, links_sc):
        try:
            links += fn()
        except Exception as e:  # noqa: BLE001
            log(fn.__name__, 'failed', e)
    for court, title, url in links:
        if not TOPIC.search(title):
            continue
        h = hashlib.sha1((court + title).encode()).hexdigest()[:16]
        if h in seen and not (seen[h].get('unread') and seen[h].get('tries', 0) < 3):
            seen[h]['last'] = iso(today)
            continue
        tries = seen.get(h, {}).get('tries', 0) + 1
        found = classify(title, today)
        body = ''
        try:
            body = notice_body(court, url)
        except Exception as e:  # noqa: BLE001
            log('notice', title[:60], 'failed', e)
        for d, k in classify(body, today) if body else []:
            if (d, k) not in found:
                found.append((d, k))
        benches = which_benches(title + ' ' + body) if court == 'bhc' else ''
        # an annual list of holidays (dozens of dates) belongs in calendar.json, not here
        annual = len(found) > 8 or re.search(r'(?i)holidays? (?:notification|list)?\s*(?:for the year )?\d{4}|calendar', title)
        seen[h] = {'court': court, 'title': title, 'url': url, 'read': iso(today), 'last': iso(today),
                   'tries': tries, 'unread': not body,
                   'benches': benches, 'dates': found, 'use': bool(found) and not annual,
                   'note': ('annual holiday list: add to calendar.json' if annual else
                            '' if found else 'no dates found' + ('' if body else ' (could not read the PDF)'))}
        log('notice', court, title[:80], found)
    # forget notices not seen on the sites for 60 days
    for h in [h for h, v in seen.items() if v.get('last', '') < iso(today - timedelta(60))]:
        del seen[h]
    return seen


# ---------------------------------------------------------------- layer 4: cause lists
def room_times(op, page):
    """Court room -> coram and the time on each of its cause lists, from page 1 of each judges' list PDF
    ("COURT NO. 46 ... AT 11:00 AM"). {room: {'coram': ..., 'lists': {'Daily Main': '11:00', 'Production': '15:00'}}}"""
    import urllib.request
    rooms, n = {}, 0
    for row in re.findall(r'(?s)<tr.*?</tr>', page):
        tds = re.findall(r'(?s)<td[^>]*>(.*?)</td>', row)
        if not tds or not re.search(r"(?i)HON'BLE|JUSTICE", tds[0]):
            continue
        coram = re.sub(r"(?i)HON'BLE\s+(?:SHRI\.?|SMT\.?|MRS?\.?|MS\.?|DR\.?|THE)?\s*", '', collect.clean(tds[0].replace('<br>', ' & ')))
        cols = ['Daily', 'Weekly', 'Production', 'Chamber']
        for ci, td in enumerate(tds[1:5]):
            for href, label in re.findall(r'(?s)<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', td):
                label = collect.clean(label) or cols[ci]
                if cols[ci] not in label:
                    label = cols[ci] + ' ' + label
                if n >= 160 or 'Weekly' in label:
                    continue
                n += 1
                try:
                    with op.open(urllib.request.Request(html.unescape(href), headers={'User-Agent': collect.UA}), timeout=60) as r:
                        data = r.read()
                except Exception as e:  # noqa: BLE001
                    log('list pdf', label, e)
                    continue
                txt = first_page(data)
                cr = re.search(r'(?i)COURT\s*(?:ROOM\s*)?NO\.?\s*:?\s*([0-9]{1,3}[A-Z]?|[A-Z]{1,2})\b', txt)
                at = re.search(r'(?i)\bAT\s+(\d{1,2})[.:](\d{2})\s*([AP])\.?\s*M', txt)
                if not cr or not at:
                    continue
                h = int(at.group(1)) % 12 + (12 if at.group(3).upper() == 'P' else 0)
                room = rooms.setdefault(cr.group(1).upper(), {'coram': coram, 'lists': {}})
                room['lists'][label] = f'{h:02d}:{at.group(2)}'
    return rooms


def first_page(data):
    if not shutil.which('pdftotext') or not data or data[:5] != b'%PDF-':
        return ''
    try:
        r = subprocess.run(['pdftotext', '-l', '1', '-layout', '-', '-'], input=data, capture_output=True, timeout=60)
        return '\n'.join(r.stdout.decode('utf-8', 'replace').splitlines()[:40])
    except Exception:  # noqa: BLE001
        return ''


def bhc_lists(bench, days, room_days=()):
    """{date: 'judges' | 'officer' | 'none'} for one BHC bench, and for room_days the court room list times"""
    import urllib.error, urllib.parse, urllib.request
    sw = collect.opener(follow=False)
    try:
        sw.open(urllib.request.Request(f'{BHC}/bhc/bench/change?bench={bench}', headers={'User-Agent': collect.UA}), timeout=40)
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303):
            raise
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(sw.jar), urllib.request.HTTPSHandler(context=collect.CTX))
    page = collect.get(op, f'{BHC}/bhc/causelistFinal')
    i = page.find('m_causedt')
    form = page[page.rfind('<form', 0, i):page.find('</form>', i)]
    fd = {}
    for inp in re.findall(r'<input[^>]*>', form):
        n, v, t = (re.search(rf'{a}="([^"]*)"', inp) for a in ('name', 'value', 'type'))
        if n and not (t and t.group(1).lower() in ('radio', 'checkbox') and 'checked' not in inp):
            fd[n.group(1)] = html.unescape(v.group(1)) if v else ''
    out, rooms = {}, {}
    for d in days:
        fd['m_causedt'] = d.strftime('%d-%m-%Y')
        for a in range(3):
            try:
                req = urllib.request.Request(f'{BHC}/bhc/causelist/get-data', data=urllib.parse.urlencode(fd).encode(),
                                             headers={'User-Agent': collect.UA, 'X-CSRF-TOKEN': fd.get('_token', ''),
                                                      'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'})
                with op.open(req, timeout=60) as r:
                    js = json.loads(r.read())
                t = collect.clean(re.sub(r'(?s)<style.*?</style>', '', str(js.get('page') or '')))
                shown = re.search(r'(?i)(?:Causelist - |Causelist Not Available for )(\w+)', t)
                if shown and shown.group(1).lower() != BENCHES[bench].lower():
                    raise RuntimeError(f'site showed {shown.group(1)}, not {BENCHES[bench]}')
                out[iso(d)] = ('judges' if re.search(r"HON'BLE|JUSTICE", t, re.I) else
                               'officer' if re.search(r"(?i)officer'?s causelist", t) else 'none')
                if d in room_days and out[iso(d)] == 'judges':
                    rooms[iso(d)] = room_times(op, str(js.get('page') or ''))
                break
            except Exception as e:  # noqa: BLE001
                log('bhc list', bench, iso(d), 'try', a + 1, e)
                time.sleep(3)
    return out, rooms


def dhc_lists():
    """Dates for which DHC judges' cause lists are on the Cause List page."""
    have = set()
    for p in (0, 1, 2):
        page = get_text(f'{DHC}/web/cause-lists/cause-list' + (f'?page={p}' if p else ''))
        for row in re.findall(r'(?s)<tr.*?</tr>', page):
            t = collect.clean(row)
            if re.search(r'(?i)cause\s*list', t) and not re.search(r'(?i)lok adalat|deletion|corrigendum|pronouncement|targett?ed', t):
                for _, _, d in find_dates(t)[:1]:
                    have.add(iso(d))
    return have


def khc_lists(bench, days, halls=('1', '2', '3', '4')):
    """Dates for which Karnataka HC cause lists are out at one bench. The search works per court hall, so a few
    halls are tried; finding none proves nothing (those judges may be on leave), so only finds are returned."""
    import urllib.parse, urllib.request
    op = collect.opener()
    have = set()
    for d in days:
        dmy = d.strftime('%d/%m/%Y')
        for ch in halls:
            q = f'flg::2|so::3|bench::{bench}|SearchType::1|keyWord::{ch}|fromDt::{dmy}|toDt::{dmy}|radioc::D'
            req = urllib.request.Request(KHC + 'encrypt.php', data=urllib.parse.urlencode({'url': q}).encode(),
                                         headers={'User-Agent': collect.UA, 'X-Requested-With': 'XMLHttpRequest',
                                                  'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'})
            with op.open(req, timeout=40) as r:
                tok = collect.clean(r.read().decode('utf-8', 'replace'))
            t = collect.clean(collect.get(op, KHC + 'causeListSearchResp.php?dataset=' + tok, tries=2))
            if re.search(r'(?i)court\s*hall\s*no', t) and re.search(r'(?i)cause\s*list\s*no', t):
                have.add(iso(d))
                break
    return have


# ---------------------------------------------------------------- layer 5: today's board
def board_moving(key, today):
    path = f'data/{today.strftime("%Y/%m/%d")}/{key}.jsonl'
    if not os.path.exists(path):
        return False
    # the board must have changed during the day: a board left over from the last sitting day shows rows too
    items, snaps = set(), 0
    with open(path) as fh:
        for line in fh:
            try:
                s = json.loads(line)
            except ValueError:
                continue
            snaps += 1
            for r in s.get('rows') or []:
                v = r.get('sr', r.get('item'))
                if v not in (None, '', 0):
                    items.add((r.get('cr'), v))
    return snaps >= 3 and len(items) >= 3


# ---------------------------------------------------------------- putting it together
def load(path, default):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save(path, obj):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w') as fh:
        json.dump(obj, fh, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def main():
    now = datetime.now(IST)
    today = now.date()
    # --hourly: read calendars, notices and cause lists only if that was last done 55 minutes ago or more
    last = load(f'{STATE}/last.json', {}).get('full', '')
    full = '--hourly' not in sys.argv or last < (now - timedelta(minutes=55)).strftime('%Y-%m-%d %H:%M')
    if full:  # marked at the start, so a second copy started meanwhile does only the quick check
        save(f'{STATE}/last.json', {'full': now.strftime('%Y-%m-%d %H:%M')})
    days = [today + timedelta(n) for n in range(AHEAD + 1)]
    auto = load(f'{STATE}/calendars.json', {})
    if full and auto.get('read') != iso(today):
        fresh = {'read': iso(today)}
        try:
            for y in sorted({today.year, (today + timedelta(AHEAD)).year}):
                b = bhc_calendar(y)
                if b:
                    for k in ('vacations', 'work'):
                        fresh.setdefault('bhc', {}).setdefault(k, {}).update(b[k])
                    for bn, v in b['benches'].items():
                        bb = fresh.setdefault('bhc', {}).setdefault('benches', {}).setdefault(bn, {'work': {}, 'holidays': {}})
                        bb['work'].update(v['work'])
                        bb['holidays'].update(v['holidays'])
        except Exception as e:  # noqa: BLE001
            log('bhc calendar failed', e)
        try:
            s = sc_calendar()
            if s:
                fresh['sc'] = {'holidays': s['holidays'], 'vacations': s['vacations']}
        except Exception as e:  # noqa: BLE001
            log('sc calendar failed', e)
        for k in ('bhc', 'sc'):  # keep yesterday's reading if today's failed
            if k not in fresh and k in auto:
                fresh[k] = auto[k]
        keep = iso(today - timedelta(1))
        for c in fresh.values():
            if isinstance(c, dict):
                for m in [c.get('holidays'), c.get('vacations'), c.get('work')] + [x for b in (c.get('benches') or {}).values() for x in b.values()]:
                    for k in [k for k in (m or {}) if k < keep]:
                        del m[k]
        auto = fresh
        save(f'{STATE}/calendars.json', auto)
    cal = load_calendar({k: v for k, v in auto.items() if k in ('bhc', 'dhc', 'sc', 'khc')})

    seen = load(f'{STATE}/notices.json', {})
    if full:
        seen = read_notices(seen, today)
        save(f'{STATE}/notices.json', seen)

    out = {}
    for key in COURTS:
        court, _, bench = key.partition('-')
        out[key] = {}
        for d in days:
            s, why = base_day(cal, key, d)
            out[key][iso(d)] = [s, why, 'calendar']
        for v in seen.values():
            if not v.get('use') or v['court'] != court or (court == 'bhc' and v['benches'] != '*' and bench not in v['benches']):
                continue
            for d, kind in v['dates']:
                if d in out[key]:
                    s0 = out[key][d][0]
                    if kind == 'open' and s0 != 'open':
                        out[key][d] = ['open', 'Declared a court working day: ' + v['title'][:140], 'notice']
                    elif kind == 'closed' and s0 != 'closed':
                        out[key][d] = ['closed', 'Declared a holiday: ' + v['title'][:140], 'notice']

    # cause lists for today and the next three days that are not Sundays
    lists = load(f'{STATE}/lists.json', {})
    if full:
        check = [d for d in days[:5] if d.weekday() != 6][:4]
        if now.hour >= 19:
            check = [d for d in check if d > today]
        fresh = {}
        rooms = load(f'{STATE}/rooms.json', {})
        hm_now = now.strftime('%H:%M')
        for b in BENCHES:
            key = f'bhc-{b}'
            have = rooms.get(key, {})
            # court room list times: today's once lists are out (again after 1 PM for production lists),
            # the next day's from 5 PM
            want = set()
            for d in check:
                got = have.get(iso(d), {}).get('at')
                if d == today and (not got or (got < '13:00' <= hm_now)):
                    want.add(d)
                elif d > today and hm_now >= '17:00' and not got:
                    want.add(d)
                    break
            try:
                fresh[key], rt = bhc_lists(b, check, want)
                for d, r in rt.items():
                    rooms.setdefault(key, {})[d] = {'at': hm_now, 'rooms': r}
            except Exception as e:  # noqa: BLE001
                log('bhc lists', b, 'failed', e)
        rooms = {k: {d: v for d, v in per.items() if d >= iso(today)} for k, per in rooms.items()}
        save(f'{STATE}/rooms.json', rooms)
        try:
            have = dhc_lists()
            fresh['dhc'] = {iso(d): ('judges' if iso(d) in have else 'none') for d in check}
        except Exception as e:  # noqa: BLE001
            log('dhc lists failed', e)
        for b in KHC_BENCHES:
            try:
                # only days the calendar says are not plain sitting days: lists then show a special sitting
                odd = [d for d in check if out[f'khc-{b}'][iso(d)][0] != 'open']
                fresh[f'khc-{b}'] = {d: 'judges' for d in khc_lists(b, odd)}
            except Exception as e:  # noqa: BLE001
                log('khc lists', b, 'failed', e)
        for k, v in fresh.items():
            lists.setdefault(k, {}).update(v)
        lists = {k: {d: x for d, x in v.items() if d >= iso(today)} for k, v in lists.items()}
        save(f'{STATE}/lists.json', lists)
    after_start = (now.hour, now.minute) >= (10, 30)
    for key, per in lists.items():
        for d, x in per.items():
            if d not in out.get(key, {}):
                continue
            s, why, by = out[key][d]
            if x == 'judges':
                if s == 'vacation':
                    out[key][d] = ['vacation', (why + ': ' if why else '') + 'vacation court lists published', 'causelist']
                elif s == 'open':
                    out[key][d] = ['open', why or 'Judges\' cause lists published', 'causelist']
                else:
                    # a closed day with judges' lists: a special sitting, often one or two benches only
                    out[key][d] = ['special', f'Cause lists published although the calendar says: {why}. Some benches sit; check the lists.', 'causelist']
            elif d == iso(today) and after_start and s == 'open' and by == 'calendar':
                out[key][d] = ['closed', 'No judges\' cause list for today', 'causelist']

    for key in COURTS:
        if key != 'sc' and not key.startswith('khc') and board_moving(key, today):
            s, why, by = out[key][iso(today)]
            if s != 'open':
                out[key][iso(today)] = ['open', 'Display board is moving' + (f' (expected: {why})' if why else ''), 'board']

    res = {'updated': now.strftime('%Y-%m-%d %H:%M'), 'today': iso(today), 'courts': {}}
    hours = load(os.path.join(HERE, 'calendar.json'), {}).get('hours', {})
    rooms = load(f'{STATE}/rooms.json', {})
    for key, name in COURTS.items():
        dd = out[key]
        nxt = next((d for d in sorted(dd) if d > iso(today) and dd[d][0] == 'open'), None)
        res['courts'][key] = {'name': name, 'today': dd[iso(today)], 'next': nxt, 'days': dd,
                              'hours': hours.get(key) or hours.get(key.split('-')[0] + '-other') or hours.get(key.split('-')[0])}
        r = {d: v['rooms'] for d, v in rooms.get(key, {}).items() if d in (iso(today), nxt)}
        if r:
            res['courts'][key]['rooms'] = r
    res['notices'] = sorted(({k: v[k] for k in ('court', 'title', 'url', 'read', 'benches', 'dates', 'use', 'note')}
                             for v in seen.values()), key=lambda v: v['read'], reverse=True)[:40]
    res['sources'] = {'calendar': 'collector/calendar.json', 'read_live': {k: auto.get('read') for k in ('bhc', 'sc') if k in auto}}
    tmp = 'sitting.json.tmp'
    save(tmp, res)
    os.replace(tmp, 'sitting.json')
    for key in COURTS:
        print('sitting', key, *res['courts'][key]['today'], 'next', res['courts'][key]['next'])


if __name__ == '__main__':
    main()
