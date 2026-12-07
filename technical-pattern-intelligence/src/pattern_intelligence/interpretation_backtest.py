"""Frozen, causal interpretation experiments; no trading or model promotion.

The dashboard is descriptive, so these explicit hypotheses are not a hidden
deployed buy/sell algorithm. Recognition accuracy still needs independent labels.
"""
from collections import defaultdict
from copy import deepcopy

import numpy as np

from .candlestick_review import outcome_summary
from .momentum import age_matched_outcomes, outcome
from .sequences import transition_sequence
from .strategy_replay import replay_bracket, replay_filters, summarize
from .trend_filters import trend_indicators

HORIZONS = (1, 3, 5, 10, 20)
COSTS_BPS = (0, 10, 20, 50)
RULES = ('supertrend_only', 'macd_aligned', 'ema50_aligned', 'ema200_aligned',
         'adx25', 'macd_ema50_adx25', 'vwap20_aligned', 'macd_vwap20_aligned',
         'context_candle', 'uncontested_context', 'context_at_existing_level',
         'macd_context', 'macd_context_at_level', 'macd_context_volume',
         'five_candle_range_break')
PROTOCOL = {
    'version': 'interpretation_v2_age_review', 'supertrend': [20, 2], 'macd': [12, 26, 9],
    'warmup_bars': 200, 'context_bars': 5, 'horizons_bars': list(HORIZONS),
    'rules': list(RULES), 'costs_bps_round_trip': list(COSTS_BPS),
    'entry': 'Next open after completed decision candle',
    'fixed_exit': 'Nth subsequent close; no future-informed early exit',
    'bracket': {'stop_atr': 1, 'target_atr': 2, 'timeout_bars': 10,
                'cost_bps': 20, 'gaps': 'Observed open', 'collision': 'Stop first'},
    'reservation': 'Common 20-bar reservation, including filtered-out events',
    'blocks': 'Five equal post-warmup bar-count blocks; exit crossing block boundary excluded',
    'final_bar': 'Unverified, excluded from decisions and outcomes',
    'frequency_probe': '5-bar gross positive outcome; previous matured common events only; '
                       'Beta(1,1) frequency, minimum 20; no trained ML or deployment',
    'frequency_context': 'Same direction, MACD alignment, usable contextual candle and prior-level location',
    'deployed_age_review': {'ages_bars': [0, 3, 5, 10, 20], 'horizon_bars': 5,
                           'minimum_past_cases': 20, 'overlap': 'Five-bar reservations within each age',
                           'history': 'Exact deployed same-direction, flip-MACD-aligned, survivor cohort; exits before anchor'},
}


def finite(value):
    return float(value) if value is not None and np.isfinite(value) else None


def decision_snapshot(frame, index, observations, levels, *, allow_volume=True):
    """Use the SAME sequence as the chart, removing all future close reviews."""
    direction = int(frame.st_direction.iloc[index])
    sequence = transition_sequence(frame, {'index': index, 'direction': direction}, observations)
    patterns = []
    for pattern in sequence['patterns']:
        p = deepcopy(pattern)
        required = p['pattern'] in {'HangingMan', 'InvertedHammer'}
        usable = (p['context_aligned'] is True and
                  p['development_by_flip'] != 'range_rejected' and
                  p['close_review_by_flip'] != 'invalidated_on_close' and
                  (not required or p['close_review_by_flip'] == 'close_confirmation'))
        p['usable_at_decision'] = bool(usable)
        p['confirmation_required'] = required
        patterns.append(p)
    aligned = [p for p in patterns if p['usable_at_decision'] and p['direction'] == direction]
    opposed = [p for p in patterns if p['usable_at_decision'] and p['direction'] == -direction]
    at_level = [p for p in aligned if p['pre_existing_level_location'] in {'near_support', 'near_resistance'}]
    row = frame.iloc[index]
    flags = replay_filters(row, direction)
    relative_volume = None
    if allow_volume and 'Volume' in frame and index >= 20:
        reference = float(frame.Volume.iloc[index-20:index].mean())
        if reference > 0:
            relative_volume = float(row.Volume) / reference
    flags.update(context_candle=bool(aligned),
                 uncontested_context=bool(aligned) and not opposed,
                 context_at_existing_level=bool(at_level),
                 macd_context=flags['macd_aligned'] and bool(aligned),
                 macd_context_at_level=flags['macd_aligned'] and bool(at_level),
                 macd_context_volume=flags['macd_aligned'] and bool(aligned) and
                                     relative_volume is not None and relative_volume >= 1.,
                 five_candle_range_break=bool(sequence['summary'][
                     'flip_close_above_previous_four_highs' if direction > 0 else
                     'flip_close_below_previous_four_lows']))
    zones = next((r['zones'] for r in levels['snapshots'] if r['index'] == index), [])
    return {'index': index, 'time': str(row.Date), 'direction': direction,
            'supertrend': finite(row.supertrend), 'atr': finite(row.event_atr),
            'macd_histogram': finite(row.macd_histogram),
            'rolling_vwap20': finite(row.get('replay_vwap20')),
            'relative_volume_prior20': relative_volume, 'filters': flags,
            'patterns': patterns, 'levels_known_at_close': deepcopy(zones),
            'five_candle_summary': sequence['summary'],
            'cohort_key': f"{direction}|{int(flags['macd_aligned'])}|{int(bool(aligned))}|{int(bool(at_level))}"}


def score_paths(paths, cost_bps=20., *, include_equity=False):
    """Returns/cost sensitivity, not a calibrated classification probability."""
    values = [p['directional_return'] - cost_bps / 10000 for p in paths]
    result = outcome_summary(values, [p['mae'] for p in paths])
    result.update(mean_net_return=result.pop('mean_directional_return'), cost_bps=cost_bps,
                  opposite_flip_failures=sum(p['opposite_flip'] for p in paths),
                  median_favorable_excursion=float(np.median([p['mfe'] for p in paths])) if paths else None,
                  p90_adverse_excursion=float(np.quantile([p['mae'] for p in paths], .9)) if paths else None,
                  return_quantiles={str(q): float(np.quantile(values, q)) if values else None
                                    for q in (.1, .5, .9)},
                  max_trade_sequence_drawdown=None)
    gains = sum(v for v in values if v > 0)
    losses = -sum(v for v in values if v < 0)
    result['profit_factor'] = gains/losses if losses else None
    if values and include_equity:
        equity = np.r_[1., np.cumprod(np.maximum(0., 1+np.asarray(values)))]
        result['max_trade_sequence_drawdown'] = float((1-equity/np.maximum.accumulate(equity)).max())
    return result


def summarize_events(events, *, include_equity=False):
    results = {}
    for rule in RULES:
        chosen = [e for e in events if e['decision']['filters'][rule]]
        horizons = {}
        for h in HORIZONS:
            paths = [e['outcomes'][str(h)] for e in chosen]
            long_returns = [e['decision']['direction']*p['directional_return'] for e, p in zip(chosen, paths)]
            horizons[str(h)] = {'costs': {str(c): score_paths(paths, c, include_equity=include_equity) for c in COSTS_BPS},
                                'same_dates_always_long_mean_gross': float(np.mean(long_returns)) if long_returns else None}
        bracket = summarize([e['bracket'] for e in chosen if e['bracket'] is not None], include_equity=include_equity)
        # This measures selection, not a causal effect: all hypotheses use the
        # same baseline events and selected outcomes, with no changed entry time.
        baseline = [e['outcomes']['5']['directional_return']-.002 for e in events]
        selected = [e['outcomes']['5']['directional_return']-.002 for e in chosen]
        rejected = [e['outcomes']['5']['directional_return']-.002 for e in events
                    if not e['decision']['filters'][rule]]
        results[rule] = {'coverage': len(chosen)/len(events) if events else None,
                         'five_bar_mean_lift_vs_baseline': float(np.mean(selected)-np.mean(baseline)) if selected else None,
                         'rejected_five_bar_mean_net': float(np.mean(rejected)) if rejected else None,
                         'horizons': horizons, 'bracket': bracket}
    return results


def frequency_probe(events):
    """Walk-forward frequency diagnostics. Abstain instead of inventing certainty."""
    ledger = []
    for e in events:
        i = e['decision']['index']
        matured = [old for old in events if old['decision']['index'] < i and old['outcomes']['5']['exit_index'] <= i]
        cohort = [old for old in matured if old['decision']['cohort_key'] == e['decision']['cohort_key']]
        def estimate(sample):
            return ((sum(t['outcomes']['5']['win'] for t in sample)+1)/(len(sample)+2)
                    if len(sample) >= 20 else None)
        ledger.append({'index': i, 'time': e['decision']['time'],
                       'past_cases': len(matured), 'context_cases': len(cohort),
                       'last_matured_exit_index': max((old['outcomes']['5']['exit_index'] for old in matured), default=None),
                       'past_frequency': estimate(matured), 'context_frequency': estimate(cohort),
                       'observed_positive': int(e['outcomes']['5']['win'])})
    scores = {}
    for key in ('past_frequency', 'context_frequency'):
        sample = [r for r in ledger if r[key] is not None]
        bins = []
        for low in (0., .2, .4, .6, .8):
            rows = [r for r in sample if low <= r[key] < low+.2]
            bins.append({'lower': low, 'upper': low+.2, 'cases': len(rows),
                         'mean_frequency': float(np.mean([r[key] for r in rows])) if rows else None,
                         'observed_rate': float(np.mean([r['observed_positive'] for r in rows])) if rows else None})
        scores[key] = {'cases': len(sample), 'abstentions': len(ledger)-len(sample),
                       'brier': float(np.mean([(r[key]-r['observed_positive'])**2 for r in sample])) if sample else None,
                       'brier_constant_50_same_cases': .25 if sample else None,
                       'brier_past_frequency_same_cases': float(np.mean([(r['past_frequency']-r['observed_positive'])**2 for r in sample])) if sample else None,
                       'calibration_bins': bins}
    return {'scores': scores, 'ledger': ledger, 'note': 'Exploratory matured-history frequency probe; not deployed or calibrated ML.'}


def chronological_blocks(frame, events):
    """Equal BAR-count boundaries, purge future exits at EVERY block boundary."""
    edges = np.linspace(200, max(200, len(frame)-1), 6, dtype=int)
    blocks = []
    for fold, (start, end) in enumerate(zip(edges, edges[1:]), 1):
        selected = [e for e in events if start <= e['decision']['index'] < end and
                    e['outcomes']['20']['exit_index'] < end]
        crossed = [e for e in events if start <= e['decision']['index'] < end and
                   e['outcomes']['20']['exit_index'] >= end]
        blocks.append({'block': fold, 'start_index': int(start), 'end_index_exclusive': int(end),
                       'boundary_exclusions': len(crossed), 'events': selected,
                       'scores': summarize_events(selected, include_equity=True)})
    return blocks


def evaluate_interpretation(data, scan, *, allow_volume=True):
    frame = trend_indicators(data)
    frame['replay_vwap20'] = np.nan
    if allow_volume:
        total = frame.Volume.rolling(20, min_periods=20).sum().replace(0, np.nan)
        frame['replay_vwap20'] = (((frame.High+frame.Low+frame.Close)/3)*frame.Volume).rolling(20, min_periods=20).sum()/total
    observations, levels = scan['recognition_observations'], scan['level_analysis']
    events, all_decisions, reserved = [], [], -1
    for i in range(200, len(frame)-1):
        direction = int(frame.st_direction.iloc[i])
        if direction == int(frame.st_direction.iloc[i-1]):
            continue
        decision = decision_snapshot(frame, i, observations, levels, allow_volume=allow_volume)
        record = {'decision': decision, 'exclusion': None}
        if i+20 >= len(frame)-1:
            record['exclusion'] = 'Incomplete 20-bar completed outcome'
        elif i+1 <= reserved:
            record['exclusion'] = 'Shared baseline reservation'
        else:
            results = {str(h): outcome(frame, i, direction, h) for h in HORIZONS}
            bracket = replay_bracket(frame, i, direction)
            event = {'decision': decision, 'outcomes': results, 'bracket': bracket}
            events.append(event)
            reserved = i+20
        all_decisions.append(record)
    blocks = chronological_blocks(frame, events)
    return {'bars': len(frame), 'first_bar': str(frame.Date.iloc[0]), 'last_bar': str(frame.Date.iloc[-1]),
            'all_completed_flips_post_warmup': len(all_decisions), 'eligible_events': len(events),
            'all_decisions': all_decisions, 'ledger': events,
            'full': summarize_events(events, include_equity=True), 'chronological_blocks': blocks,
            'final_block': blocks[-1]['scores'], 'frequency_probe': frequency_probe(events),
            'deployed_age_review': evaluate_age_review(frame),
            'pattern_library': evaluate_patterns(frame, observations, scan['formations'])}


def evaluate_age_review(frame):
    """Test the displayed survivor-frequency interpretation at fixed trend ages.

    Survival is required only up to the decision time, not its later outcome.
    Exact deployed cohort uses older outcomes ending BEFORE the new flip. Ages
    are reported separately: their decisions overlap, so pooling would be wrong.
    """
    confirmed = []
    for i in range(20, len(frame)-1):
        direction = int(frame.st_direction.iloc[i])
        if direction != int(frame.st_direction.iloc[i-1]):
            histogram = finite(frame.macd_histogram.iloc[i])
            confirmed.append({'index': i, 'direction': direction,
                              'macd_aligned': None if histogram is None else bool(direction*histogram > 0)})
    rows = []
    for age in (0, 3, 5, 10, 20):
        ledger, reserved = [], -1
        for anchor in confirmed:
            if anchor['index'] < 200:
                continue
            i, direction = anchor['index']+age, anchor['direction']
            if i+5 >= len(frame)-1 or i+1 <= reserved:
                continue
            if not (frame.st_direction.iloc[anchor['index']:i+1] == direction).all():
                continue
            reserved = i+5
            historical = age_matched_outcomes(frame, confirmed, anchor, age, horizons=(5,))[0]
            observed = outcome(frame, i, direction, 5)
            p = historical['success_rate'] if historical['cases'] >= 20 else None
            ledger.append({'anchor_index': anchor['index'], 'decision_index': i,
                           'decision_time': str(frame.Date.iloc[i]), 'direction': direction,
                           'historical_cases': historical['cases'], 'historical_frequency': p,
                           'historical_median_mae': historical['median_mae'], 'outcome': observed})
        evaluated = [r for r in ledger if r['historical_frequency'] is not None]
        known = [r for r in evaluated if r['historical_frequency'] >= .5]
        predicted = [r['historical_frequency'] >= .5 for r in evaluated]
        truth = [r['outcome']['win'] for r in evaluated]
        rows.append({'age_bars': age, 'eligible_decisions': len(ledger), 'forecast_cases': len(evaluated),
                     'abstentions': len(ledger)-len(evaluated),
                     'brier': float(np.mean([(r['historical_frequency']-int(r['outcome']['win']))**2 for r in evaluated])) if evaluated else None,
                     'brier_constant_50_same_cases': .25 if evaluated else None,
                     'classification_at_50': {'tp': sum(p and y for p,y in zip(predicted,truth)),
                                               'fp': sum(p and not y for p,y in zip(predicted,truth)),
                                               'tn': sum(not p and not y for p,y in zip(predicted,truth)),
                                               'fn': sum(not p and y for p,y in zip(predicted,truth))},
                     'direction_follow_at_frequency_ge_50_net20': score_paths([r['outcome'] for r in known], 20),
                     'ledger': ledger})
    return {'rows': rows, 'note': 'Exact deployed age-matched gross-frequency cohort, replayed without future survival. Ages overlap each other; do not pool or call calibrated ML.'}


def evaluate_patterns(frame, observations, formations):
    """Independent per-label five-bar descriptive samples, NOT pooled trades.

    Context filters select from the same raw-morphology reservations. Delayed
    required confirmation has a SEPARATE entry/universe, never backdated.
    All first structure breakouts count, including those later invalidated.
    """
    groups = defaultdict(list)
    neutral = defaultdict(int)
    for event in observations:
        if event['source'] == 'price_structure' or event['bar_index'] < 200 or event['bar_index'] >= len(frame)-1:
            continue
        name, direction = event['canonical_pattern'], int(event['expected_direction'])
        if not direction:
            neutral[name] += 1
        else:
            groups[(name, direction)].append(event)
    rows = []
    for (name, direction), candidates in sorted(groups.items()):
        samples = {'shape_at_close': [], 'context_ready_at_close': [],
                   'context_existing_level_at_close': [], 'after_required_confirmation': []}
        reserved, delayed_reserved = -1, -1
        for event in sorted(candidates, key=lambda e: e['bar_index']):
            i, review = int(event['bar_index']), event['candle_review']
            # Required next-close confirmation can become known AFTER the
            # morphology, so test it from its real later availability index.
            ci = review.get('confirmation_index')
            if (review['confirmation_required'] and review['context_compatible'] is True and
                    review['follow_through'] == 'close_confirmation' and ci is not None and ci+1 > delayed_reserved):
                delayed = outcome(frame, ci, direction, 5)
                if delayed:
                    samples['after_required_confirmation'].append(delayed)
                    delayed_reserved = ci+5
            result = outcome(frame, i, direction, 5)
            if result is None or i+1 <= reserved:
                continue
            reserved = i+5
            samples['shape_at_close'].append(result)
            if review['context_compatible'] is True and not review['confirmation_required']:
                samples['context_ready_at_close'].append(result)
                if review['location'] in {'near_support', 'near_resistance'}:
                    samples['context_existing_level_at_close'].append(result)
        rows.append({'pattern': name, 'direction': direction, 'observations': len(candidates),
                     'horizon': 5, 'net_20bps': {k: score_paths(v, 20) for k, v in samples.items()}})
    breakouts = defaultdict(list)
    for formation in formations:
        for transition in formation['transitions']:
            if transition['state'] == 'breakout_confirmed':
                direction = int(formation.get('breakout_direction', formation['expected_direction']))
                breakouts[(formation['canonical_pattern'], direction)].append(
                    (int(transition['bar_index']), formation['formation_id']))
                break
    structure_rows = []
    for (name, direction), candidates in sorted(breakouts.items()):
        samples, identities, reserved = [], [], -1
        for i, identity in sorted(candidates):
            if i < 200 or i+1 <= reserved:
                continue
            result = outcome(frame, i, direction, 5)
            if result:
                samples.append(result)
                identities.append({'id': identity, 'breakout_index': i, 'direction': direction, 'outcome': result})
                reserved = i+5
        structure_rows.append({'pattern': name, 'direction': direction, 'breakout_observations': len(candidates),
                               'net_20bps': score_paths(samples, 20), 'ledger': identities})
    return {'candles': rows, 'neutral_observations_no_directional_forecast': dict(neutral),
            'structures': structure_rows, 'note': 'Overlaps excluded within each label/direction only; labels overlap each other. Do not pool as independent trades. No human recognition ground truth.'}
