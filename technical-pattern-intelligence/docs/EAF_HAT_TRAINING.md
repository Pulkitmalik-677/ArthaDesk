# EAF-HAT: our model and its training code

EAF-HAT is our own model, published at NetCrypt 2026 (IEEE, Paper ID 1834, A. Bhardwaj, P. Malik, S. Sengar). In the paper it reached 93.99% accuracy, 93.98% weighted F1 and 98.62% AUC on SEntFiN, trained on a GPU for 30 epochs with an 85/15 stratified split.

The paper's split was made by row, so a headline can appear in both training and validation, and the research input includes hints built from labels; so the paper's figures describe the research setting and are not live-news accuracy.

The application serves a checkpoint from a short CPU run of the training code here. The paper is the source for the model's accuracy; this repository does not claim a separate accuracy for the served checkpoint or for live Indian news.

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

## How this training code differs from the paper's run

The model settings are the same (layer-wise learning rates, cosine schedule, weight averaging from epoch 8, R-Drop, focal loss, entity masking). The data handling is stricter, because an application cannot know the answers in advance:

* **Split by headline**, so that no headline is in two splits.
* **No contrast hint** built from the labels of other companies in the same headline.
* **No label prefixes** in front of the text.
* **Separate test split.** The best epoch is chosen on validation, and the test split is scored once.

## Speed

On a laptop CPU (8 threads, mains power): model load 7.1 s, 89 ms for one story, 29 ms per story in batches of 32, about 2 GB of memory.

## Limits

* The served checkpoint comes from a short run, not the paper's 30-epoch GPU run.
* It has not been tested on live Indian news with human labels, on new companies, or on other periods and sources.
* The class scores are not calibrated probabilities. They describe the text, not the share price.
* A story the model cannot judge stays unlabelled, never neutral.
