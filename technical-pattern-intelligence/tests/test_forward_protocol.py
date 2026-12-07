"""Tests for the forward outcome harness.

All prices, signals and forecasts here are SYNTHETIC TEST FIXTURES chosen so the
arithmetic can be checked by hand. They are not market data and not evidence about
any model, pattern or strategy.
"""
import copy
import json

import numpy as np
import pandas as pd
import pytest

from pattern_intelligence import forward_protocol as fp
from pattern_intelligence.forward_protocol import ProtocolRefusal, PromotionRefused

COST = {"TEST.FIX": 20.0}


def protocol(**overrides):
    base = copy.deepcopy(fp.DEFAULT_PROTOCOL)
    base.update(overrides)
    return base


def bars(n=40, slope=1.0, start="2026-01-01", body=1.0):
    """Bar k: Open=100+slope*k, Close=Open+body, High=max(O,C)+1, Low=min(O,C)-1 (valid OHLC).

    Defaults give High=Open+2, Low=Open-1, Close=Open+1, which the hand calculations rely on."""
    opens = 100 + slope * np.arange(n)
    closes = opens + body
    return pd.DataFrame({"Date": pd.date_range(start, periods=n, freq="D", tz="UTC"), "Open": opens,
                         "High": np.maximum(opens, closes) + 1, "Low": np.minimum(opens, closes) - 1,
                         "Close": closes, "Volume": 1.0})


def signal(index, frame, direction=1, sid=None, origin="walk_forward_refit", probability=None, recorded=None, ref=None):
    return {"signal_id": sid or f"s{index}", "symbol": "TEST.FIX", "interval": "1d", "direction": direction,
            "signal_bar_time": frame["Date"].iloc[index].isoformat(), "forecast_origin": origin,
            "probability": probability, "recorded_at_utc": recorded, "reference_direction": ref}


def run(signals, frame, stage="development", proto=None, closed=None, costs=COST, registry=None):
    return fp.evaluate_signals(signals, {("TEST.FIX", "1d"): frame}, closed or frame["Date"].iloc[-1].isoformat(),
                               costs, proto or protocol(), stage=stage, registry_dir=registry)


# ---------------------------------------------------------------- outcome arithmetic

def test_outcome_arithmetic_long_and_short_by_hand():
    frame = bars()
    valid = np.ones(len(frame), dtype=bool)
    long, _ = fp.outcome(frame, valid, 3, 1, 3, 20.0)
    # entry = Open[4] = 104; exit = Close[6] = 107; gross = 3/104; net = gross - 20bp
    assert long["entry_price"] == 104 and long["gross_return"] == pytest.approx(3 / 104)
    assert long["net_return"] == pytest.approx(3 / 104 - 0.002) and long["success"] is True
    # window bars 4..6: max High = 108, min Low = 103
    assert long["favourable_excursion"] == pytest.approx(4 / 104) and long["adverse_excursion"] == pytest.approx(1 / 104)
    short, _ = fp.outcome(frame, valid, 3, -1, 3, 20.0)
    assert short["gross_return"] == pytest.approx(-3 / 104) and short["success"] is False
    assert short["favourable_excursion"] == pytest.approx(1 / 104) and short["adverse_excursion"] == pytest.approx(4 / 104)


def test_cost_can_turn_a_small_gross_gain_into_a_net_loss():
    frame = bars()
    valid = np.ones(len(frame), dtype=bool)
    gross_gain, _ = fp.outcome(frame, valid, 3, 1, 1, 0.0001)  # entry 104, exit close 105 => +0.96%
    assert gross_gain["success"] is True
    cheap, _ = fp.outcome(frame, valid, 3, 1, 1, 50.0)
    assert cheap["gross_return"] == pytest.approx(1 / 104) and cheap["net_return"] == pytest.approx(1 / 104 - .005)
    costly, _ = fp.outcome(frame, valid, 3, 1, 1, 150.0)
    assert costly["success"] is False  # 0.96% gross < 1.5% round-trip cost


def test_unmatured_and_invalid_windows_are_excluded_not_guessed():
    frame = bars(10)
    valid = np.ones(10, dtype=bool)
    assert fp.outcome(frame, valid, 8, 1, 3, 20.0) == (None, "unmatured")
    valid[5] = False
    assert fp.outcome(frame, valid, 3, 1, 3, 20.0) == (None, "invalid_ohlc_in_window")


def test_final_supplied_candle_is_excluded_until_closure_is_established():
    frame = bars(12)
    # last bar is still forming: closed_through is the previous bar
    report = run([signal(8, frame)], frame, closed=frame["Date"].iloc[-2].isoformat(), proto=protocol(horizons_bars=[1, 3], primary_horizon_bars=3))
    assert report["bars"]["TEST.FIX|1d"]["excluded_after_closed_through"] == 1
    assert report["excluded"]["unmatured"] >= 1  # h=3 would have needed the excluded bar
    assert report["pooled"]["h1"]["signals"] == 1 and report["pooled"]["h3"]["signals"] == 0


def test_invalid_ohlc_bars_are_flagged_and_exclude_affected_outcomes():
    frame = bars(20)
    frame.loc[6, "High"] = frame.loc[6, "Low"] - 1  # impossible bar
    report = run([signal(4, frame)], frame, proto=protocol(horizons_bars=[3], primary_horizon_bars=3))
    assert report["bars"]["TEST.FIX|1d"]["invalid_bars"] == 1
    assert report["excluded"]["invalid_ohlc_in_window"] == 1 and report["outcome_rows"] == 0


# ---------------------------------------------------------------- statistics

def test_max_drawdown_formula():
    assert fp.max_drawdown([0.10, -0.20], 1.0)["max_drawdown"] == pytest.approx(1 - 0.88 / 1.10)
    assert fp.max_drawdown([0.10, -0.20], 0.5)["max_drawdown"] == pytest.approx(1 - 0.945 / 1.05)
    assert fp.max_drawdown([0.1, 0.1], 1.0)["max_drawdown"] == pytest.approx(0.0)
    assert fp.max_drawdown([], 1.0)["max_drawdown"] is None


def test_brier_score_and_skill_by_hand():
    p, y = np.array([.8, .2, .6, .4]), np.array([1, 0, 1, 0])
    rows = [{"horizon": 5, "probability": float(pp), "success": bool(yy)} for pp, yy in zip(p, y)]
    report = fp._calibration(rows, protocol(), 5)
    assert report["brier"] == pytest.approx(np.mean((p - y) ** 2))  # (0.04+0.04+0.16+0.16)/4 = 0.10
    assert report["brier"] == pytest.approx(0.10)
    assert report["baseline_brier"] == pytest.approx(0.25)  # constant 0.5
    assert report["brier_skill_vs_sample_rate"] == pytest.approx(1 - 0.10 / 0.25)
    assert fp._calibration([{"horizon": 5, "probability": None, "success": True}], protocol(), 5)["status"] == "not_applicable"


def test_non_overlapping_keeps_only_independent_signals_per_cell():
    rows = [{"symbol": "A", "interval": "1d", "signal_id": f"s{i}", "entry_index": i + 1, "exit_index": i + 5} for i in range(10)]
    kept = fp.non_overlapping(rows)
    assert [r["signal_id"] for r in kept] == ["s0", "s5"]  # s0 exits at 5; next must enter after 5, i.e. s5 (entry 6)


def test_sample_size_gate_marks_small_samples_and_blocks_a_conclusion():
    frame = bars()
    report = run([signal(i, frame) for i in (3, 10, 20)], frame)
    primary = report["pooled"]["h5"]
    assert primary["status"] == "insufficient_sample"
    assert "insufficient sample" in report["verdict_primary_horizon"]


def test_negative_result_is_reported_as_negative():
    frame = bars(60, slope=-1.0, body=-1.0)  # steadily falling prices, falling bodies
    proto = protocol(horizons_bars=[1], primary_horizon_bars=1, min_matured_signals_per_cell=5)
    report = run([signal(i, frame, direction=1) for i in range(2, 40, 2)], frame, proto=proto)
    assert report["pooled"]["h1"]["mean_net_return"] < 0
    assert report["verdict_primary_horizon"].startswith("negative")
    assert report["promotion"]["evidence_gates_met"] is False


def test_baselines_are_paired_on_the_same_signal_bars_and_reproducible():
    frame = bars(60)
    proto = protocol(horizons_bars=[1], primary_horizon_bars=1)
    sigs = [signal(i, frame, direction=1, ref=1 if i % 2 else -1) for i in range(2, 40)]
    a, b = run(sigs, frame, proto=proto), run(sigs, frame, proto=proto)
    assert a["baselines"]["random_direction"] == b["baselines"]["random_direction"]  # seeded
    long_baseline = a["baselines"]["always_long"]
    assert long_baseline["signal_minus_baseline"]["mean"] == pytest.approx(0.0)  # signals were all long too
    assert a["baselines"]["always_short"]["mean_net_return"] < a["baselines"]["always_long"]["mean_net_return"]
    assert a["baselines"]["no_trade"]["mean_net_return"] == 0.0
    no_ref = run([signal(i, frame) for i in range(2, 20)], frame, proto=proto)
    assert no_ref["baselines"]["reference_trend"]["skipped_missing_direction"] == 18


def test_costs_are_required_and_positive():
    frame = bars()
    with pytest.raises(ProtocolRefusal, match="positive round-trip cost"):
        run([signal(3, frame)], frame, costs={})
    with pytest.raises(ProtocolRefusal, match="positive round-trip cost"):
        run([signal(3, frame)], frame, costs={"TEST.FIX": 0})


# ---------------------------------------------------------------- walk-forward

def test_walk_forward_is_chronological_and_purges_overlapping_training_labels():
    times = list(pd.date_range("2026-01-01", periods=100, freq="D", tz="UTC"))
    ends = [t + pd.Timedelta(5, unit="D") for t in times]
    folds = fp.walk_forward_folds(times, ends, folds=4, min_train_dates=60)
    assert len(folds) == 4
    covered = []
    for fold in folds:
        start = pd.Timestamp(fold["test_start"])
        assert fold["train"] and fold["test"]
        assert all(times[i] < start and ends[i] < start for i in fold["train"])  # no label overlaps the test period
        assert max(times[i] for i in fold["train"]) < min(times[i] for i in fold["test"])
        covered += fold["test"]
    assert covered == sorted(set(covered)) and min(covered) >= 60  # disjoint, strictly later than min training history
    # purge actually removed something: the last 5 days before each test start were excluded
    first = folds[0]
    assert len(first["train"]) < 60 and max(first["train"]) <= 54
    with pytest.raises(ProtocolRefusal, match="distinct signal dates"):
        fp.walk_forward_folds(times[:30], ends[:30], 4, 60)


def test_development_report_contains_walk_forward_and_is_not_evidence():
    frame = bars(200)
    proto = protocol(horizons_bars=[1], primary_horizon_bars=1, walk_forward={"folds": 3, "min_train_dates": 60})
    sigs = [signal(i, frame, probability=0.6) for i in range(2, 150)]
    report = run(sigs, frame, proto=proto)
    assert report["evidence_class"] == "development_diagnostic"
    assert report["walk_forward"]["status"] == "development_diagnostic" and len(report["walk_forward"]["folds"]) == 3
    assert "calibration" in report["walk_forward"]["folds"][0]


# ---------------------------------------------------------------- protocol freezing and leakage

def frozen(at="2026-01-10T00:00:00Z", **overrides):
    return fp.freeze_protocol(protocol(**overrides), at)


def test_freeze_hash_detects_edits_and_refuses_refreezing():
    p = frozen()
    assert p["frozen_sha256"] == fp.protocol_sha256(p)
    edited = {**p, "primary_horizon_bars": 10}
    assert fp.protocol_sha256(edited) != p["frozen_sha256"]
    with pytest.raises(ProtocolRefusal, match="already frozen"):
        fp.freeze_protocol(p, "2026-02-01T00:00:00Z")
    with pytest.raises(ProtocolRefusal, match="declared in advance"):
        fp.validate_protocol(protocol(primary_horizon_bars=7))


def prospective(frame, indexes, recorded_offset_days=-1, **kw):
    out = []
    for i in indexes:
        at = frame["Date"].iloc[i + 1] + pd.Timedelta(recorded_offset_days, unit="D")  # offset -1D: recorded before the entry bar opens
        out.append(signal(i, frame, origin="frozen_prospective", recorded=at.isoformat(), **kw))
    return out


def test_confirmatory_refuses_unfrozen_protocol_and_edited_frozen_protocol(tmp_path):
    frame = bars(60)
    sigs = prospective(frame, [20, 22])
    with pytest.raises(ProtocolRefusal, match="frozen protocol"):
        run(sigs, frame, stage="confirmatory", registry=tmp_path)
    p = frozen()
    p["horizons_bars"] = [1, 3, 5, 10, 20]
    with pytest.raises(ProtocolRefusal, match="no longer matches"):
        run(sigs, frame, stage="confirmatory", proto=p, registry=tmp_path)
    assert not list(tmp_path.iterdir())  # nothing consumed by refusals


@pytest.mark.parametrize("make,message", [
    (lambda f: [signal(20, f, origin="walk_forward_refit", recorded="2026-02-01T00:00:00Z")], "not frozen_prospective"),
    (lambda f: [signal(20, f, origin="frozen_prospective")], "no recorded_at_utc"),
    (lambda f: prospective(f, [20], recorded_offset_days=-30), "recorded before the protocol was frozen"),
    (lambda f: prospective(f, [20], recorded_offset_days=+3), "not prospective"),
    (lambda f: [signal(2, f, origin="frozen_prospective", recorded="2026-02-01T00:00:00Z")], "precedes the freeze"),
])
def test_confirmatory_refuses_anything_that_is_not_untouched_prospective(tmp_path, make, message):
    frame = bars(60)
    with pytest.raises(ProtocolRefusal, match=message):
        run(make(frame), frame, stage="confirmatory", proto=frozen("2026-01-10T00:00:00Z"), registry=tmp_path)
    assert not list(tmp_path.iterdir())


def test_untouched_set_can_be_scored_once_per_frozen_protocol(tmp_path):
    frame = bars(80)
    p = frozen("2026-01-10T00:00:00Z", horizons_bars=[1], primary_horizon_bars=1)
    sigs = prospective(frame, list(range(15, 50)), probability=0.6)
    report = run(sigs, frame, stage="confirmatory", proto=p, registry=tmp_path)
    assert report["evidence_class"] == "untouched_prospective" and report["walk_forward"] is None
    assert (tmp_path / f"untouched_consumed_{p['frozen_sha256']}.json").exists()
    with pytest.raises(ProtocolRefusal, match="already consumed"):
        run(sigs, frame, stage="confirmatory", proto=p, registry=tmp_path)


def test_in_sample_forecasts_are_never_accepted():
    frame = bars()
    bad = signal(3, frame, origin="in_sample")
    with pytest.raises(ProtocolRefusal, match="In-sample"):
        run([bad], frame)
    with pytest.raises(ProtocolRefusal, match="forecast_origin"):
        run([{**signal(3, frame), "forecast_origin": None}], frame)


# ---------------------------------------------------------------- promotion gate

def test_promotion_refused_without_untouched_evidence():
    frame = bars(80)
    proto = protocol(horizons_bars=[1], primary_horizon_bars=1, min_matured_signals_per_cell=5)
    development = run([signal(i, frame, probability=0.9) for i in range(2, 60)], frame, proto=proto)
    assert development["promotion"]["promoted"] is False
    assert any(r.startswith("no_untouched_evidence") for r in development["promotion"]["reasons_unmet"])
    with pytest.raises(PromotionRefused, match="no_untouched_evidence"):
        fp.require_promotion_evidence(development, proto)


def test_promotion_refused_for_small_or_weak_untouched_sample(tmp_path):
    frame = bars(80, slope=-1.0, body=-1.0)
    p = frozen("2026-01-10T00:00:00Z", horizons_bars=[1], primary_horizon_bars=1, min_matured_signals_per_cell=5)
    sigs = prospective(frame, list(range(15, 50, 2)), probability=0.9)  # long signals into falling prices
    report = run(sigs, frame, stage="confirmatory", proto=p, registry=tmp_path)
    reasons = " ".join(report["promotion"]["reasons_unmet"])
    assert "untouched_sample_too_small" in reasons and "net_return_lower_bound_not_above_zero" in reasons
    with pytest.raises(PromotionRefused):
        fp.require_promotion_evidence(report, p)


def test_assessment_can_report_gates_met_but_still_never_promotes():
    p = protocol(min_untouched_signals=10)
    report = {"stage": "confirmatory", "signals_supplied": 12,
              "pooled": {"h5": {"status": "adequate_sample", "drawdown": {"max_drawdown": 0.05},
                                "net_return_interval_non_overlapping": {"lower": 0.001, "upper": 0.01}}},
              "calibration": {"status": "diagnostic", "brier_skill_vs_sample_rate": 0.1},
              "baselines": {"random_direction": {"signal_minus_baseline": {"lower": 0.001}},
                            "reference_trend": {"signal_minus_baseline": {"lower": 0.001}}}}
    assessment = fp.promotion_assessment(report, p)
    assert assessment["evidence_gates_met"] is True and assessment["promoted"] is False
    fp.require_promotion_evidence(report, p)  # gates met: no exception, still no promotion performed
    report["pooled"]["h5"]["drawdown"]["max_drawdown"] = 0.5
    assert "max_drawdown_exceeds_limit" in " ".join(fp.promotion_assessment(report, p)["reasons_unmet"])
    report["pooled"]["h5"]["drawdown"]["max_drawdown"] = 0.05
    report["baselines"]["random_direction"]["signal_minus_baseline"]["lower"] = -0.001
    assert "does_not_beat_baseline_random_direction" in " ".join(fp.promotion_assessment(report, p)["reasons_unmet"])


# ---------------------------------------------------------------- command line

def test_cli_freeze_and_refusal_exit_code(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    script = Path(__file__).resolve().parents[1] / "scripts" / "evaluate_forward_outcomes.py"
    spec = importlib.util.spec_from_file_location("evaluate_forward_outcomes_cli", script)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setattr(cli, "ROOT", tmp_path / "out")
    proto_path = tmp_path / "p.json"
    proto_path.write_text(json.dumps(protocol()))
    assert cli.main(["freeze", "--protocol", str(proto_path)]) == 0
    frozen_file = next((tmp_path / "out" / "protocols").glob("*/protocol.json"))
    assert json.loads(frozen_file.read_text())["frozen_sha256"]
    frame = bars(30)
    frame.to_csv(tmp_path / "bars.csv", index=False)
    (tmp_path / "signals.json").write_text(json.dumps([signal(5, frame)]))
    manifest = {"signals": "signals.json", "closed_through": frame["Date"].iloc[-1].isoformat(),
                "costs_bps": COST, "bars": {"TEST.FIX|1d": "bars.csv"}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    # unfrozen protocol + retrospective signal in the confirmatory stage must be refused with exit code 2
    assert cli.main(["evaluate", "--protocol", str(proto_path), "--manifest", str(tmp_path / "manifest.json"),
                     "--stage", "confirmatory"]) == 2
    assert cli.main(["evaluate", "--protocol", str(proto_path), "--manifest", str(tmp_path / "manifest.json")]) == 0
    result = json.loads(next((tmp_path / "out" / "development").glob("*/result.json")).read_text())
    assert result["evidence_class"] == "development_diagnostic" and result["promotion"]["promoted"] is False
