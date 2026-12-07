from pattern_intelligence.api import pattern_catalog, service


def test_knowledge_catalog_does_not_download_market_data(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('Knowledge catalog must not fetch market data')
    monkeypatch.setattr(service.data_client,'fetch_with_metadata',forbidden)
    result=pattern_catalog()
    assert len(result['patterns'])>=34
    assert any(p['name']=='Hammer' for p in result['patterns'])
    assert all({'name','family','source','expected_direction'}<=p.keys() for p in result['patterns'])
