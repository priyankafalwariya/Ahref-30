"""Builds the HTML report and posts a Slack summary."""
import os
from datetime import date
from html import escape as esc

import requests

CSS = """
:root{--bg:#f7f7f5;--card:#fff;--text:#1d1d1b;--muted:#6b6b66;--line:#e4e4df;--up:#1a7f37;--down:#c62828;
--accent:#2f5bea;--err:#c62828;--warn:#b26a00;--note:#5a6270}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--card:#1f1f1d;--text:#ececea;--muted:#9a9a94;
--line:#33332f;--up:#4cc26a;--down:#ff6b6b;--accent:#7b9bff;--err:#ff6b6b;--warn:#f0a940;--note:#a0a7b4}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:32px 20px}h1{font-size:26px;margin:0 0 4px}
h2{font-size:20px;margin:40px 0 12px;padding-top:8px;border-top:1px solid var(--line)}
h3{font-size:16px;margin:24px 0 8px}.muted{color:var(--muted)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
.card .v{font-size:24px;font-weight:600}.card .l{color:var(--muted);font-size:13px}
.wrap{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:8px 10px;text-align:left;
border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-weight:500}
tr:last-child td{border-bottom:0}td.n{text-align:right;font-variant-numeric:tabular-nums}
.up{color:var(--up)}.down{color:var(--down)}.sev-error{color:var(--err);font-weight:600}
.sev-warning{color:var(--warn);font-weight:600}.sev-notice{color:var(--note)}
.url{word-break:break-all}.errbox{border:1px solid var(--err);border-radius:10px;padding:12px;margin:16px 0}
svg.spark{display:block;width:100%;height:60px}
"""


def n(x, d=0):
    return "—" if x is None else f"{x:,.{d}f}"


def pct(x):
    return "—" if x is None else f"{x * 100:.1f}%"


def chg(c, invert=False, d=1):
    if c is None:
        return '<span class="muted">new</span>'
    good = c > 0 if not invert else c < 0
    if abs(c) < 0.05:
        return '<span class="muted">0</span>'
    return f'<span class="{"up" if good else "down"}">{"▲" if c > 0 else "▼"} {abs(c):,.{d}f}</span>'


def table(headers, rows, numeric=()):
    if not rows:
        return '<p class="muted">Nothing to show.</p>'
    th = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(
        f'<td class="n">{c}</td>' if i in numeric else f"<td>{c}</td>" for i, c in enumerate(r)) + "</tr>"
        for r in rows)
    return f'<div class="wrap"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def spark(values, w=600, h=60):
    if len(values) < 2:
        return ""
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    pts = " ".join(f"{i * w / (len(values) - 1):.1f},{h - 4 - (v - lo) / span * (h - 8):.1f}"
                   for i, v in enumerate(values))
    return (f'<svg class="spark" viewBox="0 0 {w} {h}" preserveAspectRatio="none">'
            f'<polyline fill="none" stroke="var(--accent)" stroke-width="2" points="{pts}"/></svg>')


def card(label, value, sub=""):
    return f'<div class="card"><div class="l">{label}</div><div class="v">{value}</div><div>{sub}</div></div>'


def rank_section(r):
    t, p = r["totals"], r["prev_totals"]
    pos_delta = (p["position"] - t["position"]) if t["position"] and p["position"] else None
    h = [f'<h2>Rankings</h2><p class="muted">{r["period"][0]} to {r["period"][1]} vs '
         f'{r["prev_period"][0]} to {r["prev_period"][1]} (Google Search Console)</p><div class="cards">',
         card("Clicks", n(t["clicks"]), chg(t["clicks"] - p["clicks"], d=0)),
         card("Impressions", n(t["impressions"]), chg(t["impressions"] - p["impressions"], d=0)),
         card("CTR", pct(t["ctr"]), chg((t["ctr"] - p["ctr"]) * 100, d=2)),
         card("Avg. position", n(t["position"], 1), chg(pos_delta)), "</div>"]
    if r.get("daily"):
        h.append('<h3>Daily clicks (both periods)</h3><div class="card">' +
                 spark([d["clicks"] for d in r["daily"]]) + "</div>")
    if r.get("tracked"):
        h.append("<h3>Tracked keywords</h3>")
        h.append(table(["Keyword", "Position", "Change", "Clicks", "Impressions", "Trend"],
                       [[esc(k["query"]), n(k["position"], 1),
                         chg(k["change"]) if k["position"] else '<span class="muted">not ranking</span>',
                         n(k["clicks"]), n(k["impressions"]),
                         " → ".join(f"{pos:.0f}" for _, pos in k["history"]) or "—"]
                        for k in r["tracked"]], numeric=(1, 3, 4)))
    row = lambda k: [esc(k["query"]), n(k["position"], 1), chg(k["change"]), n(k["clicks"]), n(k["impressions"])]
    hdr = ["Query", "Position", "Change", "Clicks", "Impressions"]
    h.append("<h3>Biggest gains</h3>" + table(hdr, [row(k) for k in r["gainers"]], (1, 3, 4)))
    h.append("<h3>Biggest drops</h3>" + table(hdr, [row(k) for k in r["losers"]], (1, 3, 4)))
    h.append("<h3>New queries</h3>" + table(hdr, [row(k) for k in r["new"]], (1, 3, 4)))
    h.append("<h3>Lost queries</h3>" + table(
        ["Query", "Previous position", "Previous impressions"],
        [[esc(k["query"]), n(k["prev_position"], 1), n(k["prev_impressions"])] for k in r["lost"]], (1, 2)))
    return "".join(h)


def keyword_section(k):
    h = [f'<h2>Keyword opportunities</h2><p class="muted">Last 28 days, {k["period"][0]} to {k["period"][1]}</p>',
         '<h3>Striking distance</h3><p class="muted">Positions 4–20 with real demand. Improve these pages '
         "(expand content, internal links, better match intent) to reach the top 3.</p>",
         table(["Query", "Page", "Position", "Impressions", "Clicks"],
               [[esc(r["query"]), f'<span class="url">{esc(r["page"])}</span>', n(r["position"], 1),
                 n(r["impressions"]), n(r["clicks"])] for r in k["striking"][:30]], (2, 3, 4)),
         '<h3>Low click-through rate</h3><p class="muted">On page 1 but clicked far less than typical. '
         "Rewrite the title and meta description.</p>",
         table(["Query", "Page", "Position", "CTR", "Typical CTR", "Impressions"],
               [[esc(r["query"]), f'<span class="url">{esc(r["page"])}</span>', n(r["position"], 1),
                 pct(r["ctr"]), pct(r["expected_ctr"]), n(r["impressions"])] for r in k["low_ctr"][:20]],
               (2, 3, 4, 5)),
         '<h3>Cannibalization</h3><p class="muted">Several of your pages compete for the same query. '
         "Consider merging them or making one clearly the main page.</p>",
         table(["Query", "Impressions", "Competing pages"],
               [[esc(c["query"]), n(c["impressions"]),
                 "<br>".join(f'<span class="url">{esc(p)}</span> <span class="muted">(pos {pos})</span>'
                             for p, pos, _ in c["pages"])] for c in k["cannibalization"][:20]], (1,))]
    gaps = [i for i in k["ideas"] if i["status"] == "gap"]
    if k["ideas"]:
        h.append(f'<h3>New keyword ideas</h3><p class="muted">{len(k["ideas"])} ideas from Google autocomplete; '
                 f'{len(gaps)} you don\u2019t rank for yet (content gaps). Full list in the CSV.</p>')
        h.append(table(["Keyword", "Seed topic"], [[esc(i["keyword"]), esc(i["seed"])] for i in gaps[:40]]))
    return "".join(h)


def audit_section(a):
    c = a["counts"]
    h = [f'<h2>Site audit</h2><p class="muted">{a["crawled"]} pages crawled'
         f'{"" if a["complete"] else " (page limit reached; raise audit.max_pages for a full crawl)"}'
         f', {a["sitemap_urls"]} URLs in sitemap, {a["blocked"]} blocked by robots.txt.</p><div class="cards">',
         card("Health score", f'{a["health"]}%', '<span class="muted">pages without errors</span>'),
         card("Errors", n(c.get("error", 0))), card("Warnings", n(c.get("warning", 0))),
         card("Notices", n(c.get("notice", 0))), "</div><h3>Issues by type</h3>",
         table(["Severity", "Issue", "Pages"],
               [[f'<span class="sev-{g["severity"]}">{g["severity"]}</span>', esc(g["issue"]), n(g["count"])]
                for g in a["groups"]], (2,)),
         "<h3>Errors and warnings</h3>",
         table(["Severity", "Issue", "URL", "Detail"],
               [[f'<span class="sev-{i["severity"]}">{i["severity"]}</span>', esc(i["issue"]),
                 f'<span class="url">{esc(i["url"])}</span>', esc(i["detail"])]
                for i in a["issues"] if i["severity"] != "notice"][:100]),
         f'<p class="muted">Full list including notices: {esc(os.path.basename(a["csv"]))}</p>']
    return "".join(h)


def build_html(results, cfg):
    site = cfg["site"]["url"]
    parts = [f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
             f'<meta name="viewport" content="width=device-width, initial-scale=1">'
             f"<title>SEO report · {esc(site)} · {date.today()}</title><style>{CSS}</style></head><body><main>"
             f'<h1>SEO report</h1><p class="muted">{esc(site)} · generated {date.today():%d %b %Y}</p>']
    for name, err in results.get("errors", {}).items():
        parts.append(f'<div class="errbox"><strong>{esc(name)} did not run:</strong> {esc(err)}</div>')
    if "rank" in results:
        parts.append(rank_section(results["rank"]))
    if "keywords" in results:
        parts.append(keyword_section(results["keywords"]))
    if "audit" in results:
        parts.append(audit_section(results["audit"]))
    parts.append("</main></body></html>")
    return "".join(parts)


def write_report(results, cfg):
    path = cfg["_out"] / f"seo-report-{date.today()}.html"
    path.write_text(build_html(results, cfg), encoding="utf-8")
    return path


def slack_text(results, cfg):
    lines = [f"*Weekly SEO report: {cfg['site']['url']}*"]
    if "rank" in results:
        r = results["rank"]
        t, p = r["totals"], r["prev_totals"]
        d = t["clicks"] - p["clicks"]
        lines.append(f"• Clicks {t['clicks']:,.0f} ({'+' if d >= 0 else ''}{d:,.0f} vs prior week), "
                     f"impressions {t['impressions']:,.0f}, avg position {n(t['position'], 1)}")
        if r["gainers"]:
            g = r["gainers"][0]
            lines.append(f"• Top gain: “{g['query']}” {g['prev_position']:.1f} → {g['position']:.1f}")
        if r["losers"]:
            l = r["losers"][0]
            lines.append(f"• Top drop: “{l['query']}” {l['prev_position']:.1f} → {l['position']:.1f}")
        for k in r.get("tracked", []):
            if k["position"]:
                lines.append(f"   ◦ {k['query']}: {k['position']:.1f}"
                             + (f" ({'+' if k['change'] > 0 else ''}{k['change']:.1f})" if k["change"] else ""))
    if "keywords" in results:
        k = results["keywords"]
        gaps = sum(1 for i in k["ideas"] if i["status"] == "gap")
        lines.append(f"• {len(k['striking'])} striking-distance keywords, {len(k['low_ctr'])} low-CTR pages, "
                     f"{len(k['cannibalization'])} cannibalization cases, {gaps} new content gaps")
    if "audit" in results:
        a = results["audit"]
        c = a["counts"]
        lines.append(f"• Site health {a['health']}%: {c.get('error', 0)} errors, {c.get('warning', 0)} warnings "
                     f"across {a['crawled']} pages")
    for name, err in results.get("errors", {}).items():
        lines.append(f"⚠️ {name} failed: {err[:150]}")
    return "\n".join(lines)


def notify_slack(results, cfg, report_path=None):
    url = os.environ.get(cfg.get("notifications", {}).get("slack_webhook_env", "SLACK_WEBHOOK_URL"))
    if not url:
        return False
    text = slack_text(results, cfg)
    if os.environ.get("REPORT_LINK"):
        text += f"\n<{os.environ['REPORT_LINK']}|Open full report>"
    try:
        requests.post(url, json={"text": text}, timeout=15).raise_for_status()
        return True
    except requests.RequestException as e:
        print(f"Slack notification failed: {e}")
        return False
