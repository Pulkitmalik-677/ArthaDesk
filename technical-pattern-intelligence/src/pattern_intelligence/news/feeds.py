"""Bounded RSS/Atom reader. News content is untrusted data, never instructions."""
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import re
import time
from urllib.parse import urlsplit,urljoin,urlunsplit,parse_qsl,urlencode

import requests
from defusedxml import ElementTree as ET


class TextOnly(HTMLParser):
    def __init__(self):super().__init__();self.parts=[];self.ignored=0
    def handle_starttag(self,tag,attrs):
        if tag in {'script','style'}:self.ignored+=1
    def handle_endtag(self,tag):
        if tag in {'script','style'}:self.ignored=max(0,self.ignored-1)
    def handle_data(self,data):
        if not self.ignored:self.parts.append(data)


def clean_text(value,limit=320):
    parser=TextOnly();parser.feed(str(value or '')[:30000])
    return re.sub(r'\s+',' ',' '.join(parser.parts)).strip()[:limit]


def safe_url(value,domains,upgrade_http=False):
    try:
        p=urlsplit(value);port=p.port
    except ValueError:return None
    if p.scheme not in ({'https','http'} if upgrade_http else {'https'}) or p.username or p.password or port not in {None,443}:return None
    host=(p.hostname or '').lower().rstrip('.')
    if not any(host==domain or host.endswith('.'+domain) for domain in domains):return None
    query=urlencode([(k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith('utm_') and k.lower() not in {'fbclid','gclid'}])
    return urlunsplit(('https',p.netloc,p.path,query,''))


def publication_time(value):
    if not value:return None
    try:
        parsed=parsedate_to_datetime(value)
    except (ValueError,TypeError,IndexError):
        try:parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        except (ValueError,TypeError):return None
    if parsed.tzinfo is None:return None
    return parsed.astimezone(timezone.utc).isoformat()


def parse_feed(content,source):
    root=ET.fromstring(content)
    local=lambda tag:tag.split('}')[-1].lower()
    if local(root.tag) not in {'rss','feed','rdf'}:raise ValueError('Response is not RSS/Atom')
    rows=[]
    for item in (node for node in root.iter() if local(node.tag) in {'item','entry'}):
        values={};link=None
        for child in item:
            key=local(child.tag)
            values.setdefault(key,''.join(child.itertext()))
            if key=='link':
                candidate=child.attrib.get('href') or child.text or ''
                if child.attrib.get('rel','alternate')=='alternate':link=safe_url(candidate.strip(),source.domains,upgrade_http=True)
        title=clean_text(values.get('title'))
        if not title or not link:continue
        published=publication_time(values.get('pubdate') or values.get('published') or values.get('date') or values.get('updated'))
        rows.append({'title':title,'url':link,'published_at_utc':published,
                     'feed_excerpt':clean_text(values.get('description') or values.get('summary') or values.get('encoded') or values.get('content'),700),
                     'timestamp_kind':'publisher_reported' if published else 'publication_unknown',
                     'publisher_attribution':clean_text(values.get('source') or values.get('creator'),80) or None})
        if len(rows)>=60:break
    return rows


def fetch_feed(source,conditional=None):
    """Only fixed registered hosts; validate every redirect before following it."""
    session=requests.Session();session.trust_env=False
    headers={'User-Agent':'ArthaDesk-Personal-Newsreader/1.0','Accept':'application/rss+xml,application/atom+xml,application/xml,text/xml'}
    headers.update(conditional or {})
    url=source.url;started=time.monotonic()
    try:
        for _ in range(4):
            if not safe_url(url,source.domains):raise ValueError('Unapproved feed host')
            with session.get(url,headers=headers,timeout=(4,8),allow_redirects=False,stream=True) as response:
                if response.status_code==304:return None,{'http_status':304}
                if response.status_code in {301,302,303,307,308}:
                    url=urljoin(url,response.headers.get('Location',''));continue
                response.raise_for_status();chunks=[];size=0
                for chunk in response.iter_content(65536):
                    size+=len(chunk)
                    if size>1500000 or time.monotonic()-started>15:raise ValueError('Feed exceeds response budget')
                    chunks.append(chunk)
                rows=parse_feed(b''.join(chunks),source)
                return rows,{'http_status':response.status_code,'etag':response.headers.get('ETag'),
                    'last_modified':response.headers.get('Last-Modified'),'received_at_utc':datetime.now(timezone.utc).isoformat()}
        raise ValueError('Feed redirect budget exceeded')
    finally:session.close()
