"""Site audit crawler (replaces Ahrefs Site Audit).

Crawls your site politely (respects robots.txt, reads your sitemap) and flags
broken pages, redirects, title/meta/H1 problems, duplicates, noindex and
canonical issues, missing alt text, thin and slow pages, orphan pages.
"""
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict, deque
from urllib import robotparser
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from common import write_csv

NON_HTML_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".pdf", ".zip",
                ".mp4", ".mp3", ".css", ".js", ".xml", ".json", ".doc", ".docx", ".xls", ".xlsx")


def norm(url):
    url, _ = urldefrag(url)
    p = urlparse(url)
    return f"{p.scheme.lower()}://{p.netloc.lower()}{p.path or '/'}" + (f"?{p.query}" if p.query else "")


def _bare(host):
    return host[4:] if host.startswith("www.") else host


class SiteAuditor:
    def __init__(self, cfg):
        a = cfg.get("audit", {})
        self.start = norm(cfg["site"]["url"])
        self.host = _bare(urlparse(self.start).netloc)
        self.max_pages = a.get("max_pages", 500)
        self.delay = a.get("delay_seconds", 0.5)
        self.timeout = a.get("timeout_seconds", 15)
        self.slow = a.get("slow_page_seconds", 2.0)
        self.check_external = a.get("check_external_links", False)
        self.max_external = a.get("max_external_links", 300)
        self.ua = a.get("user_agent", "SEOToolkitBot/1.0")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = self.ua
        self.robots = robotparser.RobotFileParser()
        self.pages, self.blocked = {}, set()
        self.inlinks, self.external = defaultdict(set), defaultdict(set)
        self.sitemap_urls = set()
        self.complete = False

    def internal(self, url):
        return _bare(urlparse(url).netloc.lower()) == self.host

    # ---------- discovery ----------
    def _load_robots(self):
        sitemaps = []
        try:
            r = self.s.get(urljoin(self.start, "/robots.txt"), timeout=self.timeout)
            lines = r.text.splitlines() if r.status_code == 200 else []
        except requests.RequestException:
            lines = []
        self.robots.parse(lines)
        sitemaps = [l.split(":", 1)[1].strip() for l in lines if l.lower().startswith("sitemap:")]
        return sitemaps or [urljoin(self.start, "/sitemap.xml")]

    def _load_sitemaps(self, urls, depth=0):
        for sm in urls:
            try:
                r = self.s.get(sm, timeout=self.timeout)
                if r.status_code != 200:
                    continue
                root = ET.fromstring(r.content)
            except (requests.RequestException, ET.ParseError):
                continue
            locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
            if root.tag.endswith("sitemapindex"):
                if depth < 2:
                    self._load_sitemaps(locs, depth + 1)
            else:
                self.sitemap_urls.update(norm(u) for u in locs if self.internal(u))

    # ---------- crawl ----------
    def crawl(self):
        self._load_sitemaps(self._load_robots())
        queue, queued = deque([self.start]), {self.start}
        for u in sorted(self.sitemap_urls):
            if u not in queued:
                queue.append(u)
                queued.add(u)

        def enqueue(u):
            if u not in queued and not urlparse(u).path.lower().endswith(NON_HTML_EXT):
                queue.append(u)
                queued.add(u)

        while queue and len(self.pages) < self.max_pages:
            url = queue.popleft()
            if not self.robots.can_fetch(self.ua, url):
                self.blocked.add(url)
                continue
            t = time.time()
            try:
                r = self.s.get(url, timeout=self.timeout, allow_redirects=True)
            except requests.RequestException as e:
                self.pages[url] = {"url": url, "status": 0, "error": str(e)[:200],
                                   "elapsed": time.time() - t, "redirects": []}
                continue
            rec = {"url": url, "status": r.status_code, "elapsed": time.time() - t,
                   "redirects": [h.url for h in r.history], "final_url": norm(r.url),
                   "content_type": r.headers.get("Content-Type", "")}
            self.pages[url] = rec
            if rec["redirects"]:
                if self.internal(r.url):
                    enqueue(rec["final_url"])
            elif r.status_code == 200 and "html" in rec["content_type"]:
                for link in self._parse(rec, r):
                    self.inlinks[link].add(url)
                    enqueue(link)
            time.sleep(self.delay)
        self.complete = not queue

    def _parse(self, rec, resp):
        soup = BeautifulSoup(resp.text, "html.parser")
        links, insecure = set(), 0
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
                continue
            u = urljoin(resp.url, href)
            if urlparse(u).scheme not in ("http", "https"):
                continue
            n = norm(u)
            if self.internal(n):
                links.add(n)
                if self.start.startswith("https:") and n.startswith("http:"):
                    insecure += 1
            else:
                self.external[n].add(rec["url"])

        md = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
        rm = soup.find("meta", attrs={"name": re.compile("^robots$", re.I)})
        canon = soup.find("link", rel="canonical")
        robots_txt = ((rm.get("content") or "") if rm else "") + resp.headers.get("X-Robots-Tag", "")
        rec.update(
            title=soup.title.get_text(strip=True) if soup.title else "",
            description=(md.get("content") or "").strip() if md else "",
            h1_count=len(soup.find_all("h1")),
            canonical=urljoin(resp.url, canon["href"]) if canon and canon.get("href") else "",
            noindex="noindex" in robots_txt.lower(),
            images_no_alt=sum(1 for i in soup.find_all("img") if i.get("alt") is None),
            insecure_links=insecure,
        )
        for tag in soup(["script", "style", "noscript", "nav", "footer"]):
            tag.decompose()
        rec["words"] = len(soup.get_text(" ").split())
        return links

    # ---------- analysis ----------
    def analyze(self):
        issues = []
        add = lambda url, sev, issue, detail="": issues.append(
            {"url": url, "severity": sev, "issue": issue, "detail": detail})
        html = [p for p in self.pages.values() if "title" in p]
        titles = Counter(p["title"] for p in html if p["title"])
        descs = Counter(p["description"] for p in html if p["description"])
        linked_from = lambda u: ", ".join(sorted(self.inlinks.get(u, []))[:5])

        for url, p in self.pages.items():
            st = p["status"]
            if st == 0:
                add(url, "error", "Page failed to load", p.get("error", ""))
            elif st >= 400:
                add(url, "error", f"Broken page ({st})", f"Linked from: {linked_from(url) or 'sitemap only'}")
                if url in self.sitemap_urls:
                    add(url, "warning", "Broken URL in sitemap")
            if p.get("redirects"):
                hops = len(p["redirects"])
                if hops > 1:
                    add(url, "warning", "Redirect chain", f"{hops} hops to {p.get('final_url')}")
                if self.inlinks.get(url):
                    add(url, "notice", "Internal links point to a redirect",
                        f"{len(self.inlinks[url])} page(s) link here; final URL {p.get('final_url')}")
                if url in self.sitemap_urls:
                    add(url, "warning", "Redirecting URL in sitemap", f"-> {p.get('final_url')}")
            if p.get("elapsed", 0) > self.slow:
                add(url, "warning", "Slow page", f"{p['elapsed']:.1f}s to respond")
            if "title" not in p:
                continue

            t, d = p["title"], p["description"]
            if not t:
                add(url, "error", "Missing title tag")
            else:
                if len(t) > 60:
                    add(url, "warning", "Title too long", f"{len(t)} chars")
                elif len(t) < 30:
                    add(url, "notice", "Title too short", f"{len(t)} chars")
                if titles[t] > 1:
                    add(url, "warning", "Duplicate title", t[:80])
            if not d:
                add(url, "warning", "Missing meta description")
            else:
                if len(d) > 160:
                    add(url, "notice", "Meta description too long", f"{len(d)} chars")
                if descs[d] > 1:
                    add(url, "warning", "Duplicate meta description", d[:80])
            if p["h1_count"] == 0:
                add(url, "warning", "Missing H1")
            elif p["h1_count"] > 1:
                add(url, "notice", "Multiple H1 tags", str(p["h1_count"]))
            if p["noindex"]:
                if url in self.sitemap_urls:
                    add(url, "warning", "Noindex page in sitemap")
                else:
                    add(url, "notice", "Page is noindex")
            if not p["canonical"]:
                add(url, "notice", "Missing canonical tag")
            elif norm(p["canonical"]) != url:
                add(url, "notice", "Canonical points to a different URL", p["canonical"])
            if p["images_no_alt"]:
                add(url, "notice", "Images missing alt text", f"{p['images_no_alt']} image(s)")
            if p["words"] < 300:
                add(url, "notice", "Low word count", f"{p['words']} words")
            if p["insecure_links"]:
                add(url, "warning", "Links to HTTP (insecure) pages", f"{p['insecure_links']} link(s)")

        if self.complete:
            for u in self.sitemap_urls:
                if u != self.start and self.pages.get(u, {}).get("status") == 200 and not self.inlinks.get(u):
                    add(u, "notice", "Orphan page", "In sitemap but no internal links point to it")

        if self.check_external:
            for ext in sorted(self.external)[: self.max_external]:
                try:
                    r = self.s.head(ext, timeout=self.timeout, allow_redirects=True)
                    if r.status_code in (403, 405):  # some servers reject HEAD
                        r = self.s.get(ext, timeout=self.timeout, stream=True)
                    st = r.status_code
                except requests.RequestException:
                    st = 0
                if st >= 400 or st == 0:
                    add(ext, "warning", "Broken external link",
                        f"Status {st or 'no response'}; linked from: {', '.join(sorted(self.external[ext])[:5])}")
                time.sleep(self.delay)
        return issues


def run(cfg):
    a = SiteAuditor(cfg)
    a.crawl()
    issues = a.analyze()
    order = {"error": 0, "warning": 1, "notice": 2}
    issues.sort(key=lambda i: (order[i["severity"]], i["issue"], i["url"]))
    crawled = len(a.pages)
    error_urls = {i["url"] for i in issues if i["severity"] == "error" and i["url"] in a.pages}
    groups = Counter((i["severity"], i["issue"].split(" (")[0]) for i in issues)
    out = cfg["_out"]
    stamp = time.strftime("%Y-%m-%d")
    issues_csv = write_csv(out / f"audit_issues_{stamp}.csv", issues, ["severity", "issue", "url", "detail"])
    write_csv(out / f"audit_pages_{stamp}.csv", a.pages.values(),
              ["url", "status", "elapsed", "final_url", "title", "description", "h1_count",
               "canonical", "noindex", "words", "images_no_alt"])
    return {
        "crawled": crawled, "complete": a.complete, "blocked": len(a.blocked),
        "sitemap_urls": len(a.sitemap_urls),
        "health": round(100 * (1 - len(error_urls) / crawled)) if crawled else 0,
        "counts": dict(Counter(i["severity"] for i in issues)),
        "groups": [{"severity": s, "issue": n, "count": c}
                   for (s, n), c in sorted(groups.items(), key=lambda x: (order[x[0][0]], -x[1]))],
        "issues": issues, "csv": str(issues_csv),
    }
