"""Phone alerts for the BoardWatch app, sent from the board record every 5 minutes.

Someone who taps "Alert me" in the BoardWatch phone app (https://board-watch.github.io/app/) gives the app
permission to show notifications. The app then posts its court rooms and item numbers for today, with the phone's
push address, to a mailbox on ntfy.sh. Each message is encrypted to this script's key, so the mailbox and anyone
reading it see only scrambled text. This script, run in the live workflow after progress.py, reads the mailbox,
compares each matter with today's board record and sends a push alert to the phone when the item gets near, very
close, is on, or is kept back. Each alert goes once per matter and level; the record of what was sent is kept in
alerts/state.json as hashes only.

Needs the BW_PUSH_KEY secret (the raw P-256 private key, base64url). Without it the script does nothing.
"""
import base64, hashlib, json, os, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
MAILBOX = 'https://ntfy.sh/bw-subs-88e9964e5ca5681a'
APP = 'https://board-watch.github.io/app/'
BENCH = {'B': 'Bombay', 'A': 'Aurangabad', 'N': 'Nagpur', 'G': 'Goa', 'K': 'Kolhapur'}
KHC_BENCH = {'B': 'Bengaluru', 'D': 'Dharwad', 'K': 'Kalaburagi'}
RANK = {'near': 1, 'close': 2, 'now': 3}
CLOSE = 3
MAX_SUBS = 2000


def b64d(s):
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def open_box(key, text):
    """'bw1:' + base64url(ephemeral P-256 public key (65) | iv (12) | AES-GCM ciphertext)."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives import hashes
    if not text.startswith('bw1:'):
        return None
    raw = b64d(text[4:])
    peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw[:65])
    shared = key.exchange(ec.ECDH(), peer)
    aes = HKDF(algorithm=hashes.SHA256(), length=16, salt=b'', info=b'boardwatch-sub-v1').derive(shared)
    return json.loads(AESGCM(aes).decrypt(raw[65:77], raw[77:], None))


def read_mailbox(key):
    """Latest message per subscriber id, from the last 12 hours."""
    req = urllib.request.Request(MAILBOX + '/json?poll=1&since=12h', headers={'User-Agent': 'boardwatch-alerts'})
    subs = {}
    with urllib.request.urlopen(req, timeout=30) as r:
        for line in r.read().decode('utf-8', 'replace').splitlines():
            try:
                m = json.loads(line)
                if m.get('event') != 'message':
                    continue
                s = open_box(key, m.get('message') or '')
            except Exception:
                continue
            if not isinstance(s, dict) or not re.fullmatch(r'[A-Za-z0-9_-]{8,40}', str(s.get('id', ''))):
                continue
            old = subs.get(s['id'])
            if not old or s.get('at', 0) >= old.get('at', 0):
                subs[s['id']] = s
    return list(subs.values())[:MAX_SUBS]


def reg_pos(seq, g):
    """Where a Bombay list has got to in its ordinary run."""
    return run_pos([q[1] for q in (grp('bhc', x[1]) for x in seq) if q and q[0] == g])


def run_pos(nums):
    """Where a list has got to in its ordinary run: items called again from earlier (kept back, recalled) don't
    move it back, and a big jump ahead counts once the board carries on from there."""
    reg = pend = None
    for n in nums:
        if pend is not None:
            if n > pend:
                reg = pend
            pend = None
        if reg is None or reg < n <= reg + 15 or (reg >= 300 and n < reg - 150):
            reg = n  # a drop from 300+ to far below is another list starting (Goa once ran 401-418 first)
        elif n > reg:
            pend = n
    return reg


def num(v):
    m = re.match(r'^\D{0,3}?(\d{1,4})', str(v or '').strip())
    return int(m.group(1)) if m and int(m.group(1)) > 0 else None


def grp(c, v):
    """Item number groups: Bombay 900+ supplementary, 500s production, else regular; Delhi letter + number.
    (Karnataka and the Supreme Court use plain numbers: see judge_khc and judge_sc.)"""
    v = str(v or '').strip().upper()
    if c == 'dhc':
        m = re.match(r'^([A-Z]*)\s*(\d+)$', v)
        return (m.group(1), int(m.group(2))) if m else None
    m = re.match(r'^(\d+)$', v)
    if not m or int(m.group(1)) <= 0:
        return None
    n = int(m.group(1))
    return ('S' if n >= 900 else 'P' if n >= 500 else 'R', n)


MSG_TIME = r'\d{1,2}(?:[.:]\d{2})?\s*[ap]\.?\s*m\.?'


def msg_nums(t):
    t = re.sub(MSG_TIME, ' ', t, flags=re.I)
    t = re.sub(r'cr\.?\s*no\.?\s*\d+[a-z]?', ' ', t, flags=re.I)
    t = re.sub(r'\d{1,2}[./-]\d{1,2}[./-]\d{2,4}', ' ', t)
    t = re.sub(r'\d{1,2}(?:st|nd|rd|th)?[\s./-]*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:[\s,./-]*\d{4})?', ' ', t, flags=re.I)
    out = []
    for a, b, c in re.findall(r'(\d{1,3})\s*(?:to|-|\u2013|till|upto)\s*(\d{1,3})|(\d{1,3})', t, flags=re.I):
        out.extend(range(int(a), int(b) + 1) if a else [int(c)])
    return [n for n in out if n > 0]


def msg_adj_kb(msgs, item):
    """('adj' | 'kb' | None) for a Bombay item, from the court messages ("SR. NO. 6,22,42 ARE ADJ.", "KB 9, 10",
    "Kept back matters Sr. Nos. 901, 5 will be taken up at 2.30 p.m.", "Sr No 23 is not adjourned")."""
    adj, un, kb = set(), set(), set()
    for m in msgs:
        t = m[1] if isinstance(m, (list, tuple)) else str(m)
        if re.search(r'discharg', t, re.I):
            continue
        for seg in re.split(r';|\.\s+(?=(?:sr|item|serial|matter)s?\b)|,\s*(?=sr\b)', t, flags=re.I):
            k = re.search(r'\bK\.?\s?B\.?(?=\W|$)|kept[\s-]*back', seg, re.I)
            pre, post = (seg[:k.start()], seg[k.start():]) if k else (seg, '')
            if re.search(r'\bnot\s+(?:be\s+)?adj', pre, re.I):
                un.update(msg_nums(pre))
            elif re.search(r'\badj(?:\b|\.|ourn)', pre, re.I):
                adj.update(msg_nums(pre))
            if post and not re.search(r'\bnot\b', post, re.I):
                kb.update(msg_nums(post))
    return 'adj' if item in adj and item not in un else 'kb' if item in kb else None


def surname(j):
    w = [x for x in re.sub(r"HON.?BLE|\b(SHRI|SMT|MRS?|MS|DR|JUSTICE|J)\b\.?", ' ', str(j or '').upper()).replace('.', ' ').split() if len(x) > 2]
    return w[-1] if w else ''


def load_json(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except Exception:
        return None


def dhc_rows(day):
    try:
        with open(f'data/{day}/dhc.jsonl') as fh:
            lines = [l for l in fh if l.strip()]
        return json.loads(lines[-1]).get('rows') or []
    except Exception:
        return []


def gap_alert(where, item, gap, cur_s, m):
    near = max(1, min(30, int(m.get('near') or 10)))
    who = m.get('n') or ''
    if gap == 0:
        return ('now', where + ': your item ' + item + ' is ON NOW', (who + '\n' if who else '') + 'Go to court now.')
    if 0 < gap <= CLOSE:
        return ('close', where + ': ' + str(gap) + ' to go to item ' + item, (who + '\n' if who else '') + 'Board at item ' + cur_s + '. Very close.')
    if 0 < gap <= near:
        return ('near', where + ': ' + str(gap) + ' to go to item ' + item, (who + '\n' if who else '') + 'Board at item ' + cur_s + '.')
    return None


def judge_khc(m, today, boards):
    """Karnataka: a court hall goes through its cause lists (List No. 1, 2, ...) one after another; the matter
    carries its list number (l, 1 if not given) and its serial number on that list (i)."""
    b = m.get('b') if m.get('b') in KHC_BENCH else 'B'
    d = boards.get('khc-' + b)
    me, lst = num(m.get('i')), num(m.get('l')) or 1
    room = str(m.get('r') or '').upper()
    if not d or d.get('date') != today or not me or not room:
        return None
    ct = (d.get('courts') or {}).get(room)
    if not ct or ct.get('state') != 'sit' or not ct.get('seq'):
        return None
    last = ct['seq'][-1]
    if last[1] != lst:
        return None
    pos = run_pos([x[2] for x in ct['seq'] if x[1] == lst])
    if last[2] == me:
        pos = me
    where = 'Karnataka HC · ' + KHC_BENCH[b] + ' · Hall ' + room + ('' if lst == 1 else ' · List ' + str(lst))
    return gap_alert(where, str(me), me - (pos or last[2]), str(pos or last[2]), m)


def judge_sc(m, today, boards):
    d = boards.get('sc')
    me, room = num(m.get('i')), str(m.get('r') or '').upper().replace('COURT', '').strip()
    if not d or d.get('date') != today or not me or not room:
        return None
    ct = (d.get('courts') or {}).get(room)
    if not ct or not ct.get('seq') or re.search(r'NOT IN SESSION', ct.get('state') or '', re.I):
        return None
    where = 'Supreme Court · ' + ('' if room.startswith('RC') else 'Court ') + room
    last = ct['seq'][-1]
    cur, st = num(last[1]), str(last[2] or '').upper()
    if cur == me and re.search(r'PASS', st) and not re.search(r'HEAR', st):
        return ('kept', where + ': item ' + str(me) + ' passed over', 'It may be called again later. Stay close.')
    pos = run_pos([n for n in (num(x[1]) for x in ct['seq'] if not re.search(r'MENTION', str(x[2]), re.I)) if n])
    if cur == me:
        pos = me
    if pos is None:
        return None
    return gap_alert(where, str(me), me - pos, str(pos), m)


def judge(m, today, boards):
    """(level, title, body) for one matter, or None."""
    c, item = m.get('c'), str(m.get('i') or '').strip().upper()
    if c == 'khc':
        return judge_khc(m, today, boards)
    if c == 'sc':
        return judge_sc(m, today, boards)
    me = grp(c, item)
    if not me:
        return None
    if c == 'bhc':
        b = m.get('b') if m.get('b') in BENCH else 'B'
        d = boards.get('bhc-' + b)
        if not d or d.get('date') != today:
            return None
        courts = d.get('courts') or {}
        room = str(m.get('r') or '').upper()
        ct = next((v for k, v in courts.items() if k.upper() == room), None) if room else None
        if ct is None and m.get('j'):
            sn = surname(m['j'])
            hits = [(k, v) for k, v in courts.items() if sn and sn in str(v.get('coram', '')).upper()]
            if len(hits) == 1:
                room, ct = hits[0][0], hits[0][1]
        if not ct or not ct.get('seq'):
            return None
        where = ('' if b == 'B' else BENCH[b] + ' · ') + 'Court ' + room
        cur_s = str(ct['seq'][-1][1])
        said = msg_adj_kb(ct.get('msgs') or [], me[1])
        if said == 'adj':
            return None  # adjourned by a court message: no "near" alerts for it
        if said == 'kb' or any(str(k).strip() == item for k in (ct['kbNow'] if 'kbNow' in ct else ct.get('kb')) or []):
            return ('kept', where + ': item ' + item + ' kept back', ct.get('coram', ''))
    else:
        rows = boards.get('dhc') or []
        room = str(m.get('r') or '').upper()
        r = next((x for x in rows if str(x.get('cr', '')).upper() == room), None)
        if not r:
            return None
        where = 'Delhi HC · Court ' + room
        cur_s = str(r.get('item') or '')
        # the court's own record of the day (progress/dhc.json): an item already heard gets no alert, and an
        # item passed over is said once (it is usually called again after lunch or once the supp list ends)
        pg = boards.get('dhc-prog') or {}
        ct = (pg.get('courts') or {}).get(str(r.get('cr', ''))) if pg.get('date') == today else None
        mine = [x for x in (ct or {}).get('seq') or [] if str(x[1]).upper().replace(' ', '') == item.replace(' ', '')]
        if mine and cur_s.upper().replace(' ', '') != item.replace(' ', ''):
            if mine[-1][2] == 'P':
                return ('kept', where + ': item ' + item + ' passed over', 'It may be called again later. Stay close.')
            return None
    cur = grp(c, cur_s)
    if not cur or cur[0] != me[0]:
        return None
    pos = cur[1]
    if c == 'bhc':
        rp = reg_pos(ct['seq'], me[0])
        if rp is not None and rp > pos and cur[1] != me[1]:
            pos, cur_s = rp, str(rp)  # an earlier item called again: count from where the list has reached
    return gap_alert(where, item, me[1] - pos, cur_s, m)


def main():
    raw = os.environ.get('BW_PUSH_KEY', '').strip()
    if not raw:
        print('alerts: no BW_PUSH_KEY, skipped')
        return
    from cryptography.hazmat.primitives.asymmetric import ec
    from pywebpush import webpush, WebPushException
    from py_vapid import Vapid02
    key = ec.derive_private_key(int.from_bytes(b64d(raw), 'big'), ec.SECP256R1())
    vapid = Vapid02(private_key=key)
    now = datetime.now(IST)
    today, day = now.strftime('%Y-%m-%d'), now.strftime('%Y/%m/%d')
    os.makedirs('alerts', exist_ok=True)
    st = load_json('alerts/state.json') or {}
    if st.get('date') != today:
        st = {'date': today, 'sent': {}, 'dead': {}}
    subs = [s for s in read_mailbox(key) if s.get('d') == today and isinstance(s.get('push'), dict) and s.get('m')]
    boards = {'dhc': dhc_rows(day), 'dhc-prog': load_json('progress/dhc.json')}
    for b in BENCH:
        boards['bhc-' + b] = load_json(f'progress/bhc-{b}.json')
    for b in KHC_BENCH:
        boards['khc-' + b] = load_json(f'progress/khc-{b}.json')
    boards['sc'] = load_json('progress/sc.json')
    sent = 0
    for s in subs:
        sid = hashlib.sha256(s['id'].encode()).hexdigest()[:16]
        if st['dead'].get(sid):
            continue
        for m in (s.get('m') or [])[:40]:
            if not isinstance(m, dict):
                continue
            m = dict(m, near=s.get('near'))
            res = judge(m, today, boards)
            if not res:
                continue
            level, title, body = res
            mk = hashlib.sha256((s['id'] + '|' + json.dumps([m.get('c'), m.get('b'), m.get('r'), m.get('i'), m.get('j')] + ([m.get('l')] if m.get('l') else []))).encode()).hexdigest()[:16]
            have = st['sent'].get(mk, {})
            if level == 'kept':
                if have.get('kept'):
                    continue
            elif RANK[level] <= have.get('rank', 0):
                continue
            payload = json.dumps({'title': title, 'body': body, 'tag': mk, 'url': APP, 'level': level})
            try:
                webpush(subscription_info=s['push'], data=payload, vapid_private_key=vapid,
                        vapid_claims={'sub': 'https://board-watch.github.io'}, ttl=900,
                        headers={'Urgency': 'high' if level in ('now', 'close') else 'normal'}, timeout=20)
                sent += 1
            except WebPushException as e:
                code = getattr(e.response, 'status_code', None)
                if code in (404, 410):
                    st['dead'][sid] = 1
                    break
                print('alerts: push failed', code, file=sys.stderr)
                continue
            except Exception as e:
                print('alerts: push error', type(e).__name__, file=sys.stderr)
                continue
            if level == 'kept':
                have['kept'] = 1
            else:
                have['rank'] = RANK[level]
            st['sent'][mk] = have
    with open('alerts/state.json', 'w') as fh:
        json.dump(st, fh, separators=(',', ':'))
    print(f'alerts: {len(subs)} subscribers, {sent} sent')


if __name__ == '__main__':
    main()
