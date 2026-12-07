"""Explicit evidence spans for in-place overlays, not cropped chart replacements."""

COUNTS = {
    'BullishEngulfing':2, 'BearishEngulfing':2, 'BullishHarami':2, 'BearishHarami':2,
    'PiercingLine':2, 'DarkCloudCover':2, 'TweezerTop':2, 'TweezerBottom':2,
    'MorningStar':3, 'EveningStar':3, 'ThreeWhiteSoldiers':3, 'ThreeBlackCrows':3,
}
TA_COUNTS = {
    **dict.fromkeys(['CDLENGULFING','CDLHARAMI','CDLHARAMICROSS','CDLPIERCING','CDLDARKCLOUDCOVER',
                     'CDLCOUNTERATTACK','CDLDOJISTAR','CDLHOMINGPIGEON','CDLINNECK','CDLKICKING',
                     'CDLKICKINGBYLENGTH','CDLMATCHINGLOW','CDLONNECK','CDLSEPARATINGLINES','CDLTHRUSTING'],2),
    **dict.fromkeys(['CDL2CROWS','CDL3BLACKCROWS','CDL3INSIDE','CDL3OUTSIDE','CDL3STARSINSOUTH',
                     'CDL3WHITESOLDIERS','CDLABANDONEDBABY','CDLADVANCEBLOCK','CDLEVENINGDOJISTAR',
                     'CDLEVENINGSTAR','CDLGAPSIDESIDEWHITE','CDLIDENTICAL3CROWS','CDLMORNINGDOJISTAR',
                     'CDLMORNINGSTAR','CDLSTALLEDPATTERN','CDLSTICKSANDWICH','CDLTASUKIGAP','CDLTRISTAR',
                     'CDLUNIQUE3RIVER','CDLUPSIDEGAP2CROWS','CDLXSIDEGAP3METHODS'],3),
    **dict.fromkeys(['CDLCONCEALBABYSWALL','CDL3LINESTRIKE'],4),
    **dict.fromkeys(['CDLBREAKAWAY','CDLLADDERBOTTOM','CDLMATHOLD','CDLRISEFALL3METHODS'],5),
}


def evidence_span(event, history):
    end = int(event['bar_index'])
    name = event.get('pattern','').replace('TA-Lib ', '')
    count = COUNTS.get(name, TA_COUNTS.get(name,1))
    # Hikkake confirmation can occur several bars after the initial setup.
    # Do not pretend a fixed span identifies its exact setup anchors.
    uncertain = name in {'CDLHIKKAKE','CDLHIKKAKEMOD'}
    setup = event.get('ta_setup_index')
    if uncertain and isinstance(setup, int) and isinstance(event.get('ta_value'), (int, float)):
        count = 4 if name == 'CDLHIKKAKEMOD' else 3
        confirmed = abs(event['ta_value']) == 200
        if setup >= count - 1 and ((confirmed and 1 <= end - setup <= 3) or
                                    (abs(event['ta_value']) == 100 and setup == end)):
            start = setup - count + 1
            return {'start_index': start, 'end_index': end, 'bar_count': end-start+1,
                    'setup_end_index': setup, 'confirmation_index': end if confirmed else None,
                    'scope': 'pattern_candles',
                    'note': 'Localized TA-Lib setup plus its confirmation candle; not price-outcome success' if confirmed else
                            'Localized TA-Lib setup; confirmation is a separate later event'}
    start = max(0,end-count+1)
    return {'start_index':start,'end_index':end,'bar_count':end-start+1,
            'scope':'detection_candle_only' if uncertain else 'pattern_candles',
            'note':'Variable-length setup: only detection candle highlighted' if uncertain else
                   'Morphology candles; preceding trend context is separate'}
