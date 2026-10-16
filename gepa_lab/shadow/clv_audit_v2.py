#!/usr/bin/env python3
"""CLV 审计 v2: g1 影子账本 决策时价格 vs Polymarket 开球前收盘线(链上价格历史)
close = CLOB prices-history 在开球前最后一个价格点
CLV(概率口径) = (close - entry) / entry, 正 = 入场价优于收盘线
数据源: gamma public-search 定位 event -> clobTokenIds -> clob prices-history
"""
import json, re, time, urllib.request, urllib.parse, datetime, statistics, os

LEDGER = 'gepa_lab/shadow/g1_ledger.jsonl'
CACHE = 'gepa_lab/shadow/clv_cache.json'

def get(url):
    req = urllib.request.Request(url, headers={'User-Agent':'Mozilla/5.0'})
    return json.loads(urllib.request.urlopen(req, timeout=25).read())

def ko_utc(ko):
    if not ko: return None
    ko = ko.strip().replace('UTC', '+00:00').replace('Z', '+00:00')
    try:
        d = datetime.datetime.fromisoformat(ko)
        if d.tzinfo is None: d = d.replace(tzinfo=datetime.timezone.utc)
        return d.astimezone(datetime.timezone.utc)
    except Exception:
        return None

cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}

def resolve_event(match, ko):
    key = f"{match}|{ko.strftime('%Y-%m-%d')}"
    if key in cache: return cache[key]
    q = urllib.parse.quote(match)
    try:
        r = get(f'https://gamma-api.polymarket.com/public-search?q={q}&limit_per_type=10')
        evs = (r.get('events') or [])[:10]
    except Exception as e:
        time.sleep(2); return resolve_event.__wrapped__(match, ko) if False else None
    best = None
    for ev in evs:
        title = ev.get('title','')
        ed = ev.get('endDate','') or ''
        # 日期窗: endDate 距开球 0~36h（赛果在开球后几小时内出）
        try:
            end = datetime.datetime.fromisoformat(ed.replace('Z','+00:00'))
        except Exception: continue
        if not (0 <= (end-ko).total_seconds() <= 36*3600): continue
        # 队名粗匹配: 标题里能找到双方首词
        parts = re.split(r'\s+vs\.?\s+', match)
        if not all(p.split()[0].lower() in title.lower() for p in parts): continue
        best = ev; break
    cache[key] = best and {'slug': best['slug'], 'id': best['id']} or None
    json.dump(cache, open(CACHE,'w'))
    return cache[key]

def close_from_history(ev, ko):
    """取 event 内 1x2 市场, 每口价取开球前最后一个价格点"""
    key = f"px|{ev['slug']}"
    if key in cache: return cache[key]
    try:
        markets = get(f"https://gamma-api.polymarket.com/events/{ev['id']}").get('markets', [])
    except Exception:
        time.sleep(2); return None
    out = None
    title_ev = ev.get('slug','')
    # slug 形如 unl-den-prt-2026-10-01，无队名全称；直接扫子市场
    res = {}
    end_ts = int(ko.timestamp()); start_ts = end_ts - 7*86400
    for m in markets:
        q = (m.get('question') or '')
        ql = q.lower()
        if any(k in ql for k in ('spread','total','both teams','corners','cards','1st','first half','ht ')):
            continue
        outcomes = json.loads(m.get('outcomes')) if isinstance(m.get('outcomes'), str) else (m.get('outcomes') or [])
        toks = json.loads(m.get('clobTokenIds') or '[]')
        if outcomes != ['Yes','No'] or not toks: continue
        if 'draw' in ql or 'tie' in ql:
            side = 'draw'
        elif ql.startswith('will ') and ' win' in ql:
            # 队名 = Will X win... 提取；无法精确时用 event 市场序列顺序不可靠，改用 gamma groupItemTitle
            side = None
        else:
            continue
        tok = toks[0]  # Yes 口
        try:
            h = get(f'https://clob.polymarket.com/prices-history?market={tok}&startTs={start_ts}&endTs={end_ts}&fidelity=60')
        except Exception:
            time.sleep(2); continue
        pts = h.get('history') or []
        if pts and side:
            res[side] = {'close': pts[-1]['p'], 't': pts[-1]['t'], 'n_pts': len(pts)}
    # 主/客胜：需要知道双方顺序，从 slug 或首批 win 市场的 question 提取
    win_qs = []
    for m in markets:
        ql = (m.get('question') or '').lower()
        if ql.startswith('will ') and ' win' in ql and not ('draw' in ql or 'tie' in ql):
            win_qs.append(m)
    if len(win_qs) >= 2:
        # 用 groupItemTitle/顺序无法保证，比较 question 队名与 event title
        try:
            et = get(f"https://gamma-api.polymarket.com/events/{ev['id']}").get('title','')
        except Exception:
            et = ''
        parts_ev = re.split(r'\s+vs\.?\s+', et) if et else []
        for m in win_qs:
            q = m.get('question') or ''
            toks = json.loads(m.get('clobTokenIds') or '[]')
            if not toks: continue
            team = q[5:q.lower().index(' win')].strip().lower()
            side = None
            if len(parts_ev) == 2:
                if similar(parts_ev[0], team): side = 'home'
                elif similar(parts_ev[1], team): side = 'away'
            if side is None: continue
            try:
                h = get(f'https://clob.polymarket.com/prices-history?market={toks[0]}&startTs={start_ts}&endTs={end_ts}&fidelity=60')
            except Exception:
                time.sleep(2); continue
            pts = h.get('history') or []
            if pts:
                res[side] = {'close': pts[-1]['p'], 't': pts[-1]['t'], 'n_pts': len(pts)}
    if len(res) >= 3:
        out = res
    cache[key] = out
    json.dump(cache, open(CACHE,'w'))
    return out

def normalize_outcome(name, title):
    n = name.lower()
    if 'draw' in n or 'tie' in n: return 'draw'
    # home/away 需相对标题: gamma outcomes 常直接是队名
    parts = re.split(r'\s+vs\.?\s+', title)
    if len(parts) == 2:
        if similar(parts[0], n): return 'home'
        if similar(parts[1], n): return 'away'
    return n

def similar(a, b):
    wa, wb = set(re.findall(r'[a-z]+', a.lower())), set(re.findall(r'[a-z]+', b.lower()))
    wa = {w for w in wa if w not in ('fc','cf','ac','sc','afc','club','de','cd','calcio','09','1899')}
    wb = {w for w in wb if w not in ('fc','cf','ac','sc','afc','club','de','cd','calcio','09','1899')}
    return bool(wa & wb) if wa and wb else False

rows = [json.loads(l) for l in open(LEDGER)]
audits = []
for r in rows:
    pp = r.get('poly_price')
    if not pp: continue
    parts = re.split(r'\s+vs\.?\s+', r['match'])
    ko = ko_utc(r.get('kickoff'))
    if len(parts) != 2 or ko is None: continue
    ev = resolve_event(r['match'], ko)
    if not ev:
        audits.append({'match': r['match'], 'date': r['date'], 'entry': pp, 'close': None, 'err': 'no_event'})
        continue
    cp = close_from_history(ev, ko)
    audits.append({'match': r['match'], 'date': r['date'], 'entry': pp, 'close': cp,
                   'err': None if cp else 'no_history'})
    time.sleep(0.4)

json.dump(audits, open('gepa_lab/shadow/clv_audit_result.json','w'), ensure_ascii=False, indent=1)

ok = [a for a in audits if a['close']]
print(f"可审计 {len(ok)}/{len(audits)} (无事件/无历史: {len(audits)-len(ok)})\n")

def report(name, items):
    if not items: print(f"{name}: n=0"); return
    beats = sum(1 for c in items if c > 0)
    print(f"{name}: n={len(items)}, 平均CLV={statistics.mean(items):+.1%}, 中位={statistics.median(items):+.1%}, 击败收盘线 {beats}/{len(items)} ({beats/len(items):.0%})")

def cold_side(p):
    h, a = p.get('home'), p.get('away')
    if h is None or a is None: return None
    return ('home', h) if h < a else ('away', a)

for arm, lo, hi, draw_max in (('g1',0.13,0.30,None),('g1-a',0.13,0.25,None),('g1-b',None,None,0.20)):
    items = []
    for a in ok:
        c = cold_side(a['entry'])
        if c and lo is not None and lo <= c[1] <= hi:
            cl = a['close'].get(c[0])
            if cl: items.append((cl['close']-c[1])/c[1])
        d = a['entry'].get('draw')
        if draw_max and d is not None and d <= draw_max:
            cl = a['close'].get('draw')
            if cl: items.append((cl['close']-d)/d)
    report(f"臂 {arm}", items)

print()
det = []
for a in ok:
    c = cold_side(a['entry'])
    if c and a['close'].get(c[0]):
        cp = a['close'][c[0]]['close']
        det.append(((cp-c[1])/c[1], a['date'], a['match'], c[0], c[1], cp))
det.sort()
print("冷门侧明细(按CLV升序):")
for clv, d, m, s, p, cp in det:
    print(f"  {clv:+7.1%}  {d} {m} [{s}] 入 {p:.3f} → 收 {cp:.3f}")
