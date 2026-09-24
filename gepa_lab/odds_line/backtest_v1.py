#!/usr/bin/env python3
"""odds-line 首批回测: football-data 收盘赔率 vs Polymarket 快照价差策略 (worktree 内, 只读 DB)"""
import csv, glob, sqlite3, re, datetime, collections, json

def load_fd():
    rows=[]
    for f in glob.glob('data/*.csv'):
        for r in csv.DictReader(open(f, encoding='latin-1')):
            cols=r.keys()
            def odds(c, c2=None):
                for x in (c, c2):
                    if x and x in cols and r.get(x) and r[x].replace('.','').isdigit():
                        return float(r[x])
                return None
            oh=odds('PSCH','AvgCH') or odds('B365CH'); od=odds('PSCD','AvgCD') or odds('B365CD'); oa=odds('PSCA','AvgCA') or odds('B365CA')
            if not(oh and od and oa): continue
            d=r.get('Date','')
            try:
                dd,mm,yy=d[:2],d[3:5],d[-4:]
                date=datetime.date(int(yy),int(mm),int(dd))
            except Exception: continue
            hg,ag=r.get('FTHG'),r.get('FTAG')
            if hg=='' or ag=='': continue
            rows.append({'date':date,'h':r['HomeTeam'],'a':r['AwayTeam'],
                         'ph':1/oh,'pd':1/od,'pa':1/oa,
                         'res':'H' if hg>ag else ('A' if hg<ag else 'D')})
    return rows

STOP={'fc','cf','ac','sc','afc','cfc','club','de','cd','ca','ud','ss','ssc','calcio','1913','1907','04','05','07','09','1899','fsv','sv','sk','fk','bk','if','pfc','rc','rb','le'}
def norm(t):
    t=re.sub(r'[^a-z ]',' ',t.lower())
    s=' '.join(w for w in t.split() if w not in STOP)
    for a,b in [('manchester united','man utd'),('manchester city','man city'),('wolverhampton','wolves'),
                ('brighton hove albion','brighton'),('borussia dortmund','dortmund'),
                ('borussia monchengladbach','gladbach'),('bayern munich','bayern'),
                ('paris saint germain','psg'),('paris germain','psg'),('sporting cp','sporting'),
                ('atletico madrid','atletico'),('real sociedad','sociedad'),('athletic club','athletic'),
                ('celta vigo','celta'),('deportivo la coruna','la coruna'),('tottenham hotspur','tottenham'),
                ('west ham united','west ham'),('psv eindhoven','psv'),('real betis','betis')]:
        s=s.replace(a,b)
    return s

fd_rows=load_fd()
fd={}
for r in fd_rows: fd[f"{norm(r['h'])}|{norm(r['a'])}"]=r
print('fd rows with closing odds:', len(fd_rows))

con=sqlite3.connect('/home/longerian/Documents/auto-polymarket-trader/data/trader.db'); con.row_factory=sqlite3.Row
res={r['market_id']:r['winning_outcome'] for r in con.execute("select market_id,winning_outcome from market_resolutions")}
snaps={}
for r in con.execute("select market_id,payload_json from market_snapshots order by captured_at").fetchall():
    try: q={x['outcome']:x for x in json.loads(r['payload_json'])['quotes']}
    except Exception: continue
    if all(k in q for k in ('home','draw','away')): snaps[r['market_id']]=q

cand=matched=0
THRESH=[0.02,0.05,0.08,0.12]
recs=[]
for m in con.execute("select market_id,title,league,starts_at from markets").fetchall():
    mid=m['market_id']
    if mid not in res or mid not in snaps: continue
    cand+=1
    parts=m['title'].split(' vs. ')
    if len(parts)!=2: continue
    f=fd.get(f"{norm(parts[0])}|{norm(parts[1])}")
    if not f: continue
    matched+=1
    s=f['ph']+f['pd']+f['pa']; ph,pd,pa=f['ph']/s,f['pd']/s,f['pa']/s
    q=snaps[mid]
    for o,pb in (('home',ph),('draw',pd),('away',pa)):
        ask=float(q[o]['best_ask'])
        recs.append({'mid':mid,'outcome':o,'edge':pb-ask,'ask':ask,'win':res[mid]==o})
print(f'our settled+priced: {cand}, matched to fd: {matched} ({(matched/cand if cand else 0):.0%})')

print(f"{'阈值':>6} {'注数':>4} {'命中':>4} {'命中率':>7} {'ROI':>8} {'PnL@15$':>8}")
for th in THRESH:
    b=[r for r in recs if r['edge']>th]
    n=len(b); hits=sum(1 for r in b if r['win'])
    pnl=sum((1-r['ask'])/r['ask'] if r['win'] else -1.0 for r in b)
    roi=pnl/n*100 if n else 0
    print(f"{th:>6} {n:>4} {hits:>4} {(hits/n if n else 0):>7.1%} {roi:>+8.1f}% {pnl*15:>+8.0f}")
# 对照: 全买热门
fav=[min(recs, key=lambda r: r['ask']) for _ in [0]] if False else None
EOF_GUARD=0
