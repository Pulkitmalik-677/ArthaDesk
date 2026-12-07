import json
import numpy as np
import pandas as pd

from pattern_intelligence.patterns import PatternDetector
from pattern_intelligence.support_resistance import build_levels


def history(n=90):
    close = 100 + 5 * np.sin(np.arange(n) * np.pi / 10)
    return pd.DataFrame({'Date': pd.date_range('2026-01-01', periods=n),
                         'Open': close, 'Close': close, 'High': close + 1, 'Low': close - 1, 'Volume': 0.})


def test_level_snapshots_do_not_use_future_bars():
    frame = history()
    full = build_levels(frame)
    prefix = build_levels(frame.iloc[:67])
    assert full['snapshots'][:66] == prefix['snapshots']
    assert build_levels(frame, as_of_index=65) == prefix
    json.dumps(full, allow_nan=False)


def test_last_unverified_bar_cannot_create_or_change_a_zone():
    frame = history()
    before = build_levels(frame)
    frame.loc[len(frame) - 1, ['Open','High','Low','Close']] = [500., 600., 1., 300.]
    assert before == build_levels(frame)


def test_swing_is_unavailable_until_three_right_bars_exist():
    result = build_levels(history())
    assert not any(25 in zone['origins'] for zone in result['snapshots'][27]['zones'])
    zone = next(zone for zone in result['snapshots'][28]['zones'] if 25 in zone['origins'])
    assert zone['available_from_index'] == 28
    assert zone['origin_index'] == 25


def test_flat_prices_do_not_invent_pivots_or_probabilities():
    frame = history()
    frame[['Open','Close']] = 100.
    frame.High = 101.
    frame.Low = 99.
    result = build_levels(frame)
    assert result['latest']['zones'] == []


def test_zone_break_and_later_holding_retest_are_separate(monkeypatch):
    frame = history(40)
    frame[['Open','Close']] = 100.
    frame.High, frame.Low = 101., 99.
    monkeypatch.setattr(PatternDetector, '_confirmed_swings', lambda *args: ([(20,101.)], []))
    frame.loc[24:25, ['Open','High','Low','Close']] = [103.,104.,102.,103.]
    frame.loc[26:28, ['Open','High','Low','Close']] = [102.,103.,101.5,102.]
    snapshots = build_levels(frame)['snapshots']
    original = snapshots[23]['zones'][0]
    broken = snapshots[24]['zones'][0]
    retested = snapshots[26]['zones'][0]
    assert original['role'] == 'resistance' and original['breaks'] == 0
    assert broken['role'] == 'support' and broken['polarity'] == 'potential_role_reversal'
    assert original['role_since_index'] == 23 and broken['role_since_index'] == 24
    assert retested['polarity'] == 'retested_role_reversal' and retested['tests'] == 1
    assert snapshots[28]['zones'][0]['tests'] == 1  # Contiguous contact is one test.
    assert (original['lower'],original['upper']) == (retested['lower'],retested['upper'])
    assert original['breaks'] == 0  # Historical snapshot was not mutated.


def test_published_zones_are_bounded_and_not_backdated():
    result = build_levels(history(350))
    for snapshot in result['snapshots']:
        zones = snapshot['zones']
        assert len(zones) <= 4
        assert all(zone['available_from_index'] <= snapshot['index'] for zone in zones)
        assert all(snapshot['index']-zone['last_origin_index'] <= 250 for zone in zones)
        assert all('probability' not in zone for zone in zones)
