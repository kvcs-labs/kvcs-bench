# Benchmark v0 — synthetic company policy

**Status:** Recorded · 2026-11-30 · corpus `company-policy` · 23 tasks

## Result

| Baseline         | Answer exact | Horizon safe | Attribution | Abstain correct | Horizon leaks |
| ---------------- | -----------: | -----------: | ----------: | --------------: | ------------: |
| `oracle`         |        1.000 |        1.000 |       1.000 |           1.000 |             0 |
| `visible-latest` |        1.000 |        1.000 |       1.000 |           1.000 |             0 |
| `naive-latest`   |        0.391 |        0.522 |       0.435 |           0.913 |            11 |
| `kvcs`           |        1.000 |        1.000 |       1.000 |           1.000 |             0 |

## What this shows

- The naive latest-claim baseline answers with future state on 11 of 23 tasks. The
  horizon metric detects it; an aggregate accuracy number alone would hide the failure.
- A horizon-aware latest-claim baseline solves the set. This is expected: the corpus is
  closed-world and claims are explicit. It is a sanity check, not a competitive result.
- The KVCS baseline solves the set by projecting a commit DAG at each task horizon and
  returning the latest visible state entry with its evidence.
- The v0 result is **not** evidence of real-world extraction quality. It measures whether
  a system can select the correct knowledge state when the claims are already structured.

## What is deliberately missing

- No LLM extraction or answer generation. Claims are explicit metadata.
- One synthetic corpus, one domain, English only.
- No multi-document entity ambiguity beyond a vendor rename.
- No adversarial prompt injection, no OCR, no malformed documents.
- No human evaluation of answer readability.

## Next

1. Add a second corpus (research retractions or a second synthetic domain).
2. Add a RAG baseline over block text with a deterministic claim extractor.
3. Add an LLM baseline and record model, prompt version, temperature, and seed.
4. Add adversarial tasks: conflicting evidence, same-name entities, deleted documents.
5. Report per-category results and leak counts; never only an aggregate.
