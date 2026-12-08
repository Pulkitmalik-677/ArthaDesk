"""Company search in Google News, used only when the publisher feeds are thin for the company on screen.

Google offers this RSS feed for personal, non-commercial reading. Only the company's name is sent. Results are headlines
and links: no excerpt, no full article. Publishers this project excludes for their terms are skipped.
"""
from dataclasses import replace
from datetime import datetime,timezone,timedelta
import re
from urllib.parse import quote_plus

from .entities import ENTITIES,link_entities
from .sources import registry

SOURCE_ID='google_news'
RETRY_AFTER=timedelta(minutes=30)
KEEP=15
# Excluded for their terms, then social sites: posts are not news reports.
EXCLUDED_PUBLISHERS=('economic times','economictimes','etmarkets','reuters','associated press','ap news','bloomberg',
                     'linkedin','facebook','youtube','instagram','reddit','twitter')


def _source():
    return next(source for source in registry() if source.id==SOURCE_ID)


def query_url(symbol):
    name=ENTITIES[symbol][0].removesuffix(' Limited')
    return _source().url+'?q='+quote_plus(f'"{name}" when:7d')+'&hl=en-IN&gl=IN&ceid=IN:en'


def headline_key(title):
    return re.sub(r'[^a-z0-9]+',' ',title.lower()).strip()


def search_company(symbol,fetcher,now=None):
    """Newest headlines that name this company, each with the publisher that wrote it. [(source, story)]"""
    now=now or datetime.now(timezone.utc)
    source=replace(_source(),url=query_url(symbol))
    rows,_=fetcher(source,{})
    found=[]
    for row in rows or []:
        publisher=(row.get('publisher_attribution') or '').strip()
        published=row.get('published_at_utc')
        if not publisher or not published or any(word in publisher.casefold() for word in EXCLUDED_PUBLISHERS):continue
        if not timedelta(0)<=now-datetime.fromisoformat(published)<=timedelta(days=7):continue
        title=row['title'].removesuffix(' - '+publisher).strip()
        if not any(entity['symbol']==symbol for entity in link_entities(title,limit=len(ENTITIES))):continue
        # The feed's description repeats the headline, so there is no excerpt to read.
        found.append((replace(source,name=publisher+' · via Google News'),{**row,'title':title,'feed_excerpt':''}))
    found.sort(key=lambda item:item[1]['published_at_utc'],reverse=True)
    return found[:KEEP]
