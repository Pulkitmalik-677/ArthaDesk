"""Source-faithful reading contracts, not live sentiment-accuracy labels."""
from datetime import datetime,timedelta,timezone

import pytest

from pattern_intelligence.news.insights import assess_relevance,story_brief
from pattern_intelligence.news.stock import analyse_stock

NOW=datetime(2026,10,26,6,tzinfo=timezone.utc)
ENTITY={'symbol':'INFY.NS','name':'Infosys','mention':'Infosys'}


def article(title,excerpt=None,label='positive',score=.7,i='a'):
    return {'id':i,'title':title,'feed_excerpt':excerpt,'source_name':'Fixture publisher','url':f'https://example.com/{i}',
            'published_at_utc':(NOW-timedelta(hours=1)).isoformat(),'cluster_id':i,
            'entities':[{**ENTITY,'sentiment':{'label':label,'score':score,'evidence':title}}],
            'stock_sentiment':{'label':label,'score':score,'direction':{'positive':'bullish','negative':'bearish','neutral':'neutral','uncertain':'inconclusive'}[label],'evidence':title}}


def test_broad_market_ticker_list_does_not_establish_company_sentiment():
    item=article('Stock market prediction: Nifty levels for Monday',
        'The Nifty fell last week. Infosys, Kotak Mahindra Bank and Reliance Industries will be among stocks in focus.')
    relevance=assess_relevance(item,ENTITY)
    assert relevance['mention_only'] and relevance['kind']=='mention_only'
    brief=story_brief(item,ENTITY)
    assert brief['category']['id']=='roundup' and not brief['known_facts'] and not brief['reported_numbers']


def test_same_broad_headline_keeps_actual_issuer_development_eligible():
    item=article('Stock market prediction: Nifty levels for Monday',
        'Infosys cut its full-year revenue guidance after weaker demand. TCS retained its own growth forecast.')
    relevance=assess_relevance(item,ENTITY)
    assert not relevance['mention_only'] and relevance['kind']=='contextual'
    assert relevance['company_evidence'][0]['text']=='Infosys cut its full-year revenue guidance after weaker demand.'
    assert all('TCS' not in e['text'] for e in relevance['company_evidence'])


@pytest.mark.parametrize('excerpt',[
    'TCS cut revenue guidance. Infosys is among stocks to watch.',
    'TCS cut its guidance while Infosys remains in focus.',
])
def test_neighbouring_company_facts_cannot_rescue_a_passing_mention(excerpt):
    item=article('Market developments today',excerpt)
    relevance=assess_relevance(item,ENTITY)
    assert relevance['mention_only']
    assert all('cut' not in fact['text'] for fact in relevance['company_evidence'])


def test_direct_excerpt_leads_instead_of_repeating_headline():
    excerpt='Infosys reported revenue growth of 12 percent. The company retained its full-year guidance.'
    item=article('Infosys publishes quarterly results',excerpt)
    brief=story_brief(item,ENTITY)
    assert brief['summary']!=item['title'] and '12 percent' in brief['summary']
    assert brief['what_happened']['basis']=='publisher_excerpt'
    assert brief['reported_numbers'][0]['value']=='12 percent'
    assert brief['reported_numbers'][0]['context'] in excerpt
    assert brief['why_it_matters']['kind']=='reading_context_not_company_fact_or_price_forecast'
    assert brief['reading_questions'] and brief['missing_details']


@pytest.mark.parametrize('phrase',['not-for-profit','not for profit','non-profit','nonprofit'])
def test_community_initiative_is_not_a_quarterly_profit_report(phrase):
    item=article('Infosys Foundation announces a community township',
        f'Infosys Foundation will develop a {phrase} township, subject to approvals.')
    brief=story_brief(item,ENTITY)
    assert brief['category']['id']=='community'
    assert 'legal entity' in ' '.join(brief['reading_questions'])
    assert 'earnings or funding' in brief['why_it_matters']['text']


def test_real_earnings_are_retained_when_nonprofit_also_appears():
    item=article('Infosys quarterly profit rises 10%',
        'Infosys also announced a not-for-profit initiative.')
    assert story_brief(item,ENTITY)['category']['id']=='earnings'


def test_background_excerpt_does_not_erase_a_reported_headline_figure():
    item=article('Infosys posts 40% rise in quarterly profit',
                 'Infosys earns most of its revenue from overseas clients.')
    brief=story_brief(item,ENTITY)
    assert '40% rise in quarterly profit' in brief['summary']
    assert 'overseas clients' in brief['summary']
    assert 'profit. Infosys' in brief['summary']
    assert brief['what_happened']['basis']=='headline_and_publisher_excerpt'
    assert brief['reported_numbers'][0]['value']=='40%'
    assert brief['reported_numbers'][0]['origin']=='headline'


def test_headline_figure_is_scoped_to_its_company():
    item=article('TCS profit rises 40% while Infosys reports quarterly results',
                 'Infosys retained its revenue guidance.')
    brief=story_brief(item,ENTITY)
    assert '40%' not in brief['summary'] and not brief['reported_numbers']


def test_publisher_article_context_is_labelled_when_excerpt_uses_no_company_name():
    item=article('Infosys announces quarterly results','Profit rose 15 percent from a year ago. The company retained its outlook.')
    brief=story_brief(item,ENTITY)
    assert brief['what_happened']['basis']=='publisher_excerpt'
    assert all(fact['attribution']=='publisher_article_context' for fact in brief['known_facts'])
    assert '15 percent' in brief['summary']


def test_short_excerpt_about_another_company_is_not_a_target_fact():
    item=article('Infosys and HDFC Bank in market focus','HDFC Bank reported a 30 percent profit increase.')
    brief=story_brief(item,ENTITY)
    assert brief['what_happened']['basis']=='headline_only'
    assert not brief['reported_numbers'] and all('30 percent' not in f['text'] for f in brief['known_facts'])


def test_amounts_keep_source_currency_and_do_not_split_rs_abbreviation():
    item=article('Infosys publishes financial update','Infosys reported an order worth Rs. 25 crore and revenue growth of 10%.')
    brief=story_brief(item,ENTITY)
    assert {n['value'] for n in brief['reported_numbers']}=={'Rs. 25 crore','10%'}
    assert 'Rs. 25 crore' in brief['summary']


def test_multi_company_sentence_does_not_borrow_neighbours_numbers():
    item=article('Technology earnings update','TCS reported revenue growth of 30% while Infosys cut guidance by 2%.')
    brief=story_brief(item,ENTITY)
    assert '30%' not in brief['summary']
    assert [n['value'] for n in brief['reported_numbers']]==['2%']
    assert all(f['text'] in item['feed_excerpt'] for f in brief['known_facts'])


def test_price_reaction_is_not_promoted_to_an_independent_earnings_catalyst():
    item=article('Infosys shares fall 4% after quarterly earnings','Infosys reported a lower margin for the quarter.')
    brief=story_brief(item,ENTITY)
    assert brief['category']['id']=='reported_market_reaction'
    assert 'not a second independent business catalyst' in brief['why_it_matters']['text']


def test_analyst_interpretation_is_distinct_from_company_disclosure():
    item=article('Brokerage cuts Infosys price target by 10%','The brokerage revised its estimates for Infosys after the results.')
    brief=story_brief(item,ENTITY)
    assert brief['category']['id']=='analyst_view'
    assert 'analyst interpretation' in brief['why_it_matters']['text']


def test_missing_excerpt_does_not_invent_a_business_reason_or_numbers():
    item=article('Infosys wins a new contract')
    brief=story_brief(item,ENTITY)
    assert brief['summary']==item['title'] and brief['what_happened']['basis']=='headline_only'
    assert not brief['reported_numbers']
    assert any('No usable company-specific' in note for note in brief['missing_details'])
    assert brief['category']['id']=='orders'


def test_whole_brief_leads_with_actual_company_facts_and_preserves_score_math():
    rows=[article('Infosys announces quarterly results','Infosys reported revenue growth of 12 percent.',i='a'),
          article('Infosys cuts growth outlook','Infosys lowered its revenue outlook after weaker demand.',label='negative',score=-.8,i='b')]
    result=analyse_stock({'symbol':'INFY.NS','articles':rows},NOW)
    brief=result['investor_brief']
    assert brief['overview'].startswith('Infosys:') and '12 percent' in brief['overview']
    assert not brief['overview'].startswith('2 distinct stories')
    assert {r['id'] for r in brief['positive_drivers']}=={'a'}
    assert {r['id'] for r in brief['negative_drivers']}=={'b'}
    assert all(f['id'] in {'a','b'} and f['url'].startswith('https://') for f in brief['known_facts'])
    assert result['overall']['score']==pytest.approx(-.05)
    assert sum(d['contribution'] for d in result['explanation']['drivers'])==pytest.approx(result['overall']['score'])
    assert result['morning_brief']['overview']==brief['overview']
    assert all(e['investor_brief']['summary'] for e in result['morning_brief']['entries'])


def test_empty_coverage_has_no_invented_company_event():
    result=analyse_stock({'symbol':'INFY.NS','articles':[]},NOW)
    brief=result['investor_brief']
    assert not brief['known_facts'] and not brief['developments']
    assert 'No dated Infosys coverage' in brief['overview']
    assert result['overall']['score'] is None


def test_expert_outlook_is_not_presented_as_management_guidance():
    item=article('Infosys outlook decoded: target and expectations',
                 'According to market experts, Infosys may see stronger demand.')
    brief=story_brief(item,ENTITY)
    assert brief['category']['id']=='analyst_view'
    assert 'Management outlook' not in brief['why_it_matters']['text']
    assert 'According to market experts' in brief['summary']


def test_unspecified_outlook_does_not_invent_its_author():
    item=article('Infosys outlook for next year')
    brief=story_brief(item,ENTITY)
    assert brief['category']['id']=='outlook'
    assert 'Check whether it comes from' in brief['why_it_matters']['text']
    assert brief['what_happened']['basis']=='headline_only'


def test_reported_listing_expectation_is_not_a_realized_return():
    item=article('Infosys subsidiary IPO GMP hints at a 22% listing-day pop')
    brief=story_brief(item,ENTITY)
    assert brief['category']['id']=='market_expectations'
    assert 'does not establish an actual listing return' in brief['why_it_matters']['text']
    assert brief['what_happened']['text']==item['title']
