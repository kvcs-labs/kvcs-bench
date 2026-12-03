# Round 2 comparison protocol

This is a local development benchmark, not the H01 holdout. Report each experiment in
its own units. A factual QA query, a theme in a global summary, a fault injection and a
timed store operation are different observations and must not be averaged together.

- Passage QA: compare the same answer generator with and without a horizon-aware
  projection, and with and without graph-based retrieval. Record extraction assumptions,
  retrieved card IDs, citations, validity and temporal leaks. Compare an equally informed
  version table/graph as well as a weaker unfiltered baseline. Log identical requests
  reused across arms separately from actual generation calls. Freeze gold before inference.
- Global synthesis: compare evidence selection under an equal context budget. Distinguish
  coverage of reference themes from the accuracy and support of generated conclusions.
- Update/query costs: measure durable stores on identical changes and queries. Report
  semantic parity, timing boundaries, repetitions, initialization, and storage. Local
  timings collected on shared hardware are not a concurrency or enterprise-scale test.
- Edge sensitivity: on the existing Figure 5C and Planck/RELIKE fixtures, use the complete
  disclosed downstream pool. Starting from the supplied clean graph, remove each disclosed
  edge separately, and separately add a direct root edge to each currently unaffected,
  eligible downstream claim not already reachable. Also cross each deletion with each
  such addition. Keep gold, horizon, and nodes fixed. Compare graph-only TMS with a plain
  adjacency traversal for every perturbation; do not blend in the lexical decision rule.
  Include edits to irrelevant edges so the denominator is explicit. This is a constructed
  stress test, not an estimate of how often an extractor would make these mistakes.
- Only an executed official Microsoft GraphRAG release counts as that implementation.
  Report a missing runtime as unavailable and name any graph-inspired proxy separately.

No real-paper hosted inference, paid calls, package installation, or changes to H01 are
required. Record enough detail to replay experiments; never count a dry run as a score.
