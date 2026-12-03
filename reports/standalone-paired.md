# Standalone structured measurement queries: Round 2

On the same 30 frozen development questions, KVCS and an ordinary dependency-aware
table gave **identical full outputs**: 30/30 with curated facts and 26/30 with
rule-extracted facts. Removing dependency edges from the table yielded 25/30 and
24/30 respectively. This comparison demonstrates the effect of supplied relations
and grounding quality on this fixture. It does not establish a KVCS accuracy advantage.

## Results

Each row covers the same 20 numeric and 10 abstention targets. Numeric credit
requires both decimal equality and the original gold citation; every returned number
was also checked against its exact source span, unit, and SHA-256. Correct abstention
requires `ABSTAIN` and a null citation. A false answer is a number on a gold abstention.

| Input      | Engine                 | Correct /30 | Number + cite /20 | Correct abstain /10 | False abstain | False answer |
| ---------- | ---------------------- | ----------: | ----------------: | ------------------: | ------------: | -----------: |
| Curated    | KVCS                   |          30 |                20 |                  10 |             0 |            0 |
| Curated    | Table                  |          30 |                20 |                  10 |             0 |            0 |
| Curated    | Table, no dependencies |          25 |                20 |                   5 |             0 |            5 |
| Text rules | KVCS                   |          26 |                16 |                  10 |             4 |            0 |
| Text rules | Table                  |          26 |                16 |                  10 |             4 |            0 |
| Text rules | Table, no dependencies |          24 |                16 |                   8 |             4 |            2 |

Every false answer cited a stale derivative. No arm emitted future measurements or
citations. No returned number on a numeric target had a wrong value or citation.

### Paired comparison with generated answers

Joining the archived [schema-constrained hybrid RAG + KVCS run](round2-rag-repair.json)
on task ID, release, expected value and expected citation gives 30 identical targets.
That system got 18/20 numerical answers with their citation and 0/10 required abstentions.
With text-rule imports the standalone system got 16/20 numerical answers and 10/10
abstentions. Fourteen numerical answers were correct for both, two only for standalone,
and four only for the generator. The net 8 additional correct decisions (26 vs 18)
come from ten additional correct abstentions offset by two fewer numerical successes.
These are different input and answer contracts: the standalone importer and query
lexicon were written with knowledge of the development corpus. This difference is not
an estimate of replacing a generator on unseen free-form questions.

### Correct by original category

The KVCS/table column applies to each arm separately; paired outputs were identical.
No-deps retains reveal horizons and explicit replacements.

| Category                  | Tasks | Curated KVCS/table | Curated no-deps | Text KVCS/table | Text no-deps |
| ------------------------- | ----: | -----------------: | --------------: | --------------: | -----------: |
| Current                   |     5 |                  5 |               5 |               1 |            1 |
| Pre-correction            |     5 |                  5 |               5 |               5 |            5 |
| Historical derivative     |     2 |                  2 |               2 |               2 |            2 |
| Implicit reliance         |     2 |                  2 |               0 |               2 |            2 |
| Transitive reliance       |     3 |                  3 |               0 |               3 |            1 |
| Independent near-match    |     5 |                  5 |               5 |               5 |            5 |
| Independent remeasurement |     3 |                  3 |               3 |               3 |            3 |
| Not yet measured          |     5 |                  5 |               5 |               5 |            5 |

### Failure analysis

- **Curated no-deps:** `pivo`, `melu`, `moru`, `ezka`, and `asfi` returned stale
  values. Direct supersession alone did not retire their downstream premises.
- **Text KVCS/table:** `naro`, `orli`, `emvi`, and `unba` falsely abstained on
  corrected measurements. The correction cards did not repeat room temperature,
  packed core, objective, or uncoated, respectively. The text importer does not
  inherit conditions. The curator attributed those conditions to revisions of the
  original experiments; they are not verbatim observations on the correction cards.
- **Text no-deps:** the same four false abstentions, plus stale answers on `pivo`
  and `asfi`. On `melu`, `moru`, and `ezka` even this weak arm abstained correctly:
  the extractor bound the Sable Strip, Cedar Lens, and Amber Tray measurements to
  other specimens. Those three correct outcomes are not evidence of successful TMS.
- **Relation audit:** text rules inferred all 5 supersessions and 5/10 dependency
  edges, with no extra edges relative to the supplied annotations. Every source
  produced a measurement, but extraction coverage does not imply binding accuracy.
  The scored JSON lists individual missed edges and every task-level decision.

## What was supplied

The shared compiler uses a researcher-written lexicon of five sites, 25 named
specimens, measurement phrases, units, condition aliases, and extraction cues.
It compiled all 30 prompts. A plan contains a site, specimen, measurement, unit,
and required conditions; its envelope carries the original release horizon and a task
ID for bookkeeping. The execution function receives only the semantic key and the
eligible structured facts. A site omitted from the prompt is resolved from the
supplied unique specimen/site registry. Measurement and unit must match independently;
the specimen registry does not specify either. Unrecognized or ambiguous referents
fail compilation. Zero or multiple eligible fact matches yield abstention.

For example, the pre-correction and current Reed Frame questions both ask for a
median channel delay in ms. Neither key says which evidence to use or embeds a
number. The float qualifier is explicitly requested in the historical question;
the horizon and the committed transition determine which measurement is available.

- **Curated:** all 35 source measurements, conditions, and inherited contexts were
  manually transcribed from the notebooks, including facts never requested. Values
  are validated against literal source spans. Five replacements and ten explicit
  premise links come from the original research annotations. This is privileged
  human input, shared with the table; it is not automated knowledge acquisition.
- **Text rules:** numerical literals and units are parsed from the raw cards. The
  importer uses local specimen mentions, measurement phrases, qualifier phrases,
  and cue words for dependency or replacement. It consumes neither curated rows nor
  the original edge list to create predictions in this arm. Its lexicon and rules
  were still written after inspecting this specific corpus and its questions.
- **Execution:** KVCS commits register evidence, create specimen entities, add
  assertions with values, units and conditions, attach justification references,
  and transition replaced assertions. The adapter projects at the requested release
  and excludes transitive dependents of retired assertions using the kernel TMS.
  Both the whole-card assertion and exact literal span are retained, and the kernel
  doctor checks evidence. The ordinary table independently filters by release and
  traverses its own dependency adjacency list; the weaker control ignores only those
  edges. All engines use identical matching, ambiguity, and citation rules.

This is an existing, previously evaluated, synthetic development case with authored
knowledge. The mapping was frozen before **this** scoring pass, not before the
original benchmark or its published outcomes. There was no independent author,
blind holdout, generic language parser, retrieval, embedding, generation, or external
inference. Thirty paired results across five related worlds are not 180 independent
samples. These numbers are conditional structured-query results, not general
natural-language QA accuracy or evidence about unseen material.

## Reproduce

From the KVB-0001 worktree, using the workspace's already-installed environment and
clean `kvcs-core` checkout at `1f0f4a9691f43a0aa6c115a8c80d992ca39119ec`:

```bash
export UV_NO_SYNC=1 UV_OFFLINE=1 UV_PROJECT_ENVIRONMENT="$(realpath ../../.venv)"
export PYTHONPATH=src
uv run --frozen python -m kvcs_bench.standalone_paired predict
uv run --frozen python fixtures/synthetic/standalone-paired/score.py
sha256sum fixtures/synthetic/standalone-paired/freeze.json reports/standalone-paired-predictions.json
uv run --frozen pytest -q tests/test_standalone_paired.py
```

The exclusive `freeze` action was run once, before scoring; `predict` verifies it
and never refreshes it. The lock pins original input hashes, the core revision,
import vocabulary, curated facts, compiled plans, and inference implementation.
The separate scorer reads the frozen original gold only after predictions exist.
CarryCtx note `PX-0040` records the pre-scoring hashes.

- Plan freeze: `6ddad8242f03724eb3ff24bc6271e88298919dfac33be6cfa5da1585bc883872`
- Predictions: `a3e3d38091ddc8c049a26871c75b1e12a2d5475167e9291fe2ff2c2abd1e3d9a`
- [Predictions and structured imports](standalone-paired-predictions.json)
- [Scores, failure IDs, categories, and edge audit](standalone-paired.json)
- [Frozen plans and input manifest](../fixtures/synthetic/standalone-paired/freeze.json)
