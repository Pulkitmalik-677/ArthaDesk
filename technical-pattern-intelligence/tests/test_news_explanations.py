from eafhat_fakes import engine as fake_engine,scored


def test_eafhat_result_has_no_word_cues_and_is_not_presented_as_causal(tmp_path):
    engine,_=fake_engine(tmp_path)
    value=scored(engine,'Infosys profit grows','Infosys',name='Infosys')
    assert 'text_cues' not in value and 'cue_kind' not in value
    assert 'Not a causal explanation' in value['explanation']
    assert value['forecast_probability'] is None
