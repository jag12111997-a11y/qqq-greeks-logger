#!/usr/bin/env python3
"""Nov 29 ui agent: merge quant project summaries into quant_lab.json (the QQQ -> Options "Quant lab" card).

Usage:  python3 market-dash/quant_lab_update.py /home/claude/mine/quant/B1/summary.json [more summary.json ...]

Each summary.json may hold one project or several:
  {"id": "B1", "status": "fails", "one_line": "...", "updated": "2026-12-01"}
  {"id": ["A1", "A3"], "status": ...}                       same result for several rows
  {"projects": [{"id": "C1", ...}, {"id": "H1", ...}]}      or {"projects": {"C1": {...}, "H1": {...}}}
If "id" is missing, the parent folder name is used (quant/B1/summary.json -> B1).
"one_line" may also be given as "result", "headline" or "summary". Only status, one_line and updated change;
"updated" defaults to today. Unknown ids and unknown statuses are reported and skipped (nothing else is touched).
"""
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.join(HERE, "quant_lab.json")
STATUSES = {"queued", "running", "holds", "weak", "fails", "too few", "built"}


def entries(path):
    with open(path, encoding="utf-8") as f:
        j = json.load(f)
    folder = os.path.basename(os.path.dirname(os.path.abspath(path)))
    if isinstance(j, dict) and "projects" in j:
        P = j["projects"]
        items = [dict(v, id=k) for k, v in P.items()] if isinstance(P, dict) else list(P)
    elif isinstance(j, list):
        items = j
    else:
        items = [j]
    for it in items:
        ids = it.get("id") or folder
        for i in (ids if isinstance(ids, list) else [ids]):
            yield str(i).strip().upper(), it


def main(paths):
    if not paths:
        print(__doc__)
        return 1
    with open(LAB, encoding="utf-8") as f:
        lab = json.load(f)
    rows = {p["id"]: p for p in lab.get("projects", [])}
    today = datetime.date.today().isoformat()
    changed = 0
    for path in paths:
        try:
            got = list(entries(path))
        except Exception as e:  # bad file: report, keep going
            print("skip %s: %s" % (path, e))
            continue
        for pid, it in got:
            if pid not in rows:
                print("skip %s: no project %s in quant_lab.json" % (path, pid))
                continue
            st = str(it.get("status", rows[pid]["status"])).strip().lower()
            if st not in STATUSES:
                print("skip %s %s: status %r is not one of %s" % (path, pid, st, " | ".join(sorted(STATUSES))))
                continue
            line = next((it[k] for k in ("one_line", "result", "headline", "summary") if isinstance(it.get(k), str)), rows[pid].get("one_line", ""))
            row = rows[pid]
            row["status"], row["one_line"], row["updated"] = st, line.strip(), str(it.get("updated") or today)[:10]
            changed += 1
            print("%s -> %s%s" % (pid, st, (" · " + row["one_line"]) if row["one_line"] else ""))
    if changed:
        lab["updated"] = max([lab.get("updated", "")] + [p.get("updated", "") for p in lab["projects"]])
        tmp = LAB + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(lab, indent=1, ensure_ascii=False) + "\n")
        os.replace(tmp, LAB)
    print("%d row(s) updated in %s" % (changed, LAB))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
