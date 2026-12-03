# VersionQA snapshot routing

KVCS and an independent metadata table selected the same snapshots and returned identical ranked chunks on all 103 scored questions. At five chunks, the two version filters covered every named snapshot on 43/43 software and 60/60 legal questions. Global text BM25 scored 36/43 and 30/60, respectively. Giving BM25 the document lineage but no version filter closed most of the legal gap (59/60). This is evidence for explicit metadata routing, not a KVCS advantage over equivalent metadata or an upstream VersionQA answer score.

## Frozen task

Inputs are the official pre-chunked Parquet corpora and evaluation CSVs for [VersionQA-Software](https://huggingface.co/datasets/VersionRAG/VersionQA-Software) and [VersionQA-Legal](https://huggingface.co/datasets/VersionRAG/VersionQA-Legal). The CSV contains a category, question and answer, but no gold document or chunk IDs. The runner ignores the answer column. It uses `Change Retrieval (e)` questions whose text names corpus snapshots and scores the retrieval of those snapshots, not the underlying changes. The archive is fully disclosed at KVCS reveal ordinal 1; legal snapshot dates are a separate valid-time selector, not reveal horizons.

- **Software:** An explicit question must name exactly one of NumPy, pandas and SciPy and one three-component release. The target is that release of the project's changelog (NumPy and SciPy release notes, or pandas What's New). The other software projects are outside this curated scope. Dotted labels are normalized against matching version mentions in the first 250 characters of chunk zero; ambiguous labels fail. A security-topic screen excludes one otherwise in-scope question.
- **Legal:** An explicit question must name one Act, one numbered Part with at most one numbered Schedule, and two distinct ISO dates. It must map to the specified Part file at both dates. Questions naming only an Act, Section or Schedule are not resolved by guessing a Part. Adjacent archived versions bound half-open selection intervals for each lineage; only exact archived endpoints enter gold. These intervals describe the downloaded archive, not a guarantee of legal effect between its snapshots.
- **Both:** Require every target to exist in the pinned corpus. Retain the first exact question-text duplicate in CSV order, identified by SHA-256. Freeze the one-based CSV record numbers, hashes, inclusion outcomes and candidate labels before running either ranker or selector. Evaluation rejects a freeze that does not byte-match a fresh derivation from the pinned input.

The audit independently matched all 43 software labels to unique source filenames using raw corpus metadata and checked all 120 legal endpoints against dates in source filenames. All selected legal component numbers were corroborated in their questions. A second software pattern confirmed 42/43 project-to-release forms; the remaining row was checked separately because the project and release are joined by extra wording. The audit checks routing labels only. The annotator and implementer were the same; there was no independent reviewer or upstream evidence adjudication.

| Coverage                                                    | Software |    Legal |
| ----------------------------------------------------------- | -------: | -------: |
| Corpus chunks (each arm uses this index)                    |   21,052 |   18,935 |
| Snapshots / lineages                                        | 882 / 50 | 355 / 96 |
| Official evaluation records                                 |      869 |      547 |
| Explicit-change records                                     |      149 |       91 |
| Outside selected software projects / no uniquely named Part |       99 |       29 |
| Security-topic exclusions                                   |        1 |        0 |
| Exact-text duplicates removed                               |        6 |        2 |
| Scored cases                                                |       43 |       60 |
| Scored endpoints                                            |       43 |      120 |

## Comparators and metrics

Every arm ranks the same official chunks by the original question using one corpus-wide BM25 index (`k1=1.2`, `b=0.75`, distinct lowercase ASCII alphanumeric query terms). Order by descending score, then chunk ID; only positive lexical hits can be returned. The arms differ only in which ranked chunks are eligible:

| Arm          | Eligibility                                                                                                                                                                      |
| ------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Global BM25  | Full archive; no parsed metadata                                                                                                                                                 |
| Lineage BM25 | The parsed document lineage, all its versions                                                                                                                                    |
| Table + BM25 | The parsed lineage and release equality or date interval membership, tested directly against the snapshot table                                                                  |
| KVCS + BM25  | The same request fields and archive metadata; native `REGISTER_DOCUMENT` plus `project_state` and its `document_version_index` (software) or `as_of` authority selection (legal) |

The table does not call KVCS. Both version arms consume the same parsed request fields and catalog; neither consumes gold during selection. KVCS registers each snapshot with the hash of its ordered chunk IDs and text hashes, and an evidence anchor to chunk zero. Neither arm reranks within its filtered pool or reserves slots for different dates. One BM25 query visits the postings of its distinct query terms and then sorts the distinct matching chunks: time `O(P + H log H)` and score workspace `O(H)` for `P` visited postings and `H` matching chunks. Index memory is proportional to the number of term/chunk pairs.

**Complete@k** requires at least one returned chunk from **each** requested snapshot among the first `k` chunks. **Endpoints@k** counts distinct target snapshots hit, including partial cases. **Off-route@k** counts cases with any retrieved chunk outside the required lineage/version set; it is not a future-leak score. A different chunk from the correct snapshot still counts as a hit. For two-date legal questions, no system can satisfy Complete@1.

## Results

| Subset / arm            | Complete@1 | Complete@5 | Complete@10 | Endpoints@5 | Off-route@5 |
| ----------------------- | ---------: | ---------: | ----------: | ----------: | ----------: |
| Software / global BM25  |      24/43 |      36/43 |       39/43 |       36/43 |       43/43 |
| Software / lineage BM25 |      26/43 |      38/43 |       41/43 |       38/43 |       43/43 |
| Software / table + BM25 |      43/43 |      43/43 |       43/43 |       43/43 |        0/43 |
| Software / KVCS + BM25  |      43/43 |      43/43 |       43/43 |       43/43 |        0/43 |
| Legal / global BM25     |       0/60 |      30/60 |       47/60 |      85/120 |       60/60 |
| Legal / lineage BM25    |       0/60 |      59/60 |       60/60 |     119/120 |       59/60 |
| Legal / table + BM25    |       0/60 |      60/60 |       60/60 |     120/120 |        0/60 |
| Legal / KVCS + BM25     |       0/60 |      60/60 |       60/60 |     120/120 |        0/60 |

The independent table and native KVCS each selected the exact required set on 43/43 software and 60/60 legal cases, with zero disagreements on selected sets or top-ten chunk lists. Legal endpoint hits at one chunk were 26/120 global, 57/120 lineage-only, and 60/120 for each version filter. By ten chunks, the lineage-only legal arm covered both snapshots on every question but also included an off-route chunk on every question.

| Scored group                                | Global complete@5 | Lineage complete@5 | Table and KVCS complete@5 (each) |
| ------------------------------------------- | ----------------: | -----------------: | -------------------------------: |
| NumPy                                       |             11/13 |              13/13 |                            13/13 |
| pandas                                      |             11/14 |              11/14 |                            14/14 |
| SciPy                                       |             14/16 |              14/16 |                            16/16 |
| Data Protection Act 2018                    |               7/9 |                9/9 |                              9/9 |
| Equality Act 2010                           |               6/8 |                8/8 |                              8/8 |
| Finance Act 2003                            |              7/17 |              16/17 |                            17/17 |
| Income Tax (Earnings and Pensions) Act 2003 |             10/26 |              26/26 |                            26/26 |

No Localism Act 2011 question meets this slice's criteria. Coverage is 43/869 (4.9%) of official software questions and 60/547 (11.0%) of official legal questions. These are deliberately selected cases where the request itself supplies the target versions and metadata can be verified. Questions can share snapshots or ask about the same change in different words; this is a fixed-input comparison, not a held-out test of the question parser. No answer sufficiency, section-level evidence recall, general entity linking, implicit changes, missing-version behavior on public questions, historical disclosure safety, or VersionRAG replication is measured. Zero off-route results for exact filters are expected by construction when routing is correct. The benchmark does not establish that explicit target labels improve answer quality, or that KVCS adds accuracy beyond the independent filter.

## Reproduce offline

Run from the `kvcs-bench/.worktrees/kvb-0001` checkout. This run used Python 3.14.10 in the existing bench uv environment, KVCS `1f0f4a9691f43a0aa6c115a8c80d992ca39119ec`, and the separately provisioned GraphRAG environment's Python 3.12.16 and PyArrow 25.0.1 for Parquet decoding. No installs, network calls or inference are part of the run. The two environments communicate through a local child-process pipe; neither serialized question text nor source passages are written to results. The pinned source hashes are in [`versionqa.py`](../src/kvcs_bench/versionqa.py).

```bash
export UV_PROJECT_ENVIRONMENT="$PWD/../../.venv" UV_NO_SYNC=1 UV_OFFLINE=1
export PYTHONPATH="$PWD/src:$PWD/../../../kvcs/src"
root="$PWD/../../../references/public-benchmarks"
parquet_python="$root/../graphrag-official-3.3.0/venv/bin/python"
umask 077
mkdir -p "$root/results"
for subset in software legal; do
  args=(--subset "$subset" --source "$root/versionqa-$subset"
        --parquet-python "$parquet_python")
  base="$root/results/versionqa-$subset"
  uv run --frozen python -m kvcs_bench.versionqa freeze "${args[@]}" \
    --freeze "$base-freeze-replay.json"
  uv run --frozen python -m kvcs_bench.versionqa evaluate "${args[@]}" \
    --freeze "$base-freeze-replay.json" --out "$base-results-replay.json"
done
```

Both freezes and both result files were regenerated and verified byte-for-byte. The canonical files are local only under `references/public-benchmarks/results/`. The freezes contain review row IDs, hashes and snapshot labels; the result files also contain the ranked chunk IDs and metric counts.

| Artifact                          | SHA-256                                                            |
| --------------------------------- | ------------------------------------------------------------------ |
| `versionqa-software-freeze.json`  | `dbbc1899c71fc69879cbd2865d1d4b7ce8e02a6f9eb6c62f911466078ff6e9ea` |
| `versionqa-software-results.json` | `7687f078359270469e9a4d35a4da493b1077f0f1d642821f5437714fb0b86080` |
| `versionqa-legal-freeze.json`     | `c87123acb747dcfc00b1d6bd1d8f8bc38904105b5348d0f0b706f9c619ced5f2` |
| `versionqa-legal-results.json`    | `48cdd1201cb1bbbd30698f0898e5b96aa191bd142e9a24b9df4623a0e23bc24e` |
