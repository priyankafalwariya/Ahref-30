"""Rank tracking from Google Search Console (replaces Ahrefs Rank Tracker).

Uses your real Google data: average position, clicks, impressions per query,
compared week over week, with history stored in SQLite for trend lines.
"""
import math
import sqlite3
from datetime import timedelta

from common import write_csv
from gsc_client import date_window, get_service, query


def compare_periods(cur_rows, prev_rows, min_impr=10, top_n=20):
    cur = {r["query"]: r for r in cur_rows}
    prev = {r["query"]: r for r in prev_rows}
    rows = []
    for q, r in cur.items():
        if r["impressions"] < min_impr:
            continue
        p = prev.get(q)
        rows.append({
            "query": q, "clicks": r["clicks"], "impressions": r["impressions"],
            "ctr": r["ctr"], "position": r["position"],
            "prev_position": p["position"] if p else None,
            "change": (p["position"] - r["position"]) if p else None,  # + = moved up
            "clicks_change": r["clicks"] - (p["clicks"] if p else 0),
        })
    weight = lambda r: abs(r["change"]) * math.sqrt(r["impressions"])
    moved = [r for r in rows if r["change"] is not None]
    gainers = sorted([r for r in moved if r["change"] >= 0.5], key=weight, reverse=True)[:top_n]
    losers = sorted([r for r in moved if r["change"] <= -0.5], key=weight, reverse=True)[:top_n]
    new = sorted([r for r in rows if r["change"] is None], key=lambda r: -r["impressions"])[:top_n]
    lost = sorted(
        [{"query": q, "prev_position": p["position"], "prev_impressions": p["impressions"],
          "prev_clicks": p["clicks"]}
         for q, p in prev.items() if p["impressions"] >= min_impr and q not in cur],
        key=lambda r: -r["prev_impressions"])[:top_n]
    rows.sort(key=lambda r: -r["clicks"])
    return {"rows": rows, "gainers": gainers, "losers": losers, "new": new, "lost": lost}


def _totals(daily):
    clicks = sum(d["clicks"] for d in daily)
    impr = sum(d["impressions"] for d in daily)
    pos = sum(d["position"] * d["impressions"] for d in daily) / impr if impr else None
    return {"clicks": clicks, "impressions": impr, "ctr": clicks / impr if impr else 0, "position": pos}


def save_history(db_path, period_end, rows):
    con = sqlite3.connect(db_path)
    con.execute("""CREATE TABLE IF NOT EXISTS rankings (
        period_end TEXT, query TEXT, clicks REAL, impressions REAL, ctr REAL, position REAL,
        PRIMARY KEY (period_end, query))""")
    con.executemany("INSERT OR REPLACE INTO rankings VALUES (?,?,?,?,?,?)",
                    [(period_end, r["query"], r["clicks"], r["impressions"], r["ctr"], r["position"])
                     for r in rows])
    con.commit()
    con.close()


def tracked_history(db_path, keywords, limit=8):
    con = sqlite3.connect(db_path)
    out = {}
    for kw in keywords:
        cur = con.execute("SELECT period_end, position FROM rankings WHERE query=? "
                          "ORDER BY period_end DESC LIMIT ?", (kw.lower(), limit))
        out[kw] = list(reversed(cur.fetchall()))
    con.close()
    return out


def run(cfg, service=None):
    rc = cfg.get("rank_tracking", {})
    days, min_impr = rc.get("period_days", 7), rc.get("min_impressions", 10)
    service = service or get_service(cfg)
    prop = cfg["site"]["gsc_property"]

    cs, ce = date_window(days)
    pe = cs - timedelta(days=1)
    ps = pe - timedelta(days=days - 1)
    cur = query(service, prop, cs, ce, ["query"])
    prev = query(service, prop, ps, pe, ["query"])
    daily = sorted(query(service, prop, ps, ce, ["date"]), key=lambda d: d["date"])

    result = compare_periods(cur, prev, min_impr)
    result["period"] = (cs.isoformat(), ce.isoformat())
    result["prev_period"] = (ps.isoformat(), pe.isoformat())
    result["daily"] = daily
    result["totals"] = _totals([d for d in daily if d["date"] >= cs.isoformat()])
    result["prev_totals"] = _totals([d for d in daily if d["date"] <= pe.isoformat()])

    cur_map = {r["query"]: r for r in cur}
    prev_map = {r["query"]: r for r in prev}
    db = cfg["_data"] / "history.db"
    save_history(db, ce.isoformat(), result["rows"])
    tracked_kws = rc.get("tracked_keywords") or []
    hist = tracked_history(db, tracked_kws)
    result["tracked"] = []
    for kw in tracked_kws:
        c, p = cur_map.get(kw.lower()), prev_map.get(kw.lower())
        result["tracked"].append({
            "query": kw,
            "position": c["position"] if c else None,
            "prev_position": p["position"] if p else None,
            "change": (p["position"] - c["position"]) if c and p else None,
            "clicks": c["clicks"] if c else 0,
            "impressions": c["impressions"] if c else 0,
            "history": hist.get(kw, []),
        })
    result["csv"] = str(write_csv(cfg["_out"] / f"rankings_{ce.isoformat()}.csv", result["rows"],
                                  ["query", "clicks", "impressions", "ctr", "position",
                                   "prev_position", "change", "clicks_change"]))
    return result
