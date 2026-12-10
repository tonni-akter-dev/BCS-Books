#!/usr/bin/env python3
"""বিসিএস বইয়ের স্বয়ংক্রিয় ধারা। দুটি কমান্ড:

  python3 pipeline/bcs.py next     -> পরের কাজ ঠিক করে pipeline/work/brief.md লেখে, কী লিখতে হবে ছাপে
  python3 pipeline/bcs.py finish   -> লেখা ফাইল যাচাই করে, বইয়ের data/*.js বানায়, অবস্থা হালনাগাদ করে,
                                     GitHub-এ commit/push করে, কোন ফাইল প্রকাশ করতে হবে ছাপে

অন্য কমান্ড: status (এক লাইনের অবস্থা)
"""
import json, os, re, sys, glob, hashlib, random, subprocess, html as H
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(ROOT, 'pipeline')
WORK = os.path.join(P, 'work')
STATE = os.path.join(P, 'state.json')
MCQ_T, WR_T = 150, 10
MCQ_BATCH, WR_BATCH = 50, 5          # এক রানে সর্বোচ্চ কত
BN = str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯')
bn = lambda n: str(n).translate(BN)
STEPN = {1: 'বই পড়া ও উৎস নোট', 2: 'বিস্তারিত পাঠ', 3: 'MCQ', 4: 'লিখিত প্রশ্নোত্তর'}

# বিষয় অনুযায়ী কোন OCR বই খোঁজা হবে (ocr/ ফোল্ডারের পথের অংশ)
SRC = {
 'bn-gr': ['Bangla-Byakaran'],
 'bn-lit': ['C0910_Bangla-Sahitya', 'C0910_Bangla-Sahapath', 'C1112_Bangla-Sahityapath', 'C1112_Bangla-Sahapath'],
 'en-gr': ['C0910_English-Grammar', 'C0910_English-For-Today'],
 'en-lit': ['C1112_English-For-Today', 'C0910_English-For-Today'],
 'bd': ['C0910_BGS', 'C0910_History', 'C0910_Civics', 'C0910_Economics', 'C0910_Geography', 'C06_BGS', 'C07_BGS', 'C08_BGS'],
 'intl': ['C0910_BGS', 'C0910_History', 'C0910_Civics', 'C0910_Geography', 'C08_BGS', 'C07_BGS'],
 'geo': ['C0910_Geography', 'C0910_BGS', 'C0910_Science', 'C08_BGS', 'C07_BGS'],
 'sci': ['C0910_Science', 'C0910_Physics', 'C0910_Chemistry', 'C0910_Biology', 'C06_Science', 'C07_Science', 'C08_Science'],
 'ict': ['C0910_ICT', 'C1112_ICT'],
 'math': ['C0910_Math', 'C0910_Higher-Math', 'C06_Math', 'C07_Math', 'C08_Math'],
 'mental': ['C06_Math', 'C07_Math', 'C08_Math', 'C0910_Math'],
 'ethics': ['C0910_Religion-Ethics', 'C0910_Civics', 'C0910_BGS'],
}
SUBJ = {'bn-gr': 'বাংলা ব্যাকরণ', 'bn-lit': 'বাংলা সাহিত্য', 'en-gr': 'English Grammar', 'en-lit': 'English Literature',
        'bd': 'বাংলাদেশ বিষয়াবলি', 'intl': 'আন্তর্জাতিক বিষয়াবলি', 'geo': 'ভূগোল, পরিবেশ ও দুর্যোগ', 'sci': 'সাধারণ বিজ্ঞান',
        'ict': 'কম্পিউটার ও তথ্যপ্রযুক্তি', 'math': 'গাণিতিক যুক্তি', 'mental': 'মানসিক দক্ষতা', 'ethics': 'নৈতিকতা, মূল্যবোধ ও সুশাসন'}
LOADER = r"""(function(){window.BCS_PART=window.BCS_PART||{};(window.BCS_PARTS_LIST||[]).forEach(function(n){document.write('<script src="data/'+n+'.js"><\/script>')})})();""" + '\n'
pre = lambda i: re.sub(r'-\d+$', '', i)


def rd(p, d=None):
    try:
        with open(p, encoding='utf-8') as f: return f.read()
    except FileNotFoundError: return d
def wr(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f: f.write(s)
def die(msg):
    print('\n❌ ' + msg); sys.exit(1)

def order():
    rows = [l.split('\t') for l in rd(os.path.join(P, 'order.tsv')).strip().split('\n')[1:]]
    return [dict(n=int(r[0]), id=r[1], mcq=int(r[2]), written=int(r[3]), lesson=r[4] == '1', pyq=int(r[5]), title=r[6]) for r in rows]

def state():
    s = json.loads(rd(STATE, '{}'))
    for t in order():
        s.setdefault(t['id'], {'s1': False, 's2': t['lesson'], 'mcq_base': t['mcq'], 'wr_base': t['written'],
                               'mcq': 0, 'written': 0, 'lesson_src': 'book' if t['lesson'] else None, 'done': False})
    return s
def save_state(s): wr(STATE, json.dumps(s, ensure_ascii=False, indent=1))

def step_of(st):
    if not st['s1']: return 1
    if not st['s2']: return 2
    if st['mcq_base'] + st['mcq'] < MCQ_T: return 3
    if st['wr_base'] + st['written'] < WR_T: return 4
    return 0

def current(s):
    for t in order():
        k = step_of(s[t['id']])
        if k: return t, k
    return None, 0

# ---------------- বিগত প্রশ্ন (বইয়ের pyq.js থেকে, বইয়ের নিয়মেই মেলানো) ----------------
def pyq_for(tid):
    src = rd(os.path.join(P, 'data', 'pyq.js'))
    if not src: return []
    j, _ = json.JSONDecoder().raw_decode(src[src.index('=') + 1:].lstrip())
    O = order(); title = {t['id']: t['title'] for t in O}; ids = set(title)
    kwOf = lambda t: [w for w in re.split(r'\s+', re.sub(r'[(),:;।\-–]', ' ', t)) if len(w) >= 3 and w not in j['stop']]
    out = []
    for si, sb in enumerate(j['subjects']):
        for a in sb['areas']:
            c = [x for x in a['ids'] if x in ids]
            for k in a.get('kw') or []:
                for t in O:
                    if t['id'].startswith(sb['pre']) and t['id'] not in c and k.lower() in t['title'].lower(): c.append(t['id'])
            a['_c'] = c
    for q in j['q']:
        c = j['subjects'][q[0]]['areas'][q[1]]['_c']
        if not c: continue
        best = c[0]
        if len(c) > 1:
            txt = (q[4] + ' ' + q[5]).lower(); bs = 0
            for i in c:
                sc = sum(1 for k in kwOf(title[i]) if k.lower() in txt)
                if sc > bs: bs, best = sc, i
        if best == tid:
            sp = '*' if q[3] in j['special'] else ''
            out.append((q[2], q[3], f"{'★' * q[2] if q[2] >= 2 else ''} {q[4].strip()} → **{q[5].strip()}** ({bn(q[3])}তম{sp})".strip()))
    out.sort(key=lambda x: (-x[0], -x[1]))
    return [x[2] for x in out]

# ---------------- OCR থেকে দরকারি পাতা ----------------
def ocr_pages(tid):
    files = []
    for k in SRC.get(pre(tid), []):
        files += [f for f in glob.glob(os.path.join(ROOT, 'ocr', '**', '*.txt'), recursive=True) if k in f]
    pages = []
    for f in sorted(set(files)):
        t = rd(f, '')
        code = os.path.basename(f)[:-4]
        parts = re.split(r'^===== পাতা (\d+) \(pdf \d+\) =====$', t, flags=re.M)
        for n, body in zip(parts[1::2], parts[2::2]):
            pages.append((code, int(n), body.strip()))
    return pages

def keywords(tid, title, pq):
    stop = {'ও', 'এবং', 'এর', 'থেকে', 'বাংলাদেশ', 'বাংলাদেশের', 'প্রমুখ', 'অন্যান্য', 'and', 'the', 'of'}
    ks = [w for w in re.split(r'[\s,:;()।\-–/]+', title) if len(w) >= 3 and w not in stop]
    for line in pq:
        m = re.search(r'\*\*(.+?)\*\*', line)
        if m:
            for w in re.split(r'[\s,;()]+', m.group(1)):
                if len(w) >= 3 and not re.fullmatch(r'[\d০-৯%.]+', w) and w not in stop: ks.append(w)
    seen, out = set(), []
    for k in ks:
        if k.lower() not in seen: seen.add(k.lower()); out.append(k)
    return out[:120]

def ocr_excerpt(tid, title, pq, budget=45000):
    pages = ocr_pages(tid)
    if not pages: return '(এই বিষয়ের OCR লেখা পাওয়া যায়নি; ocr/ ফোল্ডার checkout হয়েছে কি না দেখুন)', []
    ks = keywords(tid, title, pq)
    tk = [w for w in re.split(r'[\s,:;()।\-–/]+', title) if len(w) >= 3]
    sc = []
    for code, n, body in pages:
        low = body.lower()
        s = sum(1 for k in ks if k.lower() in low) + 3 * sum(1 for k in tk if k.lower() in low)
        if s and len(body) > 200: sc.append((s, code, n, body))
    sc.sort(key=lambda x: -x[0])
    out, used, total = [], [], 0
    # প্রতিটি বইয়ের সূচিপত্রের পাতা আগে (কোন অধ্যায় কোথায়, বোঝার জন্য)
    for code in sorted({c for c, _, _ in pages}):
        toc = [(n, b) for c, n, b in pages if c == code and n <= 14 and re.search(r'সূচি|Contents|CONTENTS|অধ্যায়', b)][:2]
        for n, b in toc:
            out.append((code, n, b)); used.append(f'{code} p{n}'); total += len(b)
    sc = [x for x in sc if f'{x[1]} p{x[2]}' not in used]
    for s, code, n, body in sc:
        if total + len(body) > budget: continue
        out.append((code, n, body)); used.append(f'{code} p{n}'); total += len(body)
        if total > budget * 0.95: break
    out.sort(key=lambda x: (x[0], x[1]))
    return '\n\n'.join(f'----- [{c} p{n}] -----\n{b}' for c, n, b in out), used

# ---------------- আগের লেখা ----------------
def outdir(tid): return os.path.join(P, 'out', tid)
def load_mcq(tid):
    L = []
    for f in sorted(glob.glob(os.path.join(outdir(tid), 'mcq-*.json')), key=lambda x: int(re.findall(r'(\d+)\.json$', x)[0])):
        L += json.loads(rd(f))
    return L
def load_written(tid):
    L = []
    for f in sorted(glob.glob(os.path.join(outdir(tid), 'written-*.json')), key=lambda x: int(re.findall(r'(\d+)\.json$', x)[0])):
        L += json.loads(rd(f))
    return L
def nextpart(tid, kind):
    ns = [int(re.findall(r'(\d+)\.json$', f)[0]) for f in glob.glob(os.path.join(outdir(tid), kind + '-*.json'))]
    return max(ns or [0]) + 1

# ---------------- next ----------------
def cmd_next():
    s = state(); t, k = current(s)
    if not t: print('✅ ১৭৯টি টপিকের সব কাজ শেষ।'); return
    tid, st = t['id'], s[t['id']]
    pq = pyq_for(tid)
    rules = rd(os.path.join(P, 'RULES.md'))
    sec = re.search(r'<!-- ধাপ-%d -->(.*?)<!-- /ধাপ-%d -->' % (k, k), rules, re.S).group(1).strip()
    common = re.search(r'<!-- সাধারণ -->(.*?)<!-- /সাধারণ -->', rules, re.S).group(1).strip()
    b = [f"# কাজ: {tid} — {t['title']}", '',
         f"বিষয়: {SUBJ.get(pre(tid), pre(tid))} · ক্রম {bn(t['n'])}/১৭৯ · বিগত প্রশ্ন {bn(t['pyq'])} · **ধাপ {bn(k)}: {STEPN[k]}**", '',
         f"অবস্থা: পড়া {'✅' if st['s1'] else '—'} · পাঠ {'✅' if st['s2'] else '—'} · MCQ {bn(st['mcq_base'] + st['mcq'])}/১৫০ · লিখিত {bn(st['wr_base'] + st['written'])}/১০", '',
         '## সাধারণ নিয়ম', common, '', f'## এই ধাপে যা করতে হবে', sec, '']
    notes = os.path.join('pipeline', 'notes', tid + '.md')
    wk = os.path.join('pipeline', 'work')
    if k == 1:
        target = os.path.join(wk, f'{tid}-notes.md')
        ex, used = ocr_excerpt(tid, t['title'], pq)
        b += ['## লেখার ফাইল', f'`{target}`', '', '## বিগত প্রশ্ন', *(f'- {x}' for x in pq), '',
              '## বই থেকে বাছাই করা পাতা (OCR; বানান ভুল থাকতে পারে)',
              'নিচের পাতা স্বয়ংক্রিয়ভাবে বাছা হয়েছে। আরও দরকার হলে `grep -n "শব্দ" ocr/<পথ>.txt` দিয়ে খুঁজুন।', '', ex]
    else:
        nt = rd(os.path.join(ROOT, notes), '(নোট নেই)')
        b += ['## বিগত প্রশ্ন', *(f'- {x}' for x in pq), '', '## উৎস নোট (ধাপ ১-এ লেখা; সব তথ্য এখান থেকে)', nt, '']
        if k == 2:
            target = os.path.join(wk, f'{tid}-lesson.html')
        elif k == 3:
            have = st['mcq_base'] + st['mcq']; need = min(MCQ_BATCH, MCQ_T - have)
            target = os.path.join(wk, f'{tid}-mcq.json')
            old = load_mcq(tid)
            b += [f'## এই রানে লিখতে হবে: **{bn(need)}টি MCQ** (টপিকে এখন {bn(have)}/১৫০)', '',
                  '### আগে লেখা MCQ-এর প্রশ্ন (এগুলো আবার লিখবেন না)', *(f'- {m["q"]}' for m in old)]
        else:
            have = st['wr_base'] + st['written']; need = min(WR_BATCH, WR_T - have)
            target = os.path.join(wk, f'{tid}-written.json')
            b += [f'## এই রানে লিখতে হবে: **{bn(need)}টি লিখিত প্রশ্নোত্তর** (টপিকে এখন {bn(have)}/১০)', '',
                  '### আগে লেখা লিখিত প্রশ্ন (আবার নয়)', *(f'- {w["q"]}' for w in load_written(tid))]
        b += ['', '## লেখার ফাইল', f'`{target}`']
    wr(os.path.join(WORK, 'brief.md'), '\n'.join(b) + '\n')
    wr(os.path.join(WORK, 'current.json'), json.dumps({'id': tid, 'step': k, 'target': target}, ensure_ascii=False))
    print(f"▶ {tid} ধাপ-{k}: {STEPN[k]} ({t['title']})")
    print(f"১. পড়ুন: pipeline/work/brief.md ({bn(len(chr(10).join(b)) // 1000)}k অক্ষর)")
    print(f"২. লিখুন: {target}")
    print('৩. চালান: python3 pipeline/bcs.py finish')

# ---------------- যাচাই ----------------
class Txt(HTMLParser):
    def __init__(s): super().__init__(); s.t = []; s.tags = []
    def handle_starttag(s, tag, a): s.tags.append(tag)
    def handle_data(s, d): s.t.append(d)
def htext(h):
    p = Txt(); p.feed(h or ''); return re.sub(r'\s+', ' ', ''.join(p.t)).strip(), p.tags
norm = lambda x: re.sub(r'[\s।?,.:;\'"“”‘’!()\-–—]+', '', str(x)).lower()
ABC = re.compile(r'\(\s*[কখগঘ]\s*\)|\b[কখগঘ]\)\s|অপশন\s*[কখগঘ]\b')

def check_notes(tid, f, errs):
    t = rd(f)
    if not t: errs.append('নোট ফাইল নেই'); return
    cites = re.findall(r'\[[^\]\n]*?p\s*\d+[^\]\n]*\]', t)
    if len(t) < 6000: errs.append(f'নোট খুব ছোট ({len(t)} অক্ষর; অন্তত ৬০০০)')
    if len(cites) < 25: errs.append(f'উৎস-চিহ্ন কম ({len(cites)}টি; অন্তত ২৫টি [বই-pপাতা])')
    if 'পড়া উৎস' not in t: errs.append('"## পড়া উৎস" অংশ নেই (কোন বইয়ের কোন পাতা পড়া হলো)')

def check_lesson(tid, f, errs):
    h = rd(f)
    if not h: errs.append('lesson.html নেই'); return
    txt, tags = htext(h)
    if len(txt) < 9000: errs.append(f'পাঠ খুব ছোট ({len(txt)} অক্ষর; অন্তত ৯০০০)')
    if tags.count('h2') < 5: errs.append(f'<h2> শিরোনাম {tags.count("h2")}টি; কাঠামোর ৭টি অংশ লাগবে')
    if 'table' not in tags: errs.append('একটিও ছক (<table>) নেই')
    if 'class="box' not in h: errs.append('একটিও বাক্স (box mentor/tip/trap/info/change) নেই')
    for bad in ['<script', '<iframe', 'বিস্তারিত পাঠ আসছে']:
        if bad in h: errs.append(f'নিষিদ্ধ অংশ আছে: {bad}')
    if 'পড়ার উৎস' not in txt: errs.append('"পড়ার উৎস" অংশ নেই')

def mcq_obj(x):
    if isinstance(x, list): return {'q': x[0], 'o': x[1], 'a': x[2], 'e': x[3]}
    return {'q': x.get('q'), 'o': x.get('o') or x.get('options'), 'a': x.get('a', x.get('answer')), 'e': x.get('e') or x.get('explanation') or ''}

def check_mcq(tid, f, need, errs):
    try: L = [mcq_obj(x) for x in json.loads(rd(f))]
    except Exception as ex: errs.append(f'JSON পড়া যায়নি: {ex}'); return []
    if len(L) < need: errs.append(f'MCQ {len(L)}টি; লাগবে {need}টি')
    seen = {norm(m['q']) for m in load_mcq(tid)}
    old_js = rd(os.path.join(P, 'data', 'mcq.js'), '')
    for i, m in enumerate(L, 1):
        p = f'MCQ {i}: '
        if not m['q'] or len(str(m['q'])) < 8: errs.append(p + 'প্রশ্ন ফাঁকা/খুব ছোট')
        if not isinstance(m['o'], list) or len(m['o']) != 4: errs.append(p + 'অপশন ৪টি নয়'); continue
        if len({norm(o) for o in m['o']}) < 4: errs.append(p + 'একই অপশন দুইবার')
        if any(not str(o).strip() for o in m['o']): errs.append(p + 'ফাঁকা অপশন')
        if not isinstance(m['a'], int) or not 0 <= m['a'] <= 3: errs.append(p + 'সঠিক উত্তরের নম্বর ০–৩ নয়')
        if len(str(m['e'])) < 25: errs.append(p + 'ব্যাখ্যা খুব ছোট (অন্তত ২৫ অক্ষর)')
        if ABC.search(str(m['e'])): errs.append(p + 'ব্যাখ্যায় (ক)/(খ) ধরনের উল্লেখ; অপশনের লেখা দিয়ে বলুন')
        k = norm(m['q']) + '|' + '/'.join(sorted(norm(o) for o in m['o']))
        if norm(m['q']) in seen: errs.append(p + 'আগের MCQ-এর সাথে ডুপ্লিকেট প্রশ্ন')
        if json.dumps(m['q'], ensure_ascii=False)[1:-1] in old_js and len(m['q']) > 25: errs.append(p + 'বইয়ের mcq.js-এ একই প্রশ্ন আছে')
        seen.add(norm(m['q']))
    return L

def check_written(tid, f, need, errs):
    try: L = json.loads(rd(f))
    except Exception as ex: errs.append(f'JSON পড়া যায়নি: {ex}'); return []
    if len(L) < need: errs.append(f'লিখিত {len(L)}টি; লাগবে {need}টি')
    seen = {norm(w['q']) for w in load_written(tid)}
    for i, w in enumerate(L, 1):
        p = f'লিখিত {i}: '
        if not isinstance(w, dict) or not w.get('q') or not w.get('html'): errs.append(p + 'q বা html নেই'); continue
        txt, tags = htext(w['html'])
        if len(txt) < 2500: errs.append(p + f'উত্তর খুব ছোট ({len(txt)} অক্ষর; অন্তত ২৫০০)')
        if 'table' not in tags: errs.append(p + 'ছক নেই')
        if 'উপসংহার' not in txt: errs.append(p + '"উপসংহার" নেই')
        if 'ভূমিকা' not in txt: errs.append(p + '"ভূমিকা" নেই')
        if '<script' in w['html']: errs.append(p + '<script> নিষিদ্ধ')
        if norm(w['q']) in seen: errs.append(p + 'আগের প্রশ্নের ডুপ্লিকেট')
        seen.add(norm(w['q']))
    return L

# ---------------- বইয়ের ফাইল বানানো ----------------
def js_part(tid, obj):
    return ('(window.BCS_PART=window.BCS_PART||{})[%s]=Object.assign((window.BCS_PART||{})[%s]||{},%s);\n'
            % (json.dumps(tid), json.dumps(tid), json.dumps(obj, ensure_ascii=False)))

def shuffle(m):
    r = random.Random(hashlib.md5(m['q'].encode()).hexdigest())
    idx = [0, 1, 2, 3]; r.shuffle(idx)
    return [m['q'], [m['o'][i] for i in idx], idx.index(m['a']), m['e']]

def build(tid, s):
    st = s[tid]; made = []
    D = os.path.join(P, 'book', 'data')
    status = 3 if st['done'] else 2
    if st['lesson_src'] == 'pipeline':
        wr(os.path.join(D, f'{tid}-lesson.js'), js_part(tid, {'lesson': rd(os.path.join(outdir(tid), 'lesson.html')), 'status': status})); made.append(f'{tid}-lesson')
    elif st['done']:
        wr(os.path.join(D, f'{tid}-lesson.js'), js_part(tid, {'status': 3})); made.append(f'{tid}-lesson')
    M = load_mcq(tid)
    if M: wr(os.path.join(D, f'{tid}-mcq.js'), js_part(tid, {'mcq': [shuffle(m) for m in M]})); made.append(f'{tid}-mcq')
    W = load_written(tid)
    if W: wr(os.path.join(D, f'{tid}-written.js'), js_part(tid, {'written': [{'q': w['q'], 'marks': w.get('marks', 15), 'html': w['html']} for w in W]})); made.append(f'{tid}-written')
    names = sorted(os.path.basename(f)[:-3] for f in glob.glob(os.path.join(D, '*.js')))
    wr(os.path.join(P, 'book', 'parts.js'), '// ধাপভিত্তিক সংযোজন ফাইলের তালিকা (pipeline/bcs.py নিজে বানায়; হাতে বদলাবেন না)\nwindow.BCS_PARTS_LIST = [\n'
       + ''.join(f'"{n}",\n' for n in names) + '];\n' + LOADER)
    return made

def status_md(s):
    rows = ['# বিসিএস বই: অগ্রগতি (স্বয়ংক্রিয়)', '', '`pipeline/bcs.py` প্রতিটি ধাপ শেষে এই পাতা নিজে হালনাগাদ করে।', '']
    t, k = current(s)
    rows += [f"**পরের কাজ:** {t['id']} ধাপ-{bn(k)} ({STEPN[k]}) — {t['title']}" if t else '**সব কাজ শেষ।**', '',
             '| ক্রম | আইডি | টপিক | পড়া | পাঠ | MCQ | লিখিত | শেষ |', '|---|---|---|---|---|---|---|---|']
    for o in order():
        x = s[o['id']]
        rows.append(f"| {bn(o['n'])} | {o['id']} | {o['title']} | {'✅' if x['s1'] else '—'} | {'✅' if x['s2'] else '—'} | "
                    f"{bn(x['mcq_base'] + x['mcq'])}/১৫০ | {bn(x['wr_base'] + x['written'])}/১০ | {'✅' if x['done'] else ''} |")
    wr(os.path.join(P, 'STATUS.md'), '\n'.join(rows) + '\n')

def git(*a, check=True):
    r = subprocess.run(['git', '-C', ROOT, *a], capture_output=True, text=True)
    if check and r.returncode: print(r.stdout, r.stderr)
    return r

def cmd_finish():
    cur = json.loads(rd(os.path.join(WORK, 'current.json'), 'null') or 'null')
    if not cur: die('আগে "python3 pipeline/bcs.py next" চালান।')
    s = state(); tid, k = cur['id'], cur['step']; st = s[tid]
    t, kk = current(s)
    if not t or t['id'] != tid or kk != k: die(f'অবস্থা বদলে গেছে (এখন {t and t["id"]} ধাপ-{kk})। আবার next চালান।')
    errs = []
    tf = os.path.join(ROOT, cur['target'])
    if not os.path.exists(tf): die(f"লেখার ফাইল পাওয়া যায়নি: {cur['target']}")
    if k == 1:
        check_notes(tid, tf, errs)
    elif k == 2:
        check_lesson(tid, tf, errs)
    elif k == 3:
        need = min(MCQ_BATCH, MCQ_T - st['mcq_base'] - st['mcq']); L = check_mcq(tid, os.path.join(ROOT, cur['target']), need, errs)
    else:
        need = min(WR_BATCH, WR_T - st['wr_base'] - st['written']); L = check_written(tid, os.path.join(ROOT, cur['target']), need, errs)
    if errs:
        print('যাচাইয়ে সমস্যা পাওয়া গেছে। ফাইল ঠিক করে আবার finish চালান:')
        for e in errs[:60]: print(' -', e)
        if len(errs) > 60: print(f' … আরও {len(errs) - 60}টি')
        sys.exit(1)
    import shutil
    if k == 1: dst = os.path.join(P, 'notes', tid + '.md'); st['s1'] = True
    elif k == 2: dst = os.path.join(outdir(tid), 'lesson.html'); st['s2'] = True; st['lesson_src'] = 'pipeline'
    elif k == 3: dst = os.path.join(outdir(tid), f"mcq-{nextpart(tid, 'mcq')}.json"); st['mcq'] += len(L)
    else: dst = os.path.join(outdir(tid), f"written-{nextpart(tid, 'written')}.json"); st['written'] += len(L)
    os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.move(tf, dst)
    if k in (3, 4) and len(L) > need:   # লক্ষ্যের বেশি হলে বাড়তিগুলো বাদ
        wr(dst, json.dumps(json.loads(rd(dst))[:need], ensure_ascii=False))
        if k == 3: st['mcq'] -= len(L) - need
        else: st['written'] -= len(L) - need
        if step_of(st): st['done'] = False
    if step_of(st) == 0: st['done'] = True
    save_state(s)
    made = build(tid, s) if k > 1 or st['done'] else []
    status_md(s)
    t2, k2 = current(s)
    msg = f'{tid} ধাপ-{k} ({STEPN[k]}) শেষ' + (' · টপিক সম্পূর্ণ' if st['done'] else '')
    git('add', '-A', 'pipeline'); git('reset', '-q', 'pipeline/work')
    git('-c', 'user.name=bcs-bot', '-c', 'user.email=bcs-bot@users.noreply.github.com', 'commit', '-qm', msg)
    pushed = False
    for _ in range(3):
        if git('pull', '-q', '--rebase', 'origin', 'main', check=False).returncode == 0 and git('push', '-q', 'origin', 'HEAD:main', check=False).returncode == 0:
            pushed = True; break
    print(f'✅ {msg}')
    print('GitHub-এ জমা: ' + ('হয়েছে' if pushed else '❌ হয়নি (git push আবার চেষ্টা করুন)'))
    if made:
        files = [{'as': f'data/{n}.js', 'path': os.path.join(P, 'book', 'data', n + '.js')} for n in made]
        files.append({'as': 'parts.js', 'path': os.path.join(P, 'book', 'parts.js')})
        wr(os.path.join(WORK, 'publish.json'), json.dumps(files, ensure_ascii=False, indent=1))
        print('বইয়ে প্রকাশ করুন (publish_files, slug 9Xw7ckt9GmP29z7ihSG7Bw, files =):')
        print(json.dumps(files, ensure_ascii=False))
    else:
        print('এই ধাপে বইয়ে প্রকাশের কিছু নেই (নোট শুধু রিপোতে থাকে)।')
    print(f"পরের কাজ: {t2['id']} ধাপ-{k2} ({STEPN[k2]})" if t2 else 'সব কাজ শেষ।')

def cmd_status():
    s = state(); t, k = current(s)
    d = sum(1 for x in s.values() if x['done'])
    print(f"সম্পূর্ণ টপিক: {bn(d)}/১৭৯ · পরের কাজ: " + (f"{t['id']} ধাপ-{bn(k)} ({STEPN[k]})" if t else 'নেই'))

if __name__ == '__main__':
    c = sys.argv[1] if len(sys.argv) > 1 else 'status'
    {'next': cmd_next, 'finish': cmd_finish, 'status': cmd_status}.get(c, cmd_status)()
