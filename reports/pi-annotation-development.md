# Pi fact-card annotation on real correction chains

**Status:** Measured development pilot on two previously inspected chains. The comparator is
prior AI agreement, not human gold. The prospective OPERA holdout was not run.

## Inputs and run

The seven local source PDFs matched their pinned digests. Planck/RELIKE used the original
Planck paper, RELIKE v1, and the Planck corrigendum. Muon/CODATA used the original light-by-light
estimate, the CODATA adjustment, the authors' public correction, and the journal erratum.
See the [Planck provenance](../fixtures/paper-corrections/PLANCK-RELIKE-PROVENANCE.md) and
[muon screening report](downstream-screening-muon.md) for editions and claim boundaries.

The payload contained 13 coordinator-written factual cards with bibliographic identifiers,
locations, and reported values, plus a shared rubric and nine bounded review units. The arXiv
pages did not establish a reuse license for sending the originals; journal availability was not
treated as clearance. No PDF, source prose, human packet, prior label, or holdout input was
sent. Card wording already states some attribution and method relationships, so this is not a
test of edge extraction from papers. The model was blind to the comparison labels, not to the
context encoded by the coordinator. There was no matched KVCS-versus-baseline arm.

Pi 1.6.0 made one request per chain through `opencode-go/deepseek-v4.1-flash` with thinking off.
It used an isolated agent directory, no tools or context-file discovery, and disabled retries.
Event read-back confirmed the intended rubric and fact packet for each call. There were 2,100
input tokens, 572 output tokens, and zero reasoning tokens. Provider billing was not reported.

## Results

| Chain               | Agreement with prior AI labels | Rows with valid card IDs | Complete citations and consistent rationale |
| ------------------- | -----------------------------: | -----------------------: | ------------------------------------------: |
| Planck to RELIKE v1 |                            6/6 |                      6/6 |                                         3/6 |
| Muon to CODATA      |                            3/3 |                      3/3 |                                         1/3 |
| Total               |                            9/9 |                      9/9 |                                         4/9 |

Both prior AI reviewers per chain already agreed with each other. The new labels were
`needs_review` for six units and `not_flagged` for three. No unit was expected or labeled
`uncertain`, so this pilot does not measure real-case abstention. Rows share papers and
prompts; nine units are not nine independent trials.

The rightmost column is a **post-hoc coordinator audit**, not a preregistered metric. For a
positive decision, the cited cards must identify the old premise, its correction, and the
downstream use, including intermediate steps. For a negative decision, they must establish the
separate method or source. Material factual mistakes in the rationale fail the audit.

| Unit                            | Evidence audit finding                                                                                            |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| RELIKE abstract                 | Omits the introduction or summary card that connects its implicit comparison to the exact old bound.              |
| RELIKE exclusion after Eq. (17) | Cites the exclusion and correction but omits the original equation card.                                          |
| RELIKE summary                  | Omits the original equation card and calls the old `0.007` bound the corrected value; the replacement is `0.023`. |
| CODATA Eq. (C26)                | Cites direct reuse but omits the correction card.                                                                 |
| CODATA Eq. (C27)                | Cites the sum and reused input but omits the original equation and correction cards.                              |

These are AI-assisted development annotations. They do not establish human accuracy, reliable
evidence sufficiency, or a KVCS benefit. The result supports measuring label agreement and
evidence completeness separately. Independent reviewers should still read the pinned sources
without these cards or predictions.

## Local reproduction

The unversioned workspace directory `references/pi-annotation-development-v1/` contains the
frozen payloads, original events, `inputs.sha256`, the post-hoc `evidence-audit.json`, the
offline `score.jq`, `score.json`, and `results.sha256`. Score SHA-256:
`92f52a863e83b2cc7d3b8d6af80d3d5b91155c59305d5bda185cbc729f9a954a`.
From that directory, verify the inputs and rescore without calling a model:

```bash
set -euo pipefail
sha256sum --strict -c inputs.sha256
sha256sum --strict -c results.sha256
for chain in planck muon; do
  jq -es --arg chain "$chain" --rawfile rubric rubric.txt \
    --rawfile packet_raw "$chain.json" --slurpfile packet "$chain.json" \
    --slurpfile audit evidence-audit.json \
    --rawfile review_a "../agent-review-v1/$chain-A/return.csv" \
    --rawfile review_b "../agent-review-v1/$chain-B/return.csv" \
    -f score.jq "$chain.events.jsonl"
done | jq -s . | cmp score.json -
```

The prior human packet and OPERA freeze manifests still verify. They remain separate from this
record and no human label or holdout outcome was generated.
