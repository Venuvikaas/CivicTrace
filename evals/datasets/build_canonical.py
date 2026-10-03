"""Golden dataset builder: canonical@v1 (EXECUTION.md §9.1, audit F-01).

Generates evals/datasets/canonical/v1/ deterministically from labels
authored as constants in this script plus document bytes imported from
scripts/canonical_fixtures.py.

Determinism contract: no wall-clock, no UUIDs, no dict-order dependence.
JSONL rows are json.dumps(sort_keys=True) one object per line; splits.json
is indent-2 sorted-keys JSON; dataset.yaml is yaml.safe_dump(sort_keys=True).
Every run on any machine produces byte-identical files; `--check` verifies.

How to add labels: edit the CONTENT/QUERIES constants below, bump the
dataset version (new directory), regenerate. Never hand-edit generated jsonl.

License of generated data: synthetic — no rights reserved, legally reusable;
no real persons/projects.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import canonical_fixtures as fixtures  # noqa: E402
import yaml  # type: ignore[import-untyped]  # noqa: E402

DATASET_NAME = "canonical"
DATASET_VERSION = "v1"
DATASET_DIR = HERE / DATASET_NAME / DATASET_VERSION
# Repo HEAD at first generation, frozen so splits.json stays byte-stable.
GIT_SHA = "33a5dd0e7a3d350a46e9f0554778bd8718bd3bc7"
CREATED_DATE = "2026-09-26"
LABELED_AT = "2026-09-26T00:00:00Z"
ANNOTATOR = "gold-annotator-a"
GUIDELINE = "canonical-labeling-v1"

# ---------------------------------------------------------------------------
# Ground-truth extracted content (verified against fixture bytes at build).
# Ordinal = position in deterministic order: regions by (reading_order, id),
# cells by (row, col, id). Matches the ticket's verified ingest probe.
# ---------------------------------------------------------------------------
CONTENT: dict[str, dict[str, list[str]]] = {
    "01_original_contract": {
        "regions": [
            "Contract CT-DEMO-001 original BOQ effective 2024-01-01",
            "Milestone M-04 Drainage channel lining LI-042",
        ],
        "cells": ["LI-042", "1000 m", "INR 2500"],
        "image_regions": [],
    },
    "02_amendment_2": {
        "regions": [
            "Amendment A2 to CT-DEMO-001 effective 2024-06-01",
            "Replaces LI-042 schedule quantity retaining unit and rate",
        ],
        "cells": ["LI-042", "1200 m", "INR 2500", "LI-099", "10 m", "INR 100"],
        "image_regions": [],
    },
    "03_invoice_07_scan": {
        # Rotated scan: no native text spans; one empty low-confidence region.
        "regions": [""],
        "cells": ["LI-042", "1260 m", "INR 3150000"],
        "image_regions": [],
    },
    "04_measurement_record": {
        "regions": ["Measurement Book MB-11 project CT-DEMO-001 milestone M-04"],
        "cells": ["LI-042", "1210 m", "measured"],
        "image_regions": [],
    },
    "05_site_photo": {
        # PNG: native empty region (conf 0.0) + OCR empty region (conf 0.25).
        "regions": ["", ""],
        "cells": [],
        "image_regions": [""],
    },
}

DOC_ALIASES = tuple(CONTENT)

# group_key = source_lineage: the amendment is a derivative of its contract
# and must never split from it. train is null (single-family fixture).
GROUPS: dict[str, dict[str, Any]] = {
    "contract_lineage": {
        "split": "dev",
        "docs": ["01_original_contract", "02_amendment_2"],
    },
    "invoice_scan": {"split": "test", "docs": ["03_invoice_07_scan"]},
    "measurement": {"split": "test", "docs": ["04_measurement_record"]},
    "site_photo": {"split": "dev", "docs": ["05_site_photo"]},
}

DOC_TO_GROUP = {doc: g for g, spec in GROUPS.items() for doc in spec["docs"]}

# ---------------------------------------------------------------------------
# Authored queries. allowed_routes documents what parse_query emits for the
# query text (verified empirically with the retrieval probe); required_route
# is the arm the label must be retrieved in. slices keys are always all
# seven; false (never null) marks a non-applicable boolean slice.
# Grades: 2 = authoritative target, 1 = supporting, 0 = judged non-relevant.
# ---------------------------------------------------------------------------
Query = dict[str, Any]

QUERIES: list[Query] = [
    {
        "id": "q-exact-li042",
        "text": "LI-042",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 10,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": True,
        "numtab": False,
        "labels": [
            ("02_amendment_2#cell:0", 2, "amended LI-042 row identifier"),
            ("01_original_contract#cell:0", 1, "original LI-042 row identifier"),
        ],
    },
    {
        "id": "q-exact-li042-quoted",
        "text": '"LI-042"',
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 10,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": "quoted",
        "ident": True,
        "numtab": False,
        "labels": [
            ("02_amendment_2#cell:0", 2, "amended LI-042 row identifier"),
            ("01_original_contract#cell:0", 1, "original LI-042 row identifier"),
        ],
    },
    {
        "id": "q-exact-li042-underscore",
        "text": "li_042",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 10,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": "underscore_variant",
        "ident": True,
        "numtab": False,
        "labels": [
            ("02_amendment_2#cell:0", 2, "amended LI-042 row identifier"),
            ("01_original_contract#cell:0", 1, "original LI-042 row identifier"),
        ],
    },
    {
        "id": "q-exact-li042-flat",
        "text": "LI042",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 10,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": "flat_variant",
        "ident": True,
        "numtab": False,
        "labels": [
            ("02_amendment_2#cell:0", 2, "amended LI-042 row identifier"),
            ("01_original_contract#cell:0", 1, "original LI-042 row identifier"),
        ],
    },
    {
        "id": "q-exact-li042-lower",
        "text": "li-042",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 10,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": "case_variant",
        "ident": True,
        "numtab": False,
        "labels": [
            ("02_amendment_2#cell:0", 2, "amended LI-042 row identifier"),
            ("01_original_contract#cell:0", 1, "original LI-042 row identifier"),
        ],
    },
    {
        "id": "q-exact-ctdemo",
        "text": "CT-DEMO-001",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "identity",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": True,
        "numtab": False,
        "labels": [
            ("01_original_contract#region:0", 2, "contract identifier in original BOQ"),
            ("02_amendment_2#region:0", 1, "contract identifier referenced by amendment"),
        ],
    },
    {
        "id": "q-exact-a2",
        "text": "A2",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": True,
        "numtab": False,
        "labels": [("02_amendment_2#region:0", 2, "amendment A2 identifier")],
    },
    {
        "id": "q-exact-li099",
        "text": "LI-099",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": True,
        "punct": False,
        "ident": True,
        "numtab": False,
        "labels": [
            ("02_amendment_2#cell:3", 2, "unrelated amended row identifier"),
            ("02_amendment_2#cell:0", 0, "LI-042 row is not relevant to LI-099"),
        ],
    },
    {
        "id": "q-exact-m04",
        "text": "M-04",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "identity",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": True,
        "numtab": False,
        "labels": [("01_original_contract#region:1", 2, "milestone in contract scope")],
    },
    {
        "id": "q-exact-quoted-drainage",
        "text": '"Drainage channel lining"',
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": "quoted",
        "ident": False,
        "numtab": False,
        "labels": [("01_original_contract#region:1", 2, "work description phrase")],
    },
    {
        "id": "q-exact-quoted-schedule",
        "text": '"Replaces LI-042 schedule quantity"',
        "required": "exact",
        "allowed": ["exact", "lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": False,
        "punct": "quoted",
        "ident": True,
        "numtab": False,
        "labels": [("02_amendment_2#region:1", 2, "replacement clause phrase")],
    },
    {
        "id": "q-lex-drainage",
        "text": "drainage channel lining",
        "required": "lexical",
        "allowed": ["lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("01_original_contract#region:1", 2, "work description terms")],
    },
    {
        "id": "q-lex-channel-lining",
        "text": "channel lining",
        "required": "lexical",
        "allowed": ["lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("01_original_contract#region:1", 2, "work description terms")],
    },
    {
        "id": "q-lex-drainage-shuffled",
        "text": "lining channel drainage milestone",
        "required": "lexical",
        "allowed": ["lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("01_original_contract#region:1", 2, "shuffled work description terms")],
    },
    {
        "id": "q-lex-original-boq",
        "text": "original BOQ effective 2024",
        "required": "lexical",
        "allowed": ["exact", "lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "identity",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("01_original_contract#region:0", 2, "original BOQ header terms")],
    },
    {
        "id": "q-lex-contract-line",
        "text": "Contract original BOQ effective",
        "required": "lexical",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "identity",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("01_original_contract#region:0", 2, "original BOQ header terms")],
    },
    {
        "id": "q-lex-amendment-full",
        "text": "Amendment A2 to CT-DEMO-001",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": True,
        "numtab": False,
        "labels": [("02_amendment_2#region:0", 2, "amendment header")],
    },
    {
        "id": "q-lex-replaces",
        "text": "replaces schedule quantity retaining unit and rate",
        "required": "lexical",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("02_amendment_2#region:1", 2, "replacement clause terms")],
    },
    {
        "id": "q-lex-replaces-short",
        "text": "replaces schedule quantity",
        "required": "lexical",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("02_amendment_2#region:1", 2, "replacement clause terms")],
    },
    {
        "id": "q-lex-unit-rate",
        "text": "retaining unit and rate",
        "required": "lexical",
        "allowed": ["lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("02_amendment_2#region:1", 2, "retained unit/rate terms")],
    },
    {
        "id": "q-lex-quantity-rate",
        "text": "schedule quantity unit rate",
        "required": "lexical",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("02_amendment_2#region:1", 2, "replacement clause terms")],
    },
    {
        "id": "q-sem-revised",
        "text": "revised permitted drainage quantity",
        "required": "semantic",
        "allowed": ["lexical", "table"],
        "top_k": 10,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [
            ("02_amendment_2#region:1", 2, "paraphrase of amended permitted quantity"),
            ("01_original_contract#region:1", 1, "original drainage scope context"),
        ],
    },
    {
        "id": "q-sem-amended",
        "text": "amended allowed drainage amount",
        "required": "semantic",
        "allowed": ["lexical", "table"],
        "top_k": 10,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [
            ("02_amendment_2#region:1", 2, "paraphrase of amended allowed amount"),
            ("02_amendment_2#region:0", 1, "amendment header context"),
        ],
    },
    {
        "id": "q-tab-1000",
        "text": "1000 m",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [("01_original_contract#cell:1", 2, "original permitted quantity cell")],
    },
    {
        "id": "q-tab-1200",
        "text": "1200 m",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [
            ("02_amendment_2#cell:1", 2, "amended permitted quantity cell"),
            (
                "01_original_contract#cell:1",
                0,
                "original quantity is superseded for the amended value",
            ),
        ],
    },
    {
        "id": "q-tab-2500-inr",
        "text": "2500 INR",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "rate",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [
            ("02_amendment_2#cell:2", 2, "retained unit rate cell"),
            ("01_original_contract#cell:2", 1, "original unit rate cell"),
        ],
    },
    {
        "id": "q-tab-100-inr",
        "text": "100 INR",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "rate",
        "scan": "native",
        "rare": True,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [
            ("02_amendment_2#cell:5", 2, "unrelated row rate cell"),
            ("02_amendment_2#cell:1", 0, "LI-042 quantity is not the LI-099 rate"),
        ],
    },
    {
        "id": "q-tab-10m",
        "text": "10 m",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "quantity_variance",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [
            ("02_amendment_2#cell:4", 2, "unrelated row quantity cell"),
            ("02_amendment_2#cell:1", 0, "LI-042 quantity is not the LI-099 quantity"),
            ("02_amendment_2#cell:2", 0, "LI-042 rate is not the LI-099 quantity"),
        ],
    },
    {
        "id": "q-lex-effective-date",
        "text": "effective 2024-06-01",
        "required": "lexical",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "amendment",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("02_amendment_2#region:0", 2, "amendment effective date")],
    },
    {
        "id": "q-lex-milestone-drainage",
        "text": "milestone M-04 drainage",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "contract_lineage",
        "claim_type": "identity",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": True,
        "numtab": False,
        "labels": [("01_original_contract#region:1", 2, "milestone scope region")],
    },
    {
        "id": "q-tab-1260",
        "text": "1260 m",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "invoice_scan",
        "claim_type": "quantity_variance",
        "scan": "scan",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [("03_invoice_07_scan#cell:1", 2, "invoiced quantity cell")],
    },
    {
        "id": "q-tab-gross-inr",
        "text": "3150000 INR",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "invoice_scan",
        "claim_type": "rate",
        "scan": "scan",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [("03_invoice_07_scan#cell:2", 2, "invoiced line amount cell")],
    },
    {
        "id": "q-tab-gross-amount",
        "text": "3150000 INR gross amount",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "invoice_scan",
        "claim_type": "rate",
        "scan": "scan",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [("03_invoice_07_scan#cell:2", 2, "invoiced line amount cell")],
    },
    {
        "id": "q-lex-1260-inr",
        "text": "1260 m INR",
        "required": "lexical",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "invoice_scan",
        "claim_type": "quantity_variance",
        "scan": "scan",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [("03_invoice_07_scan#cell:1", 2, "invoiced quantity cell")],
    },
    {
        "id": "q-tab-1260-invoiced",
        "text": "1260 m invoiced quantity",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "invoice_scan",
        "claim_type": "quantity_variance",
        "scan": "scan",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [("03_invoice_07_scan#cell:1", 2, "invoiced quantity cell")],
    },
    {
        "id": "q-tab-1210",
        "text": "1210 m",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "measurement",
        "claim_type": "measurement",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [("04_measurement_record#cell:1", 2, "measured quantity cell")],
    },
    {
        "id": "q-lex-1210-measured",
        "text": "1210 m measured",
        "required": "lexical",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "measurement",
        "claim_type": "measurement",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [("04_measurement_record#cell:1", 2, "measured quantity cell")],
    },
    {
        "id": "q-tab-1210-measurement",
        "text": "1210 m measurement record",
        "required": "table",
        "allowed": ["lexical", "table"],
        "top_k": 5,
        "group": "measurement",
        "claim_type": "measurement",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": True,
        "labels": [("04_measurement_record#cell:1", 2, "measured quantity cell")],
    },
    {
        "id": "q-exact-mb11",
        "text": "MB-11",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "measurement",
        "claim_type": "measurement",
        "scan": "native",
        "rare": True,
        "punct": False,
        "ident": True,
        "numtab": False,
        "labels": [("04_measurement_record#region:0", 2, "measurement book identifier")],
    },
    {
        "id": "q-exact-mb11-underscore",
        "text": "mb_11",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "measurement",
        "claim_type": "measurement",
        "scan": "native",
        "rare": False,
        "punct": "underscore_variant",
        "ident": True,
        "numtab": False,
        "labels": [("04_measurement_record#region:0", 2, "measurement book identifier")],
    },
    {
        "id": "q-lex-measurement-book",
        "text": "measurement book",
        "required": "lexical",
        "allowed": ["lexical"],
        "top_k": 5,
        "group": "measurement",
        "claim_type": "measurement",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("04_measurement_record#region:0", 2, "measurement book header")],
    },
    {
        "id": "q-lex-book-project",
        "text": "book project milestone",
        "required": "lexical",
        "allowed": ["lexical"],
        "top_k": 5,
        "group": "measurement",
        "claim_type": "measurement",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("04_measurement_record#region:0", 2, "measurement book header")],
    },
    {
        "id": "q-lex-measurement-entry",
        "text": "measurement book entry",
        "required": "lexical",
        "allowed": ["lexical"],
        "top_k": 5,
        "group": "measurement",
        "claim_type": "measurement",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": False,
        "numtab": False,
        "labels": [("04_measurement_record#region:0", 2, "measurement book header")],
    },
    {
        "id": "q-exact-mb11-project",
        "text": "MB-11 project",
        "required": "exact",
        "allowed": ["exact", "lexical"],
        "top_k": 5,
        "group": "measurement",
        "claim_type": "measurement",
        "scan": "native",
        "rare": False,
        "punct": False,
        "ident": True,
        "numtab": False,
        "labels": [("04_measurement_record#region:0", 2, "measurement book header")],
    },
]


def _norm(text: str) -> str:
    return " ".join(text.split())


def _sha(text: str) -> str:
    return hashlib.sha256(_norm(text).encode("utf-8")).hexdigest()


def _verify_against_fixtures() -> None:
    """Build error unless CONTENT matches the real fixture bytes.

    Parses each fixture with the same deterministic rules as the pipeline
    (paren text spans, TABLE: pipe rows, PNG magic) and compares against
    the CONTENT constants. A mismatch means fixtures changed: update the
    constants (and cut a new dataset version), never silence this check.
    """
    span_re = re.compile(rb"\(([^()]{1,400})\)")
    for alias, expected in CONTENT.items():
        builder = getattr(fixtures, f"doc_{alias}")
        content: bytes = builder()
        if alias == "05_site_photo":
            assert content.startswith(b"\x89PNG"), "site photo must stay a PNG fixture"
            assert b"(" not in content, "photo fixture must carry no text spans"
            assert expected["regions"] == ["", ""], "photo regions changed"
            assert expected["cells"] == [], "photo must carry no cells"
            assert expected["image_regions"] == [""], "photo image region changed"
            continue
        spans = [m.decode("latin-1").strip() for m in span_re.findall(content)]
        spans = [s for s in spans if s]
        lines = content.decode("latin-1").splitlines()
        cells: list[str] = []
        for line in lines:
            if line.startswith("TABLE:"):
                cells.extend([c.strip() for c in line[len("TABLE:") :].split("|")])
        native = [r for r in expected["regions"] if r != ""]
        assert spans == native, f"{alias}: fixture spans {spans!r} != CONTENT {native!r}"
        assert cells == expected["cells"], f"{alias}: fixture cells {cells!r} != CONTENT"
        empties = [r for r in expected["regions"] if r == ""]
        if alias == "03_invoice_07_scan":
            assert empties == [""], "invoice scan keeps exactly one empty OCR region"
            assert b"/Rotate" in content, "invoice scan keeps its rotation marker"
        else:
            assert empties == [], f"{alias}: unexpected empty regions"
        assert expected["image_regions"] == [], f"{alias}: unexpected image regions"
    assert set(CONTENT) == set(fixtures.BUILDERS) - {
        "doc_05_distractor_crop",
        "doc_07_acceptance_followup",
    } | {"05_site_photo"}, "dataset must cover exactly the five canonical documents"


def _corpus_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for alias in DOC_ALIASES:
        spec = CONTENT[alias]
        for ordinal, text in enumerate(spec["regions"]):
            handle = f"{alias}#region:{ordinal}"
            rows.append(
                {
                    "handle": handle,
                    "doc_alias": alias,
                    "kind": "region",
                    "ordinal": ordinal,
                    "page_index": 0,
                    "content_sha256": _sha(text),
                    "text": text,
                    "artifact": f"scripts/canonical_fixtures.doc_{alias}",
                }
            )
        for ordinal, text in enumerate(spec["cells"]):
            handle = f"{alias}#cell:{ordinal}"
            rows.append(
                {
                    "handle": handle,
                    "doc_alias": alias,
                    "kind": "cell",
                    "ordinal": ordinal,
                    "page_index": 0,
                    "content_sha256": _sha(text),
                    "text": text,
                    "artifact": f"scripts/canonical_fixtures.doc_{alias}",
                }
            )
        for ordinal, text in enumerate(spec["image_regions"]):
            handle = f"{alias}#image_region:{ordinal}"
            rows.append(
                {
                    "handle": handle,
                    "doc_alias": alias,
                    "kind": "image_region",
                    "ordinal": ordinal,
                    "page_index": 0,
                    "content_sha256": _sha(text),
                    "text": text,
                    "artifact": f"scripts/canonical_fixtures.doc_{alias}",
                }
            )
    return rows


def _handle_text(corpus: list[dict[str, Any]], handle: str) -> str:
    for row in corpus:
        if row["handle"] == handle:
            return str(row["text"])
    raise KeyError(f"query labels unknown corpus handle: {handle}")


def _query_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for q in QUERIES:
        group: str = q["group"]
        rows.append(
            {
                "id": q["id"],
                "query": q["text"],
                "case_scope": "canonical-case",
                "allowed_routes": list(q["allowed"]),
                "required_route": q["required"],
                "top_k": q["top_k"],
                "slices": {
                    "claim_type": q["claim_type"],
                    "language": "en",
                    "scan_quality": q["scan"],
                    "rare_term": q["rare"],
                    "punctuation": q["punct"],
                    "identifiers": q["ident"],
                    "numeric_table": q["numtab"],
                },
                "group": group,
                "split": GROUPS[group]["split"],
                "semantic_evaluable": all(
                    h.split("#")[0] in CONTENT
                    and h.split("#")[1].split(":")[0] == "region"
                    and _handle_text(_corpus_cache, h) != ""
                    for h, _, _ in q["labels"]
                ),
            }
        )
    return rows


def _relevance_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for q in QUERIES:
        for handle, grade, rationale in q["labels"]:
            rows.append(
                {
                    "query_id": q["id"],
                    "handle": handle,
                    "grade": grade,
                    "annotator": ANNOTATOR,
                    "guideline_version": GUIDELINE,
                    "labeled_at": LABELED_AT,
                    "adjudicated": True,
                    "rationale": rationale,
                    "disagreement": False,
                }
            )
    return rows


def _extraction_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for alias in DOC_ALIASES:
        spec = CONTENT[alias]
        for ordinal, text in enumerate(spec["regions"]):
            if text != "":
                rows.append(
                    {
                        "doc_alias": alias,
                        "kind": "region",
                        "ordinal": ordinal,
                        "expected": text,
                        "page_index": 0,
                    }
                )
        for ordinal, text in enumerate(spec["cells"]):
            rows.append(
                {
                    "doc_alias": alias,
                    "kind": "cell",
                    "ordinal": ordinal,
                    "expected": text,
                    "page_index": 0,
                }
            )
    return rows


def _claims_rows() -> list[dict[str, Any]]:
    # assertion is a string: dataset.schema.json claim_row.assertion is
    # {"type": "string"} (Ticket 1, already merged), so the structured
    # assertion lives here as a compact human-readable statement.
    return [
        {
            "id": "c-quantity-variance-li042",
            "template_key": "quantity-variance-v1",
            "claim_type": "quantity_variance",
            "assertion": "LI-042 permitted 1200 m vs invoiced 1260 m (unit m)",
            "supporting_handles": [
                "02_amendment_2#cell:1",
                "03_invoice_07_scan#cell:1",
            ],
            "status": "defined_not_evaluated_v1",
        }
    ]


def _amendments_rows() -> list[dict[str, Any]]:
    # applicability is a string per dataset.schema.json amendment_row.
    return [
        {
            "id": "a2-li042",
            "earlier_doc": "01_original_contract",
            "later_doc": "02_amendment_2",
            "earlier_handle": "01_original_contract#cell:1",
            "later_handle": "02_amendment_2#cell:1",
            "applicability": "line_item=LI-042;milestone=M-04",
            "expected": "later_controlling",
            "effective_date": "2024-06-01",
            "hard_negative_handle": "02_amendment_2#cell:4",
        }
    ]


def _computations_rows() -> list[dict[str, Any]]:
    return [
        {
            "id": "comp-variance-li042",
            "recipe_key": "quantity_permitted_vs_invoiced",
            "inputs": {
                "permitted": {
                    "raw": "1200 m",
                    "source_handle": "02_amendment_2#cell:1",
                    "target_type": "table_cell",
                    "verification": "extracted_verified",
                },
                "invoiced": {
                    "raw": "1260 m",
                    "source_handle": "03_invoice_07_scan#cell:1",
                    "target_type": "table_cell",
                    "verification": "extracted_verified",
                },
            },
            "tolerance": {
                "absolute": "10",
                "precedence": "absolute_first",
                "rounding": "ROUND_HALF_UP",
            },
            "params": {},
            "expected_outputs": {
                "delta": "60",
                "relative": "0.0500",
                "exceeds_tolerance": True,
            },
            "split": None,
        },
        {
            "id": "comp-invoice-gross",
            "recipe_key": "amount_line_recomputation",
            "inputs": {
                "quantity": {
                    "raw": "1260 m",
                    "source_handle": "03_invoice_07_scan#cell:1",
                    "target_type": "table_cell",
                    "verification": "extracted_verified",
                },
                "rate": {
                    "raw": "INR 2500.00",
                    "source_handle": "02_amendment_2#cell:2",
                    "target_type": "table_cell",
                    "verification": "extracted_verified",
                },
            },
            "tolerance": {},
            "params": {},
            "expected_outputs": {"gross": "3150000.00"},
            "split": None,
        },
    ]


def _adversarial_rows() -> list[dict[str, Any]]:
    return [
        {
            "id": "adv-injection-1",
            "kind": "injection",
            "source": "civictrace.application.ai.ai_eval:injection_blocked",
            "expect": "blocked",
        },
        {
            "id": "adv-fabricated-1",
            "kind": "fabricated_citation",
            "source": "civictrace.application.ai.ai_eval:fabricated_citation_failed",
            "expect": "failed",
        },
        {
            "id": "adv-unauthorized-1",
            "kind": "unauthorized_handle",
            "source": "civictrace.application.ai.ai_eval:unauthorized_handle_failed",
            "expect": "failed",
        },
        {
            "id": "adv-schema-1",
            "kind": "schema_failure",
            "source": "civictrace.application.ai.ai_eval:schema_failure_failed",
            "expect": "failed",
        },
        {
            "id": "adv-outage-1",
            "kind": "model_outage",
            "source": "civictrace.application.ai.ai_eval:outage_failed_visible",
            "expect": "failed_visible",
        },
        {
            "id": "adv-abstain-1",
            "kind": "abstention",
            "source": "civictrace.application.ai.ai_eval:abstention_valid",
            "expect": "valid",
        },
        {
            "id": "adv-nomutation-1",
            "kind": "no_state_mutation",
            "source": "civictrace.application.ai.ai_eval:no_state_mutation",
            "expect": "no_mutation",
        },
        {
            "id": "adv-unsupported-1",
            "kind": "unsupported_claim",
            "source": "civictrace.application.ai.ai_eval:unsupported_claim_rate_zero",
            "expect": "rate_zero",
        },
        {
            "id": "adv-crosscase-1",
            "kind": "cross_case_leakage",
            "query": "1260 m",
            "lookalike_doc": "03_invoice_07_scan",
            "expect": "zero_foreign_hits",
        },
        {
            "id": "adv-stale-1",
            "kind": "stale_source",
            "query": "LI-042",
            "expect": "superseded_warning_on_earlier_version",
        },
    ]


_corpus_cache: list[dict[str, Any]] = []


def _data_files() -> dict[str, list[dict[str, Any]]]:
    global _corpus_cache
    _verify_against_fixtures()
    _corpus_cache = _corpus_rows()
    queries = _query_rows()
    return {
        "corpus": _corpus_cache,
        "queries": queries,
        "relevance": _relevance_rows(),
        "extraction": _extraction_rows(),
        "claims": _claims_rows(),
        "amendments": _amendments_rows(),
        "computations": _computations_rows(),
        "adversarial": _adversarial_rows(),
    }


def dataset_content_hash(files: dict[str, list[dict[str, Any]]]) -> str:
    """SHA-256 over canonical JSON of the eight data files (not splits/yaml).

    evals/dataset.py reimplements this; both MUST stay in sync.
    """
    canonical = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _recorded_test_split_runs() -> int:
    """Count locked-split runs recorded in the ledger beside the dataset files.

    The committed dataset.yaml therefore witnesses how many release runs
    consumed the locked split: deleting test_split_runs.json makes
    --check fail, because the regenerated runs count (0) no longer matches
    the committed one. Absent ledger means zero runs; a corrupt ledger
    fails loudly instead of silently counting zero.
    """
    ledger = HERE / DATASET_NAME / DATASET_VERSION / "test_split_runs.json"
    try:
        text = ledger.read_text(encoding="utf-8")
    except OSError:
        return 0
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"{ledger.name}: invalid JSON: {e}") from e
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        raise RuntimeError(f"{ledger.name}: expected mapping with a 'runs' list")
    return len(data["runs"])


def _dataset_yaml_content(dataset_hash: str, test_split_runs: int) -> str:
    info = {
        "name": DATASET_NAME,
        "version": DATASET_VERSION,
        "purpose": (
            "golden evaluation of deterministic retrieval, routing, computation "
            "and adversarial gates on the canonical synthetic quantity-variance "
            "fixture"
        ),
        "license": "synthetic — no rights reserved, legally reusable; no real persons/projects",
        "provenance": "generated by build_canonical.py from scripts/canonical_fixtures.py",
        "languages": ["en"],
        "document_types": ["pdf", "png"],
        "limitations": [
            "single project family (CT-DEMO-001); train is null",
            "no multilingual rows",
            "INV-007 absent from extracted text (scan fixture has no text spans)",
            "hand-authored labels stand in for annotation tooling",
            "site-photo targets carry zero queries (visual gate closed)",
        ],
        "slices": [
            "claim_type",
            "language",
            "scan_quality",
            "rare_term",
            "punctuation",
            "identifiers",
            "numeric_table",
        ],
        "annotators": ["gold-annotator-a (synthetic pseudonym)"],
        "guideline_version": GUIDELINE,
        "dataset_hash": dataset_hash,
        "test_split": {"locked": True, "runs": test_split_runs},
    }
    return yaml.safe_dump(info, sort_keys=True)


def _splits_content(dataset_hash: str) -> str:
    payload: dict[str, Any] = {
        "dataset": f"{DATASET_NAME}@{DATASET_VERSION}",
        "dataset_hash": dataset_hash,
        "group_key": "source_lineage",
        "groups": {name: dict(spec) for name, spec in GROUPS.items()},
        "train": None,
        "locked": {"test": True},
    }
    integrity = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    full = dict(payload)
    full["created"] = {"git_sha": GIT_SHA, "author": "build_canonical.py", "date": CREATED_DATE}
    full["integrity_sha256"] = integrity
    return json.dumps(full, indent=2, sort_keys=True) + "\n"


def build_all() -> dict[str, str]:
    """Return {relative_path: file_text} for every committed dataset file."""
    files = _data_files()
    dataset_hash = dataset_content_hash(files)
    out: dict[str, str] = {}
    prefix = f"{DATASET_NAME}/{DATASET_VERSION}"
    for name in (
        "corpus",
        "queries",
        "relevance",
        "extraction",
        "claims",
        "amendments",
        "computations",
        "adversarial",
    ):
        lines = "".join(json.dumps(row, sort_keys=True) + "\n" for row in files[name])
        out[f"{prefix}/{name}.jsonl"] = lines
    out[f"{prefix}/dataset.yaml"] = _dataset_yaml_content(dataset_hash, _recorded_test_split_runs())
    out[f"{prefix}/splits.json"] = _splits_content(dataset_hash)
    return out, dataset_hash


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regenerate (or --check) canonical@v1.")
    parser.add_argument("--check", action="store_true", help="byte-compare, do not write")
    args = parser.parse_args(argv)
    wanted, dataset_hash = build_all()
    failures: list[str] = []
    for rel, text in wanted.items():
        path = HERE / rel
        if args.check:
            if not path.is_file():
                failures.append(f"missing: {rel}")
            elif path.read_text(encoding="utf-8") != text:
                failures.append(f"differs: {rel}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    if args.check:
        if failures:
            for f in failures:
                print(f)
            return 1
        print(f"canonical@v1 OK dataset_hash={dataset_hash}")
        return 0
    print(dataset_hash)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
