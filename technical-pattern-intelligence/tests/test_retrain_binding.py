"""The research training script must not mix results made from different data, flags or checkpoints.

Tiny fake files only. Nothing here trains or loads a model: every case stops before the model is built.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("retrain_eafhat", ROOT / "scripts" / "retrain_eafhat.py")
retrain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retrain)


class Reached(Exception):
    """Raised in place of loading the model: the input checks passed."""


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    def stop(args, data=None):
        raise Reached
    monkeypatch.setattr(retrain, "setup", stop)


def dataset(path, extra=""):
    rows = [{"group_id": i, "text": f"Company {i} reports result {extra}", "masked_text": f"[MASK] {i} reports",
             "label": i % 3, "is_augmented": 0, "entity": f"Company {i}", "aspect": "General", "aspect_ctx": "",
             "contrast_text": ""} for i in range(30)]
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def arguments(tmp_path, **changes):
    values = {"data": tmp_path / "data.csv", "out_dir": tmp_path / "run", "seed": 42, "no_contrast": False,
              "strip_boundary_prefix": False, "resume": True}
    return argparse.Namespace(**{**values, **changes})


def finished_run(tmp_path):
    """The files a finished run leaves, with a few bytes standing in for the checkpoint."""
    args = arguments(tmp_path)
    dataset(args.data)
    args.out_dir.mkdir()
    header = retrain.binding(args, retrain.load_data(args)[-1])
    checkpoint = args.out_dir / "best.pt"
    checkpoint.write_bytes(b"not a model")
    (args.out_dir / "run_config.json").write_text(json.dumps(header), encoding="utf-8")
    (args.out_dir / "selected.json").write_text(json.dumps({
        "checkpoint": str(checkpoint), "checkpoint_sha256": hashlib.sha256(b"not a model").hexdigest(),
        "run_config": header}), encoding="utf-8")
    return header


def snapshot(folder):
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}


MODES = [retrain.mode_train, retrain.mode_val, retrain.mode_test]


@pytest.mark.parametrize("mode", MODES)
def test_unchanged_inputs_pass_the_checks(tmp_path, mode):
    finished_run(tmp_path)
    with pytest.raises(Reached):
        mode(arguments(tmp_path))


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("change,word", [("data", "data_sha256"), ("no_contrast", "use_contrast"),
                                         ("strip_boundary_prefix", "strip_boundary_prefix"), ("seed", "seed")])
def test_changed_data_or_flags_are_refused_and_nothing_is_written(tmp_path, mode, change, word):
    finished_run(tmp_path)
    before = snapshot(tmp_path / "run")
    args = arguments(tmp_path)
    if change == "data":
        dataset(args.data, extra="restated")
    else:
        setattr(args, change, 7 if change == "seed" else True)
    with pytest.raises(SystemExit) as refused:
        mode(args)
    assert "Refusing" in str(refused.value) and word in str(refused.value)
    assert snapshot(tmp_path / "run") == before


@pytest.mark.parametrize("mode", [retrain.mode_val, retrain.mode_test])
def test_a_replaced_checkpoint_is_not_scored(tmp_path, mode):
    finished_run(tmp_path)
    (tmp_path / "run" / "best.pt").write_bytes(b"another file")
    before = snapshot(tmp_path / "run")
    with pytest.raises(SystemExit, match="checkpoint hash"):
        mode(arguments(tmp_path))
    assert snapshot(tmp_path / "run") == before


def test_a_fresh_run_does_not_overwrite_results_made_from_other_inputs(tmp_path):
    finished_run(tmp_path)
    before = snapshot(tmp_path / "run")
    with pytest.raises(SystemExit):
        retrain.mode_train(arguments(tmp_path, resume=False, no_contrast=True))
    assert snapshot(tmp_path / "run") == before


@pytest.mark.parametrize("name", ["state.pt", "state_mid.pt"])
def test_resume_refuses_a_saved_state_from_other_inputs(tmp_path, name):
    torch = pytest.importorskip("torch")
    header = finished_run(tmp_path)
    torch.save({"binding": {**header, "data_sha256": "0" * 64}, "state": {}}, tmp_path / "run" / name)
    before = snapshot(tmp_path / "run")
    with pytest.raises(SystemExit, match="data_sha256"):
        retrain.mode_train(arguments(tmp_path))
    assert snapshot(tmp_path / "run") == before


def test_resume_refuses_a_replaced_best_checkpoint(tmp_path):
    torch = pytest.importorskip("torch")
    header = finished_run(tmp_path)
    torch.save({"binding": header, "state": {"best_sha256": "0" * 64}}, tmp_path / "run" / "state.pt")
    with pytest.raises(SystemExit, match="best.pt"):
        retrain.mode_train(arguments(tmp_path))


def test_results_without_a_run_record_are_not_resumed(tmp_path):
    finished_run(tmp_path)
    (tmp_path / "run" / "run_config.json").unlink()
    with pytest.raises(SystemExit, match="run_config"):
        retrain.mode_train(arguments(tmp_path))
