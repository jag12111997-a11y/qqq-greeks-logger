#!/usr/bin/env python3
"""Read the Morning: add each new session's daily rows by itself (Dec 26, 2026). No network.

Appends to rtm_src/qqq_vix_daily.csv and rtm_src/qqq_mornings_1h.csv every session after the last row, from files the site
already saves: market-dash/history/<day>.json (full-market 1-min candles) and market-dash/archive/<day>/vix_live.json.
Checked against the hand-added Yahoo rows for Dec 4-18: prices within $0.18, VIX within 0.12.
VIX close: that day's last saved value if it was read after 4:00 PM ET, else the previous close in the next session's file.
A day whose VIX close isn't known yet waits for the next run, so rows are only ever appended, in order. Prints what it wrote.
"""
import csv
import datetime as dt
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
MD = os.path.join(os.path.dirname(HERE), 'market-dash')
DAILY, MORN = (os.path.join(HERE, 'rtm_src', f) for f in ('qqq_vix_daily.csv', 'qqq_mornings_1h.csv'))


def jload(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None


def last_date(p):
    return [r['date'] for r in csv.DictReader(open(p))][-1]


def main():
    hist = sorted(f[:10] for f in os.listdir(os.path.join(MD, 'history')) if f.startswith('20') and f.endswith('.json'))
    vix = {d: jload(os.path.join(MD, 'archive', d, 'vix_live.json')) for d in hist}

    def vix_close(d):
        v = vix.get(d)
        if v and v.get('last') and str(v.get('src_time') or '') >= d + 'T21:00':
            return float(v['last'])
        nxt = [x for x in hist if x > d]
        n = vix.get(nxt[0]) if nxt else None
        if not nxt:
            return None                                     # newest day: wait for the next session
        last, pc = (v or {}).get('last'), (n or {}).get('prev_close')
        before = [x for x in hist if x < d]
        old = (vix.get(before[-1]) or {}).get('last') if before else None
        if pc and not (last and old and abs(pc - old) < 0.005 and abs(last - old) >= 0.005):
            return float(pc)
        return float(last) if last else (float(pc) if pc else None)   # stale prev_close (Dec 23 repeated Dec 21's): use the day's own value

    start, added = last_date(DAILY), []
    for d in [x for x in hist if x > start]:
        C = (jload(os.path.join(MD, 'history', d + '.json')) or {}).get('candles') or []
        v = vix_close(d)
        if v is None and d == hist[-1]:
            print('waiting on', d, '(no VIX close yet)')
            break
        if v is None or len(C) < 200:
            print('SKIPPED', d, '(no VIX saved)' if v is None else '(short session file)')   # one bad day never stalls the rest
            continue
        with open(DAILY, 'a') as f:
            f.write('%s,%.4f,%.4f,%.4f,%.4f,%.2f\n' % (d, C[0]['open'], max(c['high'] for c in C), min(c['low'] for c in C), C[-1]['close'], v))
        if d > last_date(MORN):
            m = C[:180]
            with open(MORN, 'a') as f:
                f.write('%s,%.4f,%.4f,%.4f,%.4f,%.4f\n' % (d, m[0]['open'], max(c['high'] for c in m), min(c['low'] for c in m), m[-1]['close'], C[59]['close']))
        added.append(d)
    print('added', added or 'nothing')


if __name__ == '__main__':
    main()
