"""Causal, fixed-width horizontal zones with explicit provenance and polarity.

No probability is inferred from contact counts. Historical snapshots contain
only information known by their index; the last supplied bar never creates a zone.
"""
import hashlib

from .candlestick_review import context_fit, prior_trend
from .momentum import wilder_atr
from .patterns import PatternDetector


PATTERN_LEVELS = {'Hammer', 'InvertedHammer', 'BullishEngulfing', 'BearishEngulfing',
                  'HangingMan', 'ShootingStar', 'PiercingLine', 'DarkCloudCover',
                  'MorningStar', 'EveningStar', 'TweezerBottom', 'TweezerTop'}


def build_levels(history, events=(), *, as_of_index=None, lookback=250, per_side=2):
    if lookback < 20 or per_side < 1:
        raise ValueError('Level lookback must be at least 20 and per-side count positive.')
    end = len(history) - 2 if as_of_index is None else min(int(as_of_index), len(history) - 2)
    if end < 0:
        return {'snapshots': [], 'latest': None, 'policy': 'No completed bars.'}
    data = history.iloc[:end + 1]
    atrs = wilder_atr(data, 20)
    seeds = {}

    def seed(ready, origin, price, role, source):
        seeds.setdefault(ready, []).append((origin, float(price), role, source))

    highs, lows = PatternDetector._confirmed_swings(data, end, 3, len(data))
    for role, points in [('resistance', highs), ('support', lows)]:
        for i, price in points:
            seed(i + 3, i, price, role, 'confirmed_swing')
    for event in events:
        i = int(event['bar_index'])
        name = event.get('canonical_pattern', event['pattern'])
        if name not in PATTERN_LEVELS or i > end or event.get('source') == 'price_structure':
            continue
        start = int(event['evidence_span']['start_index'])
        value = atrs.iloc[start - 1] if start > 0 else float('nan')
        prior = prior_trend(data, start, float(value) if value == value else None)
        if context_fit(event, prior['state']) is not True:
            continue
        ready = i
        if name in {'HangingMan', 'InvertedHammer'}:
            if i + 1 > end:
                continue
            boundary = (min(data.Open.iloc[i], data.Close.iloc[i]) if name == 'HangingMan'
                        else max(data.Open.iloc[i], data.Close.iloc[i]))
            if int(event['expected_direction']) * (data.Close.iloc[i + 1] - boundary) <= 0:
                continue
            ready = i + 1
        role = 'support' if event['expected_direction'] > 0 else 'resistance'
        span = data.iloc[start:i + 1]
        price = span.Low.min() if role == 'support' else span.High.max()
        seed(ready, i, price, role, name)

    zones = []
    snapshots = []
    for i in range(end + 1):
        row = data.iloc[i]
        atr = float(atrs.iloc[i])
        zones = [zone for zone in zones if i - zone['last_origin_index'] <= lookback]
        # First update known levels with this completed close, THEN add new evidence.
        for zone in zones:
            outside = ((zone['role'] == 'support' and row.Close < zone['lower'] - zone['break_buffer']) or
                       (zone['role'] == 'resistance' and row.Close > zone['upper'] + zone['break_buffer']))
            contact = bool(row.Low <= zone['upper'] and row.High >= zone['lower'])
            if outside:
                zone['role'] = 'resistance' if zone['role'] == 'support' else 'support'
                zone['breaks'] += 1
                zone['last_break_index'] = i
                zone['role_since_index'] = i
                zone['polarity'] = 'potential_role_reversal'
            elif contact and not zone['contact_active'] and i - zone['last_test_index'] >= 3:
                zone['tests'] += 1
                zone['last_test_index'] = i
                if zone['polarity'] == 'potential_role_reversal' and i > zone['last_break_index']:
                    held = row.Close >= zone['upper'] if zone['role'] == 'support' else row.Close <= zone['lower']
                    if held:
                        zone['polarity'] = 'retested_role_reversal'
            zone['contact_active'] = contact
        if atr == atr and atr > 0:
            for origin, price, role, source in seeds.get(i, []):
                # A fixed band avoids transitive clustering and retrospective widening.
                nearby = [zone for zone in zones if zone['role'] == role and zone['lower'] <= price <= zone['upper']]
                if nearby:
                    zone = min(nearby, key=lambda item: abs(item['price'] - price))
                    if origin not in zone['origins']:
                        zone['origins'].append(origin)
                    if source not in zone['sources']:
                        zone['sources'].append(source)
                    zone['last_origin_index'] = max(zone['last_origin_index'], origin)
                    continue
                lower, upper = price - .35 * atr, price + .35 * atr
                # Evidence that is already broken when it becomes observable is not active support/resistance.
                if (role == 'support' and row.Close < lower - .1 * atr) or (role == 'resistance' and row.Close > upper + .1 * atr):
                    continue
                identity = hashlib.sha256(f'{data.Date.iloc[origin]}|{role}|{source}'.encode()).hexdigest()[:12]
                zones.append({'id': identity, 'price': price, 'lower': lower, 'upper': upper,
                              'role': role, 'original_role': role, 'available_from_index': i,
                              'role_since_index': i,
                              'origin_index': origin, 'last_origin_index': origin, 'origins': [origin],
                              'sources': [source], 'tests': 0, 'breaks': 0, 'last_break_index': -1,
                              'last_test_index': i, 'contact_active': bool(row.Low <= upper and row.High >= lower),
                              'polarity': 'original', 'break_buffer': .1 * atr})
        chosen = []
        for role in ('support', 'resistance'):
            eligible = [zone for zone in zones if zone['role'] == role and
                        (zone['lower'] <= row.Close if role == 'support' else zone['upper'] >= row.Close)]
            eligible.sort(key=lambda zone: (max(zone['lower'] - row.Close, row.Close - zone['upper'], 0),
                                            -len(zone['origins']), -zone['last_origin_index']))
            for zone in eligible[:per_side]:
                chosen.append({key: list(value) if isinstance(value, list) else value
                               for key, value in zone.items() if key not in {'contact_active', 'last_test_index', 'break_buffer'}})
        snapshots.append({'index': i, 'time': str(row.Date), 'close': float(row.Close), 'zones': chosen})
    return {'snapshots': snapshots, 'latest': snapshots[-1],
            'policy': f'Completed bars only. Three-bar confirmed swings and context-compatible pattern extrema; fixed ±0.35 ATR20 bands at availability, 0.1 ATR break buffer, {lookback}-bar evidence expiry. Up to {per_side} nearest zones per role, not probability-ranked. Separate touch episodes at least three bars apart. Role reversal is potential until a later test holds. Numeric thresholds are project research choices, not book quotations.'}
