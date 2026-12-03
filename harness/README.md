# Harness

The harness loads tasks, runs a baseline adapter, and emits a per-category report.

Planned interface:

```python
class Baseline(Protocol):
    name: str
    def build(self, corpus: Corpus, workdir: Path) -> None: ...
    def answer(self, query: Query, horizon: Horizon) -> Answer: ...
```

The harness owns:

- task loading and schema validation;
- horizon enforcement checks;
- metric computation;
- reproducible run metadata (model, prompt version, commit, seed);
- per-category and aggregate reporting.

The harness does not own model routing or prompt design. A baseline advertises those in
its run metadata.
