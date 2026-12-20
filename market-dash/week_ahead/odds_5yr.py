"""Empirical week odds in VIX-sigma units, 5 yrs QQQ daily + VIX. Usage: odds_5yr.py <qqq_candle_history.json> <vix_history.csv>"""
import json, sys, csv, datetime as dt, math, collections
q = json.load(open(sys.argv[1]))['daily']
bars = sorted(((dt.datetime.fromtimestamp(b['time'], dt.timezone.utc) + dt.timedelta(hours=12)).date(), b) for b in q)
vix = {dt.datetime.strptime(r['DATE'], '%m/%d/%Y').date(): float(r['CLOSE']) for r in csv.DictReader(open(sys.argv[2]))}
weeks = collections.OrderedDict()
for d, b in bars: weeks.setdefault(d.isocalendar()[:2], []).append((d, b))
K = list(weeks); rows = []
for i in range(1, len(K)):
    prev, cur = weeks[K[i-1]], weeks[K[i]]; ad, ab = prev[-1]
    if ad not in vix: continue
    a = ab['close']; v = vix[ad] / 100; N = len(cur); sw = v * math.sqrt(N / 252)
    hi = max(b['high'] for _, b in cur); lo = min(b['low'] for _, b in cur)
    zc = [math.log(b['close'] / a) / (v * math.sqrt((k + 1) / 252)) for k, (_, b) in enumerate(cur)]
    rows.append(dict(era='A' if ad.year <= 2024 else 'B', N=N, up=(hi / a - 1) / sw, dn=(1 - lo / a) / sw, R=(hi - lo) / (a * sw), zc=zc))
def q_(xs, p): xs = sorted(xs); i = p * (len(xs) - 1); f = int(i); return xs[f] + (xs[min(f + 1, len(xs) - 1)] - xs[f]) * (i - f)
out = {}
for tag, R in (('all', rows), ('A 2022-24', [r for r in rows if r['era'] == 'A']), ('B 2025-26', [r for r in rows if r['era'] == 'B'])):
    z = [x for r in R for x in r['zc']]
    cone = {p: round(q_(z, p), 3) for p in (0.025, 0.10, 0.25, 0.5, 0.75, 0.90, 0.975)}
    touch_up = {x: round(sum(r['up'] >= x for r in R) / len(R), 3) for x in (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0)}
    touch_dn = {x: round(sum(r['dn'] >= x for r in R) / len(R), 3) for x in (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0)}
    rng = {p: round(q_([r['R'] for r in R], p), 3) for p in (0.10, 0.25, 0.5, 0.75, 0.90)}
    out[tag] = dict(weeks=len(R), cone=cone, touch_up=touch_up, touch_dn=touch_dn, range_q=rng,
                    up=sorted(round(r['up'], 3) for r in R), dn=sorted(round(r['dn'], 3) for r in R), R=sorted(round(r['R'], 3) for r in R))
    print(tag, len(R), 'cone', cone, '\n  up', touch_up, '\n  dn', touch_dn, '\n  range', rng)
json.dump(out, open('odds_5yr.json', 'w'))
