"""Keyword research (replaces Ahrefs Keywords Explorer for your own site).

1. Opportunities from your Search Console data:
   - striking distance: positions 4-20 with real impressions
   - low CTR: ranking on page 1 but under-clicked (rewrite title/meta)
   - cannibalization: several of your pages competing for one query
2. New ideas from Google autocomplete for your seed topics, flagged as
   'ranking' or 'gap' depending on whether you already appear for them.
"""
import time
from collections import defaultdict

import requests

from common import write_csv
from gsc_client import date_window, get_service, query

# Rough industry benchmarks for organic CTR by position. Approximate; use as a guide only.
EXPECTED_CTR = {1: 0.28, 2: 0.15, 3: 0.10, 4: 0.07, 5: 0.05,
                6: 0.04, 7: 0.03, 8: 0.025, 9: 0.02, 10: 0.02}
PREFIXES = ["how", "what", "why", "best", "is", "can"]
SUFFIXES = ["vs", "for", "near me", "cost", "alternative", "tools", "examples"]


def find_opportunities(rows, cfg):
    kc = cfg.get("keywords", {})
    sd = kc.get("striking_distance", {})
    lo, hi = sd.get("min_position", 4), sd.get("max_position", 20)
    min_imp = sd.get("min_impressions", 50)

    striking = sorted([r for r in rows if lo <= r["position"] <= hi and r["impressions"] >= min_imp],
                      key=lambda r: -r["impressions"])

    low_ctr = []
    for r in rows:
        pos = round(r["position"])
        if 1 <= pos <= 10 and r["impressions"] >= kc.get("low_ctr_min_impressions", 200):
            exp = EXPECTED_CTR[pos]
            if r["ctr"] < exp * 0.5:
                low_ctr.append({**r, "expected_ctr": exp})
    low_ctr.sort(key=lambda r: -r["impressions"])

    by_q = defaultdict(list)
    for r in rows:
        by_q[r["query"]].append(r)
    cannibal = []
    for q, rs in by_q.items():
        tot = sum(x["impressions"] for x in rs)
        if tot < min_imp:
            continue
        sig = sorted([x for x in rs if x["impressions"] >= 0.1 * tot], key=lambda x: -x["impressions"])
        if len(sig) >= 2:
            cannibal.append({"query": q, "impressions": tot,
                             "pages": [(x["page"], round(x["position"], 1), x["impressions"]) for x in sig]})
    cannibal.sort(key=lambda c: -c["impressions"])
    return {"striking": striking, "low_ctr": low_ctr, "cannibalization": cannibal}


def query_positions(rows):
    agg = defaultdict(lambda: [0.0, 0.0, 0.0])  # weighted pos sum, impressions, clicks
    for r in rows:
        a = agg[r["query"]]
        a[0] += r["position"] * r["impressions"]
        a[1] += r["impressions"]
        a[2] += r["clicks"]
    return {q: {"position": a[0] / a[1] if a[1] else None, "impressions": a[1], "clicks": a[2]}
            for q, a in agg.items()}


def autocomplete(session, q, hl, gl):
    r = session.get("https://suggestqueries.google.com/complete/search",
                    params={"client": "firefox", "q": q, "hl": hl, "gl": gl}, timeout=10)
    r.raise_for_status()
    return r.json()[1]


def expand_seed(seed, session, kc):
    variants = [seed] + [f"{p} {seed}" for p in PREFIXES] + [f"{seed} {s}" for s in SUFFIXES]
    if kc.get("use_alphabet_expansion", True):
        variants += [f"{seed} {c}" for c in "abcdefghijklmnopqrstuvwxyz"]
    ideas, failures = {}, 0
    for v in variants:
        try:
            for s in autocomplete(session, v, kc.get("language", "en"), kc.get("country", "us")):
                ideas.setdefault(s.lower().strip(), v)
        except Exception:
            failures += 1
            if failures >= 5:  # likely rate-limited; stop politely
                break
        time.sleep(kc.get("request_delay_seconds", 0.4))
    return ideas


def run(cfg, service=None, session=None):
    kc = cfg.get("keywords", {})
    service = service or get_service(cfg)
    s, e = date_window(kc.get("period_days", 28))
    rows = query(service, cfg["site"]["gsc_property"], s, e, ["query", "page"])

    result = find_opportunities(rows, cfg)
    result["period"] = (s.isoformat(), e.isoformat())
    qpos = query_positions(rows)

    session = session or requests.Session()
    session.headers.setdefault("User-Agent", "Mozilla/5.0")
    ideas = []
    for seed in kc.get("seeds") or []:
        for kw, src in expand_seed(seed, session, kc).items():
            p = qpos.get(kw)
            ideas.append({"keyword": kw, "seed": seed, "from_query": src,
                          "status": "ranking" if p else "gap",
                          "position": round(p["position"], 1) if p and p["position"] else None,
                          "impressions": p["impressions"] if p else 0})
    ideas.sort(key=lambda i: (i["status"] != "gap", i["seed"], i["keyword"]))
    result["ideas"] = ideas

    out = cfg["_out"]
    write_csv(out / f"striking_distance_{e}.csv", result["striking"],
              ["query", "page", "position", "impressions", "clicks", "ctr"])
    write_csv(out / f"low_ctr_{e}.csv", result["low_ctr"],
              ["query", "page", "position", "impressions", "clicks", "ctr", "expected_ctr"])
    write_csv(out / f"cannibalization_{e}.csv",
              [{"query": c["query"], "impressions": c["impressions"],
                "pages": " | ".join(f"{p} (pos {pos}, {imp:.0f} impr)" for p, pos, imp in c["pages"])}
               for c in result["cannibalization"]], ["query", "impressions", "pages"])
    write_csv(out / f"keyword_ideas_{e}.csv", ideas,
              ["keyword", "seed", "from_query", "status", "position", "impressions"])
    return result
