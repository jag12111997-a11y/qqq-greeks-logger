#!/usr/bin/env python3
"""Read the Morning data. Writes free-throws/rtm.json for the "Read the Morning" drill.

Usage (from the repo root, no network needed):  python3 free-throws/rtm_build.py
  optional: --root <repo root with data/ and market-dash/>  (default: parent of this folder)

Inputs
  free-throws/rtm_src/qqq_vix_daily.csv    QQQ daily OHLC (consolidated, Yahoo) + ^VIX close, 2021-01 ->
  free-throws/rtm_src/qqq_mornings_1h.csv  QQQ 6:30-9:30 PT morning from the first three 1h bars (Yahoo), 2024-01-24 ->
     (the repo has no VIX history and its daily bars are IEX, so these two were pulled once and committed;
      append rows to extend them)
  market-dash/history/<date>.json          SIP 1-min candles (the same ones the simulator plays)
  market-dash/story_history.json           story phases (first RIDE = the "first clean ride")
  data/<date>/am/qqq_greeks_{calls,puts}_<date>_am.csv   0DTE chain, every minute
  free-throws/pool.json                    which days the simulator has (rtm.json uses the same day ids)

Output  rtm.json = { days: {<id>: {card, out, opt}}, buckets: {...} }
  card : what is known by 6:25 PT. The gap uses the 6:30 open as the stand-in for the 6:25 pre-market print.
  out  : what happened 6:30-9:00 PT (day type, range, gap fill by 9:30, option facts at the first ride).
  buckets: "days like this" tables with a count n on every number.
Definitions follow RTM_QUANT.md (trend morning = 6:30-9:00 net move >= 50% of the morning range).
"""
import csv, json, os, sys, math, hashlib, statistics, datetime as dt
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if '--root' in sys.argv: ROOT = os.path.abspath(sys.argv[sys.argv.index('--root') + 1])
SRC = os.path.join(HERE, 'rtm_src')
PT = ZoneInfo('America/Los_Angeles'); UTC = dt.timezone.utc
SALT = 'free-throws-v1'                     # same as build_pack.py -> same day ids
LATE = {'2026-11-19': 7 * 60 + 32}          # option quotes frozen before 7:32 PT that day (see build_pack.py)
WD = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
GAPC = ['big down', 'down', 'flat', 'up', 'big up']      # >1s down, 0.3-1s down, +-0.3s, 0.3-1s up, >1s up
TIERS = [('atm', 'ATM', (0,), 0), ('n12', '$1\u20132 OTM', (1, 2), 2), ('n35', '$3\u20135 OTM', (3, 4, 5), 4), ('lotto', 'Lotto', tuple(range(6, 11)), 7)]
HOLDS = [('h1', 5), ('h2', 20), ('h3', 45)]  # "<10 min" sells at +5, "10-30" at +20, "30+" at +45 (or 9:00)


def r2(x, n=2):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(x, n)


def med(a):
    a = [x for x in a if x is not None]
    return statistics.median(a) if a else None


def mean(a):
    a = [x for x in a if x is not None]
    return sum(a) / len(a) if a else None


def gap_class(g):        # same bins as RTM_QUANT (pd.cut, right-inclusive)
    if g <= -1: return 0
    if g <= -0.3: return 1
    if g <= 0.3: return 2
    if g <= 1: return 3
    return 4


# ---------------------------------------------------------------- daily features (info through the prior close)
def load_daily():
    rows = [r for r in csv.DictReader(open(os.path.join(SRC, 'qqq_vix_daily.csv')))]
    D = []
    for r in rows:
        D.append(dict(date=r['date'], o=float(r['open']), h=float(r['high']), l=float(r['low']), c=float(r['close']), vix=float(r['vix_close'])))
    a12, a26 = 2 / 13, 2 / 27
    e12 = e26 = None
    for i, d in enumerate(D):
        e12 = d['c'] if e12 is None else a12 * d['c'] + (1 - a12) * e12
        e26 = d['c'] if e26 is None else a26 * d['c'] + (1 - a26) * e26
        d['macd_t'] = e12 - e26                     # through this day's close
        d['sma50_t'] = sum(x['c'] for x in D[i - 49:i + 1]) / 50 if i >= 49 else None
        d['tr'] = d['h'] - d['l'] if i == 0 else max(d['h'] - d['l'], abs(d['h'] - D[i - 1]['c']), abs(d['l'] - D[i - 1]['c']))
    for i, d in enumerate(D):
        if i < 50: continue
        p, pp = D[i - 1], D[i - 2]
        d['pc'] = p['c']; d['vix_p'] = p['vix']
        d['sig'] = p['vix'] / 100 / math.sqrt(252) * p['c']
        d['gap'] = d['o'] - p['c']; d['gap_s'] = d['gap'] / d['sig']
        d['vix_chg'] = p['vix'] - pp['vix']
        d['prng_s'] = (p['h'] - p['l']) / d['sig']
        d['pret_s'] = (p['c'] - pp['c']) / d['sig']
        d['above50'] = p['c'] > p['sma50_t']; d['sma50'] = p['sma50_t']
        d['macd'] = p['macd_t']; d['macd_pos'] = p['macd_t'] > 0
        d['trend'] = 'up' if d['above50'] and d['macd_pos'] else ('down' if not d['above50'] and not d['macd_pos'] else 'mixed')
        d['atr5'] = sum(x['tr'] for x in D[i - 5:i]) / 5
        d['wd'] = dt.date.fromisoformat(d['date']).weekday()
        d['i'] = i
    return D


# ---------------------------------------------------------------- 728 hourly mornings (6:30-9:30 PT)
def hourly_set(DD):
    M = []
    for r in csv.DictReader(open(os.path.join(SRC, 'qqq_mornings_1h.csv'))):
        d = DD.get(r['date'])
        if not d or 'sig' not in d or d['date'] < '2021-12-15': continue
        O, H, L, C = (float(r[k]) for k in ('open', 'high', 'low', 'close'))
        R = H - L
        eff = abs(C - O) / R if R > 0 else 0
        fill = (L <= d['pc']) if d['gap'] > 0 else (H >= d['pc'])
        M.append(dict(date=r['date'], gc=gap_class(d['gap_s']), vr=d['vix_chg'] > 0.5, trend=eff >= 0.5, up=C > O,
                      rng_s=R / d['sig'], fill=fill, ts=d['trend'], wide=d['prng_s'] > 2.5, dump_setup=d['pret_s'] < -0.3 and d['gap_s'] < -0.3))
    return M


def bucket_stats(rows):
    n = len(rows)
    if not n: return dict(n=0)
    tu = sum(r['trend'] and r['up'] for r in rows); td = sum(r['trend'] and not r['up'] for r in rows)
    return dict(n=n, trend=r2((tu + td) / n, 3), trend_up=r2(tu / n, 3), trend_dn=r2(td / n, 3), chop=r2(1 - (tu + td) / n, 3),
                rng=r2(med([r['rng_s'] for r in rows]), 2), fill=r2(sum(r['fill'] for r in rows) / n, 3))


# ---------------------------------------------------------------- 1-min mornings + story ride
def hm(t):
    h, m = t.split(':'); return int(h) * 60 + int(m)


def candles(date):
    p = os.path.join(ROOT, 'market-dash', 'history', date + '.json')
    if not os.path.exists(p): return []
    out = []
    for c in json.load(open(p)).get('candles', []):
        t = dt.datetime.fromtimestamp(c['time'], PT)
        out.append(dict(mn=t.hour * 60 + t.minute, o=c['open'], h=c['high'], l=c['low'], c=c['close'], v=c.get('volume', 0)))
    return out


def first_ride(st):
    if not st: return None
    ph = st['phases']
    for i, p in enumerate(ph):
        if p['phase'] == 'RIDE':
            start, side, end, endph = hm(p['at']), p['side'], None, None
            for q in ph[i + 1:]:
                if q['phase'] != 'RIDE' or q['side'] != side: end, endph = hm(q['at']) + 2, q['phase']; break   # known when that 2-min bar closes
            if end is None: end, endph = 540, 'none by 9:00'
            return start + 2, side, end, endph            # entry when the 2-min bar closes
    return None


def morning(date, d, story):
    cs = candles(date)
    m = [c for c in cs if 390 <= c['mn'] < 540]
    if len(m) < 140: return None
    O, C9 = m[0]['o'], m[-1]['c']
    H = max(c['h'] for c in m); L = min(c['l'] for c in m); R = H - L
    eff = abs(C9 - O) / R
    t3 = 'trend up' if eff >= 0.5 and C9 > O else ('trend down' if eff >= 0.5 and C9 < O else 'chop')
    m930 = [c for c in cs if 390 <= c['mn'] < 570]
    gap = O - d['pc']
    filled = (min(c['l'] for c in m930) <= d['pc']) if gap > 0 else (max(c['h'] for c in m930) >= d['pc'])
    # adverse move from the open before the morning's main move
    up_x, dn_x = H - O, O - L
    if up_x >= dn_x:
        tx = max(range(len(m)), key=lambda j: (m[j]['h'], -j)); mae = O - min(c['l'] for c in m[:tx + 1])
    else:
        tx = max(range(len(m)), key=lambda j: (-m[j]['l'], -j)); mae = max(c['h'] for c in m[:tx + 1]) - O
    st = story.get(date)
    ride = first_ride(st)
    c7 = [c for c in m if c['mn'] <= 419][-1]['c']
    return dict(open=O, close9=C9, hi=H, lo=L, rng=R, rng_s=R / d['sig'], eff=eff, t3=t3, up=C9 > O, filled=filled,
                mae_main=max(mae, 0), main_side=1 if up_x >= dn_x else -1, first30_up=c7 > O,
                by_nine=st['by_nine'] if st else None, ride=ride)


# ---------------------------------------------------------------- option chain (opts.py logic, stdlib)
def load_chain(date, side):
    p = os.path.join(ROOT, 'data', date, 'am', f'qqq_greeks_{side}_{date}_am.csv')
    if not os.path.exists(p): return None
    rows = {}
    for r in csv.DictReader(open(p)):
        if r.get('expiration') != date: continue
        t = dt.datetime.strptime(r['run_time'][:19], '%Y-%m-%d %H:%M:%S').replace(tzinfo=UTC).astimezone(PT)
        mn = t.hour * 60 + t.minute
        if mn < 390 or mn > 545: continue
        try:
            k = float(r['strike']); bid = float(r['bid']) if r['bid'] not in ('', None) else None
            ask = float(r['ask']) if r['ask'] not in ('', None) else None
            dl = float(r['delta']) if r.get('delta') not in ('', None) else None; spot = float(r['spot'])
        except ValueError:
            continue
        rows[(mn, k)] = dict(bid=bid, ask=ask, delta=dl, spot=spot)     # keep last per (minute, strike)
    return rows


def opt_paths(chain, entry, side, end, horizon=540, offs=range(0, 11)):
    """Buy at the ask at the first logged minute >= entry (within 2 min). Bid path to 9:00. Returns {off: facts}."""
    if not chain: return {}
    mins = sorted({mn for mn, _ in chain})
    e = [x for x in mins if x >= entry]
    if not e or e[0] - entry > 2: return {}
    em = e[0]
    snap = {k: v for (mn, k), v in chain.items() if mn == em}
    if not snap: return {}
    spot = next(iter(snap.values()))['spot']
    atm = round(spot)
    out = {}
    for off in offs:
        k = atm + off if side == 1 else atm - off
        s0 = snap.get(float(k))
        if not s0 or not s0['ask'] or s0['ask'] <= 0: continue
        ask0 = s0['ask']
        path = sorted((mn, v['bid']) for (mn, kk), v in chain.items() if kk == float(k) and em <= mn <= horizon)
        if len(path) < 10: continue
        b, last = [], None
        for mn, bid in path:                                   # ffill the bid
            if bid is not None and not math.isnan(bid): last = bid
            b.append((mn, last))
        b = [(mn, x) for mn, x in b if x is not None]
        if not b: continue
        pk = max(x for _, x in b); pk_m = next(mn for mn, x in b if x == pk)
        pre_min = min(x for mn, x in b if mn <= pk_m)

        def at(mm):
            v = [x for mn, x in b if mn <= mm]
            return v[-1] if v else None
        rets = {}
        for key, h in HOLDS: rets[key] = at(min(em + h, horizon)) / ask0 - 1
        rets['rx'] = at(min(max(end, em), horizon)) / ask0 - 1      # ride already over at the fill: sell at once
        rets['r9'] = at(horizon) / ask0 - 1
        out[off] = dict(k=k, off=off, ask=ask0, delta=s0['delta'], em=em, pk=pk / ask0 - 1, pk_min=pk_m - em,
                        mae_c=(ask0 - pre_min) * 100, **rets)
    return out


def tier_pick(paths, offs, rep):
    if rep in paths: return paths[rep]
    c = [o for o in offs if o in paths]
    return paths[min(c, key=lambda o: abs(o - rep))] if c else None


def pack(f):
    if not f: return None
    a = f['ask']; bid = lambda r: r2(a * (1 + r))          # exit bids (0.00), so the browser does whole-contract math
    return dict(k=f['k'], off=f['off'], ask=r2(a), delta=r2(abs(f['delta']) if f['delta'] is not None else None),
                h1=bid(f['h1']), h2=bid(f['h2']), h3=bid(f['h3']), rx=bid(f['rx']), r9=bid(f['r9']),
                pk=bid(f['pk']), pk_min=f['pk_min'], mae=r2(f['mae_c'], 0))


# ---------------------------------------------------------------- main
def main():
    D = load_daily(); DD = {d['date']: d for d in D}
    story = json.load(open(os.path.join(ROOT, 'market-dash', 'story_history.json')))['days']
    pool = json.load(open(os.path.join(HERE, 'pool.json')))['days']
    pool_ids = {p['id']: p for p in pool}

    # --- 728 hourly mornings: gap class x VIX rose
    M = hourly_set(DD)
    B10 = {}
    for g in range(5):
        for vr in (False, True):
            B10[f'{g}{int(vr)}'] = bucket_stats([r for r in M if r['gc'] == g and r['vr'] == vr])
    by_gap = {str(g): bucket_stats([r for r in M if r['gc'] == g]) for g in range(5)}
    by_trend = {t: bucket_stats([r for r in M if r['ts'] == t]) for t in ('up', 'mixed', 'down')}
    by_vix = {str(int(v)): bucket_stats([r for r in M if r['vr'] == v]) for v in (False, True)}
    by_wide = bucket_stats([r for r in M if r['wide']])
    dump = bucket_stats([r for r in M if r['dump_setup']])
    allM = bucket_stats(M)

    # --- weekday from the 5-yr daily (close > open)
    D5 = [d for d in D if 'sig' in d and '2021-12-15' <= d['date']]
    wk = {}
    for w in range(5):
        xs = [d for d in D5 if d['wd'] == w]
        wk[WD[w]] = dict(n=len(xs), up=r2(sum(d['c'] > d['o'] for d in xs) / len(xs), 3))
    wk['all'] = dict(n=len(D5), up=r2(sum(d['c'] > d['o'] for d in D5) / len(D5), 3))

    # --- 1-min mornings (all history days) + option rides
    hist = sorted(os.path.basename(x)[:10] for x in os.listdir(os.path.join(ROOT, 'market-dash', 'history')) if x[:2] == '20' and x.endswith('.json'))
    X, P = {}, {}
    for date in hist:
        d = DD.get(date)
        if not d or 'sig' not in d: continue
        mo = morning(date, d, story)
        if not mo: continue
        X[date] = mo
        rd = mo['ride']
        if rd:
            entry, side, end, _ = rd
            if date in LATE and entry < LATE[date]: continue          # frozen quotes: no honest entry price
            calls, puts = load_chain(date, 'calls'), load_chain(date, 'puts')
            P[date] = {side: opt_paths(calls if side == 1 else puts, entry, side, end),
                       -side: opt_paths(puts if side == 1 else calls, entry, -side, end)}

    # --- 2x2 (VIX rose x |gap| > 0.5 sigma): mornings + option rides by tier (ride side, story exit)
    def cell(date):
        d = DD[date]; return f"{int(d['vix_chg'] > 0.5)}{int(abs(d['gap_s']) > 0.5)}"
    B4 = {}
    for key in ('00', '01', '10', '11'):
        ds = [x for x in X if cell(x) == key]
        mt = [X[x] for x in ds]
        c = dict(n=len(mt), trend=r2(sum(m['t3'] != 'chop' for m in mt) / len(mt), 3) if mt else None,
                 rng=r2(med([m['rng_s'] for m in mt]), 2))
        for tid, _, offs, _ in TIERS:
            rows = [P[x][X[x]['ride'][1]][o] for x in ds if x in P for o in offs if o in P[x][X[x]['ride'][1]]]
            nd = len({x for x in ds if x in P and any(o in P[x][X[x]['ride'][1]] for o in offs)})
            c[tid] = dict(days=nd, n=len(rows), mean=r2(mean([r['rx'] for r in rows]), 3),
                          win=r2(sum(r['rx'] > 0 for r in rows) / len(rows), 3) if rows else None,
                          pk_min=r2(med([r['pk_min'] for r in rows]), 0), mae=r2(med([r['mae_c'] for r in rows]), 0))
        B4[key] = c

    # --- Dec 26: option guidance for the 6:25 card = the same 2x2, first-ride side, sold when the ride ends, WITHOUT the day itself
    def like(date):
        ds = [x for x in X if x != date and x in P and cell(x) == cell(date)]
        o = dict(n=0)
        for tid, _, offs, _ in TIERS[:3]:
            by = [[P[x][X[x]['ride'][1]][k] for k in offs if k in P[x][X[x]['ride'][1]]] for x in ds]
            by = [b for b in by if b]
            if not by: continue
            o['n'] = max(o['n'], len(by))
            o[tid] = dict(mean=r2(mean([mean([r['rx'] for r in b]) for b in by]), 3), win=r2(sum(mean([r['rx'] for r in b]) > 0 for b in by) / len(by), 3),
                          pk=r2(med([med([r['pk_min'] for r in b]) for b in by]), 0), dip=r2(med([med([r['mae_c'] for r in b]) for b in by]), 0))
        return o

    # --- per pack day
    days = {}
    for date in hist:
        did = hashlib.sha1((SALT + date).encode()).hexdigest()[:10]
        if did not in pool_ids or date not in X: continue
        d, mo = DD[date], X[date]
        i = d['i']
        O = mo['open']; gap = O - d['pc']; gs = gap / d['sig']; gc = gap_class(gs)
        strip = []
        for p in D[i - 10:i]:
            strip.append([r2(p['o']), r2(p['h']), r2(p['l']), r2(p['c']), r2(p['sma50_t'])])
        card = dict(wd=WD[d['wd']], open=r2(O), pc=r2(d['pc']), gap=r2(gap), gap_s=r2(gs), gc=gc,
                    vix=r2(d['vix_p']), vix_chg=r2(d['vix_chg']), vix_rose=d['vix_chg'] > 0.5,
                    sig=r2(d['sig']), atr5=r2(d['atr5']), trend=d['trend'], above50=d['above50'], macd_pos=d['macd_pos'],
                    sma50=r2(d['sma50']), macd=r2(d['macd'], 3), prng_s=r2(d['prng_s']), prior_wide=d['prng_s'] > 2.5,
                    pret_s=r2(d['pret_s']), monday=d['wd'] == 0, b10=f"{gc}{int(d['vix_chg'] > 0.5)}",
                    b4=f"{int(d['vix_chg'] > 0.5)}{int(abs(gs) > 0.5)}", strip=strip, like=like(date))
        dump_setup = d['pret_s'] < -0.3 and gs < -0.3
        label = 'chop' if mo['t3'] == 'chop' else ('dump' if mo['t3'] == 'trend down' and dump_setup else 'trend')
        out = dict(t3=mo['t3'], label=label, dump_setup=dump_setup, dir='up' if mo['up'] else 'down',
                   net=r2(mo['close9'] - O), rng=r2(mo['rng']), rng_s=r2(mo['rng_s']), bigger=mo['rng'] >= d['sig'],
                   filled=mo['filled'], story=mo['by_nine'], mae_main=r2(mo['mae_main']), first30_up=mo['first30_up'])
        opt = None
        rd = mo['ride']
        if rd:
            entry, side, end, endph = rd
            opt = dict(side=side, entry=entry - 390, end=min(end, 540) - 390, endph=endph)
            if date in P:
                for sd, nm in ((side, 'ride'), (-side, 'other')):
                    opt[nm] = {tid: pack(tier_pick(P[date][sd], offs, rep)) for tid, _, offs, rep in TIERS}
                em = next((v['em'] for v in P[date][side].values()), None)
                opt['em'] = em - 390 if em is not None else None
            else:
                opt['note'] = 'Option quotes were frozen before this ride started.' if date in LATE else 'No option quotes at the ride entry.'
        days[did] = dict(card=card, out=out, opt=opt, held=pool_ids[did]['held'])

    res = dict(built=dt.datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC'),
               notes=dict(gap='The 6:30 open stands in for the 6:25 pre-market price.',
                          sigma='sigma = prior VIX close / 100 / sqrt(252) x prior close',
                          trend='Trend morning = 6:30-9:00 net move is at least half of the morning range. Otherwise chop.',
                          holds='<10 min sells 5 min after entry, 10-30 at 20 min, 30+ at 45 min (or 9:00). Per-day h1/h2/h3/rx/r9/pk are exit bids; mae = $ per contract the bid fell below the ask before the peak.',
                          tiers='ATM, $2 OTM, $4 OTM and $7 OTM stand for ATM / $1-2 / $3-5 / lotto on each day. Bucket tables average every strike in the tier.'),
               tiers=[dict(id=t[0], name=t[1], offs=list(t[2]), rep=t[3]) for t in TIERS],
               buckets=dict(b10=B10, by_gap=by_gap, by_trend=by_trend, by_vix=by_vix, by_wide=by_wide, dump=dump, all=allM, weekday=wk, b4=B4,
                            span=dict(hourly=[M[0]['date'][:7], M[-1]['date'][:7]], hourly_n=len(M), daily_n=len(D5),
                                      intra_n=len(X), opt_days=sum(1 for x in P.values() if any(x.values())))),
               days=days)
    json.dump(res, open(os.path.join(HERE, 'rtm.json'), 'w'), separators=(',', ':'))
    print('days', len(days), 'hourly mornings', len(M), '1-min mornings', len(X), 'option ride days', res['buckets']['span']['opt_days'])
    return res


if __name__ == '__main__':
    main()
