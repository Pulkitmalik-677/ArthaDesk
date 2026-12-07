"""Offline, exact-input replay of the current Indian chart interpretation."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys

import pandas as pd

from pattern_intelligence.data_quality import quality_report, validate_candles
from pattern_intelligence.features import add_technical_features
from pattern_intelligence.interpretation_backtest import (
    PROTOCOL, RULES, evaluate_interpretation, summarize_events)
from pattern_intelligence.market_data import _resample, load_ohlcv_csv
from pattern_intelligence.service import PatternIntelligenceService
from pattern_intelligence.settings import ARTIFACTS_DIR, PROJECT_ROOT, RAW_DATA_DIR

INPUTS = [
    ('^NSEI', '1d', 'INDEX_NSEI_10y_1d.csv', None),
    ('^NSEBANK', '1d', 'market_cache/NSEBANK_1d.csv', None),
    ('RELIANCE.NS', '1d', 'market_cache/RELIANCE_NS_1d.csv', None),
    ('HDFCBANK.NS', '1d', 'HDFCBANK_NS_10y_1d.csv', None),
    ('ICICIBANK.NS', '1d', 'ICICIBANK_NS_10y_1d.csv', None),
    ('TCS.NS', '1d', 'TCS_NS_10y_1d.csv', None),
    ('INFY.NS', '1d', 'INFY_NS_10y_1d.csv', None),
    ('ITC.NS', '1d', 'ITC_NS_10y_1d.csv', None),
    ('SBIN.NS', '1d', 'SBIN_NS_10y_1d.csv', None),
    ('RELIANCE.NS', '3m', 'market_cache/RELIANCE_NS_1m.csv', '3min'),
    ('RELIANCE.NS', '15m', 'market_cache/RELIANCE_NS_15m.csv', None),
    ('RELIANCE.NS', '1h', 'market_cache/RELIANCE_NS_60m.csv', None),
    ('RELIANCE.NS', '1wk', 'market_cache/RELIANCE_NS_1wk.csv', None),
]
LIMITS = [
    'This tests fixed interpretation hypotheses, not a single deployed order rule. No parameters were optimized or promoted.',
    'Previously examined snapshots, not an untouched holdout. Five chronological blocks are retrospective diagnostics.',
    'Directional success is next-open to Nth-close signed return > cost; zero is failure. Opposite flip is a separate failure definition.',
    'The common 20-bar reservation reduces sample size but prevents overlapping trades and unequal filter opportunities.',
    'Wilson intervals are descriptive binomial intervals; serial and cross-security dependence are not corrected.',
    'Fifteen filters and many pattern labels invite multiple testing. An isolated high win rate does not establish an edge.',
    'Excursions are against-direction within-holding-window wicks, not portfolio drawdown. Bracket exit-bar excursions are upper bounds.',
    'Per-symbol drawdown assumes sequential full 1x-notional reinvestment at exits; not mark-to-market or a risk-sized portfolio. Pooled drawdown omitted.',
    'Fixed 0/10/20/50 bps costs are illustrative; liquidity, taxes, borrow, spreads and variable fees are not modeled.',
    'Bearish outcomes are hypothetical short price paths. Overnight cash-equity shortability and tradable index futures/ETF basis are not modeled.',
    'Index VWAP and volume filters are disabled. Stock rolling VWAP20 is not session or event-anchored VWAP.',
    'Missing-bar coverage, exchange completion, adjustment and source correctness remain unverified. Gap sensitivity is not a repair.',
    'Intraday/weekly snapshots have limited coverage; they are separate diagnostics, never pooled with daily or claimed as ten-year intraday data.',
    'Frequency probes use only earlier matured outcomes and abstain below 20 cases. They are not calibrated or deployed ML forecasts.',
    'Outcome backtests do not measure recognition precision, recall, missed patterns, or causal explanations. Those require independent chart labels.',
    'News, order execution, learned visual recognition and continuous live feed availability are outside this offline test.',
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pct(value):
    return 'N/A' if value is None else f'{value:.2%}'


def prefix_check(service, symbol, interval, history, scan, result):
    cut = max(35, len(history)//2)
    if cut >= len(history):
        return {'passed': False, 'reason': 'Not enough bars for prefix check'}
    prefix_scan = service._scan_history(symbol, history.iloc[:cut].copy(), interval)
    prefix_result = evaluate_interpretation(history.iloc[:cut].copy(), prefix_scan, allow_volume=not symbol.startswith('^'))
    expected = [r['decision'] for r in result['all_decisions'] if r['decision']['index'] < cut-1]
    actual = [r['decision'] for r in prefix_result['all_decisions']]
    unchanged_levels = scan['level_analysis']['snapshots'][:cut-1] == prefix_scan['level_analysis']['snapshots']
    def known_breakouts(s):
        return sorted((f['formation_id'], t['bar_index'], int(f.get('breakout_direction', f['expected_direction'])))
                      for f in s['formations'] for t in f['transitions']
                      if t['state'] == 'breakout_confirmed' and t['bar_index'] < cut-1)
    structures = known_breakouts(scan) == known_breakouts(prefix_scan)
    return {'passed': expected == actual and unchanged_levels and structures,
            'cut_bars': cut, 'decisions_checked': len(actual),
            'decisions_unchanged': expected == actual, 'levels_unchanged': unchanged_levels,
            'known_structure_breakouts_unchanged': structures,
            'note': 'Truncated history retains an unverified final bar. No later close review or future breakout may change an earlier decision.'}


def write_summary(destination, manifest, results):
    lines = ['# Full available-history interpretation backtest', '',
             'Supertrend 20/2, MACD 12/26/9, five-candle interpretation, pre-existing levels, rolling VWAP and volume.',
             'Fixed hypotheses; next-open entries; no tuning, automatic deployment or fresh holdout claim.', '',
             '## Coverage and causality', '',
             '| Instrument / interval | Bars | Actual coverage (UTC / daily business dates) | Completed flips / reserved events | Prefix check |',
             '|---|---:|---|---:|---|']
    for key, row in results.items():
        if 'error' in row:
            lines.append(f"| {key} | ERROR | {row['error']} | - | FAIL |")
        else:
            lines.append(f"| {key} | {row['bars']} | {row['first_bar']} to {row['last_bar']} | {row['all_completed_flips_post_warmup']} / {row['eligible_events']} | {row['prefix_check']['passed']} |")
    daily = [row for key, row in results.items() if key.endswith('/1d') and 'error' not in row]
    main = [row for row in daily if row['symbol'] in {'^NSEI', '^NSEBANK', 'RELIANCE.NS', 'HDFCBANK.NS', 'ICICIBANK.NS'}]
    pooled = {}
    for name, rows, scope in [('core_five_final', main, 'final'), ('all_nine_final', daily, 'final'), ('all_nine_full', daily, 'full')]:
        events = [e for row in rows for e in (row['chronological_blocks'][-1]['events'] if scope == 'final' else row['ledger'])]
        pooled[name] = summarize_events(events, include_equity=False)
        lines += ['', f'## {name.replace("_", " ").title()}: five-bar exit, 20 bps', '',
                  '| Interpretation | Cases | Net positive / failure | Rate (Wilson 95%) | Mean net | Mean lift vs baseline | Opposite flips | ATR bracket mean net |',
                  '|---|---:|---:|---|---:|---:|---:|---:|']
        for rule, summary in pooled[name].items():
            score = summary['horizons']['5']['costs']['20']
            bounds = score['wilson_95']
            interval = f'{pct(bounds[0])}–{pct(bounds[1])}' if bounds else 'N/A'
            lines.append(f"| {rule} | {score['cases']} | {score['wins']} / {score['non_positive_outcomes']} | {pct(score['observed_success_rate'])} ({interval}) | {pct(score['mean_net_return'])} | {pct(summary['five_bar_mean_lift_vs_baseline'])} | {score['opposite_flip_failures']} | {pct(summary['bracket']['mean_net_return'])} |")
    lines += ['', '## Per-instrument final block: unfiltered baseline', '',
              '| Instrument / interval | Cases | Five-bar net mean | Net wins | Five-bar trade-sequence drawdown | 10-bar ATR stop / target / timeout |',
              '|---|---:|---:|---:|---:|---|']
    for key, row in results.items():
        if 'error' in row:
            continue
        final = row['final_block']['supertrend_only']
        s, b = final['horizons']['5']['costs']['20'], final['bracket']
        lines.append(f"| {key} | {s['cases']} | {pct(s['mean_net_return'])} | {pct(s['observed_success_rate'])} | {pct(s['max_trade_sequence_drawdown'])} | {b['stop_exits']} / {b['target_exits']} / {b['time_exits']} |")
    lines += ['', '## Past-frequency sustainability check (gross five-bar outcome)', '',
              '| Instrument / interval | Past-only cases / Brier | Context cases / Brier | Context abstentions | Context same-case past Brier |',
              '|---|---|---|---:|---|']
    for key, row in results.items():
        if 'error' in row:
            continue
        a, b = (row['frequency_probe']['scores'][name] for name in ('past_frequency', 'context_frequency'))
        fmt = lambda x: 'N/A' if x is None else f'{x:.4f}'
        lines.append(f"| {key} | {a['cases']} / {fmt(a['brier'])} | {b['cases']} / {fmt(b['brier'])} | {b['abstentions']} | {fmt(b['brier_past_frequency_same_cases'])} |")
    lines += ['', '## Exact displayed age-matched review', '',
              'The current trend-age review is tested separately, at ages 0/3/5/10/20 bars. '
              'Only already-survived decisions and historical outcomes ending before the flip are used. '
              'The subsequent five bars are outcomes, never a survival filter. Ages overlap and are not pooled.', '',
              '| Instrument / interval | Age | Forecasts / eligible | Brier (50% = .25) | Follow when frequency ≥50%: cases / mean net |',
              '|---|---:|---:|---:|---|']
    for key, row in results.items():
        if 'error' in row:
            continue
        for age in row['deployed_age_review']['rows']:
            net = age['direction_follow_at_frequency_ge_50_net20']
            error = 'N/A' if age['brier'] is None else f"{age['brier']:.4f}"
            lines.append(f"| {key} | {age['age_bars']} | {age['forecast_cases']} / {age['eligible_decisions']} | {error} | {net['cases']} / {pct(net['mean_net_return'])} |")
    lines += ['', '## Baseline final daily block: horizon and cost sensitivity', '',
              '| Holding bars | Cases | Mean gross | Mean net 10 / 20 / 50 bps | Net20 success | Median / p90 adverse move | Opposite flip failures |',
              '|---|---:|---:|---|---:|---|---:|']
    for h, horizon in pooled['all_nine_final']['supertrend_only']['horizons'].items():
        costs = horizon['costs']
        s = costs['20']
        lines.append(f"| {h} | {s['cases']} | {pct(costs['0']['mean_net_return'])} | {pct(costs['10']['mean_net_return'])} / {pct(s['mean_net_return'])} / {pct(costs['50']['mean_net_return'])} | {pct(s['observed_success_rate'])} | {pct(s['median_adverse_excursion'])} / {pct(s['p90_adverse_excursion'])} | {s['opposite_flip_failures']} |")
    lines += ['', 'Brier is squared probability error (lower is better; constant 50% = 0.25 on identical cases). '
              'Context and unconditional Brier must be compared on identical cases; this table includes that comparator. '
              'Sparse samples trigger abstention, not fabricated confidence.', '',
              '## Detailed evidence', '',
              'Each instrument JSON includes all completed flip interpretations and exclusion reasons, event-time patterns/levels, '
              '1/3/5/10/20-bar outcomes, cost sensitivity, long/short price-path directions, ATR bracket stops/targets, '
              'chronological blocks, past-only frequency ledger, all directional candle labels and first structure breakouts '
              '(including later-invalidated ones). Per-label samples overlap across labels and must not be pooled.', '',
              'Exact source and normalized candle copies, source/code hashes, environment versions and the frozen protocol '
              'are in manifest.json. reports are retrospective; no candidate is promoted based on the highest result.', '',
              '## Limits', '', *[f'- {limit}' for limit in LIMITS]]
    (destination/'RESULTS.md').write_text('\n'.join(lines), encoding='utf-8')
    return pooled


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-run', type=Path, help='Replay exact source snapshots from an earlier interpretation run')
    args = parser.parse_args()
    destination = ARTIFACTS_DIR/'interpretation_backtests'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    destination.mkdir(parents=True, exist_ok=False)
    manifest = {'run_utc': datetime.now(timezone.utc).isoformat(), 'protocol': PROTOCOL,
                'limits': LIMITS, 'python': sys.version,
                'packages': {p: importlib.metadata.version(p) for p in ('numpy', 'pandas', 'TA-Lib')},
                'code_sha256': {str(p.relative_to(PROJECT_ROOT)): digest(p)
                                for p in sorted((PROJECT_ROOT/'src/pattern_intelligence').glob('*.py'))}, 'inputs': []}
    manifest['code_sha256'][str(Path(__file__).relative_to(PROJECT_ROOT))] = digest(Path(__file__))
    # Save protocol BEFORE inspecting any new outcomes. No result-driven tuning.
    (destination/'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    service = PatternIntelligenceService()
    service._load_visual_verifier = lambda: None
    service._load_reviewed_model = lambda: None
    results, failed = {}, False
    for symbol, interval, relative, rule in INPUTS:
        key = f'{symbol}/{interval}'
        slug = symbol.replace('^', '').replace('.', '_')+'_'+interval
        path = args.input_run/(slug+'_source.csv') if args.input_run else RAW_DATA_DIR/relative
        try:
            source_bytes = path.read_bytes()
            source = destination/(slug+'_source.csv')
            source.write_bytes(source_bytes)
            # Reject invalid/missing/duplicate raw bars BEFORE normalization can
            # drop a row or manufacture missing volume. Exact inputs stay archived.
            validate_candles(pd.read_csv(source))
            data = _resample(load_ohlcv_csv(source), rule)
            normalized = destination/(slug+'_candles.csv')
            data.to_csv(normalized, index=False)
            quality = quality_report(data)
            print(f'{key}: scanning {len(data)} exact saved bars ...', flush=True)
            history = add_technical_features(data)
            scan = service._scan_history(symbol, history, interval)
            result = evaluate_interpretation(history, scan, allow_volume=not symbol.startswith('^'))
            result['prefix_check'] = prefix_check(service, symbol, interval, history, scan, result)
            failed |= not result['prefix_check']['passed']
            gaps = [item['index'] for item in quality['large_opening_gaps']]
            clean_events = [e for e in result['ledger'] if not any(e['decision']['index']-5 <= g <= e['outcomes']['20']['exit_index'] for g in gaps)]
            result['large_gap_sensitivity'] = {'excluded_events': len(result['ledger'])-len(clean_events),
                                               'scores': summarize_events(clean_events, include_equity=True)}
            result.update(symbol=symbol, interval=interval, quality=quality,
                          volume_enabled=not symbol.startswith('^'),
                          status='insufficient_post_warmup_events' if not result['eligible_events'] else 'retrospective_diagnostic')
            result['direction_slices'] = {
                name: summarize_events([e for e in result['ledger'] if e['decision']['direction'] == direction], include_equity=True)
                for name, direction in [('bullish_price_paths', 1), ('bearish_price_paths', -1)]}
            target = destination/(slug+'_results.json')
            target.write_text(json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')
            results[key] = result
            manifest['inputs'].append({'symbol': symbol, 'interval': interval, 'source': str(path),
                                       'snapshot': str(source), 'source_sha256': digest(source),
                                       'normalized_sha256': digest(normalized), 'resample': rule,
                                       'result': str(target)})
            print(f"{key}: {result['eligible_events']} common events; prefix={result['prefix_check']['passed']}", flush=True)
        except (OSError, ValueError) as error:
            failed = True
            results[key] = {'error': str(error), 'source': str(path)}
            print(f'{key}: ERROR {error}', flush=True)
    pooled = write_summary(destination, manifest, results)
    manifest.update(checks_passed=not failed,
                    pooled_scores=pooled,
                    errors={key: row for key, row in results.items() if 'error' in row})
    (destination/'manifest.json').write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding='utf-8')
    print(f"Report: {destination/'RESULTS.md'}", flush=True)
    if failed:
        raise SystemExit('One or more inputs/causality checks failed. Inspect report before interpreting outcomes.')


if __name__ == '__main__':
    main()
