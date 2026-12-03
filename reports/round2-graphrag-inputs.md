# Round 2 GraphRAG input export

This offline exporter prepares the passage-QA corpus for the [official run recipe](round2-graphrag.md). It uses only the Python standard library. Run it from the benchmark worktree. `MSGR_WORK` must be an absolute, private scratch directory outside the repository. The exporter refuses to overwrite a previous export.

```bash
export MSGR_WORK="$(mktemp -d)"
python - "$MSGR_WORK/snapshots" <<'PY'
import hashlib
import json
import re
import sys
from pathlib import Path

fixture = Path('fixtures/synthetic/round2-rag')
dest = Path(sys.argv[1]).resolve()
if dest.is_relative_to(Path.cwd().resolve()):
    raise SystemExit('Choose an output directory outside the repository')

def digest(data):
    return hashlib.sha256(data).hexdigest()

corpus_bytes = (fixture / 'corpus.json').read_bytes()
questions_bytes = (fixture / 'questions.json').read_bytes()
rows = json.loads(corpus_bytes)
questions = json.loads(questions_bytes)
ids = set()
for row in rows:
    key, ordinal, text = row['id'], row['ordinal'], row['text']
    if not isinstance(key, str) or not re.fullmatch(r'[a-z0-9]+', key) or key in ids:
        raise ValueError('Duplicate or unsafe source ID')
    if type(ordinal) is not int or ordinal < 1 or not isinstance(text, str) or not text.strip():
        raise ValueError('Invalid source ordinal or text')
    ids.add(key)
if not rows or not questions or any(len(q) != 3 or type(q[1]) is not int or q[1] < 1 for q in questions):
    raise ValueError('Expected sources and questions with positive integer horizons')

dest.mkdir(mode=0o700, exist_ok=False)
for horizon in [None, *sorted({q[1] for q in questions})]:
    arm = 'raw' if horizon is None else f'as-of-{horizon}'
    root = dest / arm
    inputs = root / 'input'
    inputs.mkdir(parents=True)
    documents = []
    for row in sorted(rows, key=lambda item: item['id']):
        if horizon is not None and row['ordinal'] > horizon:
            continue
        filename = row['id'] + '.txt'
        content = row['text'].encode('utf-8')
        (inputs / filename).write_bytes(content)
        documents.append({'file': filename, 'source_id': row['id'],
                          'source_ordinal': row['ordinal'], 'sha256': digest(content)})
    if not documents:
        raise ValueError(f'No eligible documents at {arm}')
    manifest = {'format_version': 1, 'fixture': fixture.as_posix(), 'snapshot': arm,
                'inclusive_horizon': horizon, 'corpus_sha256': digest(corpus_bytes),
                'questions_sha256': digest(questions_bytes), 'documents': documents}
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(arm, len(documents))
PY
```

The raw snapshot includes every source, deliberately allowing future evidence for earlier questions. An `as-of-N` snapshot includes **all** passages with `ordinal <= N`; a correction and its predecessor can both be present. This tests temporal visibility, not an oracle that also removes stale claims. The fixture has immutable passage IDs and reveal ordinals; the corpus hash pins the fixture version. Each manifest binds an opaque filename to the source ID, ordinal and exact UTF-8 text hash. No text, filenames or manifest fields are derived from gold or graph annotations. Question text and manifests are never placed in `input/`.

## Verified export

The offline export ran on December 1, 2026, for the 35-source, 30-question fixture. Corpus SHA-256: `6bae91c8807c30a06d45cea09d43c4a945c19d153b12e52ffbed47e77c5a7b40`; questions SHA-256: `6d4c10fd84e4294e8f33d761bff9818b54d00e0b9fa14bf67814e24940137a63`.

| Snapshot       | Raw | As of 1 | As of 2 | As of 3 | As of 4 | As of 6 |
| -------------- | --: | ------: | ------: | ------: | ------: | ------: |
| Input passages |  35 |       7 |      14 |      20 |      25 |      35 |

A separate check verified the exact member set of each snapshot, both fixture hashes, and all 136 exported files against their original passage bytes and manifest hashes. The last horizon has the same input set as raw. These are input counts, not GraphRAG indexing or query results.
