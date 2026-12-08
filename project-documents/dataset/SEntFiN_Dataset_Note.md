# Dataset: SEntFiN 1.0

EAF-HAT, our research model, was trained and tested on SEntFiN, a public benchmark of financial news headlines. The file is not copied into this repository: it belongs to its authors, so please download it from the source below.

| Item | Detail |
| --- | --- |
| Name | SEntFiN 1.0 (Sentiment Analysis in Finance) |
| Content | 10,753 news headlines with 14,298 entity-level sentiment labels (positive, neutral or negative for each company in a headline) |
| Source paper | A. Sinha, S. Kedas, R. Kumar and P. Malo, "SEntFiN 1.0: Entity-aware sentiment analysis for financial news," *J. Assoc. Inf. Sci. Technol.*, vol. 73, no. 9, pp. 1314-1335, Sep. 2022, doi:10.1002/asi.24634 |
| Preprint | https://arxiv.org/abs/2305.12257 |
| Used for | Training and testing EAF-HAT in the [research paper](../research-paper/EAF-HAT_Research_Paper_NetCrypt_2026.pdf) and in the training code `technical-pattern-intelligence/scripts/retrain_eafhat.py` |

The paper's results (93.99% accuracy, 93.98% weighted F1, 98.62% AUC) are for the research setting: GPU training, 30 epochs, 85/15 stratified split.

## Other data

ArthaDesk fetches the following when it runs, and does not redistribute it because of the providers' licences:

* Price candles for 54 instruments (Yahoo Finance as a research fallback, with an optional NSE cross-check).
* News stories from ten public publisher and official feeds, and an optional Google News search by company name.

The application keeps these on the user's own computer, in a SQLite database and cache folders.
