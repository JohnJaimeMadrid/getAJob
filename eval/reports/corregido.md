# Benchmark: corregido

16 fictional CVs, 159 fixed listings. 0 listings have an ISCO group. LLM: `qwen2.5:3b`. Embeddings: `nomic-embed-text`.

## Extraction

| Valid JSON | Skill precision | Skill recall | Correct seniority | Mean time |
|---|---|---|---|---|
| 16/16 | 1.00 | 1.00 | 15/16 | 14.0 s |

## Matching

| Method | Precision@5 | CVs without results | Mean time |
|---|---|---|---|
| keyword | 0.14 | 9 | 2.0 s |
| vector | 0.71 | 0 | 0.2 s |

Vector minus keyword: +0.57 (95% bootstrap interval +0.42 to +0.72). Vector is better for 14 CVs, equal for 2, worse for 0.

| CV | keyword | vector |
|---|---|---|
| cv_01 | 0.0 | 0.4 |
| cv_02 | 0.0 | 0.6 |
| cv_03 | 0.0 | 1.0 |
| cv_04 | 0.6 | 0.6 |
| cv_05 | 0.4 | 1.0 |
| cv_06 | 0.0 | 0.4 |
| cv_07 | 0.0 | 0.4 |
| cv_08 | 0.6 | 0.6 |
| cv_09 | 0.0 | 0.8 |
| cv_10 | 0.0 | 0.6 |
| cv_11 | 0.0 | 1.0 |
| cv_12 | 0.0 | 1.0 |
| cv_13 | 0.0 | 0.6 |
| cv_14 | 0.0 | 1.0 |
| cv_15 | 0.2 | 0.6 |
| cv_16 | 0.4 | 0.8 |

One person judged the listings. Only returned listings were judged, so recall is unknown. Keyword time includes ESCO requests; vector time includes the embedding of the CV.
