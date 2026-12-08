"""Operator-curated source registry. A recognised domain is not fact verification.

Local personal news-reader use only. Public/commercial redistribution must be
cleared separately with publishers. No configurable arbitrary fetch URLs.
"""
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    url: str
    domains: tuple[str, ...]
    kind: str = "publisher_feed"
    enabled: bool = True
    access: str = "personal_reader_only"
    reason: str = "Publisher RSS headlines and links; no full-article scraping. Redistribution not cleared."

    def public(self):
        return {k:v for k,v in asdict(self).items() if k!="domains"}


SOURCES = (
    Source("mint_markets","Mint · Markets","https://www.livemint.com/rss/markets",("livemint.com",)),
    Source("mint_companies","Mint · Companies","https://www.livemint.com/rss/companies",("livemint.com",)),
    Source("mint_news","Mint · News","https://www.livemint.com/rss/news",("livemint.com",)),
    Source("mint_industry","Mint · Industry","https://www.livemint.com/rss/industry",("livemint.com",)),
    Source("business_standard_companies","Business Standard · Companies","https://www.business-standard.com/rss/companies-101.rss",("business-standard.com",)),
    Source("business_standard","Business Standard · Markets","https://www.business-standard.com/rss/markets-106.rss",("business-standard.com",)),
    Source("moneycontrol","Moneycontrol","https://www.moneycontrol.com/rss/MCtopnews.xml",("moneycontrol.com",)),
    Source("rbi","Reserve Bank of India","https://www.rbi.org.in/pressreleases_rss.xml",("rbi.org.in",),"official_release"),
    Source("sebi","SEBI","https://www.sebi.gov.in/sebirss.xml",("sebi.gov.in",),"official_release"),
    Source("cnbc","CNBC · Global context","https://www.cnbc.com/id/100003114/device/rss/rss.html",("cnbc.com",)),
    Source("google_news","Google News · company search","https://news.google.com/rss/search",("news.google.com",),"news_search",
           reason="Searched by company name only when the publisher feeds hold fewer than three clear stories for the company on screen. "
                  "Google offers this feed for personal, non-commercial reading."),
    Source("economic_times","The Economic Times","https://economictimes.indiatimes.com/rss.cms",("economictimes.indiatimes.com",),enabled=False,
           access="permission_required",reason="Publisher terms restrict aggregation; disabled pending permission/licensing review."),
    Source("reuters","Reuters","https://www.reutersagency.com/",("reuters.com",),enabled=False,access="licensed_connector_required",
           reason="No Reuters wire access configured. Do not substitute an unofficial feed."),
    Source("ap","Associated Press","https://www.ap.org/",("apnews.com",),enabled=False,access="licensed_connector_required",
           reason="No AP content entitlement configured."),
    Source("bloomberg","Bloomberg","https://www.bloomberg.com/professional/",("bloomberg.com",),enabled=False,access="licensed_connector_required",
           reason="No licensed Bloomberg news connection configured."),
)


def registry():
    return list(SOURCES)
