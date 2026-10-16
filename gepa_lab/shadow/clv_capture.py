#!/usr/bin/env python3
"""clv_capture.py: 给 g1_ledger.jsonl 已结算行补记收盘线与 CLV
用法: python3 clv_capture.py [--dry-run]
规则:
- 只处理有 poly_price、kickoff 已过、且尚无 clv 字段的行
- close = CLOB prices-history 开球前最后一个价格点（对下注侧 side；三臂行按其 bet 方向）
- 写回字段: clv_close, clv_close_t, clv (=(close-entry)/entry, 概率口径)
- 事件定位失败/无历史 → clv_failed 原因标记，下次不重试
- 任何网络错误 fail-soft，不改其余行
"""
import json, re, sys, os, time, datetime, urllib.request, urllib.parse

LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'g1_ledger.jsonl')
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'clv_cache.json')
DRY = '--dry-run' in sys.argv

def get(url):
    req = urllib.request.Request(url, headers={'User-Agent':'Mozilla/5.0'})
    return json.loads(urllib.request.urlopen(req, timeout=25).read())

def ko_utc(ko):
    if not ko: return None
    ko = ko.strip().replace('UTC','+00:00').replace('Z','+00:00')
    try:
        d = datetime.datetime.fromisoformat(ko)
        if d.tzinfo is None: d = d.replace(tzinfo=datetime.timezone.utc)
        return d.astimezone(datetime.timezone.utc)
    except Exception:
        return None

cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
def save_cache(): json.dump(cache, open(CACHE,'w'))

STOP = ('fc','cf','ac','sc','afc','club','de','cd','calcio','09','1899')
def similar(a, b):
    wa = {w for w in re.findall(r'[a-z]+', a.lower()) if w not in STOP}
    wb = {w for w in re.findall(r'[a-z]+', b.lower()) if w not in STOP}
    return bool(wa & wb) if wa and wb else False

def resolve_event(match, ko):
    key = f"{match}|{ko.strftime('%Y-%m-%d')}"
    if key in cache: return cache[key]
    try:
        r = get(f"https://gamma-api.polymarket.com/public-search?q={urllib.parse.quote(match)}&limit_per_type=10")
        evs = (r.get('events') or [])[:10]
    except Exception:
        return None
    best = None
    for ev in evs:
        title = ev.get('title','')
        try:
            end = datetime.datetime.fromisoformat((ev.get('endDate') or '').replace('Z','+00:00'))
        except Exception: continue
        if not (0 <= (end-ko).total_seconds() <= 36*3600): continue
        parts = re.split(r'\s+vs\.?\s+', match)
        if not all(p.split()[0].lower() in title.lower() for p in parts): continue
        best = {'slug': ev['slug'], 'id': ev['id']}; break
    cache[key] = best; save_cache()
    return best

def close_price(ev, ko, side):
    """side: home/draw/away。三张 Yes/No 子市场，取对应 Yes 口开球前最后价"""
    key = f"px2|{ev['slug']}|{side}"
    if key in cache: return cache[key]
    try:
        ev_full = get(f"https://gamma-api.polymarket.com/events/{ev['id']}")
    except Exception:
        return None
    et = ev_full.get('title','')
    parts_ev = re.split(r'\s+vs\.?\s+', et) if et else []
    tok = None
    for m in ev_full.get('markets', []):
        q = (m.get('question') or ''); ql = q.lower()
        if any(k in ql for k in ('spread','total','both teams','corners','cards','1st','first half','ht ')): continue
        outcomes = m.get('outcomes'); toks = m.get('clobTokenIds')
        if not outcomes or not toks: continue
        outcomes = json.loads(outcomes) if isinstance(outcomes, str) else outcomes
        toks = json.loads(toks) if isinstance(toks, str) else toks
        if outcomes != ['Yes','No'] or not toks: continue
        if side == 'draw':
            if 'draw' in ql or 'tie' in ql: tok = toks[0]
        elif ql.startswith('will ') and ' win' in ql and 'draw' not in ql:
            team = q[5:ql.index(' win')].strip().lower()
            want = parts_ev[0] if side=='home' else parts_ev[1] if len(parts_ev)==2 else ''
            if want and similar(want, team): tok = toks[0]
        if tok: break
    out = None
    if tok:
        try:
            h = get(f"https://clob.polymarket.com/prices-history?market={tok}&startTs={int(ko.timestamp())-7*86400}&endTs={int(ko.timestamp())}&fidelity=60")
            pts = h.get('history') or []
            if pts: out = {'close': pts[-1]['p'], 't': pts[-1]['t']}
        except Exception:
            pass
    cache[key] = out; save_cache()
    return out

def bet_side(row):
    b = (row.get('bet') or '').lower()
    if 'abstain' in b or '弃权' in b or b in ('none','pass',''): return None
    if 'home' in b or '主' in b: return 'home'
    if 'draw' in b or '平' in b: return 'draw'
    if 'away' in b or '客' in b: return 'away'
    return None

rows = [json.loads(l) for l in open(LEDGER)]
now = datetime.datetime.now(datetime.timezone.utc)
changed = 0; skipped = 0; failed = 0
for r in rows:
    if not r.get('poly_price') or r.get('clv') is not None or r.get('clv_failed'): continue
    ko = ko_utc(r.get('kickoff'))
    if ko is None or ko > now: continue  # 未开球不处理
    side = bet_side(r)
    entry = None
    if side:
        entry = r['poly_price'].get(side)
    if entry is None:
        # 弃权行: 记冷门侧做基准
        h, a = r['poly_price'].get('home'), r['poly_price'].get('away')
        if h is not None and a is not None:
            side = 'home' if h < a else 'away'
            entry = min(h, a)
    if entry is None: continue
    parts = re.split(r'\s+vs\.?\s+', r['match'])
    if len(parts) != 2: continue
    ev = resolve_event(r['match'], ko)
    cp = ev and close_price(ev, ko, side)
    if not cp:
        r['clv_failed'] = 'no_event' if not ev else 'no_history'
        failed += 1; changed += 1
    else:
        r['clv_side'] = side
        r['clv_entry'] = entry
        r['clv_close'] = cp['close']
        r['clv_close_t'] = cp['t']
        r['clv'] = round((cp['close']-entry)/entry, 4)
        changed += 1
    time.sleep(0.3)

print(f"clv_capture: 更新 {changed} 行 (失败标记 {failed}), dry={DRY}")
if changed and not DRY:
    with open(LEDGER,'w') as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False)+'\n')
