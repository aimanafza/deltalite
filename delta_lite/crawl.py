"""Step 1, Connect (code only): find and download public help articles.

Guardrails: public pages only, robots.txt respected, at most REQUESTS_PER_SECOND per host, a custom User-Agent,
no logins and no forms. Pages that bounce to a sign-in page are skipped.
"""
from __future__ import annotations

import heapq
import re
import threading
import time
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Iterable
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

LOGIN_HINTS = ("login", "signin", "sign-in", "sso", "saml", "oauth", "auth/")
CHALLENGE_HINTS = ("captcha", "security measure", "access to this page has been denied", "verify you are a human",
                   "are you a robot", "pardon our interruption", "attention required", "just a moment...")


class BlockedError(RuntimeError):
    """The site answered with a bot challenge. We stop: solving or dodging it is off-limits."""


def is_challenge(page: "Page") -> bool:
    if "captcha" in page.url.lower() or page.status in (401, 403, 429):
        return True
    head = page.html[:6000].lower()
    title = re.search(r"<title[^>]*>(.*?)</title>", head, re.S)
    t = title.group(1) if title else ""
    return any(h in t for h in CHALLENGE_HINTS) or ("captcha" in head and len(page.html) < 60000 and "<article" not in head)
BOILERPLATE = ["script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "iframe", "button"]


@dataclass
class Page:
    url: str
    status: int
    html: str


@dataclass
class ArticleData:
    url: str
    title: str
    text: str
    last_updated: str | None
    links: list[str] = field(default_factory=list)


class Fetcher:
    """Polite HTTP: robots.txt per host, a per-host rate limit and our own User-Agent."""

    def __init__(self, user_agent: str, rps: float = 1.0, http: httpx.Client | None = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.ua = user_agent
        self.min_gap = 1.0 / rps if rps > 0 else 0
        self.http = http or httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": user_agent})
        self.clock, self.sleep = clock, sleep
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _wait(self, host: str) -> None:
        with self._guard:
            lock = self._locks.setdefault(host, threading.Lock())
        with lock:
            gap = self.clock() - self._last.get(host, -1e9)
            if gap < self.min_gap:
                self.sleep(self.min_gap - gap)
            self._last[host] = self.clock()

    def robots(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        p = urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        if root not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                self._wait(p.netloc)
                r = self.http.get(f"{root}/robots.txt")
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                elif r.status_code in (401, 403):
                    rp.parse(["User-agent: *", "Disallow: /"])  # standard: an access-denied robots.txt means stay out
                else:
                    rp.parse([])  # no robots.txt: everything allowed
            except httpx.HTTPError:
                rp.parse([])
            self._robots[root] = rp
        return self._robots[root]

    def allowed(self, url: str) -> bool:
        rp = self.robots(url)
        return True if rp is None else rp.can_fetch(self.ua, url)

    def sitemaps(self, url: str) -> list[str]:
        rp = self.robots(url)
        return list((rp.site_maps() if rp else None) or [])

    def get(self, url: str) -> Page | None:
        if not self.allowed(url):
            return None
        self._wait(urlparse(url).netloc)
        try:
            r = self.http.get(url)
        except httpx.HTTPError:
            return None
        return Page(url=str(r.url), status=r.status_code, html=r.text)

    def check(self, url: str) -> tuple[int | None, str | None]:
        """HEAD a link, falling back to GET when HEAD is refused. Returns (status, error)."""
        if not self.allowed(url):
            return None, "disallowed by robots.txt (not checked)"
        self._wait(urlparse(url).netloc)
        try:
            r = self.http.head(url)
            if r.status_code in (405, 501) or r.status_code >= 400:
                self._wait(urlparse(url).netloc)
                with self.http.stream("GET", url) as g:
                    return g.status_code, None
            return r.status_code, None
        except httpx.HTTPError as e:
            return None, type(e).__name__


# ---------- parsing ----------
def clean_url(url: str) -> str:
    url, _ = urldefrag(url)
    p = urlparse(url)
    return p._replace(query="").geturl().rstrip("/")


def help_prefix(start_url: str) -> str:
    """The path the crawl stays inside: the start URL's first path segment ("/help", "/support", "/hc")."""
    segs = [s for s in urlparse(start_url).path.split("/") if s]
    return "/" + segs[0] if segs else "/"


def in_scope(url: str, start_url: str, prefix: str) -> bool:
    a, b = urlparse(url), urlparse(start_url)
    return a.scheme in ("http", "https") and a.netloc == b.netloc and (a.path == prefix or a.path.startswith(prefix.rstrip("/") + "/"))


def looks_like_login(url: str) -> bool:
    low = url.lower()
    return any(h in low for h in LOGIN_HINTS)


PATH_RE = re.compile(r"""["'(](/[A-Za-z0-9_\-./%]+)""")


def extract_links(html: str, base: str, prefix: str) -> list[tuple[str, str]]:
    """(url, anchor text) for every link, plus same-prefix paths found inside inline JSON (JS-rendered sites)."""
    soup = BeautifulSoup(html, "html.parser")
    out: list[tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        out.append((urljoin(base, a["href"]), a.get_text(" ", strip=True)))
    for m in PATH_RE.finditer(html.replace("\\/", "/").replace('\\"', '"')):
        path = m.group(1).rstrip("\\")
        if path.startswith(prefix.rstrip("/") + "/"):
            out.append((urljoin(base, path), ""))
    return out


def _date(s: str | None) -> str | None:
    if not s:
        return None
    try:
        d = dateparser.parse(s, fuzzy=True, default=None)
    except (ValueError, OverflowError, TypeError):
        return None
    if d is None or not (2000 <= d.year <= date.today().year + 1):
        return None
    return d.date().isoformat()


UPDATED_RE = re.compile(
    r"(?:last\s+)?(?:updated|modified|reviewed)(?:\s+on)?[:\s]+([A-Z][a-z]{2,9}\.?\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|\d{1,2}\s+[A-Z][a-z]{2,9}\s+\d{4})",
    re.I,
)


def find_last_updated(soup: BeautifulSoup, html: str, text: str) -> str | None:
    for attr, name in (("property", "article:modified_time"), ("property", "og:updated_time"),
                       ("name", "last-modified"), ("itemprop", "dateModified"), ("name", "date")):
        tag = soup.find("meta", attrs={attr: name})
        if tag and (d := _date(tag.get("content"))):
            return d
    m = re.search(r'"dateModified"\s*:\s*"([^"]+)"', html) or re.search(r'"updated_at"\s*:\s*"([^"]+)"', html)
    if m and (d := _date(m.group(1))):
        return d
    t = soup.find("time", attrs={"datetime": True})
    if t and (d := _date(t["datetime"])):
        return d
    m = UPDATED_RE.search(text)
    return _date(m.group(1)) if m else None


def parse_article(html: str, url: str) -> ArticleData:
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.find("h1") or soup.find("title")
    title = title_tag.get_text(" ", strip=True) if title_tag else url
    root = soup.find("article") or soup.find("main") or soup.find(attrs={"role": "main"}) or soup.body or soup
    links = []
    for a in root.find_all("a", href=True):
        href = urljoin(url, a["href"])
        if urlparse(href).scheme in ("http", "https"):
            links.append(urldefrag(href)[0])
    for tag in root.find_all(BOILERPLATE):
        tag.decompose()
    lines = [re.sub(r"[ \t ‌]+", " ", ln).strip() for ln in root.get_text("\n").splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return ArticleData(url=url, title=title, text=text, last_updated=find_last_updated(soup, html, text),
                       links=sorted(set(links)))


def is_article(a: ArticleData, min_chars: int = 300) -> bool:
    """Category and index pages are mostly links; articles have a real block of prose."""
    words = len(a.text.split())
    return len(a.text) >= min_chars and words >= 50 and len(a.links) < max(40, words // 3)


def focus_score(url: str, anchor: str, focus: Iterable[str]) -> int:
    hay = (url + " " + anchor).lower().replace("-", " ").replace("_", " ")
    return sum(1 for w in focus if w in hay)


def sitemap_urls(fetcher: Fetcher, start_url: str, prefix: str, max_maps: int = 6) -> list[str]:
    """URLs inside the help prefix from the site's sitemaps (sitemap index files are followed)."""
    p = urlparse(start_url)
    todo = fetcher.sitemaps(start_url) or [f"{p.scheme}://{p.netloc}/sitemap.xml"]
    seen, found = set(), []
    while todo and len(seen) < max_maps:
        sm = todo.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        page = fetcher.get(sm)
        if not page or page.status != 200 or "<" not in page.html[:200]:
            continue
        for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", page.html):
            if loc.endswith(".xml") or "sitemap" in loc.rsplit("/", 1)[-1]:
                if prefix.strip("/") in loc or "help" in loc or "support" in loc:
                    todo.append(loc)
            elif in_scope(loc, start_url, prefix):
                found.append(clean_url(loc))
    return found


def discover_and_fetch(fetcher: Fetcher, start_url: str, limit: int, focus: list[str], prefix: str | None = None,
                       on_article: Callable[[ArticleData], None] | None = None,
                       on_page: Callable[[int], None] | None = None,
                       on_blocked: Callable[[str], None] | None = None) -> list[ArticleData]:
    """Best-first crawl inside the help prefix: pages whose URL or link text mention money words go first."""
    prefix = prefix or help_prefix(start_url)
    start = clean_url(start_url)
    heap: list[tuple[int, int, str]] = []
    queued: set[str] = set()
    counter = 0

    def push(u: str, anchor: str = "", bonus: int = 0) -> None:
        nonlocal counter
        u = clean_url(u)
        if u in queued or not in_scope(u, start_url, prefix) or looks_like_login(u):
            return
        queued.add(u)
        counter += 1
        heapq.heappush(heap, (-(focus_score(u, anchor, focus) + bonus), counter, u))

    push(start, bonus=100)
    for u in sitemap_urls(fetcher, start_url, prefix):
        push(u)

    articles: list[ArticleData] = []
    seen_text: set[int] = set()
    visited = blocked = 0
    max_pages = max(limit * 5, 30)
    while heap and len(articles) < limit and visited < max_pages:
        _, _, url = heapq.heappop(heap)
        page = fetcher.get(url)
        visited += 1
        if on_page:
            on_page(visited)
        if page and is_challenge(page):
            blocked += 1
            if blocked >= 2 or not articles:  # stop: no retrying, no workarounds
                msg = (f"{urlparse(url).netloc} answered with a bot challenge (CAPTCHA or access denied) after "
                       f"{visited} requests, so the crawl stopped with {len(articles)} articles.")
                if not articles:
                    raise BlockedError(msg)
                if on_blocked:
                    on_blocked(msg)
                break
            continue
        if not page or page.status != 200 or looks_like_login(page.url):
            continue
        for link, anchor in extract_links(page.html, page.url, prefix):
            push(link, anchor)
        art = parse_article(page.html, clean_url(page.url))
        h = hash(art.text)
        if url != start and is_article(art) and h not in seen_text:
            seen_text.add(h)
            articles.append(art)
            if on_article:
                on_article(art)
    return articles
