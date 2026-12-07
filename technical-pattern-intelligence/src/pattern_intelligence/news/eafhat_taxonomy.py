"""Aspect keyword taxonomy of the EAF-HAT research code, loaded from `eafhat_taxonomy.json`.

The table is a copy of `ASPECT_CONFIG` in `prepare_entity_dataset.py` (SENTIMENT ANALYSIS/Source Code), unchanged and in the same
order, together with the `clean_text` and `infer_aspect` functions. It is model input vocabulary, never text shown in the app,
so it lives in a data file. At serve time the app has no annotated aspect: the aspect is the first matching keyword group in table
order, else `General`. `tests/test_eafhat.py` pins a digest of the table so an accidental edit is caught.
"""
import json
import re
from pathlib import Path

ASPECT_CONFIG = json.loads(Path(__file__).with_name("eafhat_taxonomy.json").read_text(encoding="utf-8"))


def clean_text(t: str) -> str:
    return re.sub(r"[^ -~]", " ",
                  re.sub(r"\s+", " ", str(t).strip())).strip()


def infer_aspect(title: str) -> str:
    t = title.lower()
    for asp, cfg in ASPECT_CONFIG.items():
        if asp == "General":
            continue
        if any(kw in t for kw in cfg["kw"]):
            return asp
    return "General"
