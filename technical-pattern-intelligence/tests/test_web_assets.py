"""The browser entry point must ship every local script and stylesheet."""
from html.parser import HTMLParser
from urllib.parse import urlsplit

from pattern_intelligence.settings import PROJECT_ROOT


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths=[]
        self.scripts=[]

    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        value=attrs.get('src') if tag=='script' else attrs.get('href') if tag=='link' else None
        if value and value.startswith('/assets/'):
            self.paths.append(urlsplit(value).path.removeprefix('/assets/'))
            if tag=='script':self.scripts.append(self.paths[-1])


def test_entry_page_references_existing_local_assets():
    page=Assets()
    page.feed((PROJECT_ROOT/'web/index.html').read_text(encoding='utf-8'))
    missing=[p for p in page.paths if not (PROJECT_ROOT/'web'/p).is_file()]
    assert page.paths and not missing,f'Missing browser assets: {missing}'


def test_data_and_presenters_load_in_dependency_order():
    page=Assets()
    page.feed((PROJECT_ROOT/'web/index.html').read_text(encoding='utf-8'))
    assert page.scripts.index('investor-learning-data.js')<page.scripts.index('knowledge.js')
    assert page.scripts.index('news-view.js')<page.scripts.index('news-charts.js')<page.scripts.index('news-reader.js')<page.scripts.index('stock-desk.js')
    assert page.scripts.index('news-view.js')<page.scripts.index('watchlist.js')<page.scripts.index('stock-desk.js')
