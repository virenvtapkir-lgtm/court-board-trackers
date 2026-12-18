(()=>{const pad=n=>String(n).padStart(2,'0');const isoDate=d=>d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate());const TODAY=isoDate(new Date());const clean=s=>String(s||'').replace(/\s+/g,' ').trim();const esc=s=>String(s==null?'':s);const S={schedule:{end:'16:30'}};const T={};const hm=s=>{const m=String(s||'').match(/(\d{1,2}):(\d{2})/);return m?+m[1]*60+ +m[2]:null};const minOfDay=d=>d.getHours()*60+d.getMinutes();const minOfMs=ms=>minOfDay(new Date(ms));const fmtClock=m=>String(m);const beep=()=>{};const saveState=()=>{};
  /* ---------- next date and orders ----------
   * Delhi's Case Status needs a CAPTCHA, which only the user may answer: the tracker never reads or fills it.
   * When followed cases are due a check, the panel shows the court's code with one box; one answer checks
   * every due case in turn. With no CAPTCHA at all, the tracker also (a) watches the court's "Latest Judgment"
   * list (about the last month) for a judgment in a followed case, and (b) shows the next listing found in the
   * next day's cause lists by the end-of-day summary (S.eod.tmr), when there is one. */
  const FU_EVERY = 3 * 36e5, FU_DAYS = 21, FU_KEEP = 7, FU_JUDG = 60 * 6e4;
  S.follow = S.follow || {};
  const fuIso = s => { const m = String(s || '').match(/(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})/); return m ? m[3] + '-' + pad(+m[2]) + '-' + pad(+m[1]) : null; };
  const MON = { JAN: 1, FEB: 2, MAR: 3, APR: 4, MAY: 5, JUN: 6, JUL: 7, AUG: 8, SEP: 9, OCT: 10, NOV: 11, DEC: 12 };
  const fuIsoText = s => { const m = String(s || '').match(/(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})/); return m && MON[m[2].toUpperCase()] ? m[3] + '-' + pad(MON[m[2].toUpperCase()]) + '-' + pad(+m[1]) : fuIso(s); };
  const fuDmy = s => s ? s.slice(8, 10) + '-' + s.slice(5, 7) + '-' + s.slice(0, 4) : '';
  const fuDays = (a, b) => Math.round((new Date(b + 'T12:00:00') - new Date(a + 'T12:00:00')) / 864e5);
  const fuCk = s => String(s || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  // "W.P.(C) 11593/2025", "W.P.(C)-11593/2025", "BAIL APPLN. 3730 of 2026"
  function fuParseCase(s) {
    const m = clean(s).toUpperCase().replace(/\s+OF\s+(?=\d{4})/, '/').match(/^(.*?)[\s\-]*0*(\d{1,7})\s*\/\s*(\d{4})$/);
    if (!m || !m[1]) return null;
    const type = clean(m[1]).replace(/\s*-$/, '');
    return { type, no: +m[2], year: m[3], text: type + ' ' + m[2] + '/' + m[3], key: fuCk(type) + '/' + m[2] + '/' + m[3] };
  }
  T.fu = { cap: null };
  async function fuPage() {
    const r = await fetch('/app/get-case-type-status', { cache: 'no-store', credentials: 'same-origin' });
    if (!r.ok) throw new Error('case status page HTTP ' + r.status);
    const t = await r.text(), d = new DOMParser().parseFromString(t, 'text/html');
    const tok = (d.querySelector('meta[name="csrf-token"]') || {}).content || (t.match(/"_token"\s*:\s*"([^"]+)"/) || [])[1] || (d.querySelector('input[name="_token"]') || {}).value;
    const types = [...d.querySelectorAll('#case_type option')].map(o => o.value).filter(Boolean);
    const code = clean((d.getElementById('captcha-code') || {}).textContent);
    if (!tok || !types.length) throw new Error('the Case Status search was not found on the court site');
    T.fu.page = { tok, types, at: Date.now() };
    return { tok, types, code };
  }
  // the code the court shows, for the user to read and type (the tracker does not answer it)
  async function fuNewCaptcha() {
    const p = await fuPage();
    T.fu.cap = { code: p.code, at: Date.now() };
    if (!p.code) {
      const r = await fetch('/app/generate-captcha', { cache: 'no-store', credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' } });
      T.fu.cap.code = clean(((await r.json()) || {}).captcha_code);
    }
    return T.fu.cap;
  }
  async function fuValidate(answer) {
    const p = T.fu.page || await fuPage(); // the page that showed the code: a new page load would change it
    const fd = new URLSearchParams({ _token: p.tok, captchaInput: clean(answer) });
    const r = await fetch('/app/validateCaptcha', { method: 'POST', body: fd, credentials: 'same-origin', cache: 'no-store', headers: { 'X-CSRF-TOKEN': p.tok, 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' } });
    if (!r.ok) throw new Error('code check HTTP ' + r.status);
    const js = await r.json();
    return !!(js && js.success);
  }
  const fuText = h => clean(new DOMParser().parseFromString('<div>' + String(h || '').replace(/<br\s*\/?>/gi, ' \n ') + '</div>', 'text/html').body.textContent);
  // a Case Status row: ctype "W.P.(C) - 11593 / 2025 [STATUS]" + links to the case's orders and judgments,
  // orderdate "NEXT DATE: NA <br> Last Date: 17/12/2026 <br> COURT NO: NA" (or "Reserved Date"), h_d_dt, old_h_dt, courtno
  function fuParseRow(row) {
    const all = ['ctype', 'orderdate'].map(k => typeof row[k] === 'string' ? row[k] : '').join(' \n ');
    const txt = fuText(all), links = [...new DOMParser().parseFromString(all.replace(/href=([^\s'">]+)/g, 'href="$1"'), 'text/html').querySelectorAll('a[href]')].map(a => ({ label: clean(a.textContent).replace(/forJ/, 'for J'), href: new URL(a.getAttribute('href').trim(), location.origin).href }));
    const dt = re => { const m = txt.match(re); return m ? fuIso(m[1]) : null; };
    const next = fuIso(row.h_d_dt) || dt(/NEXT\s*DATE\s*:?\s*([0-9]{1,2}[-/.][0-9]{1,2}[-/.][0-9]{4})/i);
    const last = fuIso(row.old_h_dt) || dt(/(?:LAST|RESERVED)\s*DATE\s*:?\s*([0-9]{1,2}[-/.][0-9]{1,2}[-/.][0-9]{4})/i);
    const court = (txt.match(/COURT\s*NO\.?\s*:?\s*([0-9A-Z\-]+)/i) || [])[1];
    const st = txt.match(/\[\s*([A-Z ]{3,30})\s*\]/);
    const ord = links.find(l => /status-details/.test(l.href)), jdg = links.find(l => /status-judgment/.test(l.href));
    return { next, last, reserved: /RESERVED\s*DATE/i.test(txt), court: court && court !== 'NA' ? court : '', status: st ? clean(st[1]) : '', ordUrl: ord ? ord.href : '', jdgUrl: jdg ? jdg.href : '', at: Date.now() };
  }
  // the case's orders page (its link comes with a Case Status result) lists every order and judgment, no code needed
  async function fuOrders(f) {
    if (!f.ordUrl) return null;
    const r = await fetch(f.ordUrl + (f.ordUrl.indexOf('?') < 0 ? '?' : '&') + 'draw=1&start=0&length=-1', { cache: 'no-store', credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' } });
    if (!r.ok) throw new Error('orders page HTTP ' + r.status);
    const js = await r.json();
    const list = ((js && js.data) || []).map(x => {
      const a = new DOMParser().parseFromString(String(x.case_no_order_link || ''), 'text/html').querySelector('a[href]');
      return { date: fuIso(x.orddate) || fuIso((x.order_date || {}).display), href: a ? a.href : '', judgment: /J/.test(x.order_judgement_status || '') };
    }).filter(o => o.date).sort((a, b) => b.date.localeCompare(a.date));
    f.orders = list; f.ordAt = Date.now();
    return list;
  }
  function fuOrderNews(f) {
    const o = (f.orders || []).find(x => x.date >= f.heard && (f.reached || !f.auto || x.date > f.heard));
    f.told = f.told || {};
    if (o && f.told.order !== o.date) { f.told.order = o.date; fuNotify(f, (o.judgment ? 'Judgment' : 'Order') + ' of ' + fuDmy(o.date) + ' uploaded: ' + f.caseNo, f.parties || ''); }
    return o;
  }
  // one Case Status search; call only after the user's answer to the code has been accepted
  async function fuSearch(c) {
    const p = T.fu.page;
    const type = p.types.find(t => fuCk(t) === fuCk(c.type));
    if (!type) throw new Error('case type ' + c.type + ' is not in the Delhi case status list');
    const q = new URLSearchParams({ draw: '1', start: '0', length: '50', case_type: type, case_number: String(c.no), case_year: c.year });
    const r = await fetch('/app/get-case-type-status?' + q, { cache: 'no-store', credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' } });
    if (!r.ok) throw new Error('case status HTTP ' + r.status);
    const js = await r.json(), rows = (js && js.data) || [];
    const row = rows.find(x => { const t = fuText(Object.values(x).join(' ')); return fuCk(t).indexOf(fuCk(type) + c.no + c.year) >= 0 || new RegExp('(^|\\D)' + c.no + '\\s*/\\s*' + c.year + '(\\D|$)').test(t); }) || rows[0];
    if (!row) return null;
    return fuParseRow(row);
  }
  function followCase(caseNo, extra) {
    const c = fuParseCase(caseNo); if (!c) return null;
    if (!S.follow[c.key]) S.follow[c.key] = Object.assign({ caseNo: c.text, key: c.key, heard: TODAY, added: Date.now(), checked: 0 }, extra || {});
    else if (extra && extra.heard && extra.heard > S.follow[c.key].heard) Object.assign(S.follow[c.key], { checked: 0, done: false, told: {}, reached: 0, discharged: false, err: '', judg: null }, extra);
    saveState();
    return S.follow[c.key];
  }
  function fuFromCards(cards) {
    let ch = false;
    cards.forEach(o => {
      const c = o.mine && fuParseCase(o.mine.c); if (!c) return;
      if (!S.follow[c.key] || S.follow[c.key].heard < TODAY) { followCase(o.mine.c, { heard: TODAY, auto: true, item: o.key || o.item, coram: o.coram || o.judge, parties: clean(o.mine.p + (o.mine.r ? ' v ' + o.mine.r : '')) }); ch = true; }
      const f = S.follow[c.key]; if (f.heard !== TODAY) return;
      if (o.coram && f.coram !== o.coram) { f.coram = o.coram; ch = true; }
      if (['now', 'done', 'passed'].includes(o.level) && !f.reached) { f.reached = Date.now(); ch = true; }
      if (o.level === 'discharged' && !f.discharged) { f.discharged = true; ch = true; }
    });
    if (ch) saveState();
  }
  const fuEnd = () => (hm(S.schedule.end) || 990) - 15;
  function fuDue(f) {
    if (f.done || f.busy) return false;
    if (Date.now() - (f.checked || 0) < FU_EVERY) return false;
    return f.heard < TODAY || !f.auto || minOfDay(new Date()) >= fuEnd();
  }
  const fuDueList = () => Object.keys(S.follow).filter(k => fuDue(S.follow[k]));
  function fuNotify(f, title, body) {
    T.fu.log = (T.fu.log || []).concat({ at: Date.now(), msg: title }).slice(-20);
    beep(2);
    if ('Notification' in window && Notification.permission === 'granted') { try { new Notification(title, { body: body || '', tag: 'fu-' + f.key }); } catch (e) { /* ignore */ } }
  }
  function fuApply(f, r) {
    f.told = f.told || {};
    if (!f.auto && !f.based) { if (r.last && r.last <= TODAY) f.heard = r.last; f.based = 1; f.told.next = r.next && r.next > f.heard ? r.next : ''; }
    f.res = r; f.err = ''; f.checked = Date.now(); if (r.ordUrl) f.ordUrl = r.ordUrl;
    const nextSet = r.next && r.next > f.heard;
    if (nextSet && f.told.next !== r.next) { fuNotify(f, 'Next date ' + fuDmy(r.next) + ': ' + f.caseNo, (f.parties || '') + (r.court ? ' · Court ' + r.court : '')); f.told.next = r.next; }
    if ((nextSet || /DISPOS|DECIDED/i.test(r.status)) && (!f.reached || f.discharged || f.judg || fuOrderNews(f) || fuDays(f.heard, TODAY) >= 7)) f.done = Date.now();
  }
  // check the due cases (or the ones given) with the user's answer to the code
  async function fuCheckWith(answer, keys) {
    keys = (keys && keys.length ? keys : fuDueList().length ? fuDueList() : Object.keys(S.follow).filter(k => !S.follow[k].done)).filter(k => S.follow[k]);
    if (T.fu.busy) return false;
    T.fu.busy = true; T.fu.msg = 'Checking…'; renderFollow();
    try {
      if (!await fuValidate(answer)) { T.fu.msg = 'The court did not accept that code. Here is a new one.'; await fuNewCaptcha(); return false; }
      let n = 0;
      for (const k of keys) {
        const f = S.follow[k]; f.busy = true; renderFollow();
        try {
          const r = await fuSearch(fuParseCase(f.caseNo));
          if (r) { if (r.ordUrl) { f.ordUrl = r.ordUrl; try { await fuOrders(f); f.told = f.told || {}; if (!f.auto && !f.based) f.told.order = ((f.orders || [])[0] || {}).date || ''; } catch (e) { /* orders later */ } } fuApply(f, r); fuOrderNews(f); n++; } else { f.err = 'not found in Case Status'; f.checked = Date.now(); }
        } catch (e) { f.err = e.message || String(e); f.checked = Date.now(); }
        f.busy = false; saveState();
      }
      T.fu.msg = n === keys.length ? '' : n ? 'Checked ' + n + ' of ' + keys.length + '. The court may want the code again for the rest.' : 'The court gave no results. It may want a new code for each search.';
      T.fu.cap = null; T.fu.asked = 0;
      return true;
    } catch (e) { T.fu.msg = e.message || String(e); return false; }
    finally { T.fu.busy = false; T.fu.only = null; saveState(); renderFollow(); }
  }
  // judgments need no code: the court's Latest Judgment list
  async function fuJudgments(force) {
    const open = Object.values(S.follow).filter(f => !f.judg && fuDays(f.heard, TODAY) <= FU_DAYS);
    if (!open.length || T.fu.jBusy || (!force && Date.now() - (T.fu.jAt || 0) < FU_JUDG)) return;
    T.fu.jBusy = true;
    try {
      const r = await fetch('/web/judgement/fetch-data', { cache: 'no-store', credentials: 'same-origin' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const d = new DOMParser().parseFromString(await r.text(), 'text/html');
      [...d.querySelectorAll('table tr')].forEach(tr => {
        const td = [...tr.querySelectorAll('td')]; if (td.length < 3) return;
        const c = fuParseCase(td[1].textContent), date = fuIsoText(td[2].textContent), a = tr.querySelector('a[href]');
        const f = c && S.follow[c.key];
        if (!f || f.judg || !date || date < f.heard) return;
        f.judg = { date, href: a ? a.href : '' };
        fuNotify(f, 'Judgment of ' + fuDmy(date) + ' uploaded: ' + f.caseNo, f.parties || '');
        if (f.res && f.res.next && f.res.next > f.heard) f.done = f.done || Date.now();
      });
      T.fu.jAt = Date.now(); saveState(); renderFollow();
    } catch (e) { T.fu.jAt = Date.now() - FU_JUDG + 10 * 6e4; }
    finally { T.fu.jBusy = false; }
  }
  function fuTick() {
    Object.keys(S.follow).forEach(k => { const f = S.follow[k]; if (fuDays(f.heard, TODAY) > FU_DAYS) f.done = f.done || Date.now(); if (f.done && fuDays(f.heard, TODAY) > FU_KEEP && Date.now() - f.done > 2 * 864e5) delete S.follow[k]; });
    fuJudgments();
    // orders pages need no code: each followed case with a known link, every 30 minutes, one per round
    if (!T.fu.oBusy) {
      const f = Object.values(S.follow).find(f => !f.done && f.ordUrl && Date.now() - (f.ordAt || 0) > 30 * 6e4 && (f.heard < TODAY || f.reached || minOfDay(new Date()) >= fuEnd()));
      if (f) { T.fu.oBusy = true; fuOrders(f).then(() => { fuOrderNews(f); if (f.res && f.res.next > f.heard && fuOrderNews(f)) f.done = f.done || Date.now(); saveState(); renderFollow(); }, () => { f.ordAt = Date.now(); }).finally(() => { T.fu.oBusy = false; }); }
    }
    const due = fuDueList();
    if (due.length && !T.fu.asked) {
      T.fu.asked = Date.now();
      const f = S.follow[due[0]];
      fuNotify(f, 'Delhi HC: type the court\'s code to check next dates', due.length + ' case' + (due.length === 1 ? '' : 's') + ' due a check');
      fuNewCaptcha().then(renderFollow, () => {});
    }
  }
  const fuNextList = f => { const t = S.eod && S.eod.tmr; const h = t && t.hits && typeof caseKey === 'function' ? (t.hits[caseKey(f.caseNo)] || []).filter(x => x.date > f.heard) : []; return h[0] || null; };
  function fuResHtml(f) {
    const r = f.res, nl = fuNextList(f);
    const nextSet = r && r.next && r.next > f.heard;
    return '<div class="fuline"><b>Next date:</b> ' + (nextSet ? '<b class="fuok">' + fuDmy(r.next) + '</b>' + (r.court ? ', Court ' + esc(r.court) : '') : nl ? '<b class="fuok">' + fuDmy(nl.date) + '</b> <small>(in the next cause list' + (nl.court ? ', Court ' + esc(nl.court) : '') + (nl.sr ? ', item ' + esc(nl.sr) : '') + ')</small>' : r ? (r.next ? fuDmy(r.next) + ' <small>(not updated yet)</small>' : 'not given') : 'not checked yet') + (r && r.status ? ' · ' + esc(r.status) : '') + '</div>' +
      (f.judg ? '<div class="fuline"><b>Judgment of ' + fuDmy(f.judg.date) + ':</b> ' + (f.judg.href ? '<a class="fuord" target="_blank" rel="noopener" href="' + esc(f.judg.href) + '">Open PDF</a>' : 'uploaded') + '</div>' : '') +
      (f.orders ? (o => '<div class="fuline"><b>Order of ' + fuDmy(f.heard) + ':</b> ' + (o ? '<a class="fuord" target="_blank" rel="noopener" href="' + esc(o.href) + '">' + (o.judgment ? 'Judgment' : 'Order') + ' of ' + fuDmy(o.date) + ' (PDF)</a>' : f.reached || !f.auto ? 'not uploaded yet' : 'none expected unless the matter was taken up') +
        (!o && f.orders[0] ? ' · latest: <a class="fuord" target="_blank" rel="noopener" href="' + esc(f.orders[0].href) + '">' + fuDmy(f.orders[0].date) + ' (PDF)</a>' : '') + (f.ordUrl ? ' · <a target="_blank" rel="noopener" href="' + esc(f.ordUrl) + '">all orders</a>' : '') + '</div>')(f.orders.find(x => x.date >= f.heard)) : '') +
      (r && r.reserved ? '<div class="fuline">Judgment reserved' + (r.last ? ' on ' + fuDmy(r.last) : '') + '</div>' : '') +
      (f.err ? '<div class="fuerr">Last check: ' + esc(f.err) + '</div>' : '') +
      '<div class="fusm">' + (f.checked ? 'Case Status checked ' + fmtClock(minOfMs(f.checked)) + (fuDays(isoDate(new Date(f.checked)), TODAY) ? ' on ' + fuDmy(isoDate(new Date(f.checked))) : '') : f.auto && f.heard === TODAY ? 'Due a check from the end of court hours' : 'Not checked yet') + (f.done ? ' · done' : '') + '</div>';
  }
  function renderFollow() {
    const el = document.getElementById('bt-fulist'); if (!el) return;
    const ks = Object.keys(S.follow).sort((a, b) => (S.follow[b].heard || '').localeCompare(S.follow[a].heard || '') || (S.follow[a].done ? 1 : 0) - (S.follow[b].done ? 1 : 0));
    const sum = document.getElementById('bt-fusum'); if (sum) sum.textContent = 'Next dates and orders' + (ks.length ? ' · ' + ks.length + ' case' + (ks.length === 1 ? '' : 's') : '');
    const due = fuDueList(), cap = T.fu.cap;
    const capHtml = cap || due.length ? '<div class="fucap"><b>' + (due.length ? due.length + ' case' + (due.length === 1 ? ' is' : 's are') + ' due a check.' : 'Check your cases.') + '</b> Delhi\'s Case Status needs the court\'s code: type it below.' +
      '<div class="furow">' + (cap && cap.code ? '<span class="fucode">' + esc(cap.code) + '</span>' : '<button data-fcap="1">Show the code</button>') + '<input id="bt-fucap" inputmode="numeric" autocomplete="off" placeholder="Code"><button data-fgo="1"' + (T.fu.busy ? ' disabled' : '') + '>Check</button>' + (cap ? '<button data-fcap="1" title="New code">↻</button>' : '') + '</div></div>' : '';
    el.innerHTML = (T.fu.msg ? '<div class="fuerr">' + esc(T.fu.msg) + '</div>' : '') + capHtml + ks.map(k => {
      const f = S.follow[k];
      return '<div class="fuc' + (f.done ? ' done' : '') + '"><div class="fuh"><b>' + esc(f.caseNo) + '</b>' + (f.parties ? ' · ' + esc(f.parties) : '') +
        '<span class="fubt"><button data-fone="' + esc(k) + '"' + (f.busy ? ' disabled' : '') + '>Check now</button><button data-fdel="' + esc(k) + '">Stop following</button></span></div>' +
        '<div class="fusm">' + (f.auto ? 'Listed ' + fuDmy(f.heard) + (f.item ? ', item ' + esc(f.item) : '') + (f.coram ? ' before ' + esc(f.coram) : '') + (f.discharged ? ' · board discharged' : f.reached ? ' · reached on the board' : '') : 'Followed from ' + fuDmy(f.heard)) + '</div>' + fuResHtml(f) + '</div>';
    }).join('') + (!ks.length ? '<div class="fusm">Your tracked matters are added here once their case number is read from the cause list. You can also follow any case above.</div>' : '');
  }
  function mountFollow() {
    const el = document.getElementById('bt-fu'); if (!el) return;
    el.innerHTML = '<details class="fu"' + (S.fuClosed ? '' : ' open') + '><summary id="bt-fusum">Next dates and orders</summary>' +
      '<p class="fusm">Your matters are followed after the hearing. Delhi\'s Case Status needs the court\'s code: when cases are due a check, type it once and all of them are checked. After the first check, new orders and judgments are found on their own, with no code.</p>' +
      '<div class="furow"><input id="bt-fuin" placeholder="Follow a case: W.P.(C) 11593/2025"><button id="bt-fuadd">Follow</button></div><div id="bt-fulist"></div></details>';
    el.querySelector('details').addEventListener('toggle', e => { S.fuClosed = !e.target.open; saveState(); });
    const add = () => { const v = document.getElementById('bt-fuin').value, f = followCase(v); if (!f) { T.fu.msg = 'Type a case number like W.P.(C) 11593/2025.'; } else { document.getElementById('bt-fuin').value = ''; T.fu.msg = ''; fuJudgments(true); fuNewCaptcha().then(renderFollow, () => {}); } renderFollow(); };
    document.getElementById('bt-fuadd').onclick = add;
    document.getElementById('bt-fuin').addEventListener('keydown', e => { if (e.key === 'Enter') add(); });
    const go = keys => { const v = (document.getElementById('bt-fucap') || {}).value || ''; if (!clean(v)) { T.fu.msg = 'Type the code first.'; renderFollow(); return; } fuCheckWith(v, keys); };
    el.addEventListener('keydown', e => { if (e.target.id === 'bt-fucap' && e.key === 'Enter') go(T.fu.only); });
    el.addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.fcap) fuNewCaptcha().then(renderFollow, er => { T.fu.msg = er.message; renderFollow(); });
      else if (b.dataset.fgo) go(T.fu.only);
      else if (b.dataset.fone) { T.fu.only = [b.dataset.fone]; T.fu.msg = 'Type the code to check ' + S.follow[b.dataset.fone].caseNo + '.'; fuNewCaptcha().then(renderFollow, () => {}); renderFollow(); }
      else if (b.dataset.fdel) { delete S.follow[b.dataset.fdel]; saveState(); renderFollow(); }
    });
    renderFollow();
  }
  const followStatus = () => Object.values(S.follow).map(f => ({
    caseNo: f.caseNo, listedOn: f.heard, item: f.item || null, coram: f.coram || null, reached: !!f.reached, discharged: !!f.discharged,
    nextDate: (f.res && f.res.next) || (fuNextList(f) || {}).date || null, nextDateFrom: f.res && f.res.next > f.heard ? 'case status' : fuNextList(f) ? 'next cause list' : null, court: (f.res && f.res.court) || null, caseStatus: (f.res && f.res.status) || null,
    judgment: f.judg ? { date: f.judg.date, pdf: f.judg.href } : null, orders: (f.orders || []).slice(0, 5).map(o => ({ date: o.date, pdf: o.href, judgment: o.judgment })), checked: f.checked ? new Date(f.checked).toISOString() : null, dueACheck: fuDue(f), error: f.err || null, done: !!f.done
  }));

window.__fuTest={fuPage,fuParseCase,fuJudgments,followCase,S,T,followStatus,fuParseRow,fuSearch,fuOrders,fuOrderNews,fuApply,fuTick};})();