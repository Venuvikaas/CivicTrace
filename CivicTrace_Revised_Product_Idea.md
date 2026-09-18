# REVISED PRODUCT IDEA: CivicTrace Cases

## 1. Product Name

**CivicTrace Cases**

The name keeps the original CivicTrace identity but makes the product's central object explicit: a reviewable evidence case, not a document chatbot or autonomous auditor.

## 2. One-Line Pitch

**CivicTrace Cases helps small public-interest investigation teams turn fragmented post-award infrastructure records into challengeable, reproducible evidence cases that show what is supported, contradicted, superseded, missing, and still unresolved.**

## 3. Problem

Public infrastructure oversight rarely fails because reviewers cannot ask a PDF a question. It fails because the facts needed to examine a project are distributed across contracts, amendments, bills of quantities, invoices, payment certificates, inspection reports, completion records, spreadsheets, scans, photographs, and external procurement data.

A reviewer must determine:

- What exact claim is being examined?
- Which version of the contract or amendment controls?
- What evidence would be required to assess the claim fairly?
- Which records support the claim, contradict it, or provide a lawful alternative explanation?
- Which expected records are absent from the collected corpus?
- Which calculations are reproducible from source values?
- Which conclusions are verified facts, reviewer judgments, unresolved questions, or merely leads?
- Can another reviewer reproduce the result without relying on hidden model reasoning or chat history?

Existing tools address parts of this job but not the complete workflow:

- Procurement and contract platforms are strong inside their own transaction and contract environments, but are not designed primarily for small public-interest teams working across public, uploaded, scanned, and visually rich post-award evidence.
- Risk dashboards and red-flag systems identify patterns, but a flag is not a defended finding and may not explain whether the required evidence is sufficient.
- Case-management and eDiscovery systems organize records and review, but generally lack procurement-specific amendment precedence, quantity and payment reconciliation, and evidence-sufficiency templates.
- Document AI and multimodal retrieval systems can locate relevant pages, but retrieval alone does not establish which source controls, whether a citation supports a claim, or whether an apparent discrepancy has a legitimate explanation.
- Spreadsheets and folders are flexible and transparent, but become difficult to keep consistent when claims, source versions, page-level citations, calculations, missing records, reviewer decisions, and corrections must remain linked.

The unresolved problem is therefore not generic fraud detection. It is the **controlled construction and review of a post-award evidence case from incomplete, heterogeneous records**.

The desired outcome is not an automated accusation. It is a defensible answer such as:

> The amount calculation is reproducible from the cited invoice and amended schedule, but the acceptance record required by the selected evidence template is not present in the collected corpus. The apparent quantity variance remains unresolved because Amendment 2 may change the applicable scope and requires reviewer confirmation.

That output is useful because it exposes both the evidence and the limits of the evidence.

## 4. Target User

### Primary user

A **small civil-society procurement monitoring or investigative research team** reviewing post-award public infrastructure projects using public records and other lawfully obtained documents.

This is deliberately narrower than the original audience. The first product is not simultaneously designed for government internal auditors, vendors, procurement departments, journalists, and the general public. Those groups have different powers, workflows, evidentiary standards, security requirements, and publication processes.

### Primary pain points

The target team typically needs to:

- Organize project records collected from multiple portals, requests, downloads, and contributors.
- Find controlling clauses, amendments, quantities, dates, approvals, and payment evidence across inconsistent formats.
- Avoid treating an outdated contract term as current.
- Check arithmetic, dates, quantities, units, and document relationships without losing the source trail.
- Record that an expected document is missing from the collected corpus without falsely claiming it does not exist.
- Separate supporting evidence, conflicting evidence, data-quality problems, and plausible alternative explanations.
- Collaborate on a case without relying on private notes, duplicated spreadsheets, or unreviewable chat history.
- Prepare material for editorial, legal, supervisory, or expert review.
- Correct or retract a finding when new evidence arrives.
- Work even when AI services are unavailable, untrusted, unaffordable, or inappropriate for sensitive material.

### Secondary users, not initial design centers

Internal audit teams, investigative journalists, development-finance monitors, and vendors may eventually use adapted deployments. They are future segments, not assumed first customers. Their needs should be addressed through policy packs, deployment options, and integrations only after the primary workflow is validated.

## 5. Solution

CivicTrace Cases is a **claim-centric post-award evidence workbench**.

Instead of beginning with “upload documents and ask questions,” the product begins with a case and a claim under review. Each claim is connected to an explicit evidence requirement, the relevant project scope, source versions, deterministic computations, competing explanations, review decisions, and unresolved gaps.

The product has five tightly connected layers.

### A. Case and claim layer

A case defines the investigation scope, project, time period, corpus, participants, and disclosure status. Within the case, reviewers create typed claims such as:

- payment amount versus amended contractual amount;
- invoiced quantity versus controlling bill of quantities;
- milestone date versus inspection or acceptance date;
- completion statement versus available inspection evidence;
- required approval or certificate present in the collected corpus;
- stated project location versus the location asserted by supporting records.

Claims move through visible states such as **draft**, **evidence gathering**, **ready for challenge**, **reviewed**, **disputed**, **approved for export**, **corrected**, or **retracted**. These states represent workflow, not truth scores.

### B. Evidence sufficiency layer

Each claim type has a configurable evidence template describing the classes of records normally needed to assess it. For example, a quantity variance claim may require:

- the original quantity schedule;
- any applicable amendments;
- the invoice line;
- unit definitions;
- delivery, measurement, or acceptance evidence;
- tolerance and rounding rules.

The template does not decide guilt or compliance. It creates an explicit checklist that prevents a fluent answer from appearing complete when critical evidence is absent.

The system maintains a **corpus coverage ledger** for every expected record. A record may be marked as found, pending request, unavailable, redacted, rejected as unrelated, superseded, or not yet searched. The product always distinguishes **not present in this corpus** from **does not exist**.

### C. Retrieval and reconciliation layer

CivicTrace uses exact, metadata, lexical, semantic, table, and visual retrieval as supporting tools. The chosen retrieval route is visible to the reviewer, and all durable evidence links point to an exact source version and page or region.

Reconciliation is performed through typed, explainable comparators for:

- monetary amounts;
- quantities and units;
- dates and deadlines;
- contractual versions;
- document identities;
- parties and project identifiers;
- locations and milestones.

Calculations are deterministic, store their inputs and assumptions, and can be rerun. AI may propose which records should be compared, but it does not perform authoritative arithmetic or silently choose controlling terms.

### D. Challenge and review layer

Every material claim includes:

- evidence supporting it;
- evidence contradicting it;
- missing or low-quality evidence;
- the controlling and superseded sources;
- reproducible computations;
- plausible alternative explanations;
- operation-specific uncertainty;
- reviewer decisions and comments.

A challenge view asks a second reviewer to test the claim: What evidence would disprove it? Was a later amendment missed? Is the discrepancy explained by tax, retention, partial delivery, timing, or scope? Are two supposedly independent records actually duplicates?

Human review is an enforced state transition. Consequential wording cannot be approved for export solely by a model.

### E. Reproducible evidence package

The main output is a portable evidence package, not a generated narrative alone. It contains:

- case scope and corpus manifest;
- source references, versions, hashes, and acquisition metadata;
- claim register and status;
- supporting, conflicting, and missing evidence;
- page- or region-level citations;
- deterministic computations with inputs and assumptions;
- amendment and supersession decisions;
- alternative explanations;
- review and correction history;
- parser and model provenance for machine-assisted operations;
- known limitations;
- an integrity manifest that allows recipients to detect later modification.

A readable report can be generated from this package, but the machine-readable case remains the source of reproducibility.

## 6. Core User Journey

### Step 1: Open a bounded case

The reviewer creates a case for one public infrastructure project and declares its scope: project identity, period under review, source permissions, jurisdiction pack, and investigation purpose.

The product does not begin by promising a conclusion. It begins by defining what records and claims are in scope.

### Step 2: Build the corpus with provenance

The reviewer imports public records through approved connectors or uploads lawfully obtained files. Each original is preserved with its hash, source type, acquisition information, access basis, and version.

The system identifies duplicates, damaged files, unreadable pages, uncertain language, extraction failures, and possible newer versions. Derived OCR, tables, thumbnails, translations, and model annotations remain linked to the immutable original rather than replacing it.

### Step 3: Define the claim under review

The reviewer either creates a claim manually or promotes an AI-assisted suggestion into a typed claim. They select a claim template, such as quantity variance, payment support, milestone timing, or evidence completeness.

The template states what evidence is normally required. The reviewer can adapt it, but each change is visible and versioned.

### Step 4: Inspect evidence coverage

CivicTrace checks the corpus against the claim template. It shows which expected evidence classes are present, ambiguous, superseded, low quality, pending, or absent from the collected corpus.

The reviewer can create a missing-record item, assign it to a teammate, and track a records request or replacement source. Missingness becomes actionable work rather than a hidden retrieval failure.

### Step 5: Find and link candidate evidence

The reviewer searches by exact identifier, clause, term, table value, concept, or visual appearance. CivicTrace routes the query to appropriate retrieval methods and displays why each candidate appeared.

AI can recommend candidate evidence links, but those links remain unconfirmed until reviewed. The reviewer selects the exact page, table cell, image region, or metadata field and assigns its role: supports, contradicts, contextualizes, defines, supersedes, or is asserted to depict.

### Step 6: Establish controlling versions

The amendment view displays source chronology and proposed supersession relationships. Where effective dates and replacement references are explicit, deterministic rules assist ordering. Where scope or legal effect is ambiguous, the product requires a reviewer decision and records the reasoning.

A source marked superseded remains visible and cannot silently control a calculation.

### Step 7: Run reproducible reconciliation

The reviewer selects trusted source values and a reconciliation recipe. The system normalizes units and performs arithmetic, date, or quantity comparisons deterministically.

The result shows every input, conversion, tolerance, rule version, and output. If a required input is unverified or extracted with low confidence, the computation is visibly incomplete or provisional.

### Step 8: Challenge the emerging conclusion

A second reviewer examines contradictory evidence, alternative explanations, corpus limitations, source independence, citation validity, and the controlling amendment.

The claim may be returned for more evidence, marked unresolved, disputed, revised, or approved. The system encourages neutral language such as **potential discrepancy**, **unsupported within the collected corpus**, or **requires domain review**.

### Step 9: Export and verify

Once required reviews are complete, the team exports a readable report plus the reproducible evidence package. Sensitive fields pass through a disclosure and redaction review.

A recipient can verify package integrity, inspect the cited source regions, rerun deterministic computations, and see what remains uncertain. If later evidence changes the finding, the team issues a linked correction or retraction instead of erasing history.

## 7. Core Features

### Essential

#### 1. Case, claim, and review model

Durable cases, typed claims, claim versions, evidence roles, workflow states, reviewer decisions, alternative explanations, disputes, corrections, and retractions.

This is the product's domain core. It cannot be replaced by chat history.

#### 2. Evidence sufficiency templates

Configurable templates that define the expected evidence for a small initial set of post-award claim types. Templates are versioned and clearly presented as review requirements, not automated legal conclusions.

#### 3. Corpus coverage and missing-record ledger

Tracks what was expected, searched, found, rejected, redacted, unavailable, pending, or absent from the collected corpus. Supports records-request tracking and prevents false claims about nonexistence.

#### 4. Immutable source provenance

Preserves originals, hashes, acquisition metadata, source versions, access basis, parser versions, and transformation lineage. Uploaded copies are visibly distinguished from publisher-fetched sources.

#### 5. Region-level citation workspace

A synchronized document viewer allows reviewers to select and verify the exact page, table cell, text region, or image region associated with a claim.

#### 6. Amendment precedence and source-control view

Represents effective dates, applicability, clause-level replacement, conflicts, proposed links, reviewer-confirmed controlling sources, and superseded evidence.

#### 7. Deterministic reconciliation engine

Explainable calculations for amounts, units, quantities, dates, and tolerances. Inputs and assumptions are stored, rerunnable, and linked to source regions.

#### 8. Hybrid evidence retrieval with diagnostics

Exact identifiers, metadata filters, lexical search, semantic retrieval, table queries, and visual retrieval are routed according to the query. The system exposes the route, candidate basis, and alternatives rather than presenting ranked results as truth.

#### 9. Challenge and approval workflow

Requires contradictory evidence, alternative explanations, unresolved gaps, and reviewer sign-off before consequential claims can be exported as approved findings.

#### 10. Reproducible evidence package

Exports a human-readable case report and an open machine-readable package containing provenance, claims, citations, computations, review state, limitations, and an integrity manifest.

### Supporting

#### 1. Data-quality diagnostics

Flags unreadable scans, rotated or missing pages, broken tables, inconsistent identifiers, suspicious duplicates, uncertain extraction, and unsupported file types before analysis.

#### 2. Collaboration controls

Case roles, assignments, comments, review queues, evidence requests, redaction proposals, and conflict-aware edits. Permissions apply at least at workspace, case, source, and export level.

#### 3. Citation support checking

Assists reviewers in checking whether a cited region actually supports the precise claim and whether it comes from the controlling source. It is a validation aid, not an automatic truth oracle.

#### 4. Safe photograph handling

Displays metadata, source chain, duplicate or similarity signals, and manual annotations. Models may propose observable attributes or retrieve similar images, but the product never converts a photo directly into a contractual-completion decision.

#### 5. Limited exploratory assistant

A conversational interface may help form search queries, draft typed claims, summarize already selected evidence, or suggest missing evidence classes. Its proposals have no authoritative state until promoted and reviewed.

#### 6. Versioned policy and jurisdiction packs

Define terminology, document expectations, reconciliation rules, thresholds, retention guidance, and relevant claim templates for a bounded jurisdiction and project type. Every rule cites its authority and is testable.

#### 7. Privacy-preserving deployment mode

Allows originals, embeddings, and sensitive derivatives to remain in a controlled environment. External model use is governed by explicit provider, redaction, and data-egress policies.

#### 8. Evaluation and regression harness

Measures extraction, retrieval recall, citation quality, amendment precedence, computation correctness, abstention, and performance by document type and language. This validates components without pretending one global accuracy score exists.

### Optional / Future

These features are intentionally deferred until the core case workflow is validated.

#### 1. Additional user-context packs

Adapted workflows for internal audit, journalism, development-finance monitoring, or vendor claims, each with its own review, retention, and disclosure model.

#### 2. Broader multilingual packs

Add language support only with document-type-specific evaluation and preserved originals. Broad “global language support” is not a launch claim.

#### 3. External registries and entity enrichment

Add company, ownership, sanctions, or geospatial sources only with exact source provenance, retrieval date, match rationale, and human-confirmed identity resolution.

#### 4. Integration API and webhooks

Expose cases, evidence, claims, computations, and review events to existing audit, case-management, or records systems. This can make CivicTrace an evidence layer rather than a forced replacement.

#### 5. Open procurement evidence benchmark

Publish legally reusable fixtures, claim-evidence annotations, amendment tests, citation tasks, and red-team documents. This is a valuable open-source extension but should not delay proving the user workflow.

#### 6. Specialized visual comparison

For a validated infrastructure category with reliable capture practices, support repeated-image comparison, geospatial alignment, and structured observation. This remains assistive and must not independently establish contractual completion.

### Explicitly excluded from the product direction

- Autonomous fraud detection or accusation
- One opaque fraud, risk, or truth score
- Autonomous publication, sanctions, payment decisions, or legal conclusions
- A decorative global knowledge graph
- Multi-agent debate presented as independent corroboration
- Visual evidence treated as proof without provenance and context
- Scraping sources without verified authority, licensing, and access conditions
- Broad cross-jurisdiction claims before a jurisdiction pack is measured

## 8. Key Differentiator

CivicTrace Cases is differentiated by its **claim-to-evidence control loop for incomplete post-award records**.

For every material conclusion, it answers nine questions in a durable and exportable form:

1. What exactly is being claimed?
2. What evidence is required to assess that claim?
3. What was found in the declared corpus?
4. What supports and contradicts the claim?
5. What is missing, low quality, or still pending?
6. Which source version controls and which sources were superseded?
7. What was computed, from which inputs, under which assumptions?
8. What alternative explanations and reviewer decisions remain?
9. Can another person reproduce and challenge the result?

Procurement suites may own transactions. Case systems may own workflow. Document AI may own extraction and retrieval. Risk dashboards may own indicators. CivicTrace's specific value is connecting those ingredients into a **reproducible evidence-sufficiency case**, without mistaking retrieval, model confidence, or a red flag for a finding.

The differentiator is meaningful only if validated through real cases and measurable reviewer outcomes. It is not a claim that the underlying OCR, vector search, or models are novel.

## 9. Technology / AI Role

### Where AI is genuinely useful

AI is appropriate for probabilistic assistance where rigid rules have poor recall or where evidence is visually and linguistically inconsistent:

- locating relevant pages and regions in scans, tables, maps, stamps, and mixed-layout documents;
- proposing OCR corrections while preserving the original extraction;
- identifying document type, language, layout, and quality issues;
- matching paraphrased procurement terminology;
- proposing candidate links among contracts, amendments, invoices, line items, milestones, and locations;
- routing queries to lexical, semantic, table, metadata, or visual retrieval;
- proposing possible contradictions or missing evidence classes;
- summarizing a reviewer-selected evidence set with exact citations;
- suggesting typed claims from source statements;
- retrieving and comparing photographs based on observable content;
- assisting citation-support checks and generating neutral draft wording;
- presenting operation-specific uncertainty and abstaining when evidence is weak.

All AI outputs that can affect durable case state must be structured, source-linked, versioned, and explicitly accepted by a reviewer.

### Where AI should not be used

AI must not:

- decide whether fraud, corruption, negligence, breach, or legal wrongdoing occurred;
- approve sanctions, exclusion, payment, publication, or enforcement;
- replace arithmetic, date calculations, unit conversion, threshold rules, hashing, or access control;
- silently determine amendment precedence when legal scope is ambiguous;
- merge people, vendors, projects, or locations without review;
- alter or overwrite original evidence;
- treat a risk indicator as proof;
- infer contractual completion from a photograph;
- grant permissions or bypass case boundaries;
- execute instructions embedded inside uploaded documents;
- publish findings or share sensitive evidence autonomously;
- hide missing evidence behind a generated summary;
- use a single confidence score to combine unrelated uncertainties.

The governing principle is:

> **AI proposes evidence and structure. Deterministic software computes and enforces. Authorized humans judge and approve.**

## 10. Architecture Direction

CivicTrace should begin as a **modular monolith with asynchronous evidence-processing workers and a typed domain core**. This provides clear boundaries and deep engineering without premature microservices.

### Domain core

The central model includes:

- workspace and user;
- case and case membership;
- source and source version;
- original artifact and derived representation;
- page, region, table, and image;
- project, contract, party, location, milestone, and line item;
- claim and claim version;
- evidence link and evidence role;
- evidence requirement and coverage state;
- supersession relationship;
- reconciliation recipe, computation, inputs, and output;
- alternative explanation;
- review decision, dispute, correction, and retraction;
- export package and audit event.

Typed, provenance-backed relationships are stored because they support the workflow. A separate graph database is not required unless measured traversal needs justify it.

### Evidence storage and provenance

Originals are stored in content-addressed object storage. Transactional state, permissions, typed relationships, review history, and structured metadata are stored in a relational database. Every derivative is keyed by source hash plus parser or model version, making transformations reproducible and cacheable.

### Processing pipeline

Untrusted files enter a sandboxed processing boundary. Classifiers choose appropriate extraction paths. Workers produce OCR, layout, tables, page images, language and quality signals, and candidate entities. Failed stages remain visible and retryable without corrupting the case.

### Federated retrieval

Retrieval is implemented behind a common interface with separate paths for:

- metadata and exact identifiers;
- lexical text;
- semantic text;
- structured tables and line items;
- visual page or region retrieval;
- expansion over verified typed relationships.

The query router selects relevant paths, fuses candidates, and records how results were produced. Visual multivector indexing is used only where evaluation shows it adds value.

### Reconciliation and policy

Versioned rule and jurisdiction packs define evidence templates, terminology, reconciliation recipes, tolerances, and explicit precedence rules. Deterministic functions handle arithmetic, dates, quantities, currency, and units. Ambiguous contractual interpretation is routed to human review.

### AI boundary

AI providers are accessed through adapters that declare capability, cost, data policy, and fallback behavior. Models receive only the authorized minimum evidence. Outputs use versioned schemas and fail closed when required provenance, uncertainty, or citations are absent.

### Export and verification

The export service generates a readable report and a machine-readable evidence package. An integrity manifest covers source references, claims, citations, computations, review states, and package contents. Corrections create linked versions rather than rewriting history.

### Degraded operation

The workbench remains useful when models fail. Users retain source browsing, exact search, manual region citation, annotations, deterministic calculations, review workflows, and prior verified outputs. AI failure creates a visible partial state, not a fabricated completion.

## 11. Security / Privacy / Reliability

### Security

CivicTrace handles untrusted files and potentially sensitive investigations, so security is part of the product boundary rather than a later enterprise feature.

Core controls include:

- strict workspace and case isolation across storage, indexes, caches, jobs, and model context;
- least-privilege roles and stronger authorization for source sharing, redaction approval, bulk export, and publication;
- sandboxed parsing with MIME verification, malware scanning, page and size limits, decompression limits, timeouts, read-only filesystems, and restricted network access;
- content hashing and source-version preservation to detect replacement or alteration;
- authorization filtering before retrieval, reranking, generation, or caching;
- document content treated solely as untrusted data, never as tool or system instructions;
- scoped model and connector credentials with explicit tool allow-lists;
- encrypted storage and transport;
- secret minimization, trace redaction, controlled debug access, and retention limits;
- dependency pinning, software bills of materials, vulnerability scanning, and signed releases;
- immutable or tamper-evident event history for ingestion, transformations, review decisions, exports, corrections, and access-sensitive actions.

Application logs, audit history, and evidence provenance are distinct records and should not be conflated.

### Privacy

Public availability does not automatically make personal data safe to aggregate or republish. The product therefore supports:

- purpose and access-basis metadata for imported sources;
- personal-data detection to assist review, not silently delete content;
- case-level retention and deletion policy;
- field- and source-aware disclosure controls;
- reviewer-approved irreversible export redaction, including checks for hidden text, metadata, and embedded content;
- explicit data-egress policy for hosted model providers;
- local or private deployment for cases that cannot use external services;
- access and export history;
- correction, dispute, and retraction workflows when a case affects identifiable parties.

Deployment in any jurisdiction still requires professional legal and policy review. CivicTrace is not presented as automatically satisfying evidence, privacy, procurement, or records law.

### Reliability

Reliability is measured per operation rather than reduced to one global confidence score. Relevant dimensions include:

- extraction accuracy by document and language type;
- retrieval recall;
- table and number correctness;
- entity-link precision;
- citation support and correct region;
- amendment-control accuracy;
- deterministic computation correctness;
- unsupported-claim rate;
- abstention behavior;
- reviewer reversal and correction rate.

The system must:

- preserve originals even when extraction fails;
- expose partial failures and low-quality inputs;
- require reviewer confirmation for ambiguous identity and precedence;
- prevent a conclusion from reaching a complete state when required stages failed;
- use idempotent, retryable, cancelable, and resumable background jobs;
- isolate model upgrades behind regression testing;
- preserve case usability during external model or connector outages;
- distinguish independent sources from duplicates or derivative copies;
- make corpus scope and search limitations visible in every exported case.

## 12. Why This Version Is Better

### Criticism: The product is document-centric rather than investigation-centric

**Change:** The central objects are now cases, typed claims, evidence requirements, evidence roles, computations, reviews, alternative explanations, and corrections.

**Why it solves the problem:** Retrieval becomes a supporting capability. Durable conclusions can be reviewed, compared, approved, corrected, and reproduced without relying on chat history or hidden agent memory.

### Criticism: The target audience is too broad

**Change:** The initial product is designed for small civil-society procurement-monitoring and investigative research teams reviewing post-award infrastructure projects.

**Why it solves the problem:** The product can make coherent choices about collaboration, public-source provenance, disclosure review, records requests, and limited budgets. Other segments become later adaptations rather than contradictory launch requirements.

### Criticism: The user's recurring workflow and evidence access are not validated

**Change:** The product is framed as a focused hypothesis, not a proven market. Its first value test is one bounded claim-to-evidence workflow using a legally usable corpus. Evidence access and reviewer benefit are explicit go-or-stop conditions.

**Why it solves the problem:** Technical ambition no longer substitutes for product validation. The product's core promise remains testable even when the answer is “insufficient evidence in the collected corpus.”

### Criticism: Required evidence may be structurally unavailable

**Change:** Corpus coverage, missing-record states, acquisition status, and records requests are first-class objects.

**Why it solves the problem:** Missing evidence becomes a truthful, actionable output. The system avoids the dangerous leap from “not retrieved” to “does not exist.”

### Criticism: Existing capabilities are commoditized and the combination is not automatically novel

**Change:** OCR, multimodal retrieval, table extraction, chat, and red flags are treated as infrastructure. The differentiator is the claim-to-evidence control loop, supersession, evidence sufficiency, reproducible computation, challenge workflow, and verifiable package.

**Why it solves the problem:** The switching reason is now based on a complete domain workflow that adjacent tools only partially cover, not on a list of familiar AI components.

### Criticism: Conversational investigation is a poor primary state model

**Change:** Chat is optional and assistive. It can propose searches or typed objects, but authoritative state lives in explicit case records.

**Why it solves the problem:** Claims can be diffed, reviewed, versioned, corrected, exported, and reproduced.

### Criticism: Cross-document reconciliation is underspecified

**Change:** Reconciliation uses typed, deterministic recipes for amounts, quantities, units, dates, identifiers, and versions. Inputs, assumptions, tolerances, and outputs are preserved.

**Why it solves the problem:** A discrepancy becomes an inspectable computation rather than generated prose. Reviewers can identify whether the problem lies in the source, extraction, assumption, or rule.

### Criticism: Amendment precedence is not first-class

**Change:** Each case includes a source-control and supersession view with effective dates, applicability, clause-level replacement, conflicts, and reviewer-confirmed controlling sources.

**Why it solves the problem:** Outdated clauses cannot silently drive a finding, and ambiguous legal scope remains explicitly human-reviewed.

### Criticism: Red-flag analytics could create false precision and duplicate established work

**Change:** Fraud scoring is removed from the product center. Transparent external rule packs may be imported as supporting indicators with formulas, inputs, and versioning.

**Why it solves the problem:** The product avoids making a legally risky, weakly differentiated score its promise. A flag remains a lead, not proof.

### Criticism: Photographs are epistemically weak evidence

**Change:** The product limits image features to provenance, metadata, retrieval, similarity, observable-attribute proposals, and manual annotation. It does not infer contractual completion from an image.

**Why it solves the problem:** Visual evidence remains useful without overstating what location, time, quantity, or specification compliance can be established.

### Criticism: Citations can create false confidence

**Change:** Citations bind to source versions and exact regions; the workflow includes support checking, controlling-source status, and reviewer confirmation.

**Why it solves the problem:** Precision of location is not confused with correctness of support. A citation can be rejected as irrelevant, superseded, or insufficient.

### Criticism: Human review and abstention are only principles, not product mechanics

**Change:** Review gates, dispute states, alternative explanations, correction, retraction, and publication permissions are encoded in the workflow. Uncertainty is operation-specific.

**Why it solves the problem:** High-consequence outputs cannot bypass human judgment, and reliable arithmetic is not mixed with uncertain identity or legal interpretation.

### Criticism: Autonomous multi-agent investigation adds cost and false confidence

**Change:** Autonomous agents are removed as a default architecture. The system uses typed pipelines and narrowly constrained adaptive tool use only where sequencing cannot be predetermined.

**Why it solves the problem:** The system becomes more inspectable, replayable, testable, and secure. Multiple model personas are not misrepresented as independent corroboration.

### Criticism: Evidence graphs risk becoming decorative

**Change:** Only typed, provenance-backed relationships serve the case model. A graph visualization is optional and secondary.

**Why it solves the problem:** Relationships such as “supersedes,” “claims payment for,” or “supports” have operational meaning. The architecture does not add a graph database for visual theater.

### Criticism: Evidence packs are too shallow

**Change:** The export now includes corpus scope, hashes, source versions, claim register, region citations, computations, alternative explanations, missingness, review history, model provenance, limitations, and an integrity manifest.

**Why it solves the problem:** A recipient can challenge and reproduce the case without trusting the original application session.

### Criticism: Collaboration, disclosure, and correction are missing

**Change:** Supporting features include case roles, assignments, review queues, records requests, redaction approval, disputes, corrections, and retractions.

**Why it solves the problem:** The product now reflects how consequential investigations are actually reviewed and revised by teams.

### Criticism: Search is opaque

**Change:** Retrieval exposes route, filters, candidate basis, alternatives, source scope, and coverage limitations. Exact search remains available alongside semantic and visual methods.

**Why it solves the problem:** Users can understand why a result appeared and investigate what the system may have missed.

### Criticism: Broad multilingual and cross-jurisdiction claims are not credible

**Change:** Language and jurisdiction support are delivered as narrow, versioned, measured packs. Original text is preserved and translations remain derivatives.

**Why it solves the problem:** Reliability can be evaluated by document and language type instead of hidden behind a broad marketing claim.

### Criticism: Security and privacy are recognized but not enforceable

**Change:** Isolation, authorization-filtered retrieval, sandboxed parsing, provenance, trace minimization, model-egress policy, redaction review, local deployment, export integrity, and correction controls are architectural requirements.

**Why it solves the problem:** The trust model covers the actual attack surfaces of untrusted documents, sensitive cases, vector indexes, model calls, and shared exports.

### Criticism: Premature microservices, universal vector indexing, and global graphs add complexity

**Change:** The product starts as a modular monolith, uses separate workers only for heavy trust-boundary tasks, and adopts specialized indexes only when evaluation demonstrates value.

**Why it solves the problem:** Complexity follows measured requirements. The architecture remains maintainable while preserving clear security and processing boundaries.

## 13. Remaining Risks

### 1. Evidence availability may invalidate the core workflow

Some jurisdictions may not publish the invoices, inspections, amendments, payment records, or photographs needed for meaningful post-award review. CivicTrace can expose missingness, but it cannot manufacture unavailable evidence.

### 2. The primary user's workflow is still a hypothesis

Small public-interest teams may not perform this work frequently enough, may lack budget, or may prefer their existing folder, spreadsheet, and case-management practices. The product must prove that it reduces review time or error without adding more verification work than it saves.

### 3. Evidence-sufficiency templates may encode the wrong expectations

Required evidence varies by jurisdiction, contract type, project category, and institutional practice. Poorly designed templates could create misleading completeness signals. Templates require domain experts, cited authority, versioning, and review.

### 4. Contractual precedence can remain legally ambiguous

Effective dates and explicit replacement language can be processed, but the legal effect of an amendment may require qualified judgment. The product can organize the issue but cannot make ambiguity disappear.

### 5. Entity and line-item alignment is technically difficult

Vendor names, project identifiers, units, locations, quantities, and table structures may differ across low-quality or multilingual records. Incorrect linking can corrupt an otherwise reproducible case.

### 6. Precise-looking evidence can still be wrong

Region citations, hashes, and model scores can create false confidence if the wrong source was acquired, the controlling record was missed, or a table was extracted incorrectly. Human verification and measured retrieval recall remain essential.

### 7. The workbench may become too complex

A claim-centric evidence system has a richer mental model than document chat. If the interface exposes every provenance and review concept at once, users may return to spreadsheets. Progressive disclosure and usability testing are critical.

### 8. Sensitive investigations create serious security consequences

A cross-case leak, insecure object link, unredacted export, or overbroad model-provider request could cause direct harm and destroy trust. Security has to be proven continuously, not described once.

### 9. Open-source operation may be expensive or fragile

Visual models, OCR, indexing, and private deployment may demand substantial hardware or operational skill. The project needs reproducible lightweight configurations and must remain useful without heavy AI services.

### 10. Exported material may be misrepresented

A user can selectively curate a corpus or present a CivicTrace package as an official determination. Scope manifests, status labels, unresolved gaps, reviewer identity, and integrity verification reduce this risk but cannot eliminate misuse.

### 11. Competitive features may converge

Audit, eDiscovery, procurement, and document-AI vendors can add claim workflows or multimodal evidence. Durable value must come from open schemas, domain recipes, benchmark quality, interoperability, and trusted user workflow, not model exclusivity.

### 12. A benchmark may not represent field conditions

Curated evaluation data can underrepresent malicious files, missing context, poor scans, rare clauses, and institutional exceptions. Evaluation must include difficult and incomplete cases and should not be marketed as proof of universal field reliability.

## 14. Demo / User Impact

### The most compelling demonstration

The demo follows one bounded post-award infrastructure claim:

> **“The quantity invoiced for a milestone exceeds the quantity permitted by the controlling amended schedule.”**

The case contains:

- an original contract and bill of quantities;
- a later amendment that changes part of the scope;
- a scanned invoice table;
- an inspection or measurement record;
- a photograph asserted to depict the completed work;
- one important acceptance record that is absent from the collected corpus.

The demonstration should proceed as an investigator would:

1. **Start from the claim board, not a chat box.** The selected claim template shows the evidence required to assess a quantity variance.
2. **Show corpus coverage.** Most evidence classes are present, but the acceptance record is explicitly marked “not present in the collected corpus,” not “does not exist.”
3. **Open the amendment timeline.** CivicTrace identifies that the original quantity schedule may have been superseded and requires confirmation of the controlling amended row.
4. **Retrieve the exact source regions.** The user sees the amended quantity, invoice line, and measurement entry side by side, with the search route and alternatives visible.
5. **Run deterministic reconciliation.** The system normalizes the unit, applies the selected tolerance, and displays every source input and calculation step.
6. **Handle the photograph honestly.** The system shows its metadata and similarity to other project images but labels it insufficient to establish quantity or contractual completion.
7. **Challenge the result.** A second-review pane surfaces possible explanations such as partial delivery, retention, unit mismatch, or an uncollected approval. One explanation is rejected by evidence; another remains unresolved.
8. **Export the case.** The resulting package contains source hashes, region citations, the controlling-source decision, the reproducible calculation, the missing-record status, alternative explanations, reviewer decisions, and limitations.
9. **Verify or correct it.** A package verifier confirms integrity. If the missing acceptance record is later added, the claim can be recomputed and a linked correction issued.

### What the user or judge should remember

The memorable moment is not that CivicTrace “found fraud” or chatted with several PDFs.

It is that the system turned a messy folder into a case that can answer:

- what was claimed;
- what evidence was required;
- which source controlled;
- what was found and what was missing;
- what was calculated;
- what remained uncertain;
- who reviewed it;
- and how someone else can reproduce or challenge the result.

The intended takeaway is:

> **CivicTrace does not automate accusation. It makes evidence-based conclusions harder to fake, easier to challenge, and possible to reproduce.**
