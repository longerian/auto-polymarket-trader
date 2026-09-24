#!/usr/bin/env python3
"""odds-line 回测 v2: 用 football.db canonical 别名体系救匹配率 + 最接近开球的快照"""
import csv, glob, sqlite3, re, json, datetime, unicodedata, collections

FDB='/home/longerian/Documents/auto-polymarket-trader/data/football/football.db'
TDB='/home/longerian/Documents/auto-polymarket-trader/data/trader.db'

fc=sqlite3.connect(FDB); fc.row_factory=sqlite3.Row
teams={r['canonical_team_id']: r['name'] for r in fc.execute("select canonical_team_id,name from teams")}
fd2canon={r['provider_team_id']: r['canonical_team_id'] for r in
          fc.execute("select provider_team_id,canonical_team_id from team_aliases where provider in ('football-data','football-data-fixtures')")}
canon_names={re.sub(r'[^a-z0-9]+','-',unicodedata.normalize('NFKD',n).encode('ascii','ignore').decode().lower()).strip('-'): c
             for c,n in teams.items()}

def poly2canon(t):
    slug=re.sub(r'[^a-z0-9]+','-',unicodedata.normalize('NFKD',t).encode('ascii','ignore').decode().lower()).strip('-')
    if slug in canon_names: return canon_names[slug]
    # token 去停词重试
    STOP=('fc','cf','ac','sc','afc','club','de','cd','calcio')
    toks=[w for w in slug.split('-') if w not in STOP]
    s2='-'.join(toks)
    if s2 in canon_names: return canon_names[s2]
    for k,c in canon_names.items():
        if toks and all(w in k.split('-') for w in toks if len(w)>2) and len(toks)>=2: return c
    return None

rows=[]
for f in glob.glob('data/*.csv'):
    for r in csv.DictReader(open(f, encoding='latin-1')):
        cols=r.keys()
        def odds(c,c2=None):
            for x in (c,c2):
                if x and x in cols and r.get(x) and r[x].replace('.','').isdigit(): return float(r[x])
        oh=odds('PSCH','AvgCH') or odds('B365CH'); od=odds('PSCD','AvgCD') or odds('B365CD'); oa=odds('PSCA','AvgCA') or odds('B365CA')
        if not(oh and od and oa): continue
        hg,ag=r.get('FTHG'),r.get('FTAG')
        if hg in (None,'') or ag in (None,''): continue
        h,a=r['HomeTeam'],r['AwayTeam']
        ch,ca=fd2canon.get(h),fd2canon.get(a)
        if not ch or not ca: continue
        rows.append({'ch':ch,'ca':ca,'ph':1/oh,'pd':1/od,'pa':1/oa,
                     'res':'home' if hg>ag else ('away' if hg<ag else 'draw')})
fd={(r['ch'],r['ca']):r for r in rows}
print('fd canonical rows:', len(fd))

con=sqlite3.connect(TDB); con.row_factory=sqlite3.Row
res={r['market_id']:r['winning_outcome'] for r in con.execute("select market_id,winning_outcome from market_resolutions")}
mkt={r['market_id']:dict(r) for r in con.execute("select market_id,title,league,starts_at from markets")}
snaps=collections.defaultdict(list)
for r in con.execute("select market_id,captured_at,payload_json from market_snapshots").fetchall():
    try: q={x['outcome']:x for x in json.loads(r['payload_json'])['quotes']}
    except Exception: continue
    if all(k in q for k in ('home','draw','away')): snaps[r['market_id']].append((r['captured_at'],q))

cand=matched=0; recs=[]
for mid,r in res.items():
    if mid not in mkt or mid not in snaps: continue
    cand+=1
    parts=mkt[mid]['title'].split(' vs. ')
    if len(parts)!=2: continue
    ch,ca=poly2canon(parts[0]),poly2canon(parts[1])
    if not ch or not ca: continue
    f=fd.get((ch,ca))
    if not f: continue
    matched+=1
    # 最接近开球的快照（提前于开球）
    ko=mkt[mid]['starts_at'] or '9999'
    best=max((s for s in snaps[mid] if s[0]<ko), default=max(snaps[mid]))
    q=best[1]
    s=f['ph']+f['pd']+f['pa']
    for o,pb in (('home',f['ph']/s),('draw',f['pd']/s),('away',f['pa']/s)):
        ask=float(q[o]['best_ask'])
        recs.append({'mid':mid,'outcome':o,'edge':pb-ask,'ask':ask,'win':r==o})
print(f'settled+priced {cand}, matched {matched} ({matched/cand:.0%})')
print(f"{'阈值':>6} {'注数':>4} {'命中':>4} {'命中率':>7} {'ROI':>9} {'PnL@15$':>8}")
for th in (0.02,0.05,0.08,0.12):
    b=[r for r in recs if r['edge']>th]
    n=len(b); hits=sum(1 for r in b if r['win'])
    pnl=sum((1-r['ask'])/r['ask'] if r['win'] else -1.0 for r in b)
    print(f"{th:>6} {n:>4} {hits:>4} {(hits/n if n else 0):>7.1%} {(pnl/n*100 if n else 0):>+8.1f}% {pnl*15:>+8.0f}")
# 对照: 每场买热门(最低ask) + 全买最便宜
for mode in ('favorite','cheapest'):
    seen={}; 
    for r in recs: seen.setdefault(r['mid'],[]).append(r)
    pnl=hits=n=0
    for mid,rs in seen.items():
        r=min(rs,key=lambda x:x['ask']) if mode=='cheapest' else max(rs,key=lambda x:x['ask'])
        n+=1; hits+=r['win']; pnl+=(1-r['ask'])/r['ask'] if r['win'] else -1
    print(f"[{mode}] n={n} hits={hits}({hits/n:.0%}) ROI={pnl/n*100:+.1f}%")
