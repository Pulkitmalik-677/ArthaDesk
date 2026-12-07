"""Run the fixed ATR bracket research protocol on saved Indian daily prices."""
from datetime import datetime, timezone
import hashlib
import json

from pattern_intelligence.market_data import load_ohlcv_csv
from pattern_intelligence.settings import ARTIFACTS_DIR, RAW_DATA_DIR
from pattern_intelligence.strategy_replay import RULE_NAMES, evaluate_strategy, summarize

FILES = {
    '^NSEI': RAW_DATA_DIR/'INDEX_NSEI_10y_1d.csv',
    '^NSEBANK': RAW_DATA_DIR/'market_cache/NSEBANK_1d.csv',
    'RELIANCE.NS': RAW_DATA_DIR/'market_cache/RELIANCE_NS_1d.csv',
    'HDFCBANK.NS': RAW_DATA_DIR/'HDFCBANK_NS_10y_1d.csv',
    'ICICIBANK.NS': RAW_DATA_DIR/'ICICIBANK_NS_10y_1d.csv',
}


def main():
    destination = ARTIFACTS_DIR/'strategy_replays'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    destination.mkdir(parents=True, exist_ok=False)
    symbols = {}
    for symbol, path in FILES.items():
        try:
            # Preserve exact input bytes before rolling caches change again.
            snapshot = destination/(symbol.replace('^','').replace('.','_')+'_input.csv')
            source_bytes = path.read_bytes()
            snapshot.write_bytes(source_bytes)
            result = evaluate_strategy(load_ohlcv_csv(snapshot), allow_vwap=not symbol.startswith('^'))
            result['vwap_policy'] = 'Disabled for spot indices' if symbol.startswith('^') else 'Provider-reported volume; independent quality unverified'
            result.update(source=str(path), input_snapshot=str(snapshot), sha256=hashlib.sha256(source_bytes).hexdigest())
            symbols[symbol] = result
            print(f"{symbol}: {result['bars']} saved bars, {result['eligible_events']} events", flush=True)
        except (OSError, ValueError) as error:
            symbols[symbol] = {'error': str(error), 'source': str(path)}
            print(f'{symbol}: data unavailable', flush=True)
    pooled = {}
    for rule in RULE_NAMES:
        trades = [trade for row in symbols.values() if 'ledger' in row
                  for trade in row['ledger'][int(len(row['ledger'])*.8):] if trade['filters'][rule]]
        pooled[rule] = summarize(trades, include_equity=False)
    report = {'run_utc': datetime.now(timezone.utc).isoformat(),
              'protocol': {'version': 'fixed_atr_v2_vwap20', 'filters': list(RULE_NAMES),
                           'supertrend': [20,2], 'macd': [12,26,9], 'warmup': 200,
                           'entry': 'Next open', 'stop_atr': 1, 'target_atr': 2, 'max_holding_bars': 10,
                           'cost_bps_roundtrip': 20, 'gap_fill': 'Observed opening price',
                           'ambiguous_intrabar': 'Stop first', 'last_bar': 'Excluded from outcomes',
                           'overlap': 'Common ten-bar reservation for all filters',
                           'evaluation': 'Five chronological descriptive blocks and final 20 percent of the common event universe',
                           'limits': ['Previously examined archived daily data; no fresh independent holdout or live fills',
                                      'VWAP variants are additional retrospective hypotheses; missing/zero volume produces no eligible VWAP cases',
                                      'Spot-index VWAP filters are disabled: constituent/proxy volume is not traded index volume',
                                      'VWAP uses rolling twenty-bar HLC3 weighting, not session or anchored VWAP',
                                      'Stop/target settings are fixed research assumptions, not optimized parameters',
                                      'Cash-equity shorting availability, borrow, liquidity and variable execution costs not modeled',
                                      'Index results describe price paths, not tradable index instruments',
                                      'Trade-sequence equity assumes full 1x notional reinvestment at each trade; no leverage',
                                      'Pooled equity drawdown omitted because different securities overlap',
                                      'MAE/MFE include whole exit-bar extremes and are upper bounds',
                                      'No research result automatically changes deployed analysis']},
              'symbols': symbols, 'pooled_final_slice': pooled}
    (destination/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
    fmt = lambda value: 'N/A' if value is None else f'{value:.2%}'
    lines = ['# Fixed ATR strategy replay', '',
             'Supertrend 20/2 flip; next-open entry; 1 ATR stop; 2 ATR target; ten-bar timeout; 20 bps round-trip cost.',
             'Five fixed chronological blocks are diagnostic. Final 20% below has already-examined historical prices.',
             'VWAP20 and MACD+VWAP20 are additional retrospective comparisons, not independently validated improvements.', '',
             '| Symbol | Filter | Cases | Net wins | Mean net return | Stops / targets | Trade-sequence drawdown |',
             '|---|---|---:|---:|---:|---:|---:|']
    for symbol, row in symbols.items():
        if 'error' in row:
            lines.append(f'| {symbol} | Missing saved history | — | — | — | — | — |')
            continue
        for rule, score in row['final_slice'].items():
            lines.append(f"| {symbol} | {rule} | {score['cases']} | {fmt(score['net_win_rate'])} | {fmt(score['mean_net_return'])} | {score['stop_exits']} / {score['target_exits']} | {fmt(score['max_trade_sequence_drawdown'])} |")
    lines += ['', '## Pooled final slice (no combined equity curve)', '',
              '| Filter | Cases | Net wins | Mean net return | Profit factor |', '|---|---:|---:|---:|---:|']
    for rule, score in pooled.items():
        pf = 'N/A' if score['profit_factor'] is None else f"{score['profit_factor']:.2f}"
        lines.append(f"| {rule} | {score['cases']} | {fmt(score['net_win_rate'])} | {fmt(score['mean_net_return'])} | {pf} |")
    lines += ['', *report['protocol']['limits'], '',
              'Inspect each chronological block and ledger before comparing filters. A lower win rate can still have better expectancy; small samples cannot establish a robust improvement.']
    (destination/'RESULTS.md').write_text('\n'.join(lines), encoding='utf-8')
    print(f"Report: {destination/'RESULTS.md'}")


if __name__ == '__main__':
    main()
