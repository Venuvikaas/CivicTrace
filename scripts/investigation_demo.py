"""Populate a real local investigation using HTTP only, never SQL or TestClient.

All PDFs are explicitly synthetic. Extracted values remain unverified; links
and supersession remain proposals. No review/export approval is manufactured.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/demo/riverside-2024"
DEFAULT_STATE = ROOT / "var/local/investigation-demo/state.json"
LABEL = "SYNTHETIC DEMONSTRATION - NOT A PUBLIC RECORD"
ACCESS = "Synthetic CivicTrace demonstration; authored local fixtures, CC0-1.0; not public records."
WORDING = (
    "Potential 60 m quantity variance: Invoice INV-007 states 1260 m while Amendment A2 "
    "states 1200 m. Source control and extracted inputs await review. Final acceptance "
    "evidence is not present in the collected corpus; timing remains unresolved."
)


def load_fixture() -> dict[str, Any]:
    data = json.loads((FIXTURE / "documents.json").read_text(encoding="utf-8"))
    amount = Decimal(data["invoice_quantity"].split()[0]) * Decimal(data["unit_rate_inr"])
    if amount != Decimal("3150000.00"):
        raise ValueError("Fixture invoice arithmetic is inconsistent")
    return data


def pdf_bytes(document: dict[str, Any]) -> bytes:
    """Valid, inspectable PDFs with native text and actual ruled tables."""
    pdf = pymupdf.open()
    pdf.set_metadata(
        {
            "title": document["title"],
            "author": "CivicTrace synthetic fixtures",
            "subject": LABEL,
            "keywords": "synthetic, demonstration, CC0-1.0",
        }
    )
    count = int(document["table_page"])
    for index in range(count):
        page = pdf.new_page(width=612, height=792)
        page.insert_text((40, 38), LABEL, fontsize=10, color=(0.65, 0.1, 0.1))
        page.insert_text((40, 72), document["title"], fontsize=16)
        page.insert_text(
            (40, 94), f"Scenario date: {document['date']} | CT-DEMO-001 | M-04", fontsize=10
        )
        y = 122.0
        if index == 0:
            for paragraph in document["paragraphs"]:
                box = pymupdf.Rect(40, y, 570, y + 42)
                if page.insert_textbox(box, paragraph, fontsize=10, lineheight=1.25) < 0:
                    raise ValueError("Fixture paragraph does not fit")
                y += 44
        else:
            page.insert_text((40, y), "Bill of quantities - original Clause 5.2", fontsize=12)
            y += 30
        if index == count - 1:
            cols = [40, 118, 280, 356, 456, 572]
            rows = [
                ["Reference", "Description", "Quantity", "Unit rate", "Line value"],
                *document["rows"],
            ]
            top = y + 8
            for line in range(len(rows) + 1):
                page.draw_line((cols[0], top + line * 30), (cols[-1], top + line * 30))
            for x in cols:
                page.draw_line((x, top), (x, top + len(rows) * 30))
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    page.insert_text((cols[c] + 4, top + r * 30 + 19), str(value), fontsize=9)
        page.insert_text(
            (40, 750),
            "Fictional scenario. No real signatures or official certification. CC0-1.0.",
            fontsize=9,
        )
        page.insert_text((40, 768), f"Page {index + 1} of {count}", fontsize=9)
    content = pdf.tobytes(garbage=4, deflate=True, no_new_id=True)
    pdf.close()
    return content


class Demo:
    def __init__(self, base: str, path: Path) -> None:
        url = urlsplit(base)
        if (
            url.scheme != "http"
            or url.hostname != "127.0.0.1"
            or url.path.rstrip("/") != "/api/v1"
            or url.username
            or url.password
        ):
            raise ValueError("Only the loopback development API is supported")
        self.client = httpx.Client(base_url=base.rstrip("/") + "/", timeout=90, trust_env=False)
        self.path = path
        self.state: dict[str, Any] = (
            json.loads(path.read_text())
            if path.exists()
            else {
                "schema": "civictrace-live-investigation-v1",
                "synthetic": True,
                "documents": {},
                "checks": [],
                "blockers": [],
            }
        )

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    def call(
        self, method: str, path: str, *, expected: tuple[int, ...] = (200,), **kwargs: Any
    ) -> Any:
        response = self.client.request(method, path.lstrip("/"), **kwargs)
        self.state["checks"].append(
            {"method": method, "path": path, "status": response.status_code}
        )
        if response.status_code not in expected:
            self.save()
            raise RuntimeError(
                f"{method} {path}: HTTP {response.status_code}: {response.text[:600]}"
            )
        return response.json()

    @property
    def scope(self) -> str:
        return f"workspace_id={self.state['workspace_id']}&case_id={self.state['case_id']}"

    def populate(
        self, *, output_dir: Path | None = None, fixture_bytes: dict[str, bytes] | None = None
    ) -> None:
        data = load_fixture()
        self.call("GET", "health/ready")
        if "workspace_id" not in self.state:
            workspace = self.call(
                "POST",
                "workspaces",
                expected=(201,),
                json={"name": "Riverside investigation - SYNTHETIC demonstration"},
            )
            self.state["workspace_id"] = workspace["id"]
            self.save()
        ws = self.state["workspace_id"]
        if "case_id" not in self.state:
            case = self.call(
                "POST",
                f"workspaces/{ws}/cases",
                expected=(201,),
                json={
                    "title": "Riverside drainage: invoice vs amendment (SYNTHETIC)",
                    "purpose": (
                        "SYNTHETIC demonstration, not genuine public records. Does INV-007's "
                        "1260 m exceed A2's 1200 m? The original schedule states 1000 m; MB-11 "
                        "measures 1210 m six days before invoicing. Compare exact sources, "
                        "record missing acceptance, and keep the 60 m / 5% calculation "
                        "provisional pending review. Export is not disclosure-ready: "
                        "redaction/signature defects remain unresolved."
                    ),
                    "period_start": "2024-01-01",
                    "period_end": "2024-08-05",
                    "access_basis": ACCESS,
                    "disclosure_status": "internal",
                },
            )
            self.state["case_id"] = case["id"]
            self.save()
        case_id = self.state["case_id"]
        self.call("GET", f"cases/{case_id}?workspace_id={ws}")
        output = output_dir if output_dir is not None else FIXTURE / "generated" / case_id
        output.mkdir(parents=True, exist_ok=True)
        for document in data["documents"]:
            alias = document["alias"]
            if alias not in self.state["documents"]:
                content = fixture_bytes[alias] if fixture_bytes is not None else pdf_bytes(document)
                file = output / document["filename"]
                if file.exists():
                    if file.read_bytes() != content:
                        raise RuntimeError(
                            "Existing fixture bytes differ; refusing to overwrite them"
                        )
                else:
                    with file.open("xb") as stream:
                        stream.write(content)
                upload = self.call(
                    "POST",
                    f"cases/{case_id}/upload-sessions?workspace_id={ws}",
                    expected=(201,),
                    json={
                        "filename": document["filename"],
                        "declared_mime": "application/pdf",
                        "declared_size": len(content),
                        "source_type": "uploaded",
                        "access_basis": ACCESS,
                        "idempotency_key": f"riverside-v1-{alias}",
                    },
                )
                self.call(
                    "PUT",
                    upload["upload_url"].removeprefix("/api/v1/"),
                    content=content,
                    headers={"Content-Type": "application/pdf"},
                )
                finalized = self.call(
                    "POST",
                    f"upload-sessions/{upload['session_id']}/finalize?{self.scope}",
                    json={
                        "asserted_effective_date": document["date"],
                        "asserted_publisher_date": document["date"],
                    },
                )
                if finalized["artifact_sha256"] != hashlib.sha256(content).hexdigest():
                    raise RuntimeError("Upload hash differs from supplied bytes")
                self.state["documents"][alias] = {
                    **finalized,
                    "filename": document["filename"],
                    "fixture_path": str(file.relative_to(ROOT)),
                    "date": document["date"],
                }
                self.save()
            stored = self.state["documents"][alias]
            if "run" not in stored:
                stored["run"] = self.call("POST", f"jobs/{stored['job_id']}/run?{self.scope}")
                self.save()
            if stored["run"]["state"] not in ("succeeded", "partial"):
                raise RuntimeError(f"Real processing failed for {alias}: {stored['run']}")
            pages = self.call(
                "GET", f"sources/versions/{stored['version_id']}/pages?workspace_id={ws}"
            )["items"]
            regions = []
            for page in pages:
                for region in self.call("GET", f"pages/{page['id']}/regions?workspace_id={ws}")[
                    "items"
                ]:
                    regions.append(
                        {**region, "page_index": page["page_index"], "page_id": page["id"]}
                    )
            stored["pages"] = pages
            stored["regions"] = regions
            self.save()
            print(f"{alias}: {stored['run']['state']}, {len(pages)} pages, {len(regions)} regions")
        self.build_claim(data)
        self.exercise()

    def region(self, alias: str, value: str) -> dict[str, Any]:
        stored = self.state["documents"][alias]
        matches = [r for r in stored["regions"] if r["normalized_text"] == value]
        if len(matches) != 1:
            raise RuntimeError(
                f"Expected exactly one actual extracted {value!r} region in {alias}, "
                f"found {len(matches)}"
            )
        return {
            "source_version_id": stored["version_id"],
            "target_type": "region",
            "target_id": matches[0]["id"],
            "raw": value,
            "verification": "extracted_unverified",
        }

    def build_claim(self, data: dict[str, Any]) -> None:
        ws, case_id = self.state["workspace_id"], self.state["case_id"]
        self.call("POST", f"packs/seed?workspace_id={ws}")
        self.call("POST", f"recipes/seed?workspace_id={ws}")
        if "claim_id" not in self.state:
            claim = self.call(
                "POST",
                f"cases/{case_id}/claims?workspace_id={ws}",
                expected=(201,),
                json={
                    "template_key": "quantity-variance-v1",
                    "title": "LI-042: potential 60 m invoice variance",
                    "wording": WORDING,
                    "scope": "CT-DEMO-001 / M-04 / LI-042",
                    "assertion": {
                        "line_item_ref": "LI-042",
                        "permitted_quantity": "1200 m",
                        "invoiced_quantity": "1260 m",
                        "unit": "m",
                    },
                },
            )
            self.state.update(claim_id=claim["id"], claim_version_id=claim["versions"][-1]["id"])
            self.save()
            self.call(
                "POST",
                f"claims/{claim['id']}/transition?{self.scope}",
                json={"to_state": "evidence_gathering"},
            )
        claim_id, version_id = self.state["claim_id"], self.state["claim_version_id"]
        requirements = self.call("GET", f"claims/{claim_id}/requirements?workspace_id={ws}")[
            "items"
        ]
        if not self.state.get("coverage_created"):
            for requirement in requirements:
                missing = requirement["requirement_key"] == "acceptance"
                self.call(
                    "POST",
                    f"requirements/{requirement['id']}/coverage?{self.scope}",
                    json={
                        "state": "not_present_in_corpus" if missing else "present",
                        "search_scope": (
                            "Five labeled synthetic PDFs: original, A2, INV-007, MB-11, "
                            "derived register. No acceptance/payment certificate."
                        ),
                        "reason": (
                            "Fixture corpus inspection; found documents are not "
                            "automatically verified."
                        ),
                    },
                )
            self.state["coverage_created"] = True
            self.save()
        if "acceptance_request" not in self.state:
            acceptance = next(r for r in requirements if r["requirement_key"] == "acceptance")
            self.state["acceptance_request"] = self.call(
                "POST",
                f"claims/{claim_id}/records-requests?{self.scope}",
                expected=(201,),
                json={
                    "title": "Follow up final acceptance certificate (synthetic scenario)",
                    "requirement_id": acceptance["id"],
                },
            )
            self.save()
        self.state.setdefault("evidence_links", {})
        for alias, value, role in (
            ("contract", "1000 m", "contextualizes"),
            ("amendment", "1200 m", "supports"),
            ("invoice", "1260 m", "supports"),
            ("measurement", "1210 m", "contradicts"),
        ):
            if alias not in self.state["evidence_links"]:
                target = self.region(alias, value)
                link = self.call(
                    "POST",
                    f"claim-versions/{version_id}/links?{self.scope}",
                    expected=(201,),
                    json={
                        "source_version_id": target["source_version_id"],
                        "target_type": "region",
                        "target_id": target["target_id"],
                        "role": role,
                    },
                )
                self.state["evidence_links"][alias] = link
                self.save()
        if "computation" not in self.state:
            result = self.call(
                "POST",
                f"cases/{case_id}/computations?workspace_id={ws}",
                expected=(201,),
                json={
                    "recipe_key": "quantity_permitted_vs_invoiced",
                    "claim_id": claim_id,
                    "claim_version_id": version_id,
                    "inputs": {
                        "permitted": self.region("amendment", "1200 m"),
                        "invoiced": self.region("invoice", "1260 m"),
                    },
                    "tolerance": {
                        "absolute": "10",
                        "precedence": "absolute_first",
                        "rounding": "ROUND_HALF_UP",
                    },
                    "assumptions": [
                        "Synthetic fixture tolerance, not a jurisdictional rule.",
                        "A2 control is not reviewer-confirmed.",
                        "Values remain unverified extraction; no completion/payment conclusion.",
                    ],
                },
            )
            if result["state"] != "provisional" or result["outputs"]["delta"] != "60":
                raise RuntimeError(
                    "Unexpected computation outcome; refusing a fabricated complete result"
                )
            self.state["computation"] = result
            self.save()
        self.state["readiness"] = self.call("GET", f"claims/{claim_id}/readiness/full?{self.scope}")
        self.state["blockers"] = [
            "No human has confirmed evidence or controlling source.",
            "Computation inputs remain unverified/provisional.",
            "Final acceptance/payment evidence is not present in this corpus.",
            "Export redaction coverage and signature trust defects from audit remain unresolved.",
        ]
        self.save()
        print(
            json.dumps(
                {k: self.state[k] for k in ("workspace_id", "case_id", "claim_id")}, indent=2
            )
        )

    def exercise(self) -> None:
        """Exercise supported paths while preserving all unapproved states."""
        ws, case_id = self.state["workspace_id"], self.state["case_id"]
        claim_id, claim_version = self.state["claim_id"], self.state["claim_version_id"]
        self.state["provenance"] = {
            "origin": "authored synthetic fixtures, not public records",
            "license": "CC0-1.0",
            "generator": "riverside-native-pdf-v1",
            "pymupdf": pymupdf.VersionBind,
            "source_spec_sha256": hashlib.sha256(
                (FIXTURE / "documents.json").read_bytes()
            ).hexdigest(),
            "processing_note": (
                "Existing profile labels include heuristic compatibility names; live native text "
                "was independently checked against these PDFs. No OCR/model inference claimed."
            ),
        }
        for alias, document in self.state["documents"].items():
            response = self.client.get(
                f"sources/versions/{document['version_id']}/original?workspace_id={ws}"
            )
            response.raise_for_status()
            if hashlib.sha256(response.content).hexdigest() != document["artifact_sha256"]:
                raise RuntimeError(f"Persisted original hash mismatch: {alias}")
            with pymupdf.open(stream=response.content, filetype="pdf") as pdf:
                if any(LABEL not in page.get_text() for page in pdf):
                    raise RuntimeError("Synthetic content label is absent")
                for region in document["regions"]:
                    if region["normalized_text"] in {"1000 m", "1200 m", "1260 m", "1210 m"}:
                        observed = pdf[region["page_index"]].get_textbox(
                            pymupdf.Rect(*region["bbox"])
                        )
                        if " ".join(observed.split()) != region["normalized_text"]:
                            raise RuntimeError(
                                "Extracted citation does not match its actual PDF rectangle"
                            )
            document["download_hash_verified"] = True
        if "searches" not in self.state:
            self.state["searches"] = {}
            for query in ("LI-042", "Amendment A2", "Invoice INV-007", "1260 m"):
                result = self.call(
                    "POST",
                    f"cases/{case_id}/retrieval-runs?workspace_id={ws}",
                    expected=(201,),
                    json={"query_text": query},
                )
                if not result["candidates"]:
                    raise RuntimeError(f"No actual evidence retrieved for {query}")
                allowed = {d["version_id"] for d in self.state["documents"].values()}
                if any(c["source_version_id"] not in allowed for c in result["candidates"]):
                    raise RuntimeError("Retrieval escaped this case's uploaded corpus")
                self.state["searches"][query] = result
            self.save()
        if "contract_id" not in self.state:
            contract = self.call(
                "POST",
                f"cases/{case_id}/contracts?workspace_id={ws}",
                expected=(201,),
                json={
                    "identifier": "CT-DEMO-001",
                    "title": "Synthetic Riverside drainage contract",
                },
            )
            self.state["contract_id"] = contract["id"]
            self.save()
        if not self.state.get("contract_assertions"):
            for alias, role, quantity in (
                ("contract", "original", "1000 m"),
                ("amendment", "amendment", "1200 m"),
            ):
                document = self.state["documents"][alias]
                self.call(
                    "POST",
                    f"contracts/{self.state['contract_id']}/documents?{self.scope}",
                    expected=(201,),
                    json={
                        "source_version_id": document["version_id"],
                        "role": role,
                        "asserted_effective_date": document["date"],
                        "asserted_identifier": "CT-DEMO-001",
                    },
                )
                self.call(
                    "POST",
                    f"contracts/{self.state['contract_id']}/clauses?{self.scope}",
                    expected=(201,),
                    json={
                        "source_version_id": document["version_id"],
                        "clause_ref": "5.2",
                        "line_item_ref": "LI-042",
                        "asserted_value": quantity,
                        "milestone": "M-04",
                    },
                )
            self.state["contract_assertions"] = True
            self.save()
        if "supersession_proposal" not in self.state:
            self.state["supersession_proposal"] = self.call(
                "POST",
                f"supersession/propose?{self.scope}",
                expected=(201,),
                json={
                    "earlier_version_id": self.state["documents"]["contract"]["version_id"],
                    "later_version_id": self.state["documents"]["amendment"]["version_id"],
                    "applicability": {"line_item": "LI-042", "milestone": "M-04"},
                    "basis_earlier": self.region("contract", "1000 m"),
                    "basis_later": self.region("amendment", "1200 m"),
                },
            )
            self.save()
        if "reviewer" not in self.state:
            headers = {
                "x-test-issuer": "civictrace-local-demo",
                "x-test-subject": "riverside-development-reviewer",
            }
            home = self.call(
                "POST",
                "workspaces",
                expected=(201,),
                headers=headers,
                json={"name": "Development reviewer identity - no independent human claim"},
            )
            home_case = self.call(
                "POST",
                f"workspaces/{home['id']}/cases",
                expected=(201,),
                headers=headers,
                json={"title": "Development reviewer account setup"},
            )
            members = self.call(
                "GET", f"cases/{home_case['id']}/members?workspace_id={home['id']}", headers=headers
            )["items"]
            reviewer_id = next(m["user_id"] for m in members if m["role"] == "case_lead")
            authors = self.call("GET", f"cases/{case_id}/members?workspace_id={ws}")["items"]
            if reviewer_id in [m["user_id"] for m in authors]:
                raise RuntimeError("Reviewer must be a distinct principal")
            self.call(
                "POST",
                f"cases/{case_id}/members?workspace_id={ws}",
                expected=(201,),
                json={"user_id": reviewer_id, "role": "reviewer", "status": "active"},
            )
            self.state["reviewer"] = {
                "user_id": reviewer_id,
                "headers": headers,
                "label": "Distinct development principal, not independent human review",
            }
            self.save()
        reviewer = self.state["reviewer"]["headers"]
        if "alternative" not in self.state:
            alternative = self.call(
                "POST",
                f"claims/{claim_id}/alternatives?{self.scope}",
                expected=(201,),
                json={
                    "text": (
                        "The 1210 m measurement precedes invoicing by six days. Timing, "
                        "additional work or unaccepted quantities may explain the 50 m "
                        "measurement/invoice gap; acceptance is not collected."
                    ),
                    "category": "timing",
                },
            )
            self.state["alternative"] = alternative
            self.save()
            self.call(
                "POST",
                f"alternatives/{alternative['id']}/decide?{self.scope}",
                headers=reviewer,
                json={
                    "status": "unresolved",
                    "reason": (
                        "Development-account exercise only: corpus cannot resolve "
                        "timing/acceptance; no independent human assessment claimed."
                    ),
                },
            )
        if "source_control_review_request" not in self.state:
            self.state["source_control_review_request"] = self.call(
                "POST",
                f"claims/{claim_id}/source-control-review?{self.scope}",
                headers=reviewer,
                json={
                    "reason": (
                        "Development reviewer requests actual human confirmation of A2 "
                        "applicability and native source values. No approval is given."
                    )
                },
            )
            self.save()
        if "ai_proposal" not in self.state:
            proposal = self.call(
                "POST",
                f"cases/{case_id}/ai/propose?workspace_id={ws}",
                json={
                    "operation": "candidate_evidence_link",
                    "model": "fake-assistant-v1",
                    "payload": {"claim_version_id": claim_version, "query_text": "Invoice INV-007"},
                },
            )
            self.state["ai_proposal"] = proposal
            self.save()
        proposal = self.state["ai_proposal"]
        if "ai_acceptance" not in self.state:
            allowed_targets = {
                (d["version_id"], r["id"])
                for d in self.state["documents"].values()
                for r in d["regions"]
            }
            links = proposal.get("output", {}).get("links", [])
            if (
                proposal["status"] != "proposed"
                or not links
                or any(
                    link.get("target_type") != "region"
                    or (link.get("source_version_id"), link.get("target_id")) not in allowed_targets
                    for link in links
                )
            ):
                self.state["ai_acceptance"] = {
                    "blocked": "Output not eligible for this narrow source-checked acceptance path"
                }
            else:
                self.state["ai_acceptance"] = self.call(
                    "POST",
                    f"ai/proposals/{proposal['id']}/accept?{self.scope}",
                    json={
                        "reason": (
                            "Accept deterministic development fixture recommendations as "
                            "PROPOSED links only; not real inference, confirmation or "
                            "claim approval."
                        ),
                        "extra": {"claim_version_id": claim_version},
                    },
                )
                current_links = self.call(
                    "GET", f"claim-versions/{claim_version}/links?{self.scope}"
                )["items"]
                if any(link["status"] != "proposed" for link in current_links):
                    raise RuntimeError("A fixture acceptance must not confirm evidence")
            self.save()
        self.state["readiness"] = self.call(
            "GET", f"claims/{claim_id}/readiness/full?{self.scope}", headers=reviewer
        )
        if self.state["readiness"]["ready"]:
            raise RuntimeError("Unreviewed fixture unexpectedly passed readiness")
        self.state["challenge_attempt"] = self.call(
            "POST",
            f"claims/{claim_id}/challenge/prepare?{self.scope}",
            headers=reviewer,
            expected=(422,),
        )
        self.state["dispute_attempt"] = self.call(
            "POST",
            f"claims/{claim_id}/disputes?{self.scope}",
            expected=(422,),
            json={"statement": "Development attempt: timing and acceptance remain unreviewed."},
        )
        self.state["export_attempt"] = self.call(
            "POST", f"claims/{claim_id}/exports/request?{self.scope}", expected=(422,), json={}
        )
        exports = self.call("GET", f"cases/{case_id}/exports?workspace_id={ws}")["items"]
        if exports:
            raise RuntimeError("No package should be created for this unapproved case")
        self.save()
        print(
            "Actual search, timeline, separate development reviewer "
            "and blocked review/export checks recorded."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--confirm-write", action="store_true")
    args = parser.parse_args()
    if not args.confirm_write:
        parser.error("--confirm-write is required to populate actual local API records")
    demo = Demo(args.api_base, args.state)
    try:
        demo.populate()
    finally:
        demo.client.close()


if __name__ == "__main__":
    main()
