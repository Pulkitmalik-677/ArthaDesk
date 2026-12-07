"""Book-inspired, explicit candle context. Not a learnt forecast or trade rule."""
from statistics import median

from .momentum import wilder_atr


def prior_trend(history, start, atr):
    """Five closes BEFORE morphology; thresholds are our research policy."""
    previous = history.iloc[max(0, start - 5):start]
    if len(previous) < 5 or atr is None or atr <= 0:
        return {'state': 'unavailable', 'move_atr': None, 'bars': len(previous)}
    move = float(previous.Close.iloc[-1] - previous.Close.iloc[0]) / atr
    return {'state': 'rising' if move >= .5 else 'falling' if move <= -.5 else 'sideways',
            'move_atr': round(move, 4), 'bars': len(previous)}


def context_fit(event, trend):
    name = event.get('canonical_pattern', event['pattern'])
    direction = int(event['expected_direction'])
    if not direction or event.get('role') == 'neutral':
        return None
    if trend == 'unavailable':
        return None
    # Soldiers/crows describe strength/weakness, not invariably continuation.
    if name == 'ThreeWhiteSoldiers':
        return trend in {'falling', 'sideways'}
    if name == 'ThreeBlackCrows':
        return trend == 'rising'
    if event.get('role', 'reversal') == 'reversal':
        return trend == ('falling' if direction > 0 else 'rising')
    if event.get('role') == 'continuation':
        return trend == ('rising' if direction > 0 else 'falling')
    return None


def annotate_candles(history, events, levels):
    """Keep morphology, event-time context and later close confirmation separate."""
    atrs = wilder_atr(history, 20)
    snapshots = {row['index']: row for row in levels['snapshots']}
    completed = len(history) - 2
    cached = {}
    for event in events:
        if event.get('source') == 'price_structure':
            continue
        end = int(event['bar_index'])
        start = int(event['evidence_span']['start_index'])
        if start not in cached:
            value = atrs.iloc[start - 1] if start > 0 else float('nan')
            atr = float(value) if value == value and value > 0 else None
            cached[start] = prior_trend(history, start, atr), atr
        prior, atr = cached[start]
        fit = context_fit(event, prior['state'])
        direction = int(event['expected_direction'])
        morphology = history.iloc[start:end + 1]
        low, high = float(morphology.Low.min()), float(morphology.High.max())
        # Only zones already known before the FIRST pattern candle can corroborate it.
        known = snapshots.get(start - 1, {})
        candidates = known.get('zones', [])
        relevant = [zone for zone in candidates if zone['role'] == ('support' if direction > 0 else 'resistance')]
        extreme = low if direction > 0 else high
        near = []
        if direction and atr:
            near = [zone for zone in relevant
                    if max(zone['lower'] - extreme, extreme - zone['upper'], 0) <= .5 * atr]
        location = 'near_support' if near and direction > 0 else 'near_resistance' if near else 'no_nearby_zone'
        name = event.get('canonical_pattern', event['pattern'])
        required = name in {'HangingMan', 'InvertedHammer'}
        # Book-specific next-close checks; general follow-through is deliberately stricter.
        trigger = (max(float(history.Open.iloc[end]), float(history.Close.iloc[end])) if name == 'InvertedHammer'
                   else min(float(history.Open.iloc[end]), float(history.Close.iloc[end])) if name == 'HangingMan'
                   else high if direction > 0 else low)
        invalidation = low if direction > 0 else high
        follow = 'not_directional' if not direction else 'awaiting_close' if end > completed else 'not_observed'
        observed_index = None
        if direction and end <= completed:
            stop = min(completed, end + (1 if required else 3))
            for i in range(end + 1, stop + 1):
                close = float(history.Close.iloc[i])
                if direction * (close - invalidation) < 0:
                    follow, observed_index = 'invalidated_on_close', i
                    break
                if direction * (close - trigger) > 0:
                    follow, observed_index = 'close_confirmation' if required else 'range_follow_through', i
                    break
            if follow == 'not_observed' and stop < end + (1 if required else 3):
                follow = 'awaiting_close'
        volume = history.Volume.iloc[max(0, end - 20):end] if 'Volume' in history else []
        reference = float(volume.mean()) if len(volume) == 20 else 0
        relative_volume = float(history.Volume.iloc[end]) / reference if reference > 0 else None
        event['candle_review'] = {
            'prior_trend': prior, 'context_compatible': fit, 'location': location,
            'multi_scale_context': {str(bars): {
                'available_bars': min(start, bars),
                'return_before_pattern': float(history.Close.iloc[start-1]/history.Close.iloc[start-bars]-1) if start >= bars else None
            } for bars in (5,20,50)},
            'pre_existing_zone_ids': [zone['id'] for zone in near],
            'context_signature': f"{prior['state']}|{location}" if prior['state'] != 'unavailable' else None,
            'completion': 'unverified_last_bar' if end > completed else 'completed_shape',
            'confirmation_required': required, 'follow_through': follow,
            'confirmation_index': observed_index, 'confirmation_price': trigger if direction else None,
            'invalidation_price': invalidation if direction else None,
            'relative_volume_prior_20': relative_volume,
            'pattern_low': low, 'pattern_high': high,
            'note': 'Prior trend and existing zones were known at the pattern close. Later confirmation is time-stamped separately, never an event-time ML feature. A reversal can become a pause; these prices are review boundaries, not targets or orders.'}


def outcome_summary(values, adverse=None):
    """Descriptive gross sample; zero returns count as non-positive outcomes."""
    from math import sqrt
    n = len(values)
    wins = sum(value > 0 for value in values)
    rate = wins / n if n else None
    bounds = None
    if n:
        z = 1.96
        denominator = 1 + z * z / n
        center = (rate + z * z / (2 * n)) / denominator
        margin = z * sqrt(rate * (1 - rate) / n + z * z / (4 * n * n)) / denominator
        bounds = [round(center - margin, 4), round(center + margin, 4)]
    return {'cases': n, 'wins': wins, 'non_positive_outcomes': n - wins,
            'observed_success_rate': rate, 'wilson_95': bounds,
            'mean_directional_return': sum(values) / n if n else None,
            'median_adverse_excursion': median(adverse) if adverse else None}
