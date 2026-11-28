# Reproduce the pinned local GPU benchmark

Use a separate Python 3.12 environment. Leave the runtime CivicTrace database,
store and model registry alone. The measured profile is in
evals/local_models/qwen3-0.6b.json; package constraints describe the observed
isolated Windows CUDA 13.0 runtime. These are version constraints, not a complete
wheel-hash lock or a production dependency approval.

Install the core constraints into the new environment, then the recorded CUDA
Torch wheel from its official index, then the model runtime with constraints:

```powershell
python -m venv "<new-model-environment>"
& "<model-python>" -m pip install -r evals/local_models/core-constraints.txt
& "<model-python>" -m pip install torch==2.14.1+cu130 --index-url https://download.pytorch.org/whl/cu130
& "<model-python>" -m pip install -c evals/local_models/runtime-constraints.txt sentence-transformers==6.2.0 transformers==5.22.2 huggingface-hub==2.4.0 safetensors==0.8.0
& "<model-python>" -m pip check
```

The official CUDA wheel and a compatible local GPU/driver must actually work. The
benchmark refuses missing CUDA 13.0/GPU and version mismatches, without substituting
CPU or another model. No GPU driver, system service or runtime installation is
performed by the benchmark command itself.

Download public assets in a separate preparation process, using an explicit owned
HF hub cache outside the project and token=False. From the repository root, adapt
the cache path in this Python snippet, then run it with the isolated interpreter:

```python
import json
from pathlib import Path
from huggingface_hub import snapshot_download

profile = json.loads(Path("evals/local_models/qwen3-0.6b.json").read_text(encoding="utf-8"))
for model in profile["models"].values():
    snapshot_download(
        repo_id=model["model"],
        revision=model["revision"],
        token=False,
        cache_dir="<owned-hf-hub-cache>",
        allow_patterns=[item["file"] for item in model["files"]],
    )
```

The manifest includes the reranker's chat_template.jinja as well as safetensors,
tokenizer/config files and upstream README. Do not omit the template or replace it
with a generic one. Inference verifies all recorded file hashes/sizes, rejects
unrecorded snapshot files, sets offline/telemetry flags and removes ambient model,
token, database and Redis selection. Downloads are never performed during a
benchmark. The models are public; no account token is needed for this profile.

Run each variant in a fresh process and fresh report directory outside the repo
and model cache, preferably without concurrent GPU/CPU tests when comparing timing:

```powershell
& "<model-python>" -B scripts/local_model_benchmark.py --cache-dir "<owned-hf-hub-cache>" --report-dir "<new-baseline-reports>" --variant baseline --unsafe-synthetic-fixtures
& "<model-python>" -B scripts/local_model_benchmark.py --cache-dir "<owned-hf-hub-cache>" --report-dir "<new-embedding-reports>" --variant embedding --unsafe-synthetic-fixtures
& "<model-python>" -B scripts/local_model_benchmark.py --cache-dir "<owned-hf-hub-cache>" --report-dir "<new-combined-reports>" --variant both --unsafe-synthetic-fixtures
```

The flag acknowledges unconfined processing of the frozen synthetic dev fixtures.
The harness uses an in-memory database, temporary store and test/fake identity.
There is no held-out/test or release option. The Python socket guard is not an OS
containment guarantee and cannot replace deferred Linux acceptance.

Inspect runtime.json and all nine task reports, not only command exit zero or the
ordinary dev gate. A configured model must be available/real with the exact pin,
have nonempty finite metrics without arm errors, and apply every rerank query.
The script never promotes a model. Compare the measured baseline and candidate
using evals/gates.py's existing promotion policy; keep missing release evidence
explicit. Preserve labels, thresholds and the one-run release ledger. Current
models fail the recall-gain/confidence requirements and remain unpromoted.
