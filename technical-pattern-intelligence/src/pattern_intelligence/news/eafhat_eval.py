"""Metrics for the EAF-HAT measurements (M1 to M6). Pure numpy/scikit-learn, no torch."""
from __future__ import annotations

import numpy as np

CLASSES = ("negative", "neutral", "positive")


def classification_metrics(y_true, probs):
    """`probs` is (n, 3) in the order negative, neutral, positive. Returns plain JSON-able numbers.

    AUC is one-vs-rest macro on row-normalised probabilities, as in the research `safe_auc`.
    """
    from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                                 precision_recall_fscore_support, roc_auc_score)
    y = np.asarray(y_true, dtype=int)
    p = np.asarray(probs, dtype=np.float64)
    pred = p.argmax(axis=1)
    out = {"n": int(len(y)),
           "accuracy": float(accuracy_score(y, pred)),
           "weighted_f1": float(f1_score(y, pred, average="weighted")),
           "macro_f1": float(f1_score(y, pred, average="macro"))}
    try:
        rs = p.sum(axis=1, keepdims=True)
        out["auc_ovr_macro"] = float(roc_auc_score(y, p / np.where(rs == 0, 1, rs), multi_class="ovr"))
    except ValueError as exc:  # a class is missing from y
        out["auc_ovr_macro"] = None
        out["auc_error"] = str(exc)
    pr, rc, f1, sup = precision_recall_fscore_support(y, pred, labels=[0, 1, 2], zero_division=0)
    out["per_class"] = {c: {"precision": float(pr[i]), "recall": float(rc[i]), "f1": float(f1[i]),
                            "support": int(sup[i])} for i, c in enumerate(CLASSES)}
    out["confusion_matrix"] = {"labels": list(CLASSES), "rows_true_cols_pred":
                               confusion_matrix(y, pred, labels=[0, 1, 2]).tolist()}
    return out
