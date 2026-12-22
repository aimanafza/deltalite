"""Step 6, Broken links (code only)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

SKIP_SCHEMES = ("mailto:", "tel:", "javascript:", "sms:")
BLOCKED = {401, 403, 429}  # the site refused an automated client; not proof the page is gone


def classify(status: int | None, error: str | None) -> str | None:
    """'broken', 'blocked' or None (fine / not checked)."""
    if status is None:
        return "broken" if error and "robots" not in error else None
    if status in BLOCKED:
        return "blocked"
    return "broken" if status >= 400 else None


def check_links(fetcher, links: list[tuple[int, str]], max_links: int, workers: int = 4) -> list[dict]:
    """links = [(article_id, url)]. Each unique URL is checked once; hosts are rate-limited by the fetcher."""
    unique: dict[str, list[int]] = {}
    for art_id, url in links:
        if url.lower().startswith(SKIP_SCHEMES) or urlparse(url).scheme not in ("http", "https"):
            continue
        unique.setdefault(url, []).append(art_id)
    urls = list(unique)[:max_links]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(fetcher.check, urls))
    out = []
    for url, (status, error) in zip(urls, results):
        kind = classify(status, error)
        if kind:
            for art_id in sorted(set(unique[url])):
                out.append({"article_id": art_id, "url": url, "status": status, "error": error, "kind": kind})
    return out
