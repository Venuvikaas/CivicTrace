# Verified deterministic development evaluation

Run from the repository's Python environment. Reports should go to a new disposable
directory, preserving the committed baseline and locked release ledger.

```powershell
python -B evals/runner.py --dataset canonical@v1 --split dev --mode ci `
  --unsafe-synthetic-fixtures --report-dir "<new-disposable-report-directory>"
```

The explicit flag is an unconfined synthetic compatibility profile, not OS evidence.
Only this frozen corpus is pinned. Without the flag, strict processing requires
the configured Linux appliance and otherwise fails closed. No default runtime
database/store or production identity provider is used: the harness creates an
in-memory database, temporary filesystem store and test/fake users. Process
configuration is restored afterward.

Inspect the actual gate verdict, dataset hash, git SHA, requested/effective OCR,
processing isolation and per-task reports. Computation success means public durable
input/control proofs, complete exact typed outputs and actual replay digest equality.
The rate representation INR 2500 versus INR 2500.00 is accepted only after the domain
parser proves equal amount and currency; the confirmed target text is used without
changing gold labels. A malformed/mismatched handle/value or refused proof fails.

The adversarial report executes a positive control and a cross-case negative HTTP
request. A missing observation fails the existing gate rather than reporting zero.
Fault-injection tests ensure an accepted foreign target and a replay mismatch
cannot produce successful metrics. Independent security review is still required.

An unconfigured semantic provider is explicitly skipped. A successful deterministic
baseline does not show real embedding/reranker quality, model promotion, production
load or Linux containment. Real local adapters must use exact model revisions and
offline assets; fake providers remain is_real_model=false. Compare candidates on
the dev split first and preserve the existing promotion floors and authorization
requirements. The unsafe fixture flag cannot execute the held-out test split,
even with mode=release; it refuses before claiming the release ledger.

No test split was executed by this checkpoint. Keep the official release/test
workflow and one-run ledger intact. See ../evaluation-integrity-verification.md
for actual local results and the remaining real-model/runtime stage.
