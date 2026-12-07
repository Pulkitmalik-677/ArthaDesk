"""Independent return/fill arithmetic audit of an exact saved backtest.

Does not call the replay outcome or bracket functions. Does not independently
validate indicator definitions, source prices, recognition labels or live fills.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

import pandas as pd
import numpy as np

from pattern_intelligence.trend_filters import trend_indicators


def close(a, b):
    return math.isclose(float(a), float(b), rel_tol=1e-10, abs_tol=1e-10)


def verify(run):
    manifest = json.loads((run/'manifest.json').read_text(encoding='utf-8'))
    rows, errors, checked = [], [], 0
    for source in manifest['inputs']:
        slug = source['symbol'].replace('^', '').replace('.', '_')+'_'+source['interval']
        path = run/(slug+'_candles.csv')
        actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual_hash != source['normalized_sha256']:
            errors.append({'instrument': slug, 'error': 'Normalized input hash mismatch'})
            continue
        original = run/(slug+'_source.csv')
        if hashlib.sha256(original.read_bytes()).hexdigest() != source['source_sha256']:
            errors.append({'instrument': slug, 'error': 'Exact source input hash mismatch'})
            continue
        data = pd.read_csv(path)
        result = json.loads((run/(slug+'_results.json')).read_text(encoding='utf-8'))
        local_checks = 0
        last_reserved = -1
        for event in result['ledger']:
            d = event['decision']
            i, direction, atr = d['index'], d['direction'], d['atr']
            if i+1 <= last_reserved or i+20 >= len(data)-1:
                errors.append({'instrument':slug, 'index':i, 'error':'Overlap or unverified outcome'})
            last_reserved = i+20
            entry = float(data.Open.iloc[i+1])
            for h, outcome in event['outcomes'].items():
                end = i+int(h)
                path = data.iloc[i+1:end+1]
                expected = direction*(float(data.Close.iloc[end])-entry)/entry
                mae = max(0., (entry-float(path.Low.min()))/entry if direction > 0 else
                          (float(path.High.max())-entry)/entry)
                mfe = max(0., (float(path.High.max())-entry)/entry if direction > 0 else
                          (entry-float(path.Low.min()))/entry)
                valid = (outcome['exit_index'] == end and close(outcome['directional_return'], expected) and
                         close(outcome['mae'], mae) and close(outcome['mfe'], mfe) and
                         outcome['win'] == (expected > 0))
                if not valid:
                    errors.append({'instrument':slug, 'index':i, 'horizon':h, 'error':'Return/excursion mismatch'})
                local_checks += 1
            # Independent fixed ATR bracket: opening gaps first, then stop-first
            # OHLC collision, otherwise next ten closes. No replay helper used.
            trade = event['bracket']
            if trade is not None:
                stop, target = entry-direction*atr, entry+direction*2*atr
                end, exit_price, reason, ambiguous = i+10, float(data.Close.iloc[i+10]), 'time_exit', False
                for k in range(i+1, i+11):
                    bar = data.iloc[k]
                    if direction*(float(bar.Open)-stop) <= 0:
                        end, exit_price, reason = k, float(bar.Open), 'stop_gap'
                        break
                    if direction*(float(bar.Open)-target) >= 0:
                        end, exit_price, reason = k, float(bar.Open), 'target_gap'
                        break
                    stop_hit = float(bar.Low) <= stop if direction > 0 else float(bar.High) >= stop
                    target_hit = float(bar.High) >= target if direction > 0 else float(bar.Low) <= target
                    if stop_hit or target_hit:
                        end, exit_price = k, stop if stop_hit else target
                        reason, ambiguous = ('stop' if stop_hit else 'target'), bool(stop_hit and target_hit)
                        break
                expected = direction*(exit_price-entry)/entry
                valid = (trade['entry_index'] == i+1 and trade['exit_index'] == end and
                         close(trade['entry'], entry) and close(trade['stop'], stop) and close(trade['target'], target) and
                         close(trade['exit'], exit_price) and trade['exit_reason'] == reason and
                         close(trade['gross_return'], expected) and close(trade['net_return'], expected-.002) and
                         trade['ambiguous_bar_stop_first'] == ambiguous)
                if not valid:
                    errors.append({'instrument':slug, 'index':i, 'error':'Bracket fill/cost mismatch'})
                local_checks += 1
        for block in result['chronological_blocks']:
            for event in block['events']:
                i = event['decision']['index']
                if not (block['start_index'] <= i < block['end_index_exclusive'] and
                        event['outcomes']['20']['exit_index'] < block['end_index_exclusive']):
                    errors.append({'instrument':slug, 'index':i, 'error':'Block outcome crosses boundary'})
                local_checks += 1
        # Independently count matured prior outcomes for the two frequency
        # probes. Do not call frequency_probe or age_matched_outcomes. Shared
        # indicator arithmetic is reused; this is NOT independent ST parity.
        ledger = result['ledger']
        for probe in result['frequency_probe']['ledger']:
            current = next(e for e in ledger if e['decision']['index'] == probe['index'])
            prior = [e for e in ledger if e['decision']['index'] < probe['index'] and
                     e['outcomes']['5']['exit_index'] <= probe['index']]
            cohort = [e for e in prior if e['decision']['cohort_key'] == current['decision']['cohort_key']]
            for field, sample, size in [('past_frequency', prior, 'past_cases'),
                                         ('context_frequency', cohort, 'context_cases')]:
                probability = (sum(e['outcomes']['5']['win'] for e in sample)+1)/(len(sample)+2) if len(sample) >= 20 else None
                actual = probe[field]
                valid = probe[size] == len(sample) and (actual is None if probability is None else actual is not None and close(actual, probability))
                if not valid:
                    errors.append({'instrument':slug, 'index':probe['index'], 'error':'Matured frequency mismatch', 'field':field})
                local_checks += 1
        trends = trend_indicators(data)
        directions = trends.st_direction.to_numpy()
        histogram = trends.macd_histogram.to_numpy()
        flips = [i for i in range(20, len(data)-1) if directions[i] != directions[i-1]]
        aligned = {i:None if not math.isfinite(histogram[i]) else bool(directions[i]*histogram[i] > 0) for i in flips}
        for age_row in result['deployed_age_review']['rows']:
            age = age_row['age_bars']
            reserved = -1
            for item in age_row['ledger']:
                anchor, direction, decision = item['anchor_index'], item['direction'], item['decision_index']
                previous_end, wins, adverse, cases = -1, 0, [], 0
                for old in flips:
                    at_age = old+age
                    if old >= anchor or directions[old] != direction or aligned[old] != aligned.get(anchor):
                        continue
                    if at_age+5 >= anchor or at_age+1 <= previous_end:
                        continue
                    if not (directions[old:at_age+1] == direction).all():
                        continue
                    opening = float(data.Open.iloc[at_age+1])
                    ret = direction*(float(data.Close.iloc[at_age+5])-opening)/opening
                    window = data.iloc[at_age+1:at_age+6]
                    adverse.append(max(0., (opening-float(window.Low.min()))/opening if direction > 0 else
                                       (float(window.High.max())-opening)/opening))
                    cases += 1
                    wins += int(ret > 0)
                    previous_end = at_age+5
                expected = wins/cases if cases >= 20 else None
                p = item['historical_frequency']
                valid = decision == anchor+age and decision+1 > reserved and decision+5 < len(data)-1
                valid &= bool((directions[anchor:decision+1] == direction).all())
                valid &= item['historical_cases'] == cases
                valid &= (p is None if expected is None else p is not None and close(p, expected))
                valid &= (item['historical_median_mae'] is None if not adverse else close(item['historical_median_mae'], float(np.median(adverse))))
                opening = float(data.Open.iloc[decision+1])
                actual_return = direction*(float(data.Close.iloc[decision+5])-opening)/opening
                valid &= close(item['outcome']['directional_return'], actual_return)
                if not valid:
                    errors.append({'instrument':slug, 'index':decision, 'age':age, 'error':'Age-frequency timing/count/outcome mismatch'})
                reserved = decision+5
                local_checks += 1
        # Check ALL published aggregate counts/cost means, including rejected
        # subsets. These calculations do not reuse the summarizer.
        for name, events, scores in [('full', result['ledger'], result['full']),
                                     *[(f"block_{b['block']}", b['events'], b['scores']) for b in result['chronological_blocks']]]:
            for rule, summary in scores.items():
                chosen = [e for e in events if e['decision']['filters'][rule]]
                for h, scored in summary['horizons'].items():
                    for cost, score in scored['costs'].items():
                        values = [e['outcomes'][h]['directional_return']-float(cost)/10000 for e in chosen]
                        n = len(values)
                        valid = score['cases'] == n and score['wins'] == sum(v > 0 for v in values)
                        valid &= score['non_positive_outcomes'] == n-score['wins']
                        valid &= (score['mean_net_return'] is None if not n else close(score['mean_net_return'], sum(values)/n))
                        if not valid:
                            errors.append({'instrument':slug, 'slice':name, 'rule':rule, 'horizon':h,
                                           'cost':cost, 'error':'Published aggregate mismatch'})
                        local_checks += 1
        checked += local_checks
        examples = []
        if ledger:
            candidates = [ledger[0], min(ledger, key=lambda e:e['outcomes']['5']['directional_return']),
                          max(ledger, key=lambda e:e['outcomes']['5']['directional_return'])]
            seen = set()
            for event in candidates:
                d, o = event['decision'], event['outcomes']['5']
                if d['index'] in seen:
                    continue
                seen.add(d['index'])
                examples.append({'signal':d['time'], 'direction':d['direction'],
                                 'entry_date':str(data.Date.iloc[d['index']+1]), 'entry':float(data.Open.iloc[d['index']+1]),
                                 'exit_date':str(data.Date.iloc[o['exit_index']]), 'exit':float(data.Close.iloc[o['exit_index']]),
                                 'gross_return':o['directional_return'], 'net_20bps':o['directional_return']-.002,
                                 'mae':o['mae'], 'context_candle':d['filters']['context_candle']})
        rows.append({'instrument':slug, 'events':len(ledger), 'arithmetic_checks':local_checks, 'examples':examples})
    passed = not errors and manifest.get('checks_passed') is True
    record = {'run':str(run.resolve()), 'verified_utc':datetime.now(timezone.utc).isoformat(),
              'audit_script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'passed':passed, 'independent_arithmetic_checks':checked,
              'manifest_causality_passed':manifest.get('checks_passed'), 'instruments':rows, 'errors':errors,
              'limits':'Independent return/fill/count and prior-frequency timing arithmetic; age cohorts reuse the shared indicators. Not independent indicator parity, recognition labels, source validity, statistical edge or live execution.'}
    (run/'verification.json').write_text(json.dumps(record, indent=2, allow_nan=False), encoding='utf-8')
    lines = ['# Independent arithmetic audit', '', f'Passed: {passed}; {checked} arithmetic checks.', '', record['limits'], '',
             '| Instrument | Reserved events | Checks |', '|---|---:|---:|']
    for row in rows:
        lines.append(f"| {row['instrument']} | {row['events']} | {row['arithmetic_checks']} |")
    lines += ['', '## First / worst / best five-bar examples (descriptive, not recommendations)', '',
              '| Instrument | Signal | Direction | Entry date / price | Exit date / price | Gross / net20 | Adverse move | Context candle |',
              '|---|---|---:|---|---|---|---:|---|']
    for row in rows:
        for e in row['examples']:
            lines.append(f"| {row['instrument']} | {e['signal']} | {e['direction']} | {e['entry_date']} / {e['entry']:.4f} | {e['exit_date']} / {e['exit']:.4f} | {e['gross_return']:.2%} / {e['net_20bps']:.2%} | {e['mae']:.2%} | {e['context_candle']} |")
    if errors:
        lines += ['', '## Failures', '', json.dumps(errors, indent=2)]
    (run/'VERIFICATION.md').write_text('\n'.join(lines), encoding='utf-8')
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-run', type=Path, required=True)
    args = parser.parse_args()
    record = verify(args.input_run)
    print(f"Passed: {record['passed']}; {record['independent_arithmetic_checks']} independent arithmetic checks")
    print(f"Report: {args.input_run/'VERIFICATION.md'}")
    if not record['passed']:
        raise SystemExit('Saved-backtest arithmetic/causality audit failed; inspect verification.json')


if __name__ == '__main__':
    main()
