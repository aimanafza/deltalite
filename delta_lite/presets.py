"""Help centers the web app may audit. Each was crawled in full (50 articles) with this crawler on
2026-12-22: public pages, robots.txt allows it, no bot challenge, no duplicate or off-language pages
inside the prefix. Anything else can still be run from the CLI."""
from __future__ import annotations

PRESETS: list[dict] = [
    {"id": "etsy", "brand": "Etsy", "url": "https://help.etsy.com/hc/en-us", "prefix": "/hc/en-us",
     "blurb": "Returns, refunds and seller fees on a large marketplace"},
    {"id": "wise", "brand": "Wise", "url": "https://wise.com/help/", "prefix": "/help",
     "blurb": "Transfer fees, refunds and cancellations for a money-transfer service"},
    {"id": "squarespace", "brand": "Squarespace", "url": "https://support.squarespace.com/hc/en-us",
     "prefix": "/hc/en-us", "blurb": "Refund policies per product, chargebacks and cancelling a subscription"},
    {"id": "gumroad", "brand": "Gumroad", "url": "https://gumroad.com/help", "prefix": "/help",
     "blurb": "Refund policy, chargebacks and failed payments for digital sales"},
    {"id": "vinted-uk", "brand": "Vinted UK", "url": "https://www.vinted.co.uk/help", "prefix": "/help",
     "blurb": "Buyer protection, returns and fees: the UK side of the example report"},
]


def preset(site_id: str) -> dict | None:
    return next((p for p in PRESETS if p["id"] == site_id), None)


def preset_for_url(url: str) -> dict | None:
    return next((p for p in PRESETS if p["url"] == url), None)
