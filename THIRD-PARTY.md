# Optional local inference runtimes

The correction benchmark defaults to BM25 and does not require an embedding model.
Embedding and decision-model runs use separately provisioned software and weights,
not bundled dependencies. The decision pilot supplies only text to its local model.

| Component                                                                          | License    | Purpose                            |
| ---------------------------------------------------------------------------------- | ---------- | ---------------------------------- |
| [llama.cpp](https://github.com/ggml-org/llama.cpp)                                 | MIT        | Local embedding and chat runtimes  |
| [Qwen3-Embedding-0.6B-GGUF](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF) | Apache-2.0 | Model used in the correction pilot |
| [Qwen3-VL-2B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF) | Apache-2.0 | Local correction-review decisions  |
