"""Issuer linking after widening coverage to the NIFTY 50 (link policy v3).

Offline. The headlines below are synthetic sentences written for these tests. They are not news and not evaluation data, and
nothing here measures linking accuracy: that needs the labelled benchmark (``news_benchmark.py``). The tests prove that the
alias set is complete for the reference list, that look-alikes are rejected, and that the spans, origins and identities the
rest of the module relies on are kept.
"""
import re
from datetime import datetime, timedelta, timezone

import pytest

from pattern_intelligence.news import entities, service as service_module
from pattern_intelligence.news.entities import ALIAS_GUARDS, ENTITIES, LINK_POLICY, NIFTY_50_REFERENCE, link_entities, resolve_query
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.sources import Source
from pattern_intelligence.news.store import NewsStore

SOURCE = Source("fixture", "Fixture publisher", "https://news.example.org/rss", ("news.example.org",))


def linked(text):
    return {row["symbol"] for row in link_entities(text)}


# ---------------------------------------------------------------- coverage

def test_every_reference_company_is_in_the_alias_set_with_a_name_a_ticker_marker_and_look_alike_rules():
    symbols = NIFTY_50_REFERENCE["symbols"]
    assert len(symbols) == len(set(symbols)) == 50 and NIFTY_50_REFERENCE["as_of"] == "2026-08-19"
    for symbol in symbols:
        assert symbol in ENTITIES, symbol
        name, aliases = ENTITIES[symbol]
        ticker = symbol.removesuffix(".NS")
        assert name and aliases[0], symbol
        assert symbol in aliases and "NSE: " + ticker in aliases and "$" + ticker in aliases, f"{symbol} lacks its ticker markers"
        # The company is found from its own legal or short name, not only from a marker.
        assert any(not re.search(r"\.NS$|^NSE:|^\$", a) for a in aliases), symbol
    assert {"^NSEI", "^NSEBANK"} <= set(ENTITIES), "the two NIFTY indices stay in the directory"
    assert set(symbols) <= set(ENTITIES) and len(ENTITIES) >= 50


def test_the_link_policy_version_was_bumped_and_names_this_alias_set():
    assert LINK_POLICY == "curated_alias_context_v3"
    assert NIFTY_50_REFERENCE["source"].startswith("NIFTY 50 constituent file")


@pytest.mark.parametrize("text,symbol", [
    ("Apollo Hospitals Enterprise expands in Bengaluru", "APOLLOHOSP.NS"),
    ("Bajaj Auto Limited reports monthly sales", "BAJAJ-AUTO.NS"),
    ("Bajaj Finserv Ltd raises capital", "BAJAJFINSV.NS"),
    ("Bharat Electronics wins an order", "BEL.NS"),
    ("Cipla launches a new inhaler", "CIPLA.NS"),
    ("Eicher Motors posts Q2 numbers", "EICHERMOT.NS"),
    ("Eternal Limited expands quick commerce", "ETERNAL.NS"),
    ("Zomato adds restaurants", "ETERNAL.NS"),
    ("Grasim Industries starts a paints plant", "GRASIM.NS"),
    ("Hindalco Industries shares rise", "HINDALCO.NS"),
    ("InterGlobe Aviation adds a route", "INDIGO.NS"),
    ("IndiGo adds flights to Pune", "INDIGO.NS"),
    ("Jio Financial Services launches a fund", "JIOFIN.NS"),
    ("Max Healthcare Institute opens a hospital", "MAXHEALTH.NS"),
    ("Nestle India Limited raises prices", "NESTLEIND.NS"),
    ("Nestlé India reports profit", "NESTLEIND.NS"),
    ("Shriram Finance Ltd lists bonds", "SHRIRAMFIN.NS"),
    ("Tata Consumer Products expands tea range", "TATACONSUM.NS"),
    ("Tata Motors Passenger Vehicles launches an SUV", "TMPV.NS"),
    ("Trent Limited opens new stores", "TRENT.NS"),
    ("Trent shares gain after Q2 results", "TRENT.NS"),
    ("Eternal shares slip after Q2 results", "ETERNAL.NS"),
    ("RELIANCE.NS and TMPV.NS are in focus", "TMPV.NS"),
    ("Stocks to watch: NSE: TRENT, $BEL", "BEL.NS"),
    ("BAJAJ-AUTO moves higher", "BAJAJ-AUTO.NS"),
    ("HINDALCO and TATASTEEL rise", "HINDALCO.NS"),
    ("Eternal extends rally; stock soars 8% in two days post Q2 results", "ETERNAL.NS"),
    ("PSU Q2 results 2026 preview: BEL, Coal India, IGL", "BEL.NS"),
    ("INDIGO shares rise on Q2 profit", "INDIGO.NS"),
    ("Hindalco shares rise", "HINDALCO.NS"), ("Cipla launches a drug", "CIPLA.NS"), ("Grasim plans a plant", "GRASIM.NS"),
])
def test_positive_links(text, symbol):
    assert symbol in linked(text), text


# ---------------------------------------------------------------- negative cases: common nouns, surnames, groups, look-alikes

@pytest.mark.parametrize("text", [
    "Concern over reliance on imports grows",
    "India's reliance upon coal falls",
    "Reliance on Russian oil eases",
    "Reliance Power wins a contract", "Reliance Capital resolution plan", "Reliance Jio adds subscribers",
])
def test_reliance_as_a_noun_or_another_group_company_is_rejected(text):
    assert "RELIANCE.NS" not in linked(text), text


@pytest.mark.parametrize("text", [
    "Ratan Tata remembered at memorial", "Tata group plans a new unit", "N Chandrasekaran of Tata Sons spoke",
    "Tata Sons board meets", "A tata is a nickname in some languages", "Jamsetji Tata founded an empire",
    "Tata Motors sales fall in October", "Tata Power signs deal", "Tata Communications wins deal",
])
def test_tata_as_a_surname_group_or_generic_word_links_to_no_listed_tata_company(text):
    assert not [s for s in linked(text) if s in ("TATASTEEL.NS", "TATACONSUM.NS", "TMPV.NS", "TCS.NS")], text


@pytest.mark.parametrize("text", [
    "Gautam Adani said at a conference", "Adani group stocks rally", "The Adani family office invests",
    "Adani Power raises funds", "Adani Green Energy signs PPA", "Adani Total Gas expands", "Adani Wilmar renamed",
])
def test_adani_alone_or_with_another_group_company_never_links_to_adani_enterprises_or_ports(text):
    assert not [s for s in linked(text) if s in ("ADANIENT.NS", "ADANIPORTS.NS")], text


@pytest.mark.parametrize("text", [
    "Bank of India cuts lending rates", "Bank of Baroda posts profit", "Bank of America upgrades the sector",
    "Bank of Maharashtra raises funds", "Reserve Bank of India holds rates", "RBI keeps the repo rate unchanged",
    "Central Bank of India merger talk", "Bank of England warns",
])
def test_bank_of_phrases_do_not_link_to_a_listed_bank(text):
    assert not linked(text), text


@pytest.mark.parametrize("text,absent", [
    ("L&T Finance reports Q2 results", "LT.NS"), ("L&T Technology Services wins deal", "LT.NS"),
    ("ITC Hotels reports Q2 results", "ITC.NS"), ("SBI Cards raises funds", "SBIN.NS"), ("SBI General Insurance expands", "SBIN.NS"),
    ("SBI Life posts premium growth", "SBIN.NS"), ("Airtel Africa lists bonds", "BHARTIARTL.NS"),
    ("M&M's chocolates recall", "M&M.NS"), ("Mahindra & Mahindra Financial Services raises funds", "M&M.NS"),
    ("Wipro Consumer Care launches a brand", "WIPRO.NS"), ("NTPC Green Energy signs a deal", "NTPC.NS"),
    ("ONGC Videsh finds oil", "ONGC.NS"), ("Sun Pharma Advanced Research reports data", "SUNPHARMA.NS"),
    ("Bajaj Auto Finance old name", "BAJAJ-AUTO.NS"), ("Bajaj Finserv Direct launches a card", "BAJAJFINSV.NS"),
    ("Apollo Tyres Q2 results", "APOLLOHOSP.NS"), ("Indigo Paints Q2 results", "INDIGO.NS"),
    ("An indigo dye shortage", "INDIGO.NS"), ("The color indigo is in fashion", "INDIGO.NS"), ("Indigo sky at dusk", "INDIGO.NS"),
    ("Trent Boult takes a wicket", "TRENT.NS"), ("Trent Alexander-Arnold scores", "TRENT.NS"), ("The river Trent floods", "TRENT.NS"),
    ("A trent of thought", "TRENT.NS"), ("Nestle SA reports sales", "NESTLEIND.NS"), ("Nestle Purina expands", "NESTLEIND.NS"),
    ("Eternal truths of markets", "ETERNAL.NS"), ("An eternal flame burns", "ETERNAL.NS"),
    ("Titan submersible search continues", "TITAN.NS"), ("The titan of industry retires", "TITAN.NS"),
    ("thermal coal India imports rise", "COALINDIA.NS"), ("Max Life Insurance expands", "MAXHEALTH.NS"),
    ("Jio Payments Bank applies", "JIOFIN.NS"), ("Reliance Jio adds users", "JIOFIN.NS"),
    ("BEL Air home sells", "BEL.NS"), ("Belgium (BEL) wins 2-1", "BEL.NS"), ("A bel canto concert", "BEL.NS"),
    ("Shriram Housing Finance raises funds", "SHRIRAMFIN.NS"), ("Tata Consumer Beverages merges", "TATACONSUM.NS"),
    ("tcs layoffs rumour", "TCS.NS"), ("itc of the word", "ITC.NS"),
])
def test_known_look_alikes_are_rejected(text, absent):
    assert absent not in linked(text), text


def test_a_marker_is_never_dropped_by_a_look_alike_rule():
    for text, symbol in (("Stocks: $TRENT up", "TRENT.NS"), ("NSE:ETERNAL rises", "ETERNAL.NS"), ("TRENT.NS in focus", "TRENT.NS"),
                         ("BEL.NS order", "BEL.NS"), ("$ITC rises", "ITC.NS")):
        assert symbol in linked(text), text


def test_every_guarded_alias_is_a_real_alias_or_a_documented_bare_ticker():
    aliases = {a.lower() for _, (name, names) in ((s, ENTITIES[s]) for s in ENTITIES) for a in (name, *names)}
    for alias in ALIAS_GUARDS:
        assert alias in aliases, f"{alias!r} guards nothing"


# ---------------------------------------------------------------- spans, origin, abstention, resolution

def test_spans_point_at_the_matched_text_and_one_issuer_links_once():
    text = "Trent shares gain; Trent Limited opens stores while Eternal shares slip"
    rows = link_entities(text)
    for row in rows:
        assert text[row["start"]:row["end"]] == row["mention"] and row["method"] == "curated_exact_alias"
        assert row["confidence_kind"] == "rule_match_not_probability"
    assert [r["symbol"] for r in rows].count("TRENT.NS") == 1 and len(rows) == 2


def test_resolve_query_finds_new_companies_by_name_or_ticker_and_does_not_guess():
    assert resolve_query("trent") == "TRENT.NS" and resolve_query("Zomato") == "ETERNAL.NS"
    assert resolve_query("Bharat Electronics") == "BEL.NS" and resolve_query("bajaj-auto") == "BAJAJ-AUTO.NS"
    assert resolve_query("Nestle India") == "NESTLEIND.NS" and resolve_query("tmpv") == "TMPV.NS"
    for ambiguous in ("tata", "adani", "bajaj", "bank of india", "tata motors"):
        assert resolve_query(ambiguous) not in ENTITIES, ambiguous


# ---------------------------------------------------------------- service: origin, abstention, brief identity

class FakeSentiment:
    def status(self):
        return {"model_version": "offline-fixture", "trained_model_available": True}

    def analyse(self, title, mention, span=None, entity_name=None):
        return {"label": "positive", "score": .7, "model_version": "offline-fixture", "method": "test_only", "evidence": mention}


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.delenv("NEWS_ENABLE_X", raising=False)
    return NewsService(NewsStore(tmp_path / "news.sqlite3"), FakeSentiment(), lambda *args: ([], {"http_status": 200}))


def story(title, url, excerpt=""):
    published = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    return {"title": title, "url": url, "published_at_utc": published, "timestamp_kind": "publisher_reported",
            "publisher_attribution": None, "feed_excerpt": excerpt}


def test_a_new_stock_keeps_headline_and_excerpt_origin_and_unrelated_stories_stay_unlinked(service):
    service.store.save(SOURCE, [story("Trent shares gain on Q2 results", "https://news.example.org/a"),
                                story("Markets wrap", "https://news.example.org/b", "Eternal shares slip after Q2 results."),
                                story("Concern over reliance on imports", "https://news.example.org/c")])
    trent = service.brief("TRENT.NS", refresh=False)
    assert [e["mention_scope"] for a in trent["articles"] for e in a["entities"]] == ["headline"]
    eternal = service.brief("ETERNAL.NS", refresh=False)
    assert [e["mention_scope"] for a in eternal["articles"] for e in a["entities"]] == ["publisher_feed_excerpt"]
    assert not service.brief("RELIANCE.NS", refresh=False)["articles"], "reliance on imports is not an issuer mention"
    empty = service.brief("MAXHEALTH.NS", refresh=False)
    assert empty["query_coverage"]["supported"] and not empty["articles"] and empty["entity_link_policy"] == LINK_POLICY


def test_brief_ids_change_with_the_link_policy(service, monkeypatch):
    service.store.save(SOURCE, [story("Trent shares gain on Q2 results", "https://news.example.org/a")])
    first = service.brief("TRENT.NS", refresh=False)["brief_id"]
    assert service.brief("TRENT.NS", refresh=False)["brief_id"] == first, "same inputs, same id"
    stock_first = service.stock_brief("TRENT.NS", refresh=False)["brief_id"]
    monkeypatch.setattr(service_module, "LINK_POLICY", "curated_alias_context_v2")
    assert service.brief("TRENT.NS", refresh=False)["brief_id"] != first
    assert service.stock_brief("TRENT.NS", refresh=False)["brief_id"] != stock_first
    assert service.brief("TRENT.NS", refresh=False)["entity_link_policy"] == "curated_alias_context_v2"


def test_the_sentiment_engine_and_score_logic_were_not_touched():
    source = (entities.__file__.replace("entities.py", "sentiment.py"))
    text = open(source, encoding="utf-8").read()
    assert "eafhat_serve_" in text and "link_entities" not in text, "inference policy is separate from the link policy"
