# EAF-HAT: model, training and results

The model used by the application is an **epoch-2 snapshot of a planned 10-epoch retrain**. It is not a finished model. All results below describe that snapshot on the SEntFiN dataset. They are not a measure of how it performs on live news.

All paths and commands are relative to `technical-pattern-intelligence/`.

## What the model is

EAF-HAT gives the tone of a headline **for one named company**: negative, neutral or positive.

* Encoder: DeBERTa-v3-base.
* Two cross-attention streams, one over the company words and one over the topic ("aspect") words.
* Gated fusion, then a three-class layer.
* Code: `src/pattern_intelligence/news/eafhat_model.py`.

Input in the application: `<company> [SEP] <aspect [hint]> [SEP] <headline>`, at most 128 tokens. The aspect comes from a keyword table (`eafhat_taxonomy.json`).

Story tone is P(positive) minus P(negative). A story gets no label when the top class score is below 0.52, or when it leads the second class by less than 0.10.

## Files

| File | Role | In Git |
| --- | --- | --- |
| `scripts/retrain_eafhat.py` | Training, validation and test | Yes |
| `scripts/eafhat_measure.py` | Split overlap, speed, stored news, no-label limits | Yes |
| `models/eafhat/eafhat.pt` | The checkpoint (773 MB) | No |
| `models/deberta-v3-base/` | Encoder files from `microsoft/deberta-v3-base` | No |
| `artifacts/eafhat/` | Training runs and measurement results | No |
| `entity_dataset.csv` | Prepared training rows made from SEntFiN | No |

## Restore the checkpoint

1. Copy the checkpoint to `models\eafhat\eafhat.pt`.
2. Put `config.json`, `spm.model` and `tokenizer_config.json` from `microsoft/deberta-v3-base` in `models\deberta-v3-base\`.
3. Check the file and the model state:

```powershell
(Get-FileHash -LiteralPath .\models\eafhat\eafhat.pt -Algorithm SHA256).Hash
```

```powershell
.\run.ps1 -Action news-status
```

The hash of the checkpoint described here is `b865a64ef5e7dfda822575cca82823b83651fa9bbf2aacce5ddd08096c0bf121`. `news-status` should show the state `ready`. It never trains and never downloads. The checkpoint is shared by the team directly, not through this repository.

## Retrain

**Needs:**

* The packages from `.\run.ps1 -Action setup`.
* All four encoder files in `models\deberta-v3-base\`: `config.json`, `spm.model`, `tokenizer_config.json` and `pytorch_model.bin`.
* A prepared CSV with one row per headline and company, with these columns: `text`, `masked_text`, `entity`, `aspect`, `aspect_ctx`, `contrast_text`, `label` (0 negative, 1 neutral, 2 positive), `group_id` (same for all rows of one headline) and `is_augmented` (0 for original rows). The file and the script that prepared it are not in this repository.

**Run it on the CPU.** The pinned PyTorch is the CPU build. The script is not ready for a GPU: its validation step does not move the inputs to the GPU. On our CPU one epoch took 63 to 79 minutes.

Measure the time first:

```powershell
.\.venv\Scripts\python.exe scripts\retrain_eafhat.py --mode timing --no-contrast --strip-boundary-prefix --data <entity_dataset.csv> --out-dir artifacts\eafhat\work\run1
```

Train (add `--resume` to continue an interrupted run):

```powershell
.\.venv\Scripts\python.exe scripts\retrain_eafhat.py --mode train --epochs 10 --no-contrast --strip-boundary-prefix --data <entity_dataset.csv> --out-dir artifacts\eafhat\work\run1
```

Compare the input styles on validation, then score the test split. The script refuses to score it twice:

```powershell
.\.venv\Scripts\python.exe scripts\retrain_eafhat.py --mode val --no-contrast --strip-boundary-prefix --data <entity_dataset.csv> --out-dir artifacts\eafhat\work\run1
```

```powershell
.\.venv\Scripts\python.exe scripts\retrain_eafhat.py --mode test --no-contrast --strip-boundary-prefix --data <entity_dataset.csv> --out-dir artifacts\eafhat\work\run1
```

The best checkpoint is saved as `best.pt` in the output folder. To use it, copy it to `models\eafhat\eafhat.pt`.

## How the retrain differs from the paper's run

The settings are the same (layer-wise learning rates, cosine schedule, weight averaging from epoch 8, R-Drop, focal loss, entity masking). The data handling is stricter, because an application cannot know the answers in advance:

* **Split by headline.** The paper's code split by row. On that split, 1,402 of 2,145 validation rows (65.4%) shared a headline with training.
* **No contrast hint.** The research input held sentiment hints built from the true labels of other companies in the same headline.
* **No label prefixes.** Some research rows began with a tag chosen from the true label.
* **Separate test split.** The best epoch is chosen on validation, and the test split is scored once.

The retrain used 10,011 original training rows plus 4,754 augmented rows, 2,137 validation rows and 2,149 test rows. No headline appears in two splits.

Because of these differences, the paper's figures and the figures below must not be compared directly.

## Results of the epoch-2 snapshot

| Split | Rows | Weighted F1 | Macro F1 | Accuracy | AUC (macro) |
| --- | --- | --- | --- | --- | --- |
| Epoch 1, validation | 2,137 | 0.8653 | 0.8679 | 0.8666 | 0.9653 |
| Epoch 2, validation (used to pick the epoch) | 2,137 | 0.9032 | 0.9038 | 0.9031 | 0.9751 |
| **Epoch 2, test (scored once)** | 2,149 | **0.8825** | 0.8844 | 0.8827 | 0.9751 |

| Test, by class | Precision | Recall | F1 | Rows |
| --- | --- | --- | --- | --- |
| Negative | 0.884 | 0.911 | 0.897 | 608 |
| Neutral | 0.882 | 0.850 | 0.866 | 852 |
| Positive | 0.883 | 0.898 | 0.891 | 689 |

Speed on a laptop CPU (8 threads, mains power): model load 7.1 s, 89 ms for one story, 29 ms per story in batches of 32, about 2 GB of memory.

## Limits

* The snapshot is unfinished. We have not measured what more epochs would give.
* It has not been tested on live Indian news with human labels, on new companies, or on other periods and sources.
* The class scores are not calibrated probabilities. They describe the text, not the share price.
* A story the model cannot judge stays unlabelled, never neutral.
