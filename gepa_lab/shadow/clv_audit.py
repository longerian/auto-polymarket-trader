#!/usr/bin/env python3
"""CLV 审计: g1 影子账本 决策时价格 vs trader.db 开球前最后快照(收盘线)
CLV 定义(概率口径): (close - entry) / entry, 正 = 买在了收盘线之前的价值洼地
口径: close = 最后一张开球前快照的 (best_bid+best_ask)/2
审计面: 全部有 poly_price 的行 + 三个反事实臂 (g1 / g1-a / g1-b) 的选腿
"""
import sqlite3, json, re, unicodedata, datetime, statistics

TDB = '/home/longerian/Documents/auto-polymarket-trader/data/trader.db'
LEDGER = '/home/longerian/Documents/wt-gepa-lab/gepa_lab/shadow/g1_ledger.jsonl'

def slugify(t):
    return re.sub(r'[^a-z0-9]+','-',unicodedata.normalize('NFKD',t).encode('ascii','ignore').decode().lower()).strip('-')

con = sqlite3.connect(TDB); con.row_factory = sqlite3.Row
mkts = list(con.execute("select market_id,title,starts_at from markets"))
snaps = {}
for r in con.execute("select market_id,captured_at,payload_json from market_snapshots"):
    snaps.setdefault(r['market_id'], []).append((r['captured_at'], r['payload_json']))

def resolve_market(match, kickoff):
    # ledger match like "Wales vs Norway"; markets title like "Wales vs. Norway"
    parts = re.split(r'\s+vs\.?\s+', match)
    if len(parts) != 2 or not kickoff or 'T' not in kickoff:
        return None  # 多场合并行/窗口行/无开球时间，跳过
    a, b = slugify(parts[0]), slugify(parts[1])
    ko_date = kickoff[:10]
    for m in mkts:
        t = m['title']
        try: ha = re.split(r'\s+vs\.?\s+', t)
        except Exception: continue
        if len(ha) != 2: continue
        sa, sb = slugify(ha[0]), slugify(ha[1])
        if {a,b} == {sa,sb} and m['starts_at'][:10] == ko_date:
            return m['market_id']
    return None

def close_prices(mid, kickoff):
    rows = sorted(snaps.get(mid, []))
    if not rows: return None, None
    last = None
    for cap, pj in rows:
        if cap <= kickoff: last = (cap, pj)
        else: break
    if last is None: last = rows[0]  # 无开球前快照则用最早一张并标记
    pj = json.loads(last[1])
    out = {}
    for q in pj.get('quotes', []):
        bid, ask = q.get('best_bid'), q.get('best_ask')
        if bid and ask:
            out[q['outcome']] = (float(bid)+float(ask))/2
    return out, last[0]

rows = [json.loads(l) for l in open(LEDGER)]
audits = []
miss_reasons = {'no_price':0, 'no_market':0, 'no_snap':0, 'ok':0}
for r in rows:
    if not r.get('poly_price'): miss_reasons['no_price'] += 1; continue
    mid = resolve_market(r['match'], r['kickoff'])
    if not mid: miss_reasons['no_market'] += 1; continue
    cp, cap = close_prices(mid, r['kickoff'])
    if not cp or len(cp) < 3: miss_reasons['no_snap'] += 1; continue
    miss_reasons['ok'] += 1
    audits.append({'match': r['match'], 'date': r['date'], 'entry': r['poly_price'],
                   'close': cp, 'snap_at': cap, 'arm': r.get('arm','g1')})

# 反事实臂的选腿规则 (与 BACKTEST-2026-10-15 一致)
def cold_side(prices):
    # 双方主客价中较冷的一侧
    h, a = prices.get('home'), prices.get('away')
    if h is None or a is None: return None
    return ('home', h) if h < a else ('away', a)

def pick(arm, entry):
    sel = []
    c = cold_side(entry)
    if c:
        side, p = c
        if arm == 'g1' and 0.13 <= p <= 0.30: sel.append((side, p))
        if arm == 'g1-a' and 0.13 <= p <= 0.25: sel.append((side, p))
    d = entry.get('draw')
    if arm == 'g1-b' and d is not None and d <= 0.20: sel.append(('draw', d))
    return sel

def report(name, items):
    if not items:
        print(f"{name}: n=0"); return
    clvs = [c for c in items]
    beats = sum(1 for c in clvs if c > 0)
    print(f"{name}: n={len(clvs)}, 平均CLV={statistics.mean(clvs):+.1%}, 中位={statistics.median(clvs):+.1%}, "
          f"击败收盘线={beats}/{len(clvs)} ({beats/len(clvs):.0%})")

print(f"账本 {len(rows)} 行 | 有价格 {sum(1 for r in rows if r.get('poly_price'))} | 成功审计 {len(audits)} | 失败: {miss_reasons}")
print()
# 全价格面: 决策时 vs 收盘 三口价漂移
for side in ('home','draw','away'):
    diffs = [(a['close'][side]-a['entry'][side])/a['entry'][side] for a in audits if a['entry'].get(side) and a['close'].get(side)]
    if diffs: report(f"全样本 {side} 价漂移(收盘-决策)/决策", diffs)
print()
for arm in ('g1','g1-a','g1-b'):
    items = []
    for a in audits:
        for side, p in pick(arm, a['entry']):
            c = a['close'].get(side)
            if c: items.append((c-p)/p)
    report(f"臂 {arm} 选腿 CLV", items)
print()
# 明细: 冷门侧选腿
print("明细(冷门侧, 按CLV排序):")
det = []
for a in audits:
    c = cold_side(a['entry'])
    if c:
        side, p = c
        cp = a['close'].get(side)
        if cp: det.append(((cp-p)/p, a['date'], a['match'], side, p, cp))
det.sort()
for clv, d, m, s, p, cp in det:
    print(f"  {clv:+7.1%}  {d} {m} [{s}] 入 {p:.3f} → 收 {cp:.3f}")
