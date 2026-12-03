# Holdout H01: OPERA and Cohen/Glashow

**Status: no frozen reference labels or four-arm scores.** The
[initial LLM annotation](holdout-01-llm-annotation.md) yielded no eligible labels.
Neither model passed the [v2 synthetic calibration](holdout-01-llm-calibration.md),
so available reference coverage remains 0/4.

## Selection record

The [selection rule](holdout-01-selection.md) was saved before screening. Its SHA-256
is `f61c36f39b3f2f9784ba637b074dc0e52af5634fb6fa74c32cff71d3ba630009`.
The first family inspected, time of flight, produced one eligible chain. No other
downstream paper was screened for inclusion; the other two topic families were not
searched after the stopping condition was met. This is a purposely chosen case from a
well-known event, not a random sample or a claim of model-training novelty.

The [original OPERA edition](https://arxiv.org/abs/1109.4897v1), submitted September 22,
2011, reports an anomalous timing result. The [Cohen/Glashow edition](https://arxiv.org/abs/1109.6562v1),
submitted September 29, 2011, uses the parameter corresponding to that result in a
conditional numerical calculation (PDF p. 3, process (c), about 140 MeV). It challenges
the superluminal interpretation. The paper qualifies because the old parameter actually
enters the calculation, not because the authors endorsed the measurement. The threshold
is a conditional theoretical estimate, not an observed experimental threshold.

The [CERN chronology](https://home.cern/opera-experiment-reports-anomaly-in-flight-time-of-neutrinos-from-cern-to-gran-sasso/)
distinguishes a February 23, 2012 report of possible timing effects from the June 8,
2012 announcement of timing results consistent with light speed. The designated
[replacement OPERA edition](https://arxiv.org/abs/1109.4897v4) was submitted July 12,
2012 and expressly replaces earlier versions. The assessment cutoff is the end of
July 12 UTC. For arXiv records this fixture uses the version's submission timestamp,
not a verified minute of public announcement or receipt by a reader. The November
check, March ICARUS report, and arXiv v2/v3 are not additional
scored events. These pins describe a closed source set; July is not the first time the
original result was questioned, and today's composite CERN page is not a February snapshot.

## Four units, one chain

Freeze all quantitative assertions in the first complete process-(c) threshold paragraph
on PDF p. 3: the general threshold expression, the electron-speed precision statement,
the reduced threshold expression, and the numerical application with its condition.
The earlier parameter conversion sets the input. The introductory interaction description,
symbol definitions and qualitative concluding sentence are not separate quantitative
targets. Equations in the following paragraph and later terminal-energy calculations are
outside the contiguous passage. The four units are not four independent replications.

## Blinding and scoring

The local preflight froze 16 requests (four units by four conditions). Each uses the
same 11 visible cards and unchanged typed decision questions. A fresh-process replay
compared an actual KVCS projection with an independently traversed version table and
adjacency list: all 16 serialized requests matched byte for byte. The manifest SHA-256
is `246170211b35fbbb13e7ecc8b7b95670860beaae1ee98a890dd12dfd1d740c2b`.
This is an input-parity result, not a model score. None of these 16 requests were sent.

Each reader gets the same three files (instructions, neutral boundaries and blank sheet)
and access to the same four pinned primary sources. The source material and analyst
annotations remain local. Keep dependency edges, answer fields, past case predictions and
coordinator reasoning outside the reviewer packets. Analyst inspection for case selection
and edge preparation is not independent human adjudication.

For the optional human-reference track, freeze both original returns and measure agreement
before adjudication. Separately report
(1) label matches against frozen human judgments, (2) whether referenced cards resolve,
and (3) whether the evidence supports the answer. For (3), have a reviewer who is blind to
the arm judge the cited material, or freeze independently annotated acceptable support
sets. Human class labels alone cannot supply that metric. Until support is annotated,
report it as unmeasured. Do not treat missing human labels as `insufficient_evidence`.

Keep four-arm inference gated on frozen labels and, for hosted use, source-transfer
clearance. The original human-reference track is separate from LLM-reference evaluation;
use the linked pilot's policy for the latter and label results accordingly. No change to
the existing synthetic runner's input allowlist is required.

## Eligibility for a four-arm comparison

Freeze a reference for all four units before running a full-case comparison. Record
which rows come from supported agreement and which, if any, come from a separately
calibrated adjudicator. A missing reference is not an `insufficient_evidence` label.
Report reference coverage even if it is zero; do not score only the rows on which the
annotators happened to agree and report that number as a full-case result.

Before dispatch, verify that each label answers both the annotation question and the
frozen typed question. The annotation asks whether there is a specific reason to
recheck the claim in its original role; the typed question asks whether the current
entry relies on the corrected premise. In particular, rechecking an empirical
application need not invalidate a conditional expression. Map `not_flagged` to
`unaffected` and `uncertain` to `insufficient_evidence` only when the cited evidence
and rationale satisfy the destination definitions. Never use a label-only conversion
to resolve a discrepancy between the questions.

The eight annotation cards and the 11 prediction cards use different IDs and grouping.
This locator crosswalk identifies corresponding material, not equivalent text or
accepted support sets:

| Annotation card | Prediction card IDs  | Corresponding material                      |
| --------------- | -------------------- | ------------------------------------------- |
| `H01`           | `e68b793`            | Original timing result                      |
| `H02`           | `e35c0f8`, `eb38a09` | Parameter definition, numerical attribution |
| `H03`           | `ed89c15`            | General threshold expression                |
| `H04`           | `e201d6a`            | Electron-speed approximation                |
| `H05`           | `e74fd20`            | Reduced symbolic expression                 |
| `H06`           | `e4b2a90`            | Conditional numerical application           |
| `H07`           | `e9d051f`, `e03f17b` | February warning, June update               |
| `H08`           | `ec5a9de`            | Replacement timing result                   |
| None            | `eaa763b`            | Bibliography entries for references 6 and 7 |

Check which part of a grouped card supports the decision. For example, a citation to
`H07` does not specify which notice was used. The bibliography identifies references
but does not establish their findings independently of the downstream paper's
attribution. Keep this coordinator crosswalk out of prediction inputs.

Use a predictor that did not generate or adjudicate the reference. The frozen table
and KVCS inputs are byte-identical per arm, so a four-arm result tests access to
structured context, not a KVCS-specific effect against that matched control. Report
label agreement and semantic evidence support separately; successful input parity or
card-ID resolution is not an evidence-support score.

A complete run has four assigned predictions per arm. Count a missing or invalid
prediction as no label match and report it separately from a substantive disagreement.
Report which individual units change from right to wrong or wrong to right from text
alone to full context. Report supported-and-matching answers only after a separate
blinded evidence assessment. These are descriptive paired results for one chain, not
sixteen independent observations or an estimate of out-of-sample accuracy.
