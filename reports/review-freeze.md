# Freeze independent human returns

Use the [v1 coordinator guide](../harness/human-review/README.md) for blinding,
source verification and recruitment. Run once per chain from the repository
root: `packet` for Planck/RELIKE, `muon-packet` for Mohr/Taylor, or `holdout-01`
for H01-S2-P3. The first two use the original v1 kit; H01 uses its own manifest.
No human responses, adjudications or gold are supplied by this workflow.

Before distribution, keep a private `sources.json` mapping **every** packet
source ID to `{"path": "staged-filename", "sha256": "64 lowercase hex digits"}`.
Use hashes recorded for the exact versions distributed, not hashes generated
from unverified files at receipt. Relative paths resolve beside the JSON.
The CLI hashes the staged files offline and checks the recorded values and any
source hashes pinned by the kit. For Planck/RELIKE the coordinator must verify
the editions at preparation: the kit does not pin PDF bytes.

Set `P` to the existing access-controlled private directory, outside any Git
repository. Record the separate receipt times there. Set `PACKET` to the packet
name, and confirm both files came from independent human readers. From the
repository root, run:

```sh
umask 077
PYTHONPATH=src python3.14 -m kvcs_bench.review_freeze receive "$PACKET" \
  "$P/sources.json" "$P/return-A.csv" "$P/return-B.csv" "$P/locked" --independent
```

For **H01-S2-P3**, use this command from the worktree root once the two independent
human returns are present. `P` is the private coordinator directory for this round.
The staged `sources/inputs.json` uses paths relative to itself. The
[H01 manifest](../harness/holdout-01/freeze-v1.sha256) fixes the original blank
packet, ledger header and byte hashes of all four editions, including the cached
CERN HTML (`S3`). Its SHA-256 is
`1d9e3f5fbb966af40b8a1a3321e5a1796c155b6c4941cb70d7c9e44a21ad3d86`.
Receive records that digest; export requires the same digest for `holdout-01`.

```sh
umask 077
H01=../../../references/holdout-01
P="$H01/coordinator"
PYTHONPATH=src python3.14 -m kvcs_bench.review_freeze receive holdout-01 \
  "$H01/sources/inputs.json" "$P/return-A.csv" "$P/return-B.csv" "$P/locked" --independent
```

Keep the printed `receipt_sha256` independently in the private run log. The
new owner-only directory contains the exact read-only originals, private
receipt, pre-adjudication `agreement.json` and `ledger-template.csv`. A and B
must cover the frozen assignment exactly, with a packet label, rationale and
locators on every row. Use `S2: p. 9; S1: Eq. (1)` style locators. The CLI
rejects the same file or byte-identical copies; software cannot establish
authorship or whether the cited location supports a judgment. Invalid receipt
does not change the returns; archive them privately and handle revisions under
the coordinator protocol. Never edit a locked file.

Create a **new** private working ledger from `ledger-template.csv`. Agreement
rows are complete. For each `pending` row obtain a third human decision. Fill
`route=adjudicated`, `final_label` in packet vocabulary, `rationale`,
`source_locators`, `adjudicator_code` and `decision_utc` (ISO 8601 UTC, e.g.
`2026-01-05T16:00:00Z`). Keep original hashes and labels verbatim. Set
`RECEIPT_SHA256` to the digest recorded at receipt, then run:

```sh
PYTHONPATH=src python3.14 -m kvcs_bench.review_freeze export "$P/locked" \
  "$RECEIPT_SHA256" "$P/working-ledger.csv" "$P/release"
```

Both destinations must be new; validation failures do not replace prior
outputs. The export archives the exact completed ledger and its hash privately.
Only `gold.csv` is sanitized: `chain_id,unit_id,label`, in frozen unit order.
`not_flagged` becomes `unaffected`, `uncertain` becomes `insufficient_evidence`,
and `needs_review` stays `needs_review`. `export.json` links the horizon, gold
and ledger hashes to the original receipt. Never publish the release directory
as a whole. Use a separate private directory and receipt for the other chain.
