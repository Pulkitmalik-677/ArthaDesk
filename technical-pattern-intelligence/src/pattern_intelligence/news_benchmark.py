"""Benchmark for Indian issuer-specific news linking, sentiment and abstention.

Measures the *current serving pipeline* (curated alias linker, EAF-HAT inference with the
``eafhat_serve_*`` policy, relevance gating) against human labels. It never produces labels.

Why this exists: the EAF-HAT validation and test numbers come from the public SEntFiN
headlines. They are not live accuracy and are never used here. Nothing in this module
reports live accuracy unless reviewed labels exist.

The same rules as the chart benchmark apply: ``null`` is unreviewed, ``issuers: []`` means a
human read the item and found no supported issuer, at least two distinct reviewers are
required, unresolved disagreements need a written adjudication, and automated or
system-generated labels are refused.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .news.entities import ENTITIES, LINK_POLICY, link_entities
from .research_provenance import new_run_directory, provenance_block, sha256_file
from .review_benchmark import (BenchmarkRefusal, PILOT_BANNER, PILOT_LABEL_SOURCE, is_pilot_reviewer, looks_automated)

PROTOCOL_VERSION = "news-benchmark-v1"
SENTIMENTS = ("positive", "negative", "neutral", "uncertain")
DECISIVE = ("positive", "negative", "neutral")
UNSUPPORTED = "UNSUPPORTED:"
ABSTAIN = ("uncertain", "unavailable")
LOW_SUPPORT = 10
MIN_PAIRS_FOR_SPLIT = 10


# ---------------------------------------------------------------- template

def load_articles_readonly(db_path) -> list:
    """Latest stored version of every article, opened read-only so first-seen history is untouched."""
    import sqlite3
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        rows = db.execute("SELECT a.payload FROM articles a WHERE NOT EXISTS (SELECT 1 FROM articles b WHERE b.source_id=a.source_id "
                          "AND b.url=a.url AND (b.first_seen>a.first_seen OR (b.first_seen=a.first_seen AND b.rowid>a.rowid)))").fetchall()
    return [json.loads(r[0]) for r in rows]


def _normalise_title(title):
    return re.sub(r"[^a-z0-9]+", " ", str(title).lower()).strip()


def title_cluster(title) -> str:
    """The serving pipeline's duplicate key: identical normalised headline."""
    return hashlib.sha256(_normalise_title(title).encode()).hexdigest()[:20]


def build_master(articles, *, count, seed, cutoff_utc=None) -> dict:
    """Sample stored articles for labelling. Selection never looks at linker or model output.

    Stratified round-robin over sources with a seeded shuffle, so the sample includes stories
    the linker would ignore and stories about companies outside the alias list.
    """
    usable = [a for a in articles if a.get("title") and a.get("published_at_utc") and a.get("first_seen_at_utc")
              and a.get("content_sha256")]
    if count < 2 or len(usable) < count:
        raise BenchmarkRefusal(f"Need at least {count} dated stored articles with content hashes; found {len(usable)}")
    rng = random.Random(seed)
    by_source = defaultdict(list)
    for article in sorted(usable, key=lambda a: a["content_sha256"]):
        by_source[article.get("source_id", "unknown")].append(article)
    for rows in by_source.values():
        rng.shuffle(rows)
    chosen, order = [], sorted(by_source)
    while len(chosen) < count and any(by_source.values()):
        for source in order:
            if by_source[source] and len(chosen) < count:
                chosen.append(by_source[source].pop())
    chosen.sort(key=lambda a: (a["published_at_utc"], a["content_sha256"]))
    items = [{"item_id": a["content_sha256"][:24], "source_id": a.get("source_id"), "source_name": a.get("source_name"),
              "title": a["title"], "excerpt": a.get("feed_excerpt") or "", "url": a.get("url"),
              "published_at_utc": a["published_at_utc"], "first_seen_at_utc": a["first_seen_at_utc"],
              "content_sha256": a["content_sha256"], "reviews": [], "adjudication": None} for a in chosen]
    if len({i["item_id"] for i in items}) != len(items):
        raise BenchmarkRefusal("Item ids collided; use a different seed")
    times = sorted(i["published_at_utc"] for i in items)
    return {"schema_version": 1, "kind": "news_label_master", "protocol_version": PROTOCOL_VERSION,
            "selection": {"seed": seed, "population": len(usable), "sampled": len(items),
                          "method": "stratified round-robin by source, seeded shuffle; independent of linker and model output",
                          "by_source": dict(Counter(i["source_id"] for i in items)),
                          "population_hash": hashlib.sha256("".join(sorted(a["content_sha256"] for a in usable)).encode()).hexdigest()},
            "temporal_cutoff_utc": cutoff_utc or times[len(times) // 2],
            "provenance": None, "items": items}


def write_master(master, out_root) -> Path:
    folder = new_run_directory(out_root)
    path = folder / "labels.json"
    path.write_text(json.dumps(master, indent=2), encoding="utf-8")
    return path


def make_sheet(master_path, reviewer, out_root) -> Path:
    if looks_automated(reviewer):
        raise BenchmarkRefusal(f"Reviewer id {reviewer!r} looks automated. Sheets are for people.")
    master = json.loads(Path(master_path).read_text(encoding="utf-8"))
    if master.get("pilot"):
        raise BenchmarkRefusal(f"{PILOT_BANNER}: pilot files are never used to issue human sheets")
    sheet = {"schema_version": 1, "kind": "news_label_sheet", "reviewer": reviewer.strip(),
             "master_sha256": sha256_file(master_path),
             "instructions": "See NEWS_BENCHMARK.md. label = null means not reviewed. Do not look at the app's sentiment or links.",
             "attestation": {"human_review": False, "system_output_not_consulted": False},
             "items": [{"item_id": i["item_id"], "source_name": i["source_name"], "title": i["title"], "excerpt": i["excerpt"],
                        "published_at_utc": i["published_at_utc"], "label": None} for i in master["items"]],
             "label_example": {"issuers": [{"symbol": "RELIANCE.NS", "role": "target"}],
                               "sentiment": {"RELIANCE.NS": "positive"},
                               "alias_lookalikes": [{"symbol": "RELIANCE.NS", "text": "reliance on imports"}],
                               "notes": "optional"},
             "label_rules": {"issuers": "[] = reviewed, no supported issuer. Supported symbols only, or UNSUPPORTED:<name> for a real company outside coverage.",
                             "role": "target = the story is about the issuer. mention_only = listed or named in passing.",
                             "sentiment": f"one of {list(SENTIMENTS)} for each target issuer; none for mention_only."}}
    folder = new_run_directory(out_root)
    path = folder / f"sheet_{re.sub(r'[^A-Za-z0-9_-]+', '_', reviewer.strip())}.json"
    path.write_text(json.dumps(sheet, indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------- labels

def _validate_label(raw, item_id):
    where = f"item {item_id}"
    if raw is None:
        raise BenchmarkRefusal(f"{where}: label is null (unreviewed)")
    if not isinstance(raw, dict) or not isinstance(raw.get("issuers"), list):
        raise BenchmarkRefusal(f"{where}: label needs an issuers list; [] means reviewed, no supported issuer")
    issuers = {}
    for entry in raw["issuers"]:
        symbol, role = (entry or {}).get("symbol"), (entry or {}).get("role")
        if not isinstance(symbol, str) or not (symbol in ENTITIES or symbol.startswith(UNSUPPORTED)):
            raise BenchmarkRefusal(f"{where}: issuer {symbol!r} is not a supported symbol or {UNSUPPORTED}<name>")
        if role not in ("target", "mention_only") or symbol in issuers:
            raise BenchmarkRefusal(f"{where}: each issuer needs a unique symbol and role target|mention_only")
        issuers[symbol] = role
    sentiment = raw.get("sentiment") or {}
    targets = {s for s, r in issuers.items() if r == "target"}
    if set(sentiment) != targets:
        raise BenchmarkRefusal(f"{where}: sentiment must be given for exactly the target issuers {sorted(targets)}")
    if any(v not in SENTIMENTS for v in sentiment.values()):
        raise BenchmarkRefusal(f"{where}: sentiment must be one of {SENTIMENTS}")
    lookalikes = []
    for entry in raw.get("alias_lookalikes") or []:
        if entry.get("symbol") not in ENTITIES or not str(entry.get("text") or "").strip():
            raise BenchmarkRefusal(f"{where}: alias_lookalikes need a supported symbol and the text")
        lookalikes.append({"symbol": entry["symbol"], "text": entry["text"].strip()})
    return {"issuers": issuers, "sentiment": dict(sentiment), "lookalikes": lookalikes}


def merge_sheets(master_path, sheet_paths, out_root) -> Path:
    master = json.loads(Path(master_path).read_text(encoding="utf-8"))
    if master.get("pilot"):
        raise BenchmarkRefusal(f"{PILOT_BANNER}: pilot files are never merged into the human benchmark")
    digest = sha256_file(master_path)
    by_id = {i["item_id"]: i for i in master["items"]}
    reviewers, hashes = [], {}
    for path in sheet_paths:
        sheet = json.loads(Path(path).read_text(encoding="utf-8"))
        who = str(sheet.get("reviewer") or "").strip()
        attest = sheet.get("attestation") or {}
        if sheet.get("kind") != "news_label_sheet" or looks_automated(who):
            raise BenchmarkRefusal(f"{path}: not a news label sheet from a person")
        if attest.get("human_review") is not True or attest.get("system_output_not_consulted") is not True:
            raise BenchmarkRefusal(f"{path}: the reviewer has not attested human review and no system output")
        if who in reviewers or sheet.get("master_sha256") != digest:
            raise BenchmarkRefusal(f"{path}: duplicate reviewer or sheet issued for a different master file")
        reviewers.append(who)
        hashes[who] = sha256_file(path)
        for entry in sheet["items"]:
            item = by_id.get(entry["item_id"])
            if item is None:
                raise BenchmarkRefusal(f"{path}: unknown item {entry['item_id']!r}")
            if entry.get("label") is None:
                continue
            _validate_label(entry["label"], item["item_id"])  # refuse malformed labels at merge time
            item["reviews"].append({"reviewer": who, "label": entry["label"], "sheet_sha256": hashes[who]})
    previous = master.get("provenance") or {}
    master["provenance"] = {"label_source": "human_review", "system_generated": False,
                            "synthetic_test_fixture": bool(master.get("synthetic_test_fixture")),
                            "reviewers": (previous.get("reviewers") or []) + [{"id": r, "sheet_sha256": hashes[r]} for r in reviewers]}
    path = write_master(master, out_root)
    (path.parent / "PROVENANCE.json").write_text(json.dumps(provenance_block(
        PROTOCOL_VERSION, {"parent_sha256": digest, "sheets": hashes}, action="merge"), indent=2), encoding="utf-8")
    return path


def status_report(master, min_reviewers=2) -> dict:
    counts = {"items": len(master["items"]), "unreviewed": 0, "partly_reviewed": 0, "fully_reviewed": 0, "disputed_unadjudicated": 0}
    for item in master["items"]:
        reviews = [_validate_label(r["label"], item["item_id"]) | {"reviewer": r["reviewer"]} for r in item["reviews"]]
        if not reviews:
            counts["unreviewed"] += 1
        elif len({r["reviewer"] for r in reviews}) < min_reviewers:
            counts["partly_reviewed"] += 1
        else:
            counts["fully_reviewed"] += 1
            if item.get("adjudication") is None and len({_signature(r) for r in reviews}) > 1:
                counts["disputed_unadjudicated"] += 1
    counts["ready_to_evaluate"] = counts["fully_reviewed"] == counts["items"] and not counts["disputed_unadjudicated"]
    return counts


def _signature(label):
    return json.dumps({"i": sorted(label["issuers"].items()), "s": sorted(label["sentiment"].items())})


# ---------------------------------------------------------------- system under test

def default_pipeline(engine=None):
    """The serving pipeline for one stored article, mirroring ``news.service.brief``.

    Differences from serving, stated so they are not hidden: the excerpt is linked for every
    supported issuer, not only the selected stock, so each issuer in an item is evaluated.
    """
    from .news.insights import assess_relevance
    from .news.sentiment import SentimentEngine
    engine = engine or SentimentEngine()

    def run(item):
        article = {"title": item["title"], "feed_excerpt": item.get("excerpt", "")}
        links = [{**e, "mention_scope": "headline"} for e in link_entities(item["title"], limit=len(ENTITIES))]
        seen = {e["symbol"] for e in links}
        links += [{**e, "mention_scope": "publisher_feed_excerpt"}
                  for e in link_entities(item.get("excerpt", ""), limit=len(ENTITIES)) if e["symbol"] not in seen]
        sentiment = {}
        jobs = [((item["title"] if link["mention_scope"] == "headline" else item.get("excerpt", "")),
                 link["mention"], (link["start"], link["end"]), link["name"]) for link in links]
        if hasattr(engine, "prime"):
            engine.prime(jobs, wait_seconds=900)  # loads EAF-HAT on first use and scores the item's rows in one batch
        for link, (text, mention, span, name) in zip(links, jobs):
            value = engine.analyse(text, mention, span=span, entity_name=name)
            relevance = assess_relevance(article, link)
            if value.get("label") != "unavailable" and relevance["mention_only"]:
                value = {**value, "label": "uncertain", "abstention_reason": relevance["basis"]}
            sentiment[link["symbol"]] = {"label": value.get("label", "unavailable"), "score": value.get("score")}
        return {"links": links, "sentiment": sentiment, "cluster_id": title_cluster(item["title"])}
    run.engine = engine
    return run


# ---------------------------------------------------------------- evaluation

def _resolve(item, min_reviewers, pilot=False):
    reviews = []
    for raw in item["reviews"]:
        who = str(raw.get("reviewer") or "").strip()
        if (not is_pilot_reviewer(who)) if pilot else (looks_automated(who) or is_pilot_reviewer(who)):
            raise BenchmarkRefusal(f"item {item['item_id']}: reviewer {who!r} is not acceptable here "
                                   + ("(the pilot accepts only ai:model-<date>)" if pilot else f"({PILOT_BANNER} ids and other automated reviewers are refused)"))
        if str(raw.get("source") or "").lower() in ("system", "model", "linker", "eafhat", "eaf-hat", "auto"):
            raise BenchmarkRefusal(f"item {item['item_id']}: review source is automated")
        reviews.append({"reviewer": who, **_validate_label(raw.get("label"), item["item_id"])})
    if not reviews:
        raise BenchmarkRefusal(f"item {item['item_id']}: unreviewed")
    if len({r["reviewer"] for r in reviews}) < min_reviewers or len({r["reviewer"] for r in reviews}) != len(reviews):
        raise BenchmarkRefusal(f"item {item['item_id']}: needs {min_reviewers} distinct reviewers")
    adjudication = item.get("adjudication")
    disputed = len({_signature(r) for r in reviews}) > 1
    if adjudication is not None:
        who_adjudicates = adjudication.get("adjudicator")
        if not str(adjudication.get("rationale") or "").strip() or ((not is_pilot_reviewer(who_adjudicates)) if pilot else (looks_automated(who_adjudicates) or is_pilot_reviewer(who_adjudicates))):
            raise BenchmarkRefusal(f"item {item['item_id']}: adjudication needs a human adjudicator and a rationale")
        final = _validate_label(adjudication, item["item_id"])
        status = "adjudicated"
    elif disputed:
        return {"item": item, "status": "disputed", "reviews": reviews}
    else:
        final, status = reviews[0], "agreed"
    lookalikes = {(x["symbol"], x["text"]) for r in reviews for x in r["lookalikes"]} | {(x["symbol"], x["text"]) for x in final["lookalikes"]}
    return {"item": item, "status": status, "reviews": reviews, "issuers": final["issuers"], "sentiment": final["sentiment"],
            "lookalikes": sorted(lookalikes)}


def _prf(tp, fp, fn):
    return {"tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None, "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None}


def linking_metrics(rows, outputs):
    tp = fp = fn = 0
    false_links, missed_links = [], []
    unsupported_items = flagged_unsupported = 0
    look_items = look_false = 0
    for row in rows:
        gold = {s for s in row["issuers"] if s in ENTITIES}
        linked = {e["symbol"] for e in outputs[row["item"]["item_id"]]["links"]}
        tp += len(gold & linked); fp += len(linked - gold); fn += len(gold - linked)
        false_links += [{"item_id": row["item"]["item_id"], "symbol": s, "title": row["item"]["title"][:120]} for s in sorted(linked - gold)]
        missed_links += [{"item_id": row["item"]["item_id"], "symbol": s, "title": row["item"]["title"][:120]} for s in sorted(gold - linked)]
        if not gold:  # items with no supported issuer: any link is a false link, including unseen companies
            unsupported_items += 1
            flagged_unsupported += bool(linked)
        if row["lookalikes"]:
            look_items += 1
            look_false += any(sym in linked and sym not in gold for sym, _ in row["lookalikes"])
    return {**_prf(tp, fp, fn), "items_without_supported_issuer": unsupported_items,
            "false_link_rate_on_items_without_supported_issuer": flagged_unsupported / unsupported_items if unsupported_items else None,
            "common_noun_lookalike_items": look_items,
            "common_noun_false_links": look_false,
            "common_noun_false_link_rate": look_false / look_items if look_items else None,
            "false_links": false_links[:25], "missed_links": missed_links[:25],
            "unseen_company_items": sum(any(s.startswith(UNSUPPORTED) for s in r["issuers"]) for r in rows)}


def sentiment_metrics(rows, outputs):
    pairs = []
    mention_only_total = mention_only_abstained = 0
    for row in rows:
        out = outputs[row["item"]["item_id"]]["sentiment"]
        for symbol, role in row["issuers"].items():
            if symbol not in ENTITIES or symbol not in out:
                continue  # an unlinked issuer is a linking miss, scored there
            label = out[symbol]["label"]
            if role == "mention_only":
                mention_only_total += 1
                mention_only_abstained += label in ABSTAIN
            else:
                pairs.append((row["sentiment"][symbol], label, symbol, row["item"]["item_id"]))
    unavailable = sum(p[1] == "unavailable" for p in pairs)
    if pairs and unavailable == len(pairs):
        return {"status": "not_evaluated_model_unavailable", "pairs": len(pairs)}
    decisive = [p for p in pairs if p[0] in DECISIVE]
    answered = [p for p in decisive if p[1] in DECISIVE]
    correct = sum(g == s for g, s, *_ in answered)
    confusion = {g: {s: 0 for s in (*DECISIVE, "uncertain", "unavailable")} for g in SENTIMENTS}
    for g, s, *_ in pairs:
        confusion[g][s] += 1
    per_class = {}
    for cls in DECISIVE:
        tp = sum(g == cls and s == cls for g, s, *_ in answered)
        fp = sum(g != cls and s == cls for g, s, *_ in answered)
        fn = sum(g == cls and s != cls for g, s, *_ in decisive)  # an abstention on a decisive item is a miss
        per_class[cls] = {**_prf(tp, fp, fn), "support": sum(g == cls for g, *_ in decisive), "low_support": sum(g == cls for g, *_ in decisive) < LOW_SUPPORT}
    f1s = [v["f1"] for v in per_class.values() if v["f1"] is not None]
    uncertain_gold = [p for p in pairs if p[0] == "uncertain"]
    return {
        "status": "evaluated", "target_pairs": len(pairs), "decisive_gold_pairs": len(decisive),
        "coverage_decisive": len(answered) / len(decisive) if decisive else None,
        "accuracy_when_answered": correct / len(answered) if answered else None,
        "accuracy_abstain_counts_wrong": correct / len(decisive) if decisive else None,
        "macro_f1": float(np.mean(f1s)) if f1s else None, "per_class": per_class, "confusion_gold_by_system": confusion,
        "abstention": {
            "gold_uncertain_pairs": len(uncertain_gold),
            "system_abstained_on_gold_uncertain": sum(p[1] in ABSTAIN for p in uncertain_gold),
            "system_abstained_on_decisive": len(decisive) - len(answered),
            "mention_only_pairs": mention_only_total,
            "mention_only_abstained": mention_only_abstained,
            "note": "Abstaining on a decisive item costs coverage. Voting on a gold-uncertain or mention-only item is an error of a different kind."},
        "by_issuer": _by_issuer(answered, decisive)}


def _by_issuer(answered, decisive):
    out = {}
    for symbol in sorted({p[2] for p in decisive}):
        mine = [p for p in decisive if p[2] == symbol]
        got = [p for p in mine if p[1] in DECISIVE]
        out[symbol] = {"decisive": len(mine), "answered": len(got),
                       "accuracy_when_answered": sum(g == s for g, s, *_ in got) / len(got) if got else None,
                       "low_support": len(mine) < LOW_SUPPORT}
    return out


def duplicate_metrics(rows, outputs, groups):
    ids = {r["item"]["item_id"] for r in rows}
    human = set()
    for group in groups or []:
        members = sorted(i for i in group.get("item_ids", []) if i in ids)
        human |= {(a, b) for k, a in enumerate(members) for b in members[k + 1:]}
    by_cluster = defaultdict(list)
    for r in rows:
        by_cluster[outputs[r["item"]["item_id"]]["cluster_id"]].append(r["item"]["item_id"])
    system = set()
    for members in by_cluster.values():
        members = sorted(members)
        system |= {(a, b) for k, a in enumerate(members) for b in members[k + 1:]}
    prf = _prf(len(human & system), len(system - human), len(human - system))
    inflation = 0
    by_id = {r["item"]["item_id"]: r for r in rows}
    for group in groups or []:
        members = [i for i in group.get("item_ids", []) if i in by_id]
        votes = Counter()
        for symbol in {s for i in members for s, role in by_id[i]["issuers"].items() if role == "target" and s in ENTITIES}:
            clusters = {outputs[i]["cluster_id"] for i in members if outputs[i]["sentiment"].get(symbol, {}).get("label") in DECISIVE}
            votes[symbol] = len(clusters)
        inflation += sum(max(0, v - 1) for v in votes.values())
    return {"human_duplicate_pairs": len(human), "pipeline_duplicate_pairs": len(system), **prf,
            "extra_votes_from_unmerged_duplicates": inflation,
            "note": "The pipeline merges only identical normalised headlines. Human groups also contain rewrites and syndicated copies. "
                    "Pair recall below 1 means semantic duplicates may count as separate votes."}


def concentration_metrics(rows, outputs):
    voting = []
    for r in rows:
        for symbol, value in outputs[r["item"]["item_id"]]["sentiment"].items():
            if value["label"] in DECISIVE:
                voting.append((symbol, str(r["item"].get("source_name") or "unknown").split(" · ")[0].strip()))
    if not voting:
        return {"status": "no_voting_stories"}
    shares = Counter(p for _, p in voting)
    total = sum(shares.values())
    hhi = sum((n / total) ** 2 for n in shares.values())
    per_issuer = defaultdict(Counter)
    for symbol, publisher in voting:
        per_issuer[symbol][publisher] += 1
    concentrated = [s for s, c in per_issuer.items() if max(c.values()) / sum(c.values()) >= .75]
    return {"voting_stories": total, "publishers": len(shares), "top_publisher_share": max(shares.values()) / total,
            "hhi": hhi, "effective_publishers": 1 / hhi,
            "issuers_with_top_publisher_share_at_least_75pct": sorted(concentrated),
            "issuers_with_votes": len(per_issuer),
            "note": "Publisher count is not independence. Syndicated stories share a source."}


def _split(rows, cutoff):
    early = [r for r in rows if r["item"]["published_at_utc"] <= cutoff]
    late = [r for r in rows if r["item"]["published_at_utc"] > cutoff]
    early_issuers = {s for r in early for s in r["issuers"]}
    unseen = [r for r in late if r["issuers"] and not (set(r["issuers"]) & early_issuers)]
    return early, late, unseen


def evaluate_master(master, *, pipeline=None, min_reviewers=None, exclude_disputed=False, allow_test_fixture=False,
                    source_sha256=None, pilot=False) -> dict:
    items = master.get("items")
    if not isinstance(items, list) or not items:
        raise BenchmarkRefusal("Label file contains no items")
    if not pilot and (master.get("pilot") or (master.get("provenance") or {}).get("pilot")):
        raise BenchmarkRefusal(f"This is an AI-reviewer pilot file. {PILOT_BANNER}. It cannot be evaluated as the human benchmark.")
    min_reviewers = (1 if pilot else 2) if min_reviewers is None else min_reviewers
    unreviewed = [i.get("item_id") for i in items if not i.get("reviews")]
    if unreviewed:
        raise BenchmarkRefusal(f"{len(unreviewed)} of {len(items)} items are unreviewed (null), for example {unreviewed[:5]}. "
                               "Unreviewed items are never treated as 'no issuer'.")
    provenance = master.get("provenance")
    if not isinstance(provenance, dict):
        raise BenchmarkRefusal("Label file has no provenance block. Create it with merge from reviewer sheets.")
    declared = [(r.get("id") if isinstance(r, dict) else r) for r in provenance.get("reviewers", [])]
    if pilot:
        if provenance.get("label_source") != PILOT_LABEL_SOURCE or provenance.get("pilot") is not True \
                or provenance.get("human_validation") is not False or provenance.get("system_generated") is not False:
            raise BenchmarkRefusal("A pilot evaluation needs label_source 'ai_reviewer_pilot', pilot true, human_validation false "
                                   "and system_generated false")
        if not all(is_pilot_reviewer(r) for r in declared):
            raise BenchmarkRefusal("Pilot provenance may list only ai:model-<date> reviewers")
    else:
        if provenance.get("pilot") or master.get("pilot"):
            raise BenchmarkRefusal(f"This is an AI-reviewer pilot file. {PILOT_BANNER}. It cannot be evaluated as the human benchmark.")
        if provenance.get("label_source") != "human_review" or provenance.get("system_generated") is not False:
            raise BenchmarkRefusal("Provenance must be label_source human_review with system_generated false. "
                                   "Linker, EAF-HAT or other automated output is not an independent label.")
        if any(looks_automated(r) or is_pilot_reviewer(r) for r in declared):
            raise BenchmarkRefusal("Provenance lists an automated or AI-pilot reviewer")
    if provenance.get("synthetic_test_fixture") and not allow_test_fixture:
        raise BenchmarkRefusal("This file is a synthetic test fixture, not evidence.")
    if min_reviewers < (1 if pilot else 2):
        raise BenchmarkRefusal("min_reviewers must be at least 2")
    ids = [i.get("item_id") for i in items]
    if len(set(ids)) != len(ids) or not all(ids):
        raise BenchmarkRefusal("Item ids must be unique")
    resolved =[_resolve(i, min_reviewers, pilot) for i in items]
    disputed = [r["item"]["item_id"] for r in resolved if r["status"] == "disputed"]
    if disputed and not exclude_disputed:
        raise BenchmarkRefusal(f"{len(disputed)} items have unresolved disagreements, for example {disputed[:5]}. "
                               "Adjudicate with a rationale, or exclude them explicitly.")
    rows = [r for r in resolved if r["status"] != "disputed"]
    if not rows:
        raise BenchmarkRefusal("No resolved items remain")
    pipeline = pipeline or default_pipeline()
    outputs = {r["item"]["item_id"]: pipeline(r["item"]) for r in rows}
    decisive_gold = [(r["issuers"], r["sentiment"]) for r in rows]
    if len(rows) >= 20:
        same = all({s for s in iss if s in ENTITIES} == {e["symbol"] for e in outputs[r["item"]["item_id"]]["links"]}
                   and all(outputs[r["item"]["item_id"]]["sentiment"].get(s, {}).get("label") == v for s, v in sent.items())
                   for r, (iss, sent) in zip(rows, decisive_gold))
        if same and any(iss for iss, _ in decisive_gold):
            raise BenchmarkRefusal("Labels are identical to the pipeline's links and sentiment on every item, which indicates "
                                   "system-generated labels. Refusing to score.")
    cutoff = master.get("temporal_cutoff_utc") or sorted(r["item"]["published_at_utc"] for r in rows)[len(rows) // 2]
    early, late, unseen = _split(rows, cutoff)

    def partition(part):
        return {"items": len(part), "linking": linking_metrics(part, outputs) if part else None,
                "sentiment": sentiment_metrics(part, outputs) if part else None}
    model_state = getattr(getattr(pipeline, "engine", None), "status", lambda: {})()
    fixture = bool(provenance.get("synthetic_test_fixture"))
    status = "test_fixture_not_evidence" if fixture else "ai_reviewer_pilot" if pilot else "reviewed_benchmark"
    return {
        **({"banner": PILOT_BANNER, "human_benchmark_eligible": False, "independent_human_validation": False} if pilot else {}),
        "status": status,
        "evidence": status == "reviewed_benchmark", "promotion_allowed": False, "fusion_allowed": False,
        "items_total": len(items), "items_scored": len(rows), "items_disputed_excluded": disputed,
        "min_reviewers": min_reviewers, "temporal_cutoff_utc": cutoff,
        "all": partition(rows),
        "temporal": {"development_at_or_before_cutoff": partition(early), "later_after_cutoff": partition(late),
                     "later_with_issuers_unseen_in_development": partition(unseen),
                     "note": "Tune aliases, rules or thresholds on the development part only. The later parts are for confirmation."},
        "duplicates": duplicate_metrics(rows, outputs, master.get("duplicate_groups")),
        "source_concentration": concentration_metrics(rows, outputs),
        "claims": {"live_accuracy_claimed": False, "dataset_split_metrics_used": False,
                   "dataset_split_note": "The EAF-HAT numbers measured on the SEntFiN validation and test split are not live accuracy and are not reused here.",
                   "price_or_returns_claimed": False},
        "system_under_test": {"link_policy": LINK_POLICY, "model": {k: model_state.get(k) for k in ("model_version", "inference_policy", "inference_version", "trained_model_available")}},
        "reviewer_agreement": _agreement(items),
        "provenance": provenance_block(PROTOCOL_VERSION, {"labels_sha256": source_sha256, "selection": master.get("selection")}),
        "limitations": ["Labels are human and attested, not certified by software.",
                        "Sample comes from stored Indian business feeds and their coverage period. It does not represent all news.",
                        "Sentiment labels describe the text, not price impact.",
                        "Cells with fewer than 10 examples are flagged low_support and are unstable."],
    }


def _agreement(items):
    pairs = []
    for item in items:
        revs = [_validate_label(r["label"], item["item_id"]) | {"reviewer": r["reviewer"]} for r in item["reviews"]]
        for i in range(len(revs)):
            for j in range(i + 1, len(revs)):
                pairs.append((revs[i], revs[j]))
    if not pairs:
        return None
    return {"pairs": len(pairs),
            "issuer_set_agreement": sum({*a["issuers"]} == {*b["issuers"]} for a, b in pairs) / len(pairs),
            "role_agreement": sum(a["issuers"] == b["issuers"] for a, b in pairs) / len(pairs),
            "sentiment_agreement": sum(a["sentiment"] == b["sentiment"] for a, b in pairs) / len(pairs)}


def evaluate_file(path, **options) -> dict:
    p = Path(path)
    return evaluate_master(json.loads(p.read_text(encoding="utf-8")), source_sha256=sha256_file(p), **options)


# ---------------------------------------------------------------- fusion inputs (point in time)

def availability(item) -> datetime:
    """When the content could have been used: the later of publication and first sight."""
    # Same rule as NewsEvidence.available_at(), without needing a full evidence record.
    return max(_utc(item["published_at_utc"]), _utc(item["first_seen_at_utc"]))


def _utc(value):
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise BenchmarkRefusal(f"timestamp {value!r} has no timezone")
    return stamp.astimezone(timezone.utc)


def fusion_inputs(signals, items, windows_hours=(24, 48, 72, 168)):
    """For each signal, the news that was actually available at signal time, never later.

    ``items`` need published_at_utc, first_seen_at_utc, symbol. Availability is
    ``max(published, first_seen)``, so a story the system saw after the signal, or a live blog whose headline
    changed after publication, is not used. The window expands 24 -> 48 -> 72 -> 168h only when
    empty, as in serving. Output rows carry the cutoff so a leak is checkable.
    """
    rows = []
    for signal in signals:
        cutoff = _utc(signal["signal_time_utc"])
        window_used, chosen = None, []
        for hours in windows_hours:
            chosen = [i for i in items if i["symbol"] == signal["symbol"] and availability(i) <= cutoff
                      and 0 <= (cutoff - _utc(i["published_at_utc"])).total_seconds() / 3600 <= hours]
            if chosen:
                window_used = hours
                break
        rows.append({"signal_id": signal["signal_id"], "symbol": signal["symbol"], "cutoff_utc": cutoff.isoformat(),
                     "window_hours": window_used, "items": chosen})
    assert_no_future_news(rows)
    return rows


def assert_no_future_news(rows):
    for row in rows:
        cutoff = _utc(row["cutoff_utc"])
        for item in row["items"]:
            if availability(item) > cutoff:
                raise BenchmarkRefusal(f"Leak: story available at {availability(item).isoformat()} was joined to a signal at {cutoff.isoformat()}")


def compare_fusion_arms(outcomes, technical, news, fused, *, stage="development"):
    """Brier of technical-only, news-only and fused forecasts on identical signals.

    All three arms are required: a fusion result without both single-source baselines is refused.
    ``stage`` other than ``confirmatory`` is a development diagnostic and cannot support deployment.
    """
    arms = {"technical_only": technical, "news_only": news, "fused": fused}
    y = np.asarray(outcomes, dtype=float)
    if not len(y):
        raise BenchmarkRefusal("No outcomes supplied")
    for name, values in arms.items():
        if values is None or len(values) != len(y):
            raise BenchmarkRefusal(f"Arm {name!r} is missing or misaligned. Fusion needs technical-only, news-only and fused forecasts on the same signals.")
        v = np.asarray(values, dtype=float)
        if not np.isfinite(v).all() or ((v < 0) | (v > 1)).any():
            raise BenchmarkRefusal(f"Arm {name!r} has invalid probabilities")
    brier = {n: float(np.mean((np.asarray(v, dtype=float) - y) ** 2)) for n, v in arms.items()}
    best_single = min(brier["technical_only"], brier["news_only"])
    return {"brier": brier, "fused_minus_best_single": brier["fused"] - best_single,
            "fused_beats_both_single_source_baselines": brier["fused"] < best_single,
            "evidence_class": "development_diagnostic" if stage != "confirmatory" else "untouched_prospective",
            "deployment_allowed": False,
            "note": "Lower Brier is better. A fused gain on development data is not evidence. Confirm on untouched prospective signals."}
