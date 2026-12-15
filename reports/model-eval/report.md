# Phase 2 Model Evaluation Report

Date: 2026-12-15
Decision: **Activate `char-nb-ccsd-v2` and keep `snownlp-0.12.3` as the offline baseline.**

## Dataset and split

- Dataset: CCSD (Colloquial Chinese Sentiment Dataset), v1
- Repository: https://github.com/Xu-913/CCSD
- Pinned commit: `f6318214d20f88f8e60636d822abc8107ab5e3a8`
- Source CSV: `ccsd_v1.csv`, 692,546 bytes, SHA-256 `37acf0a58ba04387fdbfac4d6d69244f3757e0635487481953d2a264287f047c`
- Label mapping: `0 -> 偏积极`, `1 -> 中性`, `2 -> 偏消极`
- Source rows: 6,000; balanced with 2,000 rows per class; no exact duplicate texts
- Split: stratified by label, seed `42`, 70% / 15% / 15%
  - train: 4,200 rows (1,400 per class)
  - validation: 900 rows (300 per class)
  - test: 900 rows (300 per class)
- Raw rows are not committed to this repository. `backend/scripts/prepare_ccsd_dataset.py` downloads, verifies the source hash, and recreates the deterministic split.

License note: the pinned repository contains an Apache License 2.0 `LICENSE` file; its README also states that the dataset is released for research purposes. This evaluation is for research/benchmark purposes, the raw rows are not redistributed here, and legal review is required before any commercial redistribution or use.

## Selection protocol

Hyperparameters were selected on the validation split only. Each candidate was evaluated on the test split only after its acceptance criteria were recorded in `decision_policy.json`.

An initial `char-nb-ccsd-v1` candidate trained on CCSD train passed the CCSD test thresholds (macro F1 0.8591, P95 0.269 ms, peak RSS 50.8 MiB) but failed a post-evaluation general sanity check: it classified common positive sentences such as “非常满意，下次还会再来。” as 偏消极. The cause was distribution overfitting in the deliberately perturbed CCSD corpus. V1 was not activated.

`char-nb-ccsd-v2` adds the repository's existing 18-row synthetic training smoke set as a general-domain calibration source, repeated 20 times (360 weighted rows); the 6-row smoke test set is used only as a sanity check. V2 was fixed in policy version 2 before its CCSD test evaluation. The test split was reused for v2; this is a disclosed post-hoc re-evaluation, not a pristine single-use holdout.

Selected candidate:

- Backend: `char_nb`
- Version: `char-nb-ccsd-v2`
- Character n-gram range: 1–3
- Naive Bayes smoothing: `alpha=0.2`
- Training rows: 4,560 weighted rows (4,200 CCSD train rows plus 360 calibrated smoke rows)
- Artifact: `backend/artifacts/char-nb-ccsd-v2.json`
- Artifact size: 2,513,339 bytes (about 2.40 MiB)
- Artifact SHA-256: `3446639528e32eff1e840d06628b0cc2d65bf4d65cced7df201625529933fb7e`

Validation check before test evaluation:

- SnowNLP macro F1: 0.3846
- V1 candidate macro F1: 0.8456; smoke sanity macro F1: 0.4333 (rejected)
- V2 candidate macro F1: 0.8468; smoke sanity macro F1: 0.8222 across 6 synthetic rows

## Linux benchmark environment

- Host: online Linux server (`linux2`)
- OS/kernel: Ubuntu 24.04, Linux `7.0.0-1017-azure` x86_64
- CPU: 2 vCPU
- Memory: 836 MiB RAM, 2,047 MiB swap
- Python: 3.12.3
- Method: one fresh process per model, sequential execution, `nice -n 15`, one warm-up prediction, measured warm inference latency over 900 test rows
- Production `zero-backend` service remained active throughout

## Final test results

| Metric | SnowNLP 0.12.3 | `char-nb-ccsd-v2` | Change |
| --- | ---: | ---: | ---: |
| Macro F1 | 0.3848 | **0.8647** | +0.4799 absolute |
| Negative F1 | 0.4958 | 0.8735 | +0.3777 |
| Neutral F1 | 0.1444 | 0.8530 | +0.7086 |
| Positive F1 | 0.5142 | 0.8675 | +0.3533 |
| Latency P50, ms | 4.291 | 0.113 | 97.4% lower |
| Latency P95, ms | 6.354 | **0.185** | 97.1% lower |
| Model load time, ms | 1,728.707 | 72.518 | 95.8% lower |
| RSS after load, MiB | 406.5 | 44.0 | 89.2% lower |
| Stable RSS after evaluation, MiB | 406.6 | 44.2 | 89.1% lower |
| Peak RSS, MiB | 407.6 | **50.8** | 87.5% lower |
| Artifact size | package-dependent | 2.40 MiB | — |

Pre-registered acceptance checks:

| Criterion | Requirement | Result | Pass |
| --- | --- | --- | --- |
| Macro F1 | candidate >= SnowNLP - 0.02 | 0.8647 >= 0.3648 | Yes |
| Peak RSS | <= 150 MiB | 50.8 MiB | Yes |
| P95 latency | <= SnowNLP on same host | 0.185 ms <= 6.354 ms | Yes |
| General sanity gate | smoke macro F1 >= 0.80 | 0.8222 on 6 synthetic rows | Yes |

Decision: all criteria passed for v2, so `char-nb-ccsd-v2` becomes the active model through migration `0002_char_nb_ccsd_v2`. SnowNLP remains available as a historical/offline baseline and is no longer loaded by the default runtime.

## Interpretation and limits

- CCSD contains deliberately perturbed colloquial Chinese reviews. The result shows an improvement on this targeted robustness benchmark; it is not a general-domain production accuracy claim. V1's failure shows that the CCSD test split alone is insufficient as a generalization gate.
- The CCSD test split had already been observed when evaluating rejected v1; v2's CCSD test metrics are therefore a documented post-hoc re-evaluation. V2 weights were selected using CCSD validation and the synthetic smoke sets, not CCSD test labels.
- SnowNLP's neutral recall on this test set is 0.09, so its score-threshold mapping is poorly suited to this benchmark.
- The 6-row smoke sanity set is tiny synthetic data and proves only that obvious generic phrases are not completely collapsed; it is not a population accuracy metric.
- Latency is warm process inference latency after one warm-up call. It excludes HTTP, database, pinyin generation, and client polling.
- RSS is process-level memory on the same small Linux server. It was not measured under concurrent API traffic.
- User feedback is not included in this dataset, training, or test split.
- The dataset license file is Apache-2.0 while the README says research purposes; keep raw dataset redistribution out of this repository and review terms before external product use.

## Reproduction

Prepare a fresh temporary evaluation directory:

```powershell
cd backend
python scripts\prepare_ccsd_dataset.py --output-dir $env:TEMP\textlab-ccsd-eval
python scripts\train_char_nb.py `
  --input $env:TEMP\textlab-ccsd-eval\train.jsonl `
  --extra-input tests\data\train_smoke.jsonl `
  --extra-weight 20 `
  --output artifacts\char-nb-ccsd-v2.json `
  --version char-nb-ccsd-v2 `
  --name "字符 N-gram 朴素贝叶斯（CCSD v2）" `
  --alpha 0.2 --min-ngram 1 --max-ngram 3
```

On a Linux host, evaluate each model in a fresh process:

```bash
PYTHONIOENCODING=utf-8 python scripts/evaluate_models.py \
  --dataset /tmp/textlab-ccsd-eval/test.jsonl \
  --backend char_nb \
  --artifact artifacts/char-nb-ccsd-v2.json \
  --version char-nb-ccsd-v2 \
  --output /tmp/textlab-ccsd-eval/test_char_nb.json

PYTHONIOENCODING=utf-8 python scripts/evaluate_models.py \
  --dataset /tmp/textlab-ccsd-eval/test.jsonl \
  --backend snownlp \
  --output /tmp/textlab-ccsd-eval/test_snownlp.json
```

See `ccsd_v1_manifest.json`, `decision_policy.json`, the two `*_test_linux.json` reports, and `CCSD-LICENSE.txt` in this directory for machine-readable evidence.
