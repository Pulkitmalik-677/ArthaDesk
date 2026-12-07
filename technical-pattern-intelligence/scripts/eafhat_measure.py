#!/usr/bin/env python
"""Measurements for the EAF-HAT report. Every result file carries the date and time, the exact command, the checkpoint
SHA-256, the seed and the row counts, and is written to `artifacts/eafhat/` as JSON plus a short markdown summary.

  overlap       data only: how many validation rows of the research split share a headline with training (no model)
  speed         cold load, per-item time at batch 1 and 32, memory (label the power state with --power mains|battery)
  stored-news   score the stored news through the real engine and count linked, scored and unlabelled stories
  thresholds    validation-only check of the no-label rule on the retrained model
Run with the app's Python: `.venv\\Scripts\\python.exe scripts\\eafhat_measure.py <command> ...`
"""
from __future__ import annotations

import argparse
import ctypes
import importlib.util
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "src"))
OUT = APP / "artifacts" / "eafhat"


def load_retrain():
    spec = importlib.util.spec_from_file_location("retrain_eafhat", APP / "scripts" / "retrain_eafhat.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["retrain_eafhat"] = mod
    spec.loader.exec_module(mod)
    return mod


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while block := fh.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def header(args, checkpoint=None, seed=42, rows=None):
    return {"created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "command": " ".join([sys.executable] + sys.argv),
            "checkpoint": str(checkpoint) if checkpoint else None,
            "checkpoint_sha256": sha256_file(checkpoint) if checkpoint and Path(checkpoint).is_file() else None,
            "seed": seed, "row_counts": rows or {}, "python": platform.python_version(), "machine": platform.platform()}


def write(name, payload, markdown):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (OUT / f"{name}.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    print("wrote", OUT / f"{name}.json")


def peak_working_set_gb():
    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_uint32), ("PageFaultCount", ctypes.c_uint32), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    fn = k32.K32GetProcessMemoryInfo
    fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    fn.restype = wintypes.BOOL
    c = Counters(); c.cb = ctypes.sizeof(Counters)
    if not fn(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
        raise OSError(ctypes.get_last_error(), "GetProcessMemoryInfo failed")
    return c.PeakWorkingSetSize / 1e9, c.WorkingSetSize / 1e9


def power_state():
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "(Get-CimInstance Win32_Battery | Select-Object -First 1 BatteryStatus,EstimatedChargeRemaining | ConvertTo-Json -Compress)"],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        d = json.loads(out) if out else {}
        return {"on_battery": d.get("BatteryStatus") == 1, "battery_percent": d.get("EstimatedChargeRemaining")}
    except Exception:
        return {"on_battery": None, "battery_percent": None}


# --- overlap (data only) -----------------------------------------------------------------------
def cmd_overlap(args):
    import pandas as pd
    from sklearn.model_selection import train_test_split
    rt = load_retrain()
    df = pd.read_csv(args.data)
    base = df[df["is_augmented"] == 0].reset_index(drop=True)
    aug = df[df["is_augmented"] != 0].reset_index(drop=True)
    tr_base, val = train_test_split(base, test_size=0.15, random_state=42, stratify=base["label"])
    train = pd.concat([tr_base, aug], ignore_index=True)
    in_group = val["group_id"].isin(set(train["group_id"]))
    keys = {rt.norm_key(t) for t in train["text"]} | {rt.norm_key(t) for t in train["masked_text"]}
    in_text = val["text"].map(rt.norm_key).isin(keys)
    in_base_group = val["group_id"].isin(set(tr_base["group_id"]))
    clean = val[~(in_group | in_text)]
    tb, au, v, te, info = rt.make_splits(df, 42)
    new_train = pd.concat([tb, au], ignore_index=True)
    new_overlap = {"validation_group_in_train": int(v["group_id"].isin(set(new_train["group_id"])).sum()),
                   "test_group_in_train": int(te["group_id"].isin(set(new_train["group_id"])).sum()),
                   "validation_text_in_train": int(v["text"].map(rt.norm_key).isin(
                       {rt.norm_key(t) for t in new_train["text"]} | {rt.norm_key(t) for t in new_train["masked_text"]}).sum()),
                   "test_text_in_train": int(te["text"].map(rt.norm_key).isin(
                       {rt.norm_key(t) for t in new_train["text"]} | {rt.norm_key(t) for t in new_train["masked_text"]}).sum()),
                   "validation_group_in_test": int(v["group_id"].isin(set(te["group_id"])).sum())}
    res = {**header(args, rows={"research_validation_rows": int(len(val)), "research_train_base_rows": int(len(tr_base)),
                                "research_augmented_rows": int(len(aug))}),
           "research_split_row_level_15pct_seed42": {
               "validation_rows": int(len(val)), "group_id_also_in_train_base_or_augmented": int(in_group.sum()),
               "group_id_also_in_train_base": int(in_base_group.sum()),
               "normalised_text_also_in_train": int(in_text.sum()),
               "either_match": int((in_group | in_text).sum()), "clean_rows_never_in_training": int(len(clean))},
           "new_group_split_overlap_should_be_zero": new_overlap}
    r = res["research_split_row_level_15pct_seed42"]
    md = (f"# Headline overlap (data only, no model)\n\nResearch split (row-level, 15%, seed 42): of {r['validation_rows']} validation rows, "
          f"{r['either_match']} ({100 * r['either_match'] / r['validation_rows']:.1f}%) share a headline with training "
          f"(group_id in train+augmented: {r['group_id_also_in_train_base_or_augmented']}; in base train only: {r['group_id_also_in_train_base']}; "
          f"normalised text: {r['normalised_text_also_in_train']}). Clean rows: {r['clean_rows_never_in_training']}.\n\n"
          f"New group-disjoint split: {json.dumps(new_overlap)}\n")
    write("m2_overlap", res, md)


# --- speed ----------------------------------------------------------------------------------------
def cmd_speed(args):
    ckpt = Path(args.checkpoint)
    if args.child:  # a fresh process: cold load only
        t0 = time.perf_counter()
        from pattern_intelligence.news.sentiment import TorchScorer
        t1 = time.perf_counter()
        scorer = TorchScorer(ckpt, Path(args.encoder))
        t2 = time.perf_counter()
        peak, now = peak_working_set_gb()
        print(json.dumps({"import_seconds": t1 - t0, "load_seconds": t2 - t1, "peak_working_set_gb": peak, "working_set_gb": now}))
        return
    loads = []
    for _ in range(args.loads):
        out = subprocess.run([sys.executable, __file__, "speed", "--child", "--checkpoint", str(ckpt), "--encoder", args.encoder, "--power", args.power],
                             capture_output=True, text=True, timeout=900)
        loads.append(json.loads(out.stdout.strip().splitlines()[-1]))
    from pattern_intelligence.news.sentiment import TorchScorer
    import pandas as pd
    rt = load_retrain()
    scorer = TorchScorer(ckpt, Path(args.encoder))
    df = pd.read_csv(args.data)
    tb, au, val, test, info = rt.make_splits(df, 42)
    texts, keep = rt.variant_texts(val, "serve_headline")
    rows = []
    for r in val.iloc[keep[:args.items]].itertuples(index=False):
        aspect = rt.eafhat_taxonomy.infer_aspect(r.text)
        rows.append((r.entity, aspect, r.text))
    scorer.score(rows[:8])  # warm-up
    one = []
    for row in rows:
        t = time.perf_counter(); scorer.score([row]); one.append(time.perf_counter() - t)
    batch = []
    for i in range(0, len(rows) - 31, 32):
        t = time.perf_counter(); scorer.score(rows[i:i + 32]); batch.append(time.perf_counter() - t)
    peak, now = peak_working_set_gb()
    pct = lambda a, q: float(np.percentile(a, q))
    per_item32 = [b / 32 for b in batch]
    res = {**header(args, ckpt, rows={"items_timed_batch1": len(one), "batches_of_32": len(batch)}),
           "power": {"label": args.power, **power_state()}, "threads": scorer.torch.get_num_threads(), "device": str(scorer.device),
           "cold_load_fresh_process": {"runs": loads,
                                       "load_seconds_median": statistics.median(x["load_seconds"] for x in loads),
                                       "note": "fresh Python process each time; the OS file cache may already hold the weights"},
           "batch_1_seconds_per_item": {"median": statistics.median(one), "p95": pct(one, 95), "mean": statistics.fmean(one)},
           "batch_32_seconds_per_item": {"median": statistics.median(per_item32), "p95": pct(per_item32, 95)},
           "batch_32_seconds_per_batch": {"median": statistics.median(batch), "p95": pct(batch, 95)},
           "peak_working_set_gb": peak, "working_set_gb_after_timing": now,
           "note": "Items are validation headlines; timing only, no metrics. Run with nothing else heavy on the PC."}
    md = (f"# EAF-HAT speed ({args.power})\n\n- cold load (fresh process, median of {len(loads)}): {res['cold_load_fresh_process']['load_seconds_median']:.1f} s\n"
          f"- batch 1: median {res['batch_1_seconds_per_item']['median'] * 1000:.0f} ms, 95th percentile {res['batch_1_seconds_per_item']['p95'] * 1000:.0f} ms per item\n"
          f"- batch 32: median {res['batch_32_seconds_per_item']['median'] * 1000:.0f} ms, 95th percentile {res['batch_32_seconds_per_item']['p95'] * 1000:.0f} ms per item "
          f"({res['batch_32_seconds_per_batch']['median']:.2f} s per batch of 32)\n- peak working set {peak:.2f} GB\n- power: {res['power']}\n- threads {res['threads']}, device {res['device']}\n")
    write(f"m4_speed_{args.power}", res, md)


# --- stored news ------------------------------------------------------------------------------------
def scoring_timing(requested, unfinished, seconds):
    """Result fields and one summary line. A speed figure exists only when every requested pair finished."""
    if unfinished:
        return ({"status": "incomplete", "scoring_seconds_until_stopped": seconds, "seconds_per_pair": None},
                f"- INCOMPLETE: {unfinished} of {requested} pairs were not scored within the wait, so no speed is reported")
    per_pair = seconds / max(1, requested)
    return ({"status": "complete", "scoring_seconds_all_pairs": seconds, "seconds_per_pair": per_pair},
            f"- scoring time {seconds:.1f} s for {requested} pairs ({1000 * per_pair:.0f} ms per pair)")


def cmd_stored_news(args):
    import tempfile
    from pattern_intelligence.news import sentiment as sm
    from pattern_intelligence.news.entities import ENTITIES
    from pattern_intelligence.news.service import NewsService
    from pattern_intelligence.news.store import NewsStore
    store = NewsStore(APP / "artifacts" / "news" / "stock_news.sqlite3")
    engine = sm.SentimentEngine(cache_db=Path(tempfile.mkdtemp()) / "fresh.sqlite3")  # empty cache: every score is computed now
    t0 = time.perf_counter()
    engine.warm_up()
    while engine.state == "loading":
        time.sleep(0.5)
    load_s = time.perf_counter() - t0
    if engine.state != "ready":
        sys.exit(json.dumps(engine.status()))
    service = NewsService(store, engine, lambda *a: ([], {}), network_enabled=False)
    # Every stored version, read-only. store.articles() returns only the last 7 days, which is the app's own view (reported separately).
    import sqlite3
    with sqlite3.connect((APP / "artifacts" / "news" / "stock_news.sqlite3").resolve().as_uri() + "?mode=ro", uri=True) as db:
        versions = [json.loads(r[0]) for r in db.execute("SELECT payload FROM articles ORDER BY first_seen")]
    distinct_urls = len({(v["source_id"], v["url"]) for v in versions})
    app_window_versions = len(store.articles(1000))
    jobs, linked_versions, per_symbol = [], set(), {}
    for item in versions:
        links = service._links_for(item, None)
        if links:
            linked_versions.add(item["id"])
        for e in links:
            jobs.append((item["id"], service._job(item, e)))
            per_symbol[e["symbol"]] = per_symbol.get(e["symbol"], 0) + 1
    t1 = time.perf_counter()
    left = engine.prime([j for _, j in jobs], wait_seconds=args.wait)
    score_s = time.perf_counter() - t1
    labels = {"positive": 0, "negative": 0, "neutral": 0, "uncertain": 0, "unavailable": 0}
    tops, margins = [], []
    for _, (text, mention, span, name) in jobs:
        v = engine.analyse(text, mention, span=span, entity_name=name)
        labels[v["label"]] = labels.get(v["label"], 0) + 1
        if v.get("class_scores"):
            p = sorted(v["class_scores"].values(), reverse=True); tops.append(p[0]); margins.append(p[0] - p[1])
    # The app's own view: brief(ALL) applies the 168-hour window and the mention-only relevance gate.
    brief = service.brief("ALL", refresh=False)
    view = {"positive": 0, "negative": 0, "neutral": 0, "uncertain": 0, "unavailable": 0}
    for a in brief["articles"]:
        for e in a["entities"]:
            view[e["sentiment"]["label"]] = view.get(e["sentiment"]["label"], 0) + 1
    distinct_pairs = len(set((jid, j[1], j[2], j[3]) for jid, j in jobs))
    timing, timing_line = scoring_timing(len(jobs), left, score_s)
    res = {**header(args, sm.CHECKPOINT_PATH, rows={"stored_versions": len(versions), "distinct_urls": distinct_urls, "versions_in_app_7_day_window": app_window_versions,
                                                    "linked_versions": len(linked_versions),
                                                    "story_issuer_pairs": len(jobs), "distinct_pairs": distinct_pairs}),
           "input_mode": sm.INPUT_MODE, "model_load_seconds": load_s, **timing, "pairs_still_unscored": left,
           "model_labels_all_stored_pairs": labels,
           "rule": {"top_below": sm.UNCERTAIN_TOP, "margin_below": sm.UNCERTAIN_MARGIN,
                    "uncertain_by_rule": labels.get("uncertain", 0),
                    "uncertain_share": labels.get("uncertain", 0) / max(1, sum(labels.values()) - labels.get("unavailable", 0)),
                    "median_top_probability": float(np.median(tops)) if tops else None,
                    "median_margin": float(np.median(margins)) if margins else None},
           "app_view_brief_ALL_168h_with_relevance_gate": view,
           "app_view_articles": len(brief["articles"]), "supported_instruments": len(ENTITIES),
           "linked_per_symbol_top10": dict(sorted(per_symbol.items(), key=lambda kv: -kv[1])[:10])}
    scored = sum(labels.values()) - labels.get("unavailable", 0)
    md = (f"# EAF-HAT on the stored news\n\n- stored versions {len(versions)}; linked to at least one supported issuer: {len(linked_versions)}\n"
          f"- story-issuer pairs {len(jobs)}; scored {scored}; still unscored {left}\n- model labels (rule {sm.UNCERTAIN_TOP}/{sm.UNCERTAIN_MARGIN}): {labels}\n"
          f"- the app's own view (168 h window and relevance gate): {view}\n{timing_line}\n- model load {load_s:.1f} s\n")
    write("m5_stored_news", res, md)


# --- no-label rule on validation -----------------------------------------------------------------------
def cmd_thresholds(args):
    run = Path(args.run)
    data = np.load(run / "validation_probs.npz")
    labels = data["labels"]
    keep, probs = data["serve_headline_rows"], data["serve_headline_probs"]
    y = labels[keep]
    top = probs.max(1); srt = np.sort(probs, 1); margin = srt[:, -1] - srt[:, -2]; pred = probs.argmax(1)
    rows = []
    for t, m in ((0.52, 0.10), (0.40, 0.05), (0.60, 0.10), (0.70, 0.20), (0.52, 0.0), (0.0, 0.0)):
        kept = (top >= t) & (margin >= m)
        rows.append({"top_at_least": t, "margin_at_least": m, "share_labelled": float(kept.mean()),
                     "accuracy_on_labelled": float((pred[kept] == y[kept]).mean()) if kept.any() else None,
                     "accuracy_on_abstained": float((pred[~kept] == y[~kept]).mean()) if (~kept).any() else None})
    sel = json.loads((run / "selected.json").read_text(encoding="utf-8"))
    res = {**header(args, Path(sel["checkpoint"]), rows={"validation_rows_serve_headline": int(len(y))}),
           "input": "serve_headline (taxonomy aspect, blank hint, headline), validation split only", "rules": rows}
    md = "# No-label rule on validation (serve-time input)\n\n| top >= | margin >= | share labelled | accuracy when labelled | accuracy when abstained |\n|---|---|---|---|---|\n" + "\n".join(
        f"| {r['top_at_least']} | {r['margin_at_least']} | {r['share_labelled']:.3f} | {r['accuracy_on_labelled'] if r['accuracy_on_labelled'] is None else round(r['accuracy_on_labelled'], 4)} | "
        f"{r['accuracy_on_abstained'] if r['accuracy_on_abstained'] is None else round(r['accuracy_on_abstained'], 4)} |" for r in rows) + "\n"
    write("m5_threshold_check_validation", res, md)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("overlap"); p.add_argument("--data", required=True)
    p = sub.add_parser("speed")
    p.add_argument("--checkpoint", required=True); p.add_argument("--encoder", default=str(APP / "models" / "deberta-v3-base"))
    p.add_argument("--data", default=str(OUT / "work" / "data" / "entity_dataset.csv"))
    p.add_argument("--power", choices=("mains", "battery"), required=True)
    p.add_argument("--items", type=int, default=160); p.add_argument("--loads", type=int, default=3)
    p.add_argument("--child", action="store_true")
    p = sub.add_parser("stored-news"); p.add_argument("--wait", type=float, default=3600)
    p = sub.add_parser("thresholds"); p.add_argument("--run", required=True)
    args = ap.parse_args()
    {"overlap": cmd_overlap, "speed": cmd_speed, "stored-news": cmd_stored_news, "thresholds": cmd_thresholds}[args.cmd](args)


if __name__ == "__main__":
    main()
