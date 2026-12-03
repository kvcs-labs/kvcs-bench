# Independent review sheet: Planck and RELIKE v1

**DEVELOPMENT example.** This is a blank exercise for one reviewer. It is not a held-out case or a human-completed corpus.

## Question and reading order

At the date of the corrigendum, does its change to Planck Eq. (87b) give a reader a reason to recheck the particular RELIKE claim in each row? A request to recheck a claim is not a verdict that the claim is false. Judge each unit on its own.

Read the three versions identified in [the case manifest](case.json). In publication order they are: S1, the 2020 Planck article; S2, the April 28, 2021 RELIKE preprint **v1**; and S3, the August 6, 2021 corrigendum. The question is retrospective: read S2 as originally written, then assess it using S3. The change in scope is S1 Eq. (87b) to S3 Eq. (2). The neighboring pair, S1 Eq. (87a) and S3 Eq. (1), is context only. Do not substitute a later preprint, the RELIKE journal version, a revised rendering of the original equations, or a secondary source.

## What to mark

The manifest identifies six units in S2, in reading order. Each `boundary` names the smallest assertion to judge. Nearby sentences, equations and citations may inform your reading; they do not acquire that row's label. The two rows in Section IV.2 deliberately have different boundaries. If a boundary cannot be located in your pinned copy, record which locator failed; do not choose a nearby claim in its place.

Use exactly one label per row:

| Label          | Decision rule                                                                                                                                                                     |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `needs_review` | The correction gives a specific reason to recheck the bounded assertion. Identify what part of its reasoning, value or interpretation could change.                               |
| `not_flagged`  | The pinned sources support leaving this assertion unflagged for this particular correction. Explain why it stands as written for this purpose. This is not a general endorsement. |
| `uncertain`    | The pinned sources or the unit boundary do not resolve the question. Identify the missing evidence or ambiguity.                                                                  |

Shared subject matter or a citation alone does not settle the decision. Do not assume that every equation in a paper has the same status. There is no quota for any label.

## Returning the sheet

Work alone with the supplied versions. Do not consult another reviewer, a model, a benchmark fixture, a report, or a solution key. Let the coordinator know privately if you have seen case-specific decisions before or discover a wrong source version.

Complete your own copy of [sheet.csv](sheet.csv). Keep `chain_id` and `unit_id` unchanged. For every unit, fill in `label`, `rationale` (a short explanation in your own words), and `source_locators` (source IDs plus section, paragraph, equation or bullet as applicable). Identify the downstream claim and the upstream reference(s) you relied on. For `uncertain`, cite the locations you checked. Use semicolons between locators in one cell. Do not paste source passages or figures. Return the CSV privately to the coordinator without discussing it with the other reviewer.
