# Structured summary fact gate

The new public holdout was labeled independently of the prototype and frozen
before inference. Its [public source inventory](../../evals/local_models/public-records-holdout-sources-v4.json)
pins nine PDFs from eight previously unused projects. It contains 24 cases,
57 atomic facts, 46 critical facts and three explicit blank selections. The
private case file is pinned by the evaluator. It contains exact native PDF
regions, visual transcriptions and isolated blank probes.

## Scoring rules

- Credit a fact only in a validation-passing answer that cites the designated
  source. Check quantities, units, dates, party, polarity, status and conditions.
  Equivalent wording earns credit when it preserves those elements.
- Record the original exact-pattern score separately. The independent source
  reviewer can adjust semantic credit in either direction. Review every
  rendered statement for support and material relevance.
- The acceptance thresholds are at least 52/57 facts, 46/46 critical facts,
  3/3 blank abstentions, all answerable cases with valid citations, zero
  unsupported statements, and the existing 15-second warm latency limit.
- Compare both the application baseline and a no-model control that selects all
  available spans under the same renderer, capacity limit and wording guard.
  Report selection size and whether the model adds value beyond copying.
