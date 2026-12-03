# Planck corrigendum and RELIKE v1 fixture

## Frozen source chain

| Ordinal | Source                                                                                            | Anchor                                                                                                                    |
| ------- | ------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| 1       | [Planck Collaboration, A&A 641, A6 (2020)](https://doi.org/10.1051/0004-6361/201833910)           | Section 7.8, Eq. (87a) and (87b): lowE FlexKnot bounds 0.006 (flat early optical-depth prior) and 0.007 (flat knot prior) |
| 2       | [Heinrich and Hu, RELIKE, arXiv:2104.13998v1, 28 April 2021](https://arxiv.org/html/2104.13998v1) | Abstract, Sections I, IV.2, V.2, VI                                                                                       |
| 3       | [A&A corrigendum, 6 August 2021](https://doi.org/10.1051/0004-6361/201833910e)                    | Eqs. (1) and (2) replace Eqs. (87a) and (87b): 0.018 and 0.023 at the 95th percentile, respectively                       |

The ordinals are the order of the three pinned publications in this case, not a
complete publication chronology. The associated [journal article](https://doi.org/10.1103/PhysRevD.104.063505)
is not the pinned downstream version. The fixture uses original paraphrases, identifiers,
and reported numerical facts, not publisher prose or transcribed paper bodies. Ledger
spans identify these cards, not character offsets in the papers.

## Review units for Eq. (87b)

| Card                         | Anchor in RELIKE v1                                                 | Proposed label                  | Reason                                                                                                                                                                       |
| ---------------------------- | ------------------------------------------------------------------- | ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `relike-abstract-comparison` | Abstract, sentence comparing high-redshift limits                   | Needs review                    | The approximate threefold comparison refers to the old FlexKnot bound; the introduction and conclusion identify 0.007. This abstract sentence does not print the old number. |
| `relike-intro-comparison`    | Section I, paragraph reporting the cumulative optical-depth bound   | Needs review                    | Explicitly compares to the old 0.007.                                                                                                                                        |
| `relike-iv2-exclusion`       | Section IV.2, paragraph following Eq. (17)                          | Needs review                    | The historical model-exclusion comparison uses the old 0.007. The label does not resolve whether particular models are excluded by a new analysis.                           |
| `relike-iv2-own-likelihood`  | Section IV.2, Eq. (17)                                              | Not flagged for this correction | RELIKE's separate likelihood estimates do not use the published 0.007 as a numerical premise.                                                                                |
| `relike-v2-own-pca`          | Section V.2, Eq. (22)                                               | Not flagged for this correction | RELIKE's own PCA bound is computed separately, although both papers use Planck data.                                                                                         |
| `relike-vi-comparison`       | Section VI, bullet comparing the high-redshift result with FlexKnot | Needs review                    | Restates the old 0.007 and the approximate ratio.                                                                                                                            |

The review unit is a claim inside a passage, not the entire passage or paper. Review
means re-checking what relied on the old result, not retracting RELIKE or replacing its
independent numbers with Planck's. Eq. (87a) is a separately corrected neighboring
result under a different prior, not the comparison premise for this task.

The source chain is authentic. Cards and edges are research annotations. Clean edges
record direct reliance on Eq. (87b); repeated comparisons within the same preprint do
not count as independent studies. The missing-edge variant hides the abstract's
implicit dependency, and the noisy-edge variant falsely attaches the independently
computed PCA result. These interventions are synthetic. Labels are developmental;
they are not independently adjudicated by human domain experts.

## Secondary source check

A separate read-only agent checked the primary sources without seeing the initial
annotations. It agreed on the four comparisons and the two separate calculations.
The explanation of the prior in Section IV.2 may also merit review; it is out of scope
as a separate scored claim. The corrigendum itself describes the corrected limits as
similar to RELIKE's PCA result, rather than supporting the original threefold comparison.
This check is not human or domain-expert adjudication.
