"""EAF-HAT entity sentiment for stored and live stories.

The only sentiment model in ArthaDesk is our own EAF-HAT (`eafhat_model.py`). Its weights are a local file in the
git-ignored `models/eafhat/` folder. If the file, the DeBERTa tokenizer files or the torch stack is missing, the
status says "model not available" and NO sentiment is shown: there is no fallback to another classifier.

Serve-time input contains no gold information: entity = the linked company name, contrast hint = empty, aspect = the
keyword taxonomy of the research code (else `General`), text = the headline (or the target clause, see `INPUT_MODE`).

Every score is computed once per (model hash, entity, aspect, text hash) and kept in an insert-only SQLite table.
Loading and scoring run on one background thread, so a request never waits for the model to load.
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import Condition, Lock, RLock, Thread

from .entities import first_mention_end, target_context
from .eafhat_taxonomy import ASPECT_CONFIG, infer_aspect
from .eafhat_model import CLASSES as LABELS, MAX_LEN, build_eaf_text
from ..settings import ARTIFACTS_DIR, PROJECT_ROOT

MODELS_DIR = PROJECT_ROOT / "models"
CHECKPOINT_PATH = MODELS_DIR / "eafhat" / "eafhat.pt"
ENCODER_DIR = MODELS_DIR / "deberta-v3-base"
CACHE_DB = ARTIFACTS_DIR / "news" / "stock_news.sqlite3"

# 'headline': the headline or publisher excerpt exactly as supplied. 'clause': the target-centred crop built by
# `entities.target_context`. The choice is recorded in docs/EAF_HAT_RESULTS (see the M5 comparison).
INPUT_MODE = "headline"
# The old classifier's limits (0.52 top score, 0.10 margin) are kept until the EAF-HAT output has been checked.
UNCERTAIN_TOP = 0.52
UNCERTAIN_MARGIN = 0.10
BATCH = 32
_LOAD_LOCK = Lock()  # first-time imports of torch/transformers must not run in two threads at once
MAX_QUEUE = 20000
# Recorded when the 128-token limit removes every mention of the linked company. Such a pair is not scored.
CUT_OFF_REASON = "evidence cut off"


def model_input(row):
    """The exact string the model reads for one (entity name, aspect, text) row."""
    entity, aspect, text = row
    return build_eaf_text(entity, aspect, text, "", ASPECT_CONFIG[aspect]["ctx"])


def policy_name():
    return f"eafhat_serve_{INPUT_MODE}_v1"


def _now():
    return datetime.now(timezone.utc).isoformat()


class TorchScorer:
    """Loads the checkpoint and scores (entity, aspect, text) rows on CPU, or on GPU when one exists."""

    def __init__(self, checkpoint=CHECKPOINT_PATH, encoder_dir=ENCODER_DIR):
        import os
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        import torch
        from transformers import AutoTokenizer
        from transformers import logging as hf_logging
        from .eafhat_model import make_classes
        hf_logging.set_verbosity_error()
        if os.environ.get("EAFHAT_THREADS"):
            torch.set_num_threads(int(os.environ["EAFHAT_THREADS"]))
        self.torch = torch
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        digest = hashlib.sha256()
        with open(checkpoint, "rb") as fh:
            while block := fh.read(1 << 20):
                digest.update(block)
        self.model_sha256 = digest.hexdigest()
        self.tokenizer = AutoTokenizer.from_pretrained(str(encoder_dir), use_fast=False, local_files_only=True)
        _, EAFElite = make_classes()
        self.model = EAFElite(encoder_dir, 3, pretrained=False)
        # Weights-only loading: the file is our own checkpoint, and it must hold plain tensors only.
        self.model.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True))
        self.model.to(self.device).eval()

    def input_length(self, text):
        """Number of tokens, special tokens included, before any truncation."""
        return len(self.tokenizer(text, truncation=False, verbose=False)["input_ids"])

    def score(self, rows):
        from .eafhat_model import get_span_masks
        torch = self.torch
        texts = [model_input(row) for row in rows]
        out = []
        with torch.inference_mode():
            for i in range(0, len(texts), BATCH):
                enc = self.tokenizer(texts[i:i + BATCH], padding=True, truncation=True, max_length=MAX_LEN,
                                     return_tensors="pt").to(self.device)
                em, am = get_span_masks(self.tokenizer.sep_token_id, enc["input_ids"])
                logits = self.model(enc["input_ids"], enc["attention_mask"], em.to(self.device), am.to(self.device))
                out.extend(map(tuple, torch.softmax(logits.float(), -1).cpu().numpy().tolist()))
        return out


class ScoreCache:
    """Insert-only SQLite table. A stored score is never changed; a different model hash is a different row."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS eafhat_scores (model_sha256 TEXT NOT NULL, entity TEXT NOT NULL, "
                       "aspect TEXT NOT NULL, text_sha256 TEXT NOT NULL, p_negative REAL NOT NULL, "
                       "p_neutral REAL NOT NULL, p_positive REAL NOT NULL, scored_at_utc TEXT NOT NULL, "
                       "PRIMARY KEY (model_sha256, entity, aspect, text_sha256))")

    def _connect(self):
        return sqlite3.connect(self.path, timeout=30)

    def get(self, key):
        with self._lock, self._connect() as db:
            row = db.execute("SELECT p_negative,p_neutral,p_positive FROM eafhat_scores WHERE model_sha256=? AND "
                             "entity=? AND aspect=? AND text_sha256=?", key).fetchone()
        return tuple(row) if row else None

    def put_many(self, items):
        with self._lock, self._connect() as db:
            db.executemany("INSERT OR IGNORE INTO eafhat_scores VALUES (?,?,?,?,?,?,?,?)",
                           [(*key, *probs, _now()) for key, probs in items])

    def count(self, model_sha256=None):
        with self._lock, self._connect() as db:
            if model_sha256:
                return db.execute("SELECT COUNT(*) FROM eafhat_scores WHERE model_sha256=?", (model_sha256,)).fetchone()[0]
            return db.execute("SELECT COUNT(*) FROM eafhat_scores").fetchone()[0]


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SentimentEngine:
    def __init__(self, cache_db=None, checkpoint=CHECKPOINT_PATH, encoder_dir=ENCODER_DIR, scorer=None):
        self.checkpoint, self.encoder_dir = Path(checkpoint), Path(encoder_dir)
        self.cache = ScoreCache(cache_db or CACHE_DB)
        self._scorer = scorer
        self._state = "ready" if scorer is not None else "idle"
        self._error = None
        self._cv = Condition()
        self._queue = OrderedDict()
        self._active = set()  # keys taken off the queue and not yet stored; guarded by _cv, like the queue
        self._cut_memo = {}
        self._thread = None
        self._scored_this_run = 0
        self._started = False
        self.backlog = "idle"  # idle | building | queued: set by NewsService.start_scoring

    # --- state ------------------------------------------------------------------------------------
    def files_present(self):
        return self.checkpoint.is_file() and (self.encoder_dir / "spm.model").is_file() and (self.encoder_dir / "config.json").is_file()

    @property
    def model_hash(self):
        return self._scorer.model_sha256 if self._scorer is not None else None

    @property
    def state(self):
        if self._state == "ready":
            return "ready"
        if self._state == "error":
            return "error"
        return "loading" if self._state == "loading" or (self._state == "idle" and self.files_present()) else "not_available"

    def _model_version(self):
        return "sha256:" + self.model_hash if self.model_hash else None

    def inference_version(self, policy=None):
        policy = policy or policy_name()
        return "sha256:" + hashlib.sha256((self.model_hash + "|" + policy).encode()).hexdigest() if self.model_hash else None

    def status(self):
        state = self.state
        notes = {"ready": "EAF-HAT is loaded.", "loading": "EAF-HAT is loading. No sentiment is shown until it is ready.",
                 "not_available": "Model not available: the EAF-HAT weights or tokenizer files are missing from the local models folder. No sentiment is shown and no other model is used.",
                 "error": "EAF-HAT could not be loaded. No sentiment is shown and no other model is used."}
        with self._cv:
            queued, active, done = len(self._queue), len(self._active), self._scored_this_run
        return {"method": "eaf_hat" if state == "ready" else "unavailable", "state": state,
                "trained_model_available": state == "ready", "eaf_hat_available": state == "ready",
                "model_version": self._model_version(), "inference_policy": policy_name(),
                "inference_version": self.inference_version(), "input_mode": INPUT_MODE,
                "metrics": None,
                "metrics_scope": "EAF-HAT numbers come from a group-disjoint validation and test split of the SEntFiN headlines. They are not live-news accuracy; see NEWS_MODULE.md.",
                "scoring": {"pending": queued + active, "queued": queued, "active": active, "done": done,
                            "backlog": self.backlog, "scored_this_run": done,
                            "cached_for_this_model": self.cache.count(self.model_hash) if self.model_hash else 0},
                "load_error": self._error, "note": notes[state] + " Scores are uncalibrated sentiment-class scores, never price probabilities."}

    # --- background loading and scoring -------------------------------------------------------------
    def warm_up(self):
        """Start loading the model on a background thread (idempotent). Returns at once."""
        with self._cv:
            if self._started:
                return
            self._started = True
            if self._scorer is None and not self.files_present():
                self._state = "not_available"
                return
            if self._scorer is None:
                self._state = "loading"
            self._thread = Thread(target=self._run, name="eafhat-scorer", daemon=True)
            self._thread.start()

    def _run(self):
        if self._scorer is None:
            try:
                with _LOAD_LOCK:
                    self._scorer = TorchScorer(self.checkpoint, self.encoder_dir)
            except Exception as exc:  # no fallback model: report and stay unavailable
                with self._cv:
                    self._state, self._error = "error", f"{type(exc).__name__}: could not load the local EAF-HAT files ({str(exc)[:160]})"
                    self._cv.notify_all()
                return
            with self._cv:
                self._state = "ready"
                self._cv.notify_all()
        while True:
            with self._cv:
                while not self._queue:
                    self._cv.wait()
                batch = []
                while self._queue and len(batch) < BATCH:
                    batch.append(self._queue.popitem(last=False))
                self._active = {key for key, _ in batch}
            try:
                self._score_and_store(batch)
            except Exception as exc:
                with self._cv:
                    self._state, self._error = "error", f"{type(exc).__name__} while scoring"
                    self._queue.clear()
                    self._active = set()
                    self._cv.notify_all()
                return

    def _score_and_store(self, keyed_rows):
        taken = [key for key, _ in keyed_rows]
        keyed_rows = [(k, r) for k, r in keyed_rows if self.cache.get(k) is None]
        if keyed_rows:
            probs = self._scorer.score([row for _, row in keyed_rows])
            self.cache.put_many([(key, p) for (key, _), p in zip(keyed_rows, probs)])
        with self._cv:  # leaves "active" only after its scores are stored
            self._scored_this_run += len(keyed_rows)
            self._active.difference_update(taken)
            self._cv.notify_all()

    # --- scoring API --------------------------------------------------------------------------------
    def _prepare(self, headline, entity, span, entity_name):
        context = target_context(headline, entity, span=span)
        if context is None:
            return None
        text = context["evidence"] if INPUT_MODE == "clause" else headline
        name = entity_name or entity
        aspect = infer_aspect(text)
        return context, (name, aspect, text)

    def _key(self, row):
        return (self.model_hash, row[0], row[1], text_hash(row[2]))

    def _cut_off(self, row, mention):
        """True when truncation keeps no mention of the company. Needs the loaded tokenizer; the input is not changed."""
        length = getattr(self._scorer, "input_length", None)
        if length is None:
            return False
        memo_key = (row[0], row[1], text_hash(row[2]), mention)
        cut = self._cut_memo.get(memo_key)
        if cut is None:
            end = first_mention_end(row[2], row[0], mention)
            cut = end is not None and length(model_input((row[0], row[1], row[2][:end]))) > MAX_LEN
            if len(self._cut_memo) >= MAX_QUEUE:
                self._cut_memo.clear()
            self._cut_memo[memo_key] = cut
        return cut

    def enqueue(self, jobs):
        """Queue (headline, mention, span, entity_name) jobs that have no stored score. Returns how many were queued."""
        self.warm_up()
        if self.state != "ready":  # the cache key needs the model hash; callers retry once the model is ready
            return 0
        added = 0
        for headline, entity, span, entity_name in jobs:
            prepared = self._prepare(headline, entity, span, entity_name)
            if prepared is None or self._cut_off(prepared[1], entity):
                continue
            row = prepared[1]
            key = self._key(row)
            with self._cv:
                if len(self._queue) >= MAX_QUEUE:
                    break
                if key in self._queue or key in self._active or self.cache.get(key) is not None:
                    continue
                self._queue[key] = row
                added += 1
                self._cv.notify_all()
        return added

    def prime(self, jobs, wait_seconds=3.0):
        """Queue jobs and wait a short time for them. Returns the number still unscored."""
        import time
        jobs = list(jobs)
        deadline = time.monotonic() + wait_seconds
        while True:
            self.enqueue(jobs)  # no-op while the model loads; queues the rows as soon as it is ready
            left = self._unscored(jobs)
            if not left or time.monotonic() >= deadline or self.state in ("error", "not_available"):
                return left
            with self._cv:
                self._cv.wait(timeout=0.2)

    def _unscored(self, jobs):
        if self.model_hash is None:
            return len(jobs)
        n = 0
        for headline, entity, span, entity_name in jobs:
            prepared = self._prepare(headline, entity, span, entity_name)
            if (prepared is not None and not self._cut_off(prepared[1], entity)
                    and self.cache.get(self._key(prepared[1])) is None):
                n += 1
        return n

    def score_rows(self, rows):
        """Synchronous scoring of (entity, aspect, text) rows through the cache. For measurement tools and tests."""
        self.warm_up()
        while self.state == "loading":
            with self._cv:
                self._cv.wait(timeout=0.2)
        if self.state != "ready":
            raise RuntimeError(self.status()["note"])
        keys = [self._key(r) for r in rows]
        missing = [(k, r) for k, r in zip(keys, rows) if self.cache.get(k) is None]
        for i in range(0, len(missing), BATCH):
            self._score_and_store(missing[i:i + BATCH])
        return [self.cache.get(k) for k in keys]

    def _unavailable(self, reason, scoring_state):
        return {"label": "unavailable", "score": None, "method": "not_inferred", "evidence": None,
                "scoring_state": scoring_state, "abstention_reason": reason}

    def analyse(self, headline, entity, span=None, entity_name=None):
        context_row = self._prepare(headline, entity, span, entity_name)
        if context_row is None:
            return self._unavailable("The company mention could not be validated in this text.", "not_inferred")
        context, row = context_row
        state = self.state
        if state != "ready":
            reason = {"loading": "EAF-HAT is loading; no sentiment is shown yet.",
                      "not_available": "Model not available; no sentiment is shown.",
                      "error": "EAF-HAT could not be loaded; no sentiment is shown."}[state]
            if state == "loading":
                self.warm_up()
            return self._unavailable(reason, state)
        if self._cut_off(row, entity):
            return self._unavailable(CUT_OFF_REASON, "evidence_cut_off")
        probs = self.cache.get(self._key(row))
        if probs is None:
            self.enqueue([(headline, entity, span, entity_name)])
            return self._unavailable("EAF-HAT is still scoring this story; no sentiment is shown yet.", "scoring")
        scores = dict(zip(LABELS, probs))
        order = sorted(scores, key=scores.get, reverse=True)
        uncertain = scores[order[0]] < UNCERTAIN_TOP or scores[order[0]] - scores[order[1]] < UNCERTAIN_MARGIN
        policy = policy_name() if span is not None else policy_name() + "_no_span"
        return {"label": "uncertain" if uncertain else order[0],
                "score": round(scores["positive"] - scores["negative"], 4),
                "class_scores": {k: round(v, 4) for k, v in scores.items()}, "method": "eaf_hat",
                "model_version": self._model_version(), "evidence": context["evidence"],
                "inference_policy": policy, "inference_version": self.inference_version(policy),
                "mention_span": context.get("mention_span"), "evidence_span": context.get("evidence_span"),
                "model_entity": row[0], "model_aspect": row[1], "scoring_state": "scored",
                "explanation": "EAF-HAT class scores for the linked company and the source text. Not a causal explanation and not transformer attention.",
                "forecast_probability": None, "score_kind": "uncalibrated_sentiment_not_price"}
