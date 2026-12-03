# Baselines

Each baseline is a small adapter with a recorded configuration.

| Baseline       | What it tests                                  | Status  |
| -------------- | ---------------------------------------------- | ------- |
| `long-context` | full material in one prompt, no retrieval      | planned |
| `rag`          | chunk retrieval plus generation                | planned |
| `graphrag`     | entity/relation graph plus community summaries | planned |
| `kvcs`         | commit-DAG projection plus bounded tools       | planned |

Rules:

- Record model ID, prompt version, temperature, and commit hash for every run.
- Report rejected or abstained answers separately; do not fold them into accuracy.
- A baseline may not see material beyond the task horizon.
