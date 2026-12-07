from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from uuid import uuid4
from pathlib import Path

import pandas as pd

from .market_data import MarketDataRouter
from .features import add_technical_features
from .ml_detector import build_detection_training_set, train_pattern_verifier
from .modeling import train_outcome_ranker
from .research import ResearchPolicy, build_event_ledger, build_reliability_catalog, research_summary
from .service import PatternIntelligenceService
from .settings import ARTIFACTS_DIR, DEFAULT_BENCHMARK, DEFAULT_SYMBOLS, PROCESSED_DATA_DIR, ensure_project_dirs
from .vision import LEGACY_DATASET_DIR, render_candle_window, train_legacy_visual_verifier, vision_artifact_path
from .recognition_learning import export_review_windows, train_reviewed_model, ARTIFACT_NAME
from .chart_export import export_scan_images


def _symbols(value: str | None) -> list[str]:
    return [symbol.strip().upper() for symbol in (value.split(",") if value else DEFAULT_SYMBOLS) if symbol.strip()]


def run_research(args: argparse.Namespace) -> None:
    ensure_project_dirs()
    symbols = _symbols(args.symbols)
    client = MarketDataRouter()
    benchmark = client.fetch(args.benchmark, period=args.period, interval="1d")
    histories: dict[str, pd.DataFrame] = {}
    failures: dict[str, str] = {}
    for symbol in symbols:
        try:
            histories[symbol] = client.fetch(symbol, period=args.period, interval="1d")
            print(f"Fetched {symbol}: {len(histories[symbol])} daily rows")
        except Exception as error:
            failures[symbol] = str(error)
            print(f"Skipped {symbol}: {error}")
    if not histories:
        raise RuntimeError("No symbol histories were downloaded; research cannot continue.")

    policy = ResearchPolicy(horizon_sessions=args.horizon)
    events = build_event_ledger(histories, benchmark, policy, benchmark_symbol=args.benchmark)
    catalog = build_reliability_catalog(events, policy)
    detection_samples = build_detection_training_set(histories)
    event_path = PROCESSED_DATA_DIR / "events.csv"
    catalog_path = ARTIFACTS_DIR / "pattern_reliability.csv"
    metric_path = ARTIFACTS_DIR / "research_metrics.json"
    model_path = ARTIFACTS_DIR / "outcome_ranker.joblib"
    verifier_path = ARTIFACTS_DIR / "pattern_verifier.joblib"
    events.to_csv(event_path, index=False)
    detection_samples.to_csv(PROCESSED_DATA_DIR / "detection_training_windows.csv", index=False)
    catalog.to_csv(catalog_path, index=False)
    model_metrics, _ = train_outcome_ranker(events, model_path)
    verifier_metrics, _ = train_pattern_verifier(detection_samples, verifier_path)
    summary = research_summary(events, catalog, policy)
    summary["model_metrics"] = model_metrics
    summary["pattern_verifier_metrics"] = verifier_metrics
    summary["download_failures"] = failures
    metric_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"\nEvent ledger: {event_path}")
    print(f"Reliability catalog: {catalog_path}")
    print(f"Metrics: {metric_path}")
    print("\nReliable universe patterns:")
    reliable = catalog[(catalog["scope"] == "universe") & catalog["reliable"]]
    print(reliable[["pattern", "sample_size", "success_rate", "wilson_lower", "mean_directional_abnormal_return"]].to_string(index=False) if not reliable.empty else "No pattern met the conservative initial threshold.")


def run_scan(args: argparse.Namespace) -> None:
    service = PatternIntelligenceService(benchmark_symbol=args.benchmark)
    result = service.scan_symbol(args.symbol.upper(), args.period, args.interval, args.lookback)
    output_dir = ARTIFACTS_DIR / "scans"
    output_dir.mkdir(parents=True, exist_ok=True)
    symbol_name = re.sub(r"[^A-Za-z0-9_-]", "_", args.symbol.upper())
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = output_dir / f"{symbol_name}_{args.interval}_{stamp}_{uuid4().hex[:8]}.json"
    result["saved_report"] = str(output)
    output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    if getattr(args, 'save_images', False):
        result['saved_images'] = export_scan_images(output)
        output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')
    if args.json:
        print(json.dumps(result, indent=2, default=str))
        return

    summary = result["candidate_summary"]
    cache = result["market_cache"]
    print(f"\n{result['symbol']} - {result['interval']} - as of {result['as_of']}")
    print(f"Last close: {result['latest_close']} - data: {cache['status'].replace('_', ' ')}")
    print(f"Scanned {summary['bars_scanned']} candles from {summary['scan_start']} (UTC timestamps)")
    print(f"Recognition: {summary['detected_candidate_count']} candle events / tracked structures; {summary['formation_count']} unique structures")
    print(f"Geometry review: {summary['geometry_rejected_observations']} rejected or experimental structure observations saved for audit")
    print(f"Complete report: {output}")
    momentum=result.get('momentum_analysis',{})
    quality=momentum.get('data_quality',{})
    print(f"Data quality: {quality.get('status','unverified')} | zero-volume bars: {quality.get('zero_volume_bars','unknown')} | large opening gaps: {len(quality.get('large_opening_gaps',[]))}")
    current=momentum.get('current')
    print('\nEVENT MOMENTUM BASELINE: Supertrend 20/2 | MACD 12/26/9')
    if current:
        print(f"  {'Bullish' if current['direction']>0 else 'Bearish'} since {current['anchor_event']['time']} | {current['bars_since_transition']} bars since flip")
        print(f"  Event VWAP: {current['event_anchored_vwap']} | session VWAP: {momentum.get('session_vwap')} | MACD aligned: {current['macd_aligned']}")
        sequence=current['anchor_event'].get('sequence_evidence')
        if sequence:
            print('  FIVE-CANDLE TRANSITION EVIDENCE (not a forecast)')
            print('  Closes: ' + ' -> '.join(str(c['close']) for c in sequence['candles']))
            for pattern in sequence['patterns']:
                print(f"    {pattern.get('display_name', pattern['pattern'])}: candles {pattern['pattern_start_index']}..{pattern['completion_index']} | completes {pattern['completion_time']} | {pattern['relationship_to_flip']} flip | prior context aligned: {pattern['context_aligned']}")
            print('  Reviewed ML at transition: ' + sequence.get('reviewed_ml',{}).get('status','not_available'))
        for row in momentum['historical_outcomes']:
            mae='N/A' if row['median_mae'] is None else f"{row['median_mae']:.2%}"
            print(f"  {row['horizon_bars']}-bar outcome: {row['wins']}/{row['cases']} wins; opposite flips {row['opposite_flip_failures']}; median adverse move {mae}; {row['evidence']}")
            if row.get('return_quantiles'):
                q=row['return_quantiles'];ci=row['success_rate_wilson_95']
                print(f"    Historical signed return P10/median/P90: {q['p10']:.2%} / {q['p50']:.2%} / {q['p90']:.2%}; descriptive win-rate interval: {ci[0]:.1%} to {ci[1]:.1%}")
    else:
        print('  No confirmed transition in loaded history; do not infer a trend origin.')
    print('  Gross historical event outcomes, not calibrated forecasts. MAE is a return fraction. Final bar unverified.')
    if result.get('saved_images'):
        print(f"Annotated images: {result['saved_images']['directory']}")
    print("\nLAST AVAILABLE CANDLE (completion unverified)")
    live = result["live_formations"]
    if live:
        for event in live:
            _print_signal(event, "LATEST SHAPE - completion/freshness unverified")
    else:
        print("  No qualified classical formation on the current candle. This is normal; inspect recent confirmations below.")

    print("\nHISTORICAL CANDLE SHAPES (price outcome not evaluated)")
    recent = result["recent_confirmations"][-8:]
    if recent:
        for event in recent:
            _print_signal(event, "SHAPE MATCH")
    else:
        print("  No qualified confirmation in this scan window.")
    structures = sorted(result["formations"], key=lambda event: event["last_observed"])[-12:]
    if structures:
        print("\nLATEST UNIQUE STRUCTURES")
        for event in structures:
            print(f"  {event['signal_state'].upper()}: {event.get('display_name', event['canonical_pattern'])} | first seen {event['first_seen']} | observations {event['observation_count']} | id {event['formation_id']}")
    print("\nFormation states: " + str(dict(Counter(event['signal_state'] for event in result['formations']))))
    learned = result["learned_recognition"]
    print("Reviewed-chart ML: " + learned["status"] + (" | " + ", ".join(learned["labels"]) if learned["labels"] else ""))
    print("Terminal preview: latest 8 historical candle events and 12 structures; complete history is in the saved report. This does not change detection.")
    print("Heuristic scores are not recognition accuracy. Exploratory same-stock frequencies are saved under window_analysis; they are not calibrated forecasts.")


def _print_signal(event: dict, state: str) -> None:
    direction = "bullish" if int(event["expected_direction"]) > 0 else "bearish" if int(event["expected_direction"]) < 0 else "neutral"
    pattern = event.get("display_name", event.get("canonical_pattern", event["pattern"]))
    print(
        f"  {state}: {pattern} ({direction}) - {event['date']} - "
        f"heuristic shape/context {float(event['shape_score']) * 100:.1f}/{float(event['context_score']) * 100:.1f} out of 100"
    )
    vision = event.get("vision_confirmation")
    if vision and vision.get("status") == "visual_match":
        print(f"    Legacy image label agrees: {vision['visual_label']}; real-chart recognition unvalidated")
    elif vision and vision.get("status") == "visual_disagrees":
        print(f"    Legacy image label disagrees: {vision['visual_label']}; real-chart recognition unvalidated")
    elif vision and vision.get("status") != "not_covered_by_legacy_vision_set":
        print(f"    Visual check: {vision.get('note', vision.get('status'))}")


def run_vision_train(args: argparse.Namespace) -> None:
    ensure_project_dirs()
    dataset = Path(args.dataset) if args.dataset else LEGACY_DATASET_DIR
    result = train_legacy_visual_verifier(dataset, vision_artifact_path())
    print("\nVisual pattern verifier trained")
    print(f"Training images: {result['training_samples']} | held-out images: {result['test_samples']}")
    print(f"Synthetic-image test accuracy: {result['test_accuracy']:.2%} | macro F1: {result['test_macro_f1']:.2%}")
    print("Scope: visual-similarity precheck only. It is not calibrated price-outcome evidence.")


def run_audit(args: argparse.Namespace) -> None:
    ensure_project_dirs()
    market = MarketDataRouter().fetch_with_metadata(args.symbol.upper(), args.period, args.interval)
    history = add_technical_features(market.data)
    image = render_candle_window(history, len(history) - 1, context_bars=args.bars)
    safe_symbol = args.symbol.upper().replace("^", "INDEX_").replace(".", "_")
    safe_interval = args.interval.replace("/", "_")
    stamp = pd.Timestamp(history.iloc[-1]["Date"]).strftime("%Y%m%d_%H%M")
    output = ARTIFACTS_DIR / "visual_audits" / f"{safe_symbol}_{safe_interval}_{stamp}.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)
    print(f"Visual audit chart: {output}")
    print(f"Uses the exact {len(history.iloc[max(0, len(history) - args.bars):])}-bar OHLC window passed to image confirmation.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Context-aware candlestick detection and historical reliability research")
    subparsers = parser.add_subparsers(dest="command", required=True)
    images = subparsers.add_parser('chart-export', help='Save annotated images from an exact saved scan, without downloading data')
    images.add_argument('--report', required=True)
    images.add_argument('--output', help='New output directory (existing directories are protected)')
    images.set_defaults(handler=lambda args: print(json.dumps(export_scan_images(args.report, args.output), indent=2)))

    review = subparsers.add_parser("review-export", help="Export real 40-candle images and unlabelled review records")
    review.add_argument("--symbol", required=True)
    review.add_argument("--period", default="2y")
    review.add_argument("--interval", default="1d")
    review.add_argument("--output", required=True, help="New directory; existing review annotations are never overwritten")
    def run_review(args):
        history = MarketDataRouter().fetch(args.symbol.upper(), args.period, args.interval)
        print(json.dumps(export_review_windows(history,args.symbol.upper(),args.interval,args.output),indent=2))
    review.set_defaults(handler=run_review)

    learning = subparsers.add_parser("recognition-train", help="Train multi-label image/OHLC recognition from reviewed real windows")
    learning.add_argument("--dataset", required=True, help="Completed reviews.json (reviewer, labels, reviewed=true)")
    learning.set_defaults(handler=lambda args: print(json.dumps(train_reviewed_model(args.dataset,ARTIFACTS_DIR / ARTIFACT_NAME),indent=2)))

    research = subparsers.add_parser("research", help="Download historical daily data and build event-study artefacts")
    research.add_argument("--symbols", help="Comma-separated market symbols. Defaults to an NSE sample universe.")
    research.add_argument("--benchmark", default=DEFAULT_BENCHMARK)
    research.add_argument("--period", default="10y")
    research.add_argument("--horizon", type=int, default=5, choices=[1, 3, 5, 10])
    research.set_defaults(handler=run_research)

    scan = subparsers.add_parser("scan", help="Scan latest available daily candles for one market symbol")
    scan.add_argument("--symbol", required=True)
    scan.add_argument("--benchmark", default=DEFAULT_BENCHMARK)
    scan.add_argument("--period", default="2y")
    scan.add_argument("--interval", default="1d")
    scan.add_argument("--lookback", type=int, default=None, help="Optional number of recent bars; default scans all fetched history.")
    scan.add_argument("--json", action="store_true", help="Print the complete raw event payload for debugging.")
    scan.add_argument('--save-images', action='store_true', help='Save every matched candle window and every tracked structure as PNG images')
    scan.set_defaults(handler=run_scan)

    vision_train = subparsers.add_parser("vision-train", help="Train the legacy image-based visual pattern precheck")
    vision_train.add_argument("--dataset", help="Path to folders of legacy labelled candle images. Defaults to the supplied Candlestick pattern dataset.")
    vision_train.set_defaults(handler=run_vision_train)

    audit = subparsers.add_parser("audit", help="Save the exact candle image used by visual confirmation")
    audit.add_argument("--symbol", required=True)
    audit.add_argument("--period", default="5d")
    audit.add_argument("--interval", default="3m")
    audit.add_argument("--bars", type=int, default=40, choices=range(10, 121))
    audit.set_defaults(handler=run_audit)

    serve = subparsers.add_parser("serve", help="Run the FastAPI backend for dashboard integration")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    def run_server(args: argparse.Namespace) -> None:
        import uvicorn

        uvicorn.run("pattern_intelligence.api:app", host=args.host, port=args.port, reload=False, ws_max_size=4096)

    serve.set_defaults(handler=run_server)
    args = parser.parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
