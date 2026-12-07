"""Reproducible offline candle/level diagnostics, NOT labelled accuracy."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json

from pattern_intelligence.features import add_technical_features
from pattern_intelligence.market_data import load_ohlcv_csv
from pattern_intelligence.service import PatternIntelligenceService
from pattern_intelligence.settings import ARTIFACTS_DIR, RAW_DATA_DIR
from pattern_intelligence.support_resistance import build_levels

FILES = {
    '^NSEI': RAW_DATA_DIR/'INDEX_NSEI_10y_1d.csv',
    '^NSEBANK': RAW_DATA_DIR/'market_cache/NSEBANK_1d.csv',
    'RELIANCE.NS': RAW_DATA_DIR/'market_cache/RELIANCE_NS_1d.csv',
    'HDFCBANK.NS': RAW_DATA_DIR/'HDFCBANK_NS_10y_1d.csv',
    'ICICIBANK.NS': RAW_DATA_DIR/'ICICIBANK_NS_10y_1d.csv',
}


def main():
    destination = ARTIFACTS_DIR/'candle_context_audits'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    destination.mkdir(parents=True, exist_ok=False)
    service = PatternIntelligenceService()
    # Diagnostics are rule/context checks. Synthetic-image votes are not truth.
    service._load_visual_verifier = lambda: None
    service._load_reviewed_model = lambda: None
    report = {'run_utc': datetime.now(timezone.utc).isoformat(), 'symbols': {},
              'limits': ['Saved daily data only; actual coverage is reported per symbol.',
                         'No independent chart labels: recognition precision/recall and ML accuracy are unavailable.',
                         'Context counts are overlapping observations, not independent trades or votes.',
                         'Historical outcomes are gross five-bar descriptive samples, not forecasts or untouched holdout results.',
                         'Later confirmation is a separate diagnostic, never an event-time prediction feature.',
                         'Only the nearest two zones per role are inspected; missing zones are not invented.',
                         'Source prices/corporate actions require independent verification; final supplied candle excluded from levels.']}
    failed = False
    for symbol, path in FILES.items():
        try:
            source_bytes = path.read_bytes()
            snapshot = destination/(symbol.replace('^','').replace('.','_')+'_input.csv')
            snapshot.write_bytes(source_bytes)
            history = add_technical_features(load_ohlcv_csv(snapshot))
            scan = service._scan_history(symbol, history, '1d')
            candles = [event for event in scan['recognition_observations'] if event['source'] != 'price_structure']
            states = Counter('fits' if event['candle_review']['context_compatible'] is True else
                             'shape_only' if event['candle_review']['context_compatible'] is False else
                             'inconclusive' for event in candles)
            follow = Counter(event['candle_review']['follow_through'] for event in candles)
            levels = scan['level_analysis']
            # End one bar before the prefix tail, matching final-bar exclusion.
            cut = max(30, len(history)//2)
            prefix = build_levels(history.iloc[:cut], [event for event in candles if event['bar_index'] < cut])
            invariant = levels['snapshots'][:cut-1] == prefix['snapshots']
            if not invariant:
                failed = True
            report['symbols'][symbol] = {
                'source': str(path), 'snapshot': str(snapshot), 'sha256': hashlib.sha256(source_bytes).hexdigest(),
                'bars': len(history), 'first_bar': str(history.Date.iloc[0]), 'last_bar': str(history.Date.iloc[-1]),
                'candle_observations': len(candles), 'prior_context_counts': dict(states),
                'later_close_counts': dict(follow), 'level_prefix_invariant': invariant,
                'latest_levels': levels['latest'], 'recent_window': scan['window_analysis']}
            print(f'{symbol}: {len(history)} bars; {dict(states)}; historical levels invariant={invariant}', flush=True)
        except (OSError, ValueError) as error:
            failed = True
            report['symbols'][symbol] = {'error': str(error), 'source': str(path)}
            print(f'{symbol}: {error}', flush=True)
    (destination/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
    lines = ['# Candlestick context and horizontal-zone audit', '',
             'These counts diagnose classification context and causal level availability, not recognition accuracy.', '',
             '| Symbol | Actual bars | Context fits | Shape only | Inconclusive | Past levels unchanged |',
             '|---|---:|---:|---:|---:|---|']
    coverage = []
    for symbol, row in report['symbols'].items():
        if 'error' in row:
            lines.append(f'| {symbol} | ERROR | - | - | - | See JSON |')
            continue
        counts = row['prior_context_counts']
        lines.append(f"| {symbol} | {row['bars']} | {counts.get('fits',0)} | {counts.get('shape_only',0)} | {counts.get('inconclusive',0)} | {row['level_prefix_invariant']} |")
        coverage.append(f"- {symbol}: {row['first_bar']} to {row['last_bar']}.")
    lines += ['', '## Actual input coverage', '', *coverage]
    lines += ['', '## Recent patterns: descriptive same-symbol outcomes', '',
              '| Symbol | Pattern / direction | Wins / cases | Non-positive | Median adverse move | Same-context wins / cases |',
              '|---|---|---:|---:|---:|---:|']
    for symbol, row in report['symbols'].items():
        if 'error' in row:
            continue
        for result in row['recent_window']['rows']:
            context = result['same_context']
            match = 'N/A' if context is None else f"{context['wins']} / {context['cases']}"
            adverse = result['median_adverse_excursion']
            mae = 'N/A' if adverse is None else f'{adverse:.2%}'
            lines.append(f"| {symbol} | {result['display_name']} / {result['direction']} | {result['wins']} / {result['sample_size']} | {result['non_positive_outcomes']} | {mae} | {match} |")
    lines += ['', 'A win is signed next-open to fifth-close return above zero, before costs. Zero is non-positive. '
              'Each pattern/direction uses non-overlapping observations; all exits precede the current ten-bar window. '
              'Same-context cases additionally match prior trend and pre-existing zone location, not later confirmation. '
              'Adverse move is against-direction wick excursion, not portfolio drawdown. JSON includes Wilson intervals.', '', *report['limits']]
    (destination/'RESULTS.md').write_text('\n'.join(lines), encoding='utf-8')
    print(f"Report: {destination/'RESULTS.md'}", flush=True)
    if failed:
        raise SystemExit('At least one input/check failed; inspect the saved report.')


if __name__ == '__main__':
    main()
