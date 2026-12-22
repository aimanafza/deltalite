import httpx

from delta_lite.crawl import Fetcher, discover_and_fetch, in_scope, parse_article
from tests.conftest import BASE, FakeFetcher


def test_parse_article_strips_boilerplate_and_finds_date():
    f = FakeFetcher()
    a = parse_article(f.pages[f"{BASE}/help/returns-policy"], f"{BASE}/help/returns-policy")
    assert a.title == "Returns policy"
    assert "Footer text" not in a.text and "14 days" in a.text
    assert a.last_updated == "2026-03-03"
    assert "https://partner.example.org/gone" in a.links


def test_crawl_stays_in_scope_and_skips_index_and_login():
    f = FakeFetcher()
    arts = discover_and_fetch(f, f"{BASE}/help", limit=10, focus=["return"])
    assert {a.title for a in arts} == {"Returns policy", "Buyer FAQ", "Shipping"}
    assert f"{BASE}/help/login" not in f.fetched


def test_limit_is_respected():
    assert len(discover_and_fetch(FakeFetcher(), f"{BASE}/help", limit=2, focus=[])) == 2


def test_scope():
    assert in_scope(f"{BASE}/help/x", f"{BASE}/help", "/help")
    assert not in_scope(f"{BASE}/shop/x", f"{BASE}/help", "/help")
    assert not in_scope("https://other.com/help/x", f"{BASE}/help", "/help")


def test_robots_txt_is_respected_and_user_agent_sent():
    seen = []

    def handler(req):
        seen.append((str(req.url), req.headers["user-agent"]))
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /help/private\n")
        return httpx.Response(200, text="<html><body><p>ok</p></body></html>")

    http = httpx.Client(transport=httpx.MockTransport(handler), headers={"User-Agent": "DeltaLite/test"})
    f = Fetcher("DeltaLite/test", rps=1000, http=http)
    assert f.get(f"{BASE}/help/private/a") is None
    assert f.get(f"{BASE}/help/public") is not None
    assert all(ua == "DeltaLite/test" for _, ua in seen)
    assert not any("/help/private" in u for u, _ in seen)


def test_rate_limit_waits_between_requests():
    t = {"now": 0.0}
    sleeps = []
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="")))
    f = Fetcher("ua", rps=1.0, http=http, clock=lambda: t["now"], sleep=lambda s: sleeps.append(s))
    f._robots[BASE] = None
    f.get(f"{BASE}/a")
    f.get(f"{BASE}/b")
    assert sleeps and abs(sleeps[-1] - 1.0) < 1e-9


def test_bot_challenge_stops_the_crawl_without_retrying():
    import pytest

    from delta_lite.crawl import BlockedError, Page

    f = FakeFetcher()
    captcha = "<html><head><title>Security Measure | Shop</title></head><body>captcha</body></html>"
    real_get = f.get
    f.get = lambda url: Page(url=url, status=200, html=captcha) if url != f"{BASE}/help" else real_get(url)
    with pytest.raises(BlockedError):
        discover_and_fetch(f, f"{BASE}/help", limit=10, focus=[])
    assert len(f.fetched) == 1  # the index page only; the first challenge ends it


def test_challenge_after_some_articles_keeps_what_was_read():
    from delta_lite.crawl import Page

    f = FakeFetcher()
    real_get = f.get
    n = {"i": 0}

    def get(url):
        n["i"] += 1
        if n["i"] > 3:  # sitemap.xml, the index page, one article
            return Page(url="https://help.example.com/splashui/captcha?x=1", status=200, html="<title>x</title>")
        return real_get(url)

    f.get = get
    msgs = []
    arts = discover_and_fetch(f, f"{BASE}/help", limit=10, focus=["return"], on_blocked=msgs.append)
    assert len(arts) == 1 and msgs and "bot challenge" in msgs[0]
