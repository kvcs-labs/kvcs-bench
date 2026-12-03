# kvcs-bench agent guide

## Scope

- This repository is the public benchmark for evolving-knowledge tasks.
- It must not depend on downstream product code. A KVCS baseline may depend on `kvcs` at a
  pinned commit.
- Workspace rules in `../AGENTS.md` apply.

## Non-negotiables

1. Every task has a machine-readable gold answer and a declared horizon.
2. Every fixture is synthetic, public domain, or explicitly licensed.
3. No book text, paper PDFs, user data, or credentials.
4. A baseline that cannot run must fail loudly, not be skipped silently.
5. Report per-category results, not only an aggregate. One catastrophic leak is not
   redeemed by a high average.
6. English only for code, comments, and documentation.

## Gates

```sh
just check
```

## Review checklist

1. Does the task actually require knowledge-state reasoning, or is it plain retrieval?
2. Is the gold answer verifiable from the fixture?
3. Is the horizon unambiguous?
4. Could the fixture leak the answer through metadata?
5. Is the baseline configuration recorded?
