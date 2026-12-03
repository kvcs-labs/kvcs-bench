# Independent review sheet: Mohr and Taylor, Appendix C

**DEVELOPMENT example.** At the July 30, 2002 journal erratum, did the correction give a reader reason to recheck the result printed in each of Mohr and Taylor's equations (C25), (C26), and (C27)? Judge each equation separately, as it stood in the pinned 2000 edition. A reason to recheck a result is not a finding that it is false.

## What to read

Use only the four editions in [case.json](case.json). In date order: S1 is the 1997 Hayakawa and Kinoshita preprint v3; S2 is the 2000 Mohr and Taylor journal edition; S3 is the 2001 Hayakawa and Kinoshita preprint v1; S4 is the 2002 journal erratum. The manifest gives page and equation anchors for each edition. Do not use information later than S4.

All three units are on printed page 479 (PDF page 129) of S2. Each row covers the result in its numbered display, not the paragraph or Appendix C as a whole. Use adjoining prose to interpret the result. Do not carry one equation's decision over to another.

## What to return

Choose exactly one label for each row:

| Label          | Decision rule                                                                                               |
| -------------- | ----------------------------------------------------------------------------------------------------------- |
| `needs_review` | The correction gives a specific reason to recheck this result. Explain what warrants rechecking.            |
| `not_flagged`  | The pinned sources support leaving this result unflagged for this correction. Explain why.                  |
| `uncertain`    | The pinned sources or the unit boundary do not resolve the question. Identify what is missing or ambiguous. |

Work independently. Do not consult another reviewer, a model, a screening report, benchmark outputs or case-specific decisions. Tell the coordinator privately if you have seen such decisions or received a different edition. There is no quota for any label.

Complete your own copy of [sheet.csv](sheet.csv). Leave `chain_id` and `unit_id` unchanged. Fill `label`, `rationale` (your reasoning in your own words), and `source_locators` (source ID, page and equation for the unit and the evidence you used, separated by semicolons). For `uncertain`, cite the locations you checked. Do not paste passages, figures or equation text. Return your sheet privately to the coordinator.
