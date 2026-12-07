#!/usr/bin/env python
"""Retrain EAF-HAT (research `EAF_Elite` V5) on a group-disjoint 70/15/15 split.

Settings are those of the research `run_entity.py` (layer-wise LR decay, 3-cycle cosine schedule,
SWA from epoch 8, R-Drop on alternating steps, focal loss with neutral boost, adversarial entity
masking). What differs, and why:

* Split: base rows are split by `group_id` with GroupShuffleSplit (seed 42), 70% train, 15% validation,
  15% test. The research run split by row, so one headline could sit in both train and validation.
* Augmented rows (codes 1, 2 and 3) go to training only. An augmented row is dropped when its headline
  group, or its normalised headline text, is in validation or test. Base training rows with a
  normalised headline that appears in validation or test are dropped too.
* The best epoch is chosen on validation only. The test split is scored once, by `--mode test`,
  which refuses to run a second time.
* Class weights come from the training base rows only (the research run used all base rows).
* Training order is reshuffled every epoch (the research run kept one fixed order).
* The checkpoint saved at a best epoch holds the weights that produced the recorded score. The
  research script saved the live weights even when the SWA weights had scored higher.
* `--no-contrast` removes the [SENT:...] hint, which the research data builds from the gold labels of
  the other companies in the same headline. The app cannot supply it at serve time.
* `--strip-boundary-prefix` removes the `[CAUTION] ` and `[MILD-NEG] ` tokens that
  `prepare_entity_dataset.py` writes in front of the text. They are chosen from the gold label
  (neutral only and negative only), so they reveal the answer.

Modes: `timing` (short measured run and an epoch estimate), `train` (resumable), `val` (input variants on validation), `test` (once).
`train`, `val` and `test` refuse to write or score when the data file, the preprocessing flags, the seed, the split or the
saved checkpoint differ from what the output folder was made with.
Run with a Python that has torch, transformers, sentencepiece, scikit-learn and pandas.
"""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import importlib.util
import json
import math
import os
import platform
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

APP = Path(__file__).resolve().parents[1]
NEWS = APP / "src" / "pattern_intelligence" / "news"
LABELS = ("negative", "neutral", "positive")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, NEWS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


eafhat_model = _load("eafhat_model")
eafhat_eval = _load("eafhat_eval")
eafhat_taxonomy = _load("eafhat_taxonomy")
entities = _load("entities")
P = eafhat_model.EAF_PARAMS
PREFIX_RE = re.compile(r"^\[(CAUTION|MILD-NEG)\]\s+")


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()


def norm_key(text):
    text = PREFIX_RE.sub("", str(text))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


# --- data -----------------------------------------------------------------------------------
def make_splits(df, seed=42):
    from sklearn.model_selection import GroupShuffleSplit
    base = df[df["is_augmented"] == 0].reset_index(drop=True)
    aug = df[df["is_augmented"] != 0].reset_index(drop=True)
    tr_i, rest_i = next(GroupShuffleSplit(1, test_size=0.30, random_state=seed).split(base, groups=base["group_id"]))
    rest = base.iloc[rest_i].reset_index(drop=True)
    va_i, te_i = next(GroupShuffleSplit(1, test_size=0.50, random_state=seed).split(rest, groups=rest["group_id"]))
    train_base = base.iloc[tr_i].reset_index(drop=True)
    val, test = rest.iloc[va_i].reset_index(drop=True), rest.iloc[te_i].reset_index(drop=True)
    held_groups = set(val["group_id"]) | set(test["group_id"])
    held_keys = {norm_key(t) for t in val["text"]} | {norm_key(t) for t in test["text"]}

    def clean(frame):
        gone_g = frame["group_id"].isin(held_groups)
        gone_k = frame["text"].map(norm_key).isin(held_keys) | frame["masked_text"].map(norm_key).isin(held_keys)
        return frame[~(gone_g | gone_k)].reset_index(drop=True), int(gone_g.sum()), int((gone_k & ~gone_g).sum())

    train_base2, bg, bk = clean(train_base)
    aug2, ag, ak = clean(aug)
    info = {"seed": seed, "split": "GroupShuffleSplit 70/30 then 50/50 on base rows, grouped by group_id",
            "base_rows": int(len(base)), "base_groups": int(base["group_id"].nunique()),
            "train_base_rows": int(len(train_base2)), "validation_rows": int(len(val)), "test_rows": int(len(test)),
            "validation_groups": int(val["group_id"].nunique()), "test_groups": int(test["group_id"].nunique()),
            "train_groups": int(train_base2["group_id"].nunique()),
            "augmented_rows_in_file": int(len(aug)), "augmented_rows_kept": int(len(aug2)),
            "augmented_dropped_group_in_val_or_test": ag, "augmented_dropped_text_match_only": ak,
            "train_base_dropped_text_match_only": bk, "train_base_dropped_group": bg,
            "label_counts": {n: {LABELS[k]: int(v) for k, v in d["label"].value_counts().sort_index().items()}
                             for n, d in (("train_base", train_base2), ("validation", val), ("test", test))}}
    return train_base2, aug2, val, test, info


def finish_text(frame, strip_prefix):
    if strip_prefix:
        frame = frame.copy()
        for col in ("text", "masked_text"):
            frame[col] = frame[col].map(lambda s: PREFIX_RE.sub("", str(s)))
    return frame


def build_texts(frame, use_contrast, adv_prob, rng):
    out = []
    for r in frame.itertuples(index=False):
        contrast = str(r.contrast_text) if use_contrast and isinstance(r.contrast_text, str) and r.contrast_text else ""
        ctx = str(r.aspect_ctx) if isinstance(r.aspect_ctx, str) and r.aspect_ctx else ""
        masked = isinstance(r.masked_text, str) and r.masked_text
        use_mask = adv_prob > 0 and masked and rng.random() < adv_prob
        out.append(eafhat_model.build_eaf_text(r.entity, r.aspect, r.masked_text if use_mask else r.text,
                                               contrast, ctx))
    return out


# --- model helpers ----------------------------------------------------------------------------
def make_optimizer(torch, model):
    no_decay = {"bias", "LayerNorm.weight", "LayerNorm.bias", "layer_norm.weight", "layer_norm.bias"}

    def lr_for(name):
        if any(k in name for k in ("ent_stream", "asp_stream", "gate", "fusion", "classifier")):
            return P["lr_heads"]
        if "encoder.layer." in name:
            try:
                idx = int(name.split("encoder.layer.")[1].split(".")[0])
                return max(P["lr_heads"] * (P["lr_layer_decay"] ** (11 - idx)), P["lr_encoder"])
            except Exception:
                return P["lr_encoder"]
        return P["lr_encoder"]

    groups = {}
    for n, p in model.named_parameters():
        if p.requires_grad:
            groups.setdefault((lr_for(n), any(k in n for k in no_decay)), []).append(p)
    return torch.optim.AdamW([{"params": ps, "lr": lr, "weight_decay": 0. if nd else P["weight_decay"]}
                              for (lr, nd), ps in groups.items()])


def make_focal(torch, weight):
    F = torch.nn.functional

    class Focal(torch.nn.Module):
        def forward(self, inputs, targets):
            n = inputs.size(-1)
            log_p = F.log_softmax(inputs, dim=-1)
            one_hot = torch.zeros_like(inputs).scatter_(1, targets.unsqueeze(1), 1.0)
            one_hot = one_hot * (1 - P["label_smoothing"]) + P["label_smoothing"] / n
            ce = -(one_hot * log_p).sum(dim=-1) * weight[targets]
            return ((1 - torch.exp(-ce)) ** P["focal_gamma"] * ce).mean()
    return Focal()


def evaluate(torch, model, tok, frame, use_contrast, batch=32, limit=None):
    model.eval()
    rows = frame if limit is None else frame.iloc[:limit]
    rng = random.Random(0)
    chunks = []
    with torch.inference_mode():
        for i in range(0, len(rows), batch):
            b = rows.iloc[i:i + batch]
            enc = tok(build_texts(b, use_contrast, 0., rng), padding=True, truncation=True,
                      max_length=eafhat_model.MAX_LEN, return_tensors="pt")
            em, am = eafhat_model.get_span_masks(tok.sep_token_id, enc["input_ids"])
            chunks.append(torch.softmax(model(enc["input_ids"], enc["attention_mask"], em, am).float(), -1).numpy())
    return np.vstack(chunks), rows["label"].values


def target_clause(headline, entity):
    """The app's own target-centred crop (`entities.target_context`, two-argument path), or None."""
    context = entities.target_context(headline, entity)
    return context["evidence"] if context else None


def variant_texts(frame, variant):
    """Model input strings for a labelled frame, and the row positions they belong to.

    training_style: the dataset's own aspect and context (what the model saw in training).
    serve_headline: what the app supplies: taxonomy aspect, blank hint, the headline.
    serve_clause:   the same with the app's target clause as the text (only rows where a clause can be built).
    """
    cfg = eafhat_taxonomy.ASPECT_CONFIG
    texts, keep = [], []
    for pos, r in enumerate(frame.itertuples(index=False)):
        if variant == "training_style":
            ctx = str(r.aspect_ctx) if isinstance(r.aspect_ctx, str) and r.aspect_ctx else ""
            texts.append(eafhat_model.build_eaf_text(r.entity, r.aspect, r.text, "", ctx))
        else:
            text = r.text
            if variant == "serve_clause":
                text = target_clause(r.text, r.entity)
                if text is None:
                    continue
            aspect = eafhat_taxonomy.infer_aspect(text)
            texts.append(eafhat_model.build_eaf_text(r.entity, aspect, text, "", cfg[aspect]["ctx"]))
        keep.append(pos)
    return texts, keep


def evaluate_texts(torch, model, tok, texts, batch=32):
    model.eval()
    chunks = []
    with torch.inference_mode():
        for i in range(0, len(texts), batch):
            enc = tok(texts[i:i + batch], padding=True, truncation=True, max_length=eafhat_model.MAX_LEN, return_tensors="pt")
            em, am = eafhat_model.get_span_masks(tok.sep_token_id, enc["input_ids"])
            chunks.append(torch.softmax(model(enc["input_ids"], enc["attention_mask"], em, am).float(), -1).numpy())
    return np.vstack(chunks)


def score_variants(torch, model, tok, frame):
    """Every prespecified input variant on one frame. Returns {name: {rows, metrics}} and the probabilities."""
    out, probs_all = {}, {}
    labels = frame["label"].values
    for name in ("training_style", "serve_headline", "serve_clause"):
        texts, keep = variant_texts(frame, name)
        probs = evaluate_texts(torch, model, tok, texts)
        out[name] = {"rows": len(keep), "metrics": eafhat_eval.classification_metrics(labels[keep], probs)}
        probs_all[name] = (np.array(keep), probs)
        if name == "serve_clause":  # compare like with like: the headline variant on the same rows
            sub = np.array([i for i, k in enumerate(variant_texts(frame, "serve_headline")[1]) if k in set(keep)])
            hp = probs_all["serve_headline"][1][sub]
            out["serve_headline_on_clause_rows"] = {"rows": len(keep), "metrics": eafhat_eval.classification_metrics(labels[keep], hp)}
    return out, probs_all


def rss_gb():
    try:
        import psutil
        return psutil.Process().memory_info().rss / 1e9
    except Exception:
        return None


# --- binding results to their inputs ------------------------------------------------------------
BOUND = ("data_sha256", "seed", "use_contrast", "strip_boundary_prefix", "split")


def load_data(args):
    df = pd.read_csv(args.data)
    for col in ("aspect_ctx", "contrast_text"):
        df[col] = df[col].fillna("")
    tb, aug, val, test, info = make_splits(df, args.seed)
    tb, aug, val, test = (finish_text(f, args.strip_boundary_prefix) for f in (tb, aug, val, test))
    return pd.concat([tb, aug], ignore_index=True), tb, val, test, info


def binding(args, info):
    return {"data_sha256": sha256_file(args.data), "seed": args.seed, "use_contrast": not args.no_contrast,
            "strip_boundary_prefix": bool(args.strip_boundary_prefix), "split": info}


def require_same(saved, current, source):
    changed = [k for k in BOUND if not saved or saved.get(k) != current[k]]
    if changed:
        sys.exit(f"Refusing: {source} was made with a different {', '.join(changed)}. Nothing was written. "
                 "Use the same data and flags, or a new --out-dir.")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_run(args, current):
    """An output folder belongs to one set of inputs."""
    config = args.out_dir / "run_config.json"
    if config.exists():
        require_same(read_json(config), current, config.name)
    elif any((args.out_dir / name).exists() for name in ("state.pt", "state_mid.pt", "best.pt", "selected.json")):
        sys.exit("Refusing: the output folder holds results but no run_config.json. Nothing was written.")


def check_selected(args, current):
    """The selected checkpoint, and the inputs that produced it, must be the ones being scored now."""
    check_run(args, current)
    selected = read_json(args.out_dir / "selected.json")
    require_same(selected.get("run_config"), current, "selected.json")
    checkpoint = Path(selected["checkpoint"])
    if sha256_file(checkpoint) != selected["checkpoint_sha256"]:
        sys.exit("Refusing: the checkpoint hash differs from selected.json. Nothing was written.")
    return selected, checkpoint


def load_saved_states(args, current):
    """Read the resume files and check them before anything is written."""
    saved = {}
    for name in ("state.pt", "state_mid.pt"):
        path = args.out_dir / name
        if args.resume and path.exists():
            import torch
            saved[name] = torch.load(path, map_location="cpu", weights_only=False)  # our own file, written by this script
            if "binding" in saved[name]:
                require_same(saved[name]["binding"], current, name)
    best = (saved.get("state.pt") or {}).get("state", {}).get("best_sha256")
    if best and sha256_file(args.out_dir / "best.pt") != best:
        sys.exit("Refusing: best.pt is not the checkpoint recorded in state.pt. Nothing was written.")
    return saved


def setup(args, data=None):
    import torch
    from transformers import AutoTokenizer
    from transformers import logging as hf_logging
    hf_logging.set_verbosity_error()
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    if args.threads:
        torch.set_num_threads(args.threads)
    random.seed(args.seed); np.random.seed(args.seed); torch.manual_seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    train, tb, val, test, info = data or load_data(args)
    tok = AutoTokenizer.from_pretrained(str(args.encoder), use_fast=False)
    return torch, device, tok, train, tb, val, test, info


def new_model(torch, device, args):
    _, EAFElite = eafhat_model.make_classes()
    model = EAFElite(args.encoder, 3, pretrained=True).to(device)
    for p in list(model.encoder.parameters())[:P["freeze_layers"]]:
        p.requires_grad = False
    return model


def train_micro_batches(torch, model, tok, device, train_df, epoch, args, opt, sched, loss_fn, limit=None,
                        on_batch=None, start_k=0, loss0=0., save_every=0, save_cb=None):
    """One pass over the training rows. Returns (mean loss, micro-batches run).

    `start_k`/`loss0` resume inside an epoch: the shuffled order is fixed by the seed, and the batches already done are
    skipped (their text is still built, so the adversarial-masking random stream stays aligned). `save_cb(k_done, loss)` is
    called every `save_every` micro-batches, only at an optimizer-step boundary.
    """
    GA, BS, F = P["grad_accum_steps"], P["batch_size"], torch.nn.functional
    rng = random.Random(args.seed * 1000 + epoch)
    order = train_df.sample(frac=1, random_state=args.seed + epoch).reset_index(drop=True)
    starts = list(range(0, len(order), BS))
    if limit:
        starts = starts[:limit]
    model.train(); opt.zero_grad()
    total = loss0
    for k, i in enumerate(starts):
        b = order.iloc[i:i + BS]
        texts = build_texts(b, not args.no_contrast, P["adv_mask_prob"], rng)
        if k < start_k:
            continue
        enc = tok(texts, padding=True, truncation=True,
                  max_length=eafhat_model.MAX_LEN, return_tensors="pt").to(device)
        em, am = eafhat_model.get_span_masks(tok.sep_token_id, enc["input_ids"])
        labs = torch.tensor(b["label"].values).to(device)
        if k % 2 == 0:  # R-Drop on alternating steps
            l1 = model(enc["input_ids"], enc["attention_mask"], em, am)
            l2 = model(enc["input_ids"], enc["attention_mask"], em, am)
            ce = (loss_fn(l1, labs) + loss_fn(l2, labs)) / 2
            kl = (F.kl_div(F.log_softmax(l1, -1), F.softmax(l2.detach(), -1), reduction="batchmean") +
                  F.kl_div(F.log_softmax(l2, -1), F.softmax(l1.detach(), -1), reduction="batchmean")) / 2
            loss = (ce + P["rdrop_alpha"] * kl) / GA
        else:
            loss = loss_fn(model(enc["input_ids"], enc["attention_mask"], em, am), labs) / GA
        loss.backward()
        total += loss.item() * GA
        if (k + 1) % GA == 0 or (k + 1) == len(starts):
            torch.nn.utils.clip_grad_norm_(model.parameters(), P["max_grad_norm"])
            opt.step(); opt.zero_grad(); sched.step()
            if save_cb and save_every and (k + 1) % save_every == 0 and (k + 1) < len(starts):
                save_cb(k + 1, total)
        if on_batch:
            on_batch(k, len(starts))
    return total / max(1, len(starts)), len(starts)


def class_weight_tensor(torch, device, labels):
    from sklearn.utils.class_weight import compute_class_weight
    w = compute_class_weight("balanced", classes=np.array([0, 1, 2]), y=labels)
    w[1] *= P["neutral_weight_boost"]
    return torch.tensor(w, dtype=torch.float).to(device)


def run_header(args, info, train, torch, device):
    return {"created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "command": " ".join([sys.executable] + sys.argv), "python": platform.python_version(),
            "torch": torch.__version__, "device": str(device), "threads": torch.get_num_threads(),
            "seed": args.seed, "use_contrast": not args.no_contrast,
            "strip_boundary_prefix": bool(args.strip_boundary_prefix),
            "data_file": str(args.data), "data_sha256": sha256_file(args.data),
            "encoder_dir": str(args.encoder), "eaf_params": P,
            "train_rows_total": int(len(train)), "split": info}


# --- modes ------------------------------------------------------------------------------------
def mode_timing(args):
    torch, device, tok, train, tb, val, _, info = setup(args)
    t0 = time.time()
    model = new_model(torch, device, args)
    load_s = time.time() - t0
    opt = make_optimizer(torch, model)
    GA, BS = P["grad_accum_steps"], P["batch_size"]
    steps = max(1, len(train) // (BS * GA))
    from transformers import get_cosine_schedule_with_warmup
    sched = get_cosine_schedule_with_warmup(opt, int(P["warmup_ratio"] * steps * 30), steps * 30,
                                            num_cycles=P["lr_num_cycles"])
    loss_fn = make_focal(torch, class_weight_tensor(torch, device, tb["label"].values))
    n_micro_epoch = len(range(0, len(train), BS))
    stamps = []
    t_last = [time.time()]

    def tick(k, n):
        now = time.time(); stamps.append(now - t_last[0]); t_last[0] = now

    t_start = time.time()
    loss, ran = train_micro_batches(torch, model, tok, device, train, 1, args, opt, sched, loss_fn,
                                    limit=args.timing_batches, on_batch=tick)
    train_wall = time.time() - t_start
    warm = 4
    steady = np.array(stamps[warm:])
    per_batch = float(steady.mean())
    t1 = time.time()
    probs, lab = evaluate(torch, model, tok, val, not args.no_contrast, limit=args.timing_eval_rows)
    eval_s = time.time() - t1
    per_eval_row = eval_s / len(lab)
    train_epoch_s = per_batch * n_micro_epoch
    val_pass_s = per_eval_row * len(val)
    est = {
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "command": " ".join([sys.executable] + sys.argv),
        "kind": "EXTRAPOLATED estimate from a short measured run, not a full epoch",
        "device": str(device), "threads": torch.get_num_threads(), "torch": torch.__version__,
        "model_load_seconds": round(load_s, 1), "train_rows": int(len(train)),
        "base_train_rows": int(len(tb)), "validation_rows": int(len(val)),
        "micro_batches_per_epoch": int(n_micro_epoch), "optimizer_steps_per_epoch": int(math.ceil(n_micro_epoch / GA)),
        "measured_micro_batches": int(ran), "warmup_micro_batches_excluded": warm,
        "seconds_per_micro_batch_mean": round(per_batch, 3),
        "seconds_per_micro_batch_median": round(float(np.median(steady)), 3),
        "seconds_per_micro_batch_p95": round(float(np.percentile(steady, 95)), 3),
        "eval_rows_measured": int(len(lab)), "eval_seconds_per_row": round(per_eval_row, 4),
        "est_train_seconds_per_epoch": round(train_epoch_s), "est_validation_pass_seconds": round(val_pass_s),
        "est_epoch_seconds_before_swa": round(train_epoch_s + val_pass_s),
        "est_epoch_seconds_with_swa": round(train_epoch_s + 2 * val_pass_s),
        "rss_gb": None if rss_fn() is None else round(rss_fn(), 2),
        "split": info, "loss_during_timing": round(loss, 4),
    }
    for epochs in (30, 13, 10, 5):  # 13 = earliest the research early stop can fire
        sw = max(0, epochs - (P["swa_start_epoch"] - 1))
        est[f"est_hours_for_{epochs}_epochs"] = round((epochs * (train_epoch_s + val_pass_s) + sw * val_pass_s) / 3600, 1)
    out = args.out_dir; out.mkdir(parents=True, exist_ok=True)
    path = out / "timing.json"
    path.write_text(json.dumps(est, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in est.items() if k not in ("split",)}, indent=2))
    print("wrote", path)


def rss_fn():
    return rss_gb()


def atomic_save(torch, obj, path):
    tmp = str(path) + ".tmp"
    torch.save(obj, tmp)
    os.replace(tmp, path)


def mode_train(args):
    data = load_data(args)
    current = binding(args, data[-1])
    check_run(args, current)
    saved = load_saved_states(args, current)
    torch, device, tok, train, tb, val, test, info = setup(args, data)
    out = args.out_dir; out.mkdir(parents=True, exist_ok=True)
    header = run_header(args, info, train, torch, device)
    (out / "run_config.json").write_text(json.dumps(header, indent=2), encoding="utf-8")
    from torch.optim.swa_utils import AveragedModel
    from transformers import get_cosine_schedule_with_warmup
    model = new_model(torch, device, args)
    opt = make_optimizer(torch, model)
    GA, BS = P["grad_accum_steps"], P["batch_size"]
    steps = max(1, len(train) // (BS * GA))
    sched = get_cosine_schedule_with_warmup(opt, int(P["warmup_ratio"] * steps * args.epochs), steps * args.epochs,
                                            num_cycles=P["lr_num_cycles"])
    loss_fn = make_focal(torch, class_weight_tensor(torch, device, tb["label"].values))
    swa = AveragedModel(model)
    state = {"epoch": 0, "best_f1": 0., "best_meta": None, "patience": 0, "swa_on": False, "history": []}
    state_path = out / "state.pt"
    if "state.pt" in saved:
        ck = saved["state.pt"]
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"]); sched.load_state_dict(ck["sched"])
        swa.load_state_dict(ck["swa"]); state = ck["state"]
        print(f"resumed after epoch {state['epoch']}")
    mid_path = out / "state_mid.pt"
    mid = None
    if "state_mid.pt" in saved:
        mk = saved["state_mid.pt"]
        if mk["epoch"] == state["epoch"] + 1:
            model.load_state_dict(mk["model"]); opt.load_state_dict(mk["opt"]); sched.load_state_dict(mk["sched"])
            mid = mk
            print(f"resumed inside epoch {mk['epoch']} after micro-batch {mk['k_done']}", flush=True)
    log_path = out / "epoch_log.csv"
    for epoch in range(state["epoch"] + 1, args.epochs + 1):
        t0 = time.time()

        def save_mid(k_done, loss_sum, _epoch=epoch):
            atomic_save(torch, {"epoch": _epoch, "k_done": k_done, "loss": loss_sum, "binding": current,
                                "model": model.state_dict(),
                                "opt": opt.state_dict(), "sched": sched.state_dict()}, mid_path)

        start_k, loss0 = (mid["k_done"], mid["loss"]) if mid and mid["epoch"] == epoch else (0, 0.)
        loss, _ = train_micro_batches(torch, model, tok, device, train, epoch, args, opt, sched, loss_fn,
                                      start_k=start_k, loss0=loss0, save_every=args.save_every, save_cb=save_mid)
        if epoch >= P["swa_start_epoch"]:
            swa.update_parameters(model)
            state["swa_on"] = True
        probs, lab = evaluate(torch, model, tok, val, not args.no_contrast)
        m_live = eafhat_eval.classification_metrics(lab, probs)
        chosen, m_chosen, which = model, m_live, "live"
        if state["swa_on"]:
            probs_s, _ = evaluate(torch, swa.module, tok, val, not args.no_contrast)
            m_swa = eafhat_eval.classification_metrics(lab, probs_s)
            if m_swa["weighted_f1"] >= m_live["weighted_f1"]:
                chosen, m_chosen, which = swa.module, m_swa, "swa"
        elapsed = time.time() - t0
        row = {"epoch": epoch, "train_loss": round(loss, 6), "val_weighted_f1": round(m_chosen["weighted_f1"], 6),
               "val_accuracy": round(m_chosen["accuracy"], 6), "val_auc": m_chosen["auc_ovr_macro"],
               "val_macro_f1": round(m_chosen["macro_f1"], 6), "weights_scored": which,
               "live_val_weighted_f1": round(m_live["weighted_f1"], 6), "lr": f"{opt.param_groups[-1]['lr']:.2e}",
               "seconds": round(elapsed, 1), "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        new = not log_path.exists()
        with open(log_path, "a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(row)); new and w.writeheader(); w.writerow(row); fh.flush()
        print("|", " | ".join(f"{k}={v}" for k, v in row.items()), flush=True)
        state["history"].append(row["val_weighted_f1"])
        if m_chosen["weighted_f1"] > state["best_f1"]:
            state.update(best_f1=m_chosen["weighted_f1"], patience=0,
                         best_meta={"epoch": epoch, "weights": which, "val_metrics": m_chosen})
            atomic_save(torch, chosen.state_dict(), out / "best.pt")
            state["best_sha256"] = sha256_file(out / "best.pt")
            print(f"  new best on validation: {state['best_f1']:.4f} (epoch {epoch}, {which} weights)", flush=True)
        else:
            state["patience"] += 1
        state["epoch"] = epoch
        atomic_save(torch, {"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
                            "swa": swa.state_dict(), "state": state, "binding": current}, state_path)
        if state["swa_on"] and epoch >= P["swa_start_epoch"] + 5 and state["patience"] >= P["early_stopping"]:
            print("  early stop (validation, patience)", flush=True)
            break
    if state["swa_on"]:  # final SWA weights (this model has no batch norm, so no BN refresh is needed)
        probs_s, lab = evaluate(torch, swa.module, tok, val, not args.no_contrast)
        m = eafhat_eval.classification_metrics(lab, probs_s)
        atomic_save(torch, swa.module.state_dict(), out / "swa_final.pt")
        print(f"  final SWA validation weighted F1 {m['weighted_f1']:.4f}")
        if m["weighted_f1"] > state["best_f1"]:
            state.update(best_f1=m["weighted_f1"], best_meta={"epoch": "final_swa", "weights": "swa", "val_metrics": m})
            atomic_save(torch, swa.module.state_dict(), out / "best.pt")
            state["best_sha256"] = sha256_file(out / "best.pt")
    sel = {"selected_on": "validation only", "best_validation_weighted_f1": state["best_f1"], **state["best_meta"],
           "checkpoint": str(out / "best.pt"), "checkpoint_sha256": sha256_file(out / "best.pt"),
           "validation_history": state["history"], "run_config": header}
    (out / "selected.json").write_text(json.dumps(sel, indent=2), encoding="utf-8")
    print("selected:", out / "selected.json")


def mode_test(args):
    out = args.out_dir
    result_path = out / "test_result.json"
    if result_path.exists():
        sys.exit(f"{result_path} exists. The test split is scored once per run; refusing to score it again.")
    data = load_data(args)
    sel, ck = check_selected(args, binding(args, data[-1]))
    torch, device, tok, train, tb, val, test, info = setup(args, data)
    _, EAFElite = eafhat_model.make_classes()
    model = EAFElite(args.encoder, 3, pretrained=False).to(device)
    model.load_state_dict(torch.load(ck, map_location=device, weights_only=True))
    variants, probs_all = score_variants(torch, model, tok, test)
    res = {"created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "command": " ".join([sys.executable] + sys.argv), "checkpoint_sha256": sel["checkpoint_sha256"],
           "seed": args.seed, "split": info, "test_rows": int(len(test)), "variants": variants,
           "note": "One scoring event of the test split. The variants were fixed before it ran; the checkpoint and epoch "
                   "were chosen on validation only, and the serving input choice is made on validation (see validation_variants.json)."}
    result_path.write_text(json.dumps(res, indent=2), encoding="utf-8")
    np.savez(out / "test_probs.npz", labels=test["label"].values, **{f"{k}_rows": v[0] for k, v in probs_all.items()},
             **{f"{k}_probs": v[1] for k, v in probs_all.items()})
    print(json.dumps({k: v["metrics"]["weighted_f1"] for k, v in variants.items()}, indent=2))


def mode_val(args):
    """Validation-only comparison of input variants. Used to choose the serving input and to check the no-label rule."""
    data = load_data(args)
    sel, ck = check_selected(args, binding(args, data[-1]))
    torch, device, tok, train, tb, val, test, info = setup(args, data)
    _, EAFElite = eafhat_model.make_classes()
    model = EAFElite(args.encoder, 3, pretrained=False).to(device)
    model.load_state_dict(torch.load(ck, map_location=device, weights_only=True))
    variants, probs_all = score_variants(torch, model, tok, val)
    res = {"created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "command": " ".join([sys.executable] + sys.argv), "checkpoint_sha256": sel["checkpoint_sha256"],
           "seed": args.seed, "split": "validation", "rows": int(len(val)), "variants": variants}
    (args.out_dir / "validation_variants.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    np.savez(args.out_dir / "validation_probs.npz", labels=val["label"].values,
             **{f"{k}_rows": v[0] for k, v in probs_all.items()}, **{f"{k}_probs": v[1] for k, v in probs_all.items()})
    print(json.dumps({k: {"rows": v["rows"], "weighted_f1": v["metrics"]["weighted_f1"]} for k, v in variants.items()}, indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=("timing", "train", "val", "test"), required=True)
    ap.add_argument("--data", type=Path, required=True, help="work-folder copy of entity_dataset.csv")
    ap.add_argument("--encoder", type=Path, default=APP / "models" / "deberta-v3-base")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--no-contrast", action="store_true")
    ap.add_argument("--strip-boundary-prefix", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--save-every", type=int, default=300, help="micro-batches between mid-epoch saves (0 = off)")
    ap.add_argument("--timing-batches", type=int, default=60)
    ap.add_argument("--timing-eval-rows", type=int, default=128)
    args = ap.parse_args()
    {"timing": mode_timing, "train": mode_train, "val": mode_val, "test": mode_test}[args.mode](args)


if __name__ == "__main__":
    main()
