# Deep Research: CivicTrace AI

**Working hypothesis under review:** A multimodal procurement and infrastructure evidence auditor that ingests tenders, contracts, invoices, inspection reports, expenditure tables, amendments, completion certificates, and site photographs; supports citation-backed investigation; reconciles claims across artifacts; and produces auditable evidence packs.

**Research date:** 7 September 2026  
**Status:** Pre-design research. This document is not a PRD and does not recommend a final product design.

## Executive Summary

The underlying problem is real and consequential: public procurement records are fragmented across structured notices, PDFs, scans, tables, images, transaction systems, and local workflows. The OECD identifies siloed systems, outdated infrastructure, limited digital skills, and resistance to change as barriers to the digital transformation of procurement. The Open Contracting Partnership (OCP) provides standardized data and 73 documented red-flag indicators, confirming that procurement risk analysis is already a mature practice rather than a novel concept. [OECD, 2025](https://www.oecd.org/en/publications/digital-transformation-of-public-procurement_79651651-en.html) [OCP Red Flags Guide, 2024](https://www.open-contracting.org/resources/red-flags-in-public-procurement-a-guide-to-using-data-to-detect-and-mitigate-risks/)

The proposed product is **not novel at the capability level**. Contract analytics, obligation tracking, spend analytics, invoice matching, procurement risk detection, full-lifecycle procurement systems, visual-document RAG, and evidence graphs already exist separately. Icertis offers AI-native contract intelligence and procurement-specific obligation and risk analysis. KPMG Contract IQ explicitly compares supplier transactions with contractual commitments. ProcureForce is developing a government procurement platform with workflow support and an audit trail. SAS markets procurement fraud, waste, and abuse detection. Open-source projects such as ViDoRAG, VDocRAG, ColPali, and visual-rag-toolkit already implement core multimodal retrieval patterns. [Icertis](https://www.icertis.com/solutions/departmental-solutions/procurement/) [KPMG Contract IQ](https://kpmg.com/us/en/capabilities-services/advisory-services/procurement/kpmg-contract-iq.html) [ProcureForce](https://www.procureforce.net/software.html) [ViDoRAG](https://github.com/Alibaba-NLP/ViDoRAG)

The plausible opportunity is narrower: an **evidence-first, multimodal investigation layer for fragmented public infrastructure records**, aimed initially at auditors, civil-society monitors, investigative researchers, or small oversight teams that cannot buy or implement enterprise source-to-pay and contract-lifecycle platforms. Its value would depend less on “chat with documents” and more on source provenance, cross-document reconciliation, supersession logic, visual evidence retrieval, deterministic calculations, reproducible findings, and human review.

Technical feasibility is high for a bounded prototype and moderate for a dependable product. The components exist, but accuracy, data access, document quality, legal interpretation, multilingual OCR, table alignment, and operational trust are significant constraints. A one-engineer build can credibly demonstrate a narrow corpus and a measured workflow. It cannot credibly promise general fraud detection, legal conclusions, or production-grade coverage across jurisdictions in one to three months.

---

## Research Method and Evidence Discipline

This report separates statements into three categories:

- **Verified fact:** directly supported by an authoritative or primary source.
- **Inference:** a reasoned conclusion from the cited evidence, not independently validated user research.
- **Unknown:** a question requiring interviews, data sampling, legal review, or experiments.

Vendor capability claims are treated as claims about documented product positioning, not independent proof of performance. Quantitative performance claims from vendor marketing are not used as established facts unless independently validated.

---

# 1. Problem

## 1.1 Exact problem the idea is trying to solve

CivicTrace hypothesizes that reviewers cannot efficiently establish a reliable, traceable account of a procurement or infrastructure project because relevant evidence is distributed across heterogeneous artifacts and systems. The proposed system tries to reduce the work of finding, linking, comparing, and citing those artifacts.

The practical job is not simply answering a question about one PDF. It is closer to:

1. Identify the controlling contract, amendment, or policy.
2. Locate the relevant clause, table row, invoice line, inspection record, or photograph.
3. determine whether evidence agrees across sources.
4. Perform exact calculations or date comparisons.
5. Preserve provenance so another reviewer can reproduce the conclusion.
6. Distinguish a verified discrepancy from a suspicion or allegation.

**Inference:** The highest-value problem is evidence reconciliation and reviewability, not conversational access. A chatbot is only an interface to that job.

## 1.2 Who experiences the problem

OCDS guidance explicitly identifies journalists, civil-society organizations, policymakers, and auditors as stakeholders with different procurement-data objectives. It also lists value-for-money tracking, competition analysis, integrity monitoring, and milestone or service-delivery tracking as common goals. [OCDS implementation guidance](https://standard.open-contracting.org/latest/en/guidance/design/)

Potential users therefore include:

- Government internal auditors and procurement oversight units
- Supreme audit institutions and inspectorates
- Civil-society procurement monitors
- Investigative journalists and research organizations
- Infrastructure program-management offices
- Procurement and contract-management teams
- Development-finance monitoring teams
- Vendors validating payments, deliverables, or contractual obligations

**Unknown:** Which group has the strongest willingness and authority to adopt a new tool. Public-sector auditors have high need but long procurement and security cycles. Journalists and civil-society teams may be easier to reach but may have low budgets.

## 1.3 Significance and frequency

OCP states that public contracting is worth an estimated US$13 trillion annually and that procurement systems are vulnerable to waste, abuse, inefficiency, and corruption. OCP also emphasizes that red flags indicate potential risk, not proof of wrongdoing. [OCP Red Flags Guide](https://www.open-contracting.org/wp-content/uploads/2024/12/OCP2024-RedFlagProcurement-1.pdf)

The OECD describes procurement digital transformation as moving toward end-to-end integration, emerging technologies, and data-informed decision-making, while noting persistent barriers including siloed systems, outdated infrastructure, limited digital skills, and resistance to change. [OECD digital transformation report](https://www.oecd.org/en/publications/digital-transformation-of-public-procurement_79651651-en.html)

**Verified fact:** The domain is economically significant and recognized by international bodies as vulnerable to integrity and efficiency problems.

**Unknown:** The frequency of the specific CivicTrace workflow, such as comparing a progress photograph with a milestone claim, is not established by the sources reviewed. It must be measured with target users.

## 1.4 How people currently deal with it

Current approaches include:

- E-procurement and source-to-pay systems for transactions and approvals
- Contract lifecycle management systems for clauses, obligations, renewals, and workflows
- ERP and accounts-payable controls for purchase order and invoice matching
- Search, spreadsheets, shared drives, and manual document review
- Business-intelligence dashboards and rules-based red-flag analytics
- OCDS-based data publication and analysis
- Audit sampling, site inspections, and human legal or technical review
- Point AI tools for OCR, extraction, contract review, and summarization

OCDS defines a common model for publishing data and documents across the contracting process, but its guidance acknowledges that some contracting data remains on paper, in local spreadsheets, or in unstructured documents. [OCDS standard](https://standard.open-contracting.org/latest/en/) [OCDS design guidance](https://standard.open-contracting.org/latest/en/guidance/design/)

**Inference:** The problem persists where structured procurement systems stop at notices or transactions while material execution evidence remains outside them.

## 1.5 Why the problem remains poorly solved

Evidence points to five structural causes:

1. **Fragmented systems and formats.** OECD identifies siloed systems and outdated infrastructure as barriers. [OECD](https://www.oecd.org/en/publications/digital-transformation-of-public-procurement_79651651-en.html)
2. **Data availability and quality vary by jurisdiction.** The OCP Data Registry documents source coverage, fields, linked documents, and known quality issues for each dataset. [OCP Data Registry](https://data.open-contracting.org/)
3. **Documents are visually rich.** Hugging Face notes that text retrieval cannot fully handle charts, tables, and visuals, while generic image retrieval lacks document granularity. [Hugging Face Visual Document Retrieval](https://huggingface.co/docs/transformers/v5.14.0/en/tasks/visual_document_retrieval)
4. **Risk signals are not conclusions.** OCP frames red flags as risk indicators, which means expert interpretation and due process remain necessary. [OCP Red Flags](https://www.open-contracting.org/resources/red-flags-in-public-procurement-a-guide-to-using-data-to-detect-and-mitigate-risks/)
5. **Institutional adoption is not only technical.** OECD highlights skills and resistance-to-change barriers, so a technically accurate tool can still fail organizationally. [OECD](https://www.oecd.org/en/publications/digital-transformation-of-public-procurement_79651651-en.html)

---

# 2. Existing Solutions and Competition

## 2.1 Enterprise procurement and contract platforms

### Icertis Contract Intelligence

**What it does:** Icertis describes an AI-native contract platform covering drafting, negotiation, structured contract operations, analytics, procurement commitments, obligations, milestones, renewals, and risk analysis. [Icertis platform](https://www.icertis.com/) [Icertis procurement solution](https://www.icertis.com/solutions/departmental-solutions/procurement/)

**Who uses it:** The vendor targets large enterprises, public-sector organizations, procurement teams, legal teams, and other contract-heavy functions.

**Strengths:** Mature contract lifecycle, workflows, controls, integrations, structured obligations, and enterprise positioning.

**Weaknesses or limits supported by evidence:** Its documented focus is contracts and enterprise contract operations. The reviewed official pages do not establish deep analysis of site photographs or open, cross-jurisdiction public evidence.

**What it does not demonstrably solve:** The sources reviewed do not show a public-interest workflow combining visual infrastructure evidence, scans, external procurement notices, inspection records, and reproducible public evidence packs.

**Overlap:** High for contract intelligence and obligations; medium for cross-document investigation; unverified for visual infrastructure evidence.

### KPMG Contract IQ

**What it does:** KPMG states that Contract IQ continuously evaluates supplier transactions against contractual commitments to identify value leakage, overbilling, commercial ambiguity, and supplier-performance risk. [KPMG Contract IQ](https://kpmg.com/us/en/capabilities-services/advisory-services/procurement/kpmg-contract-iq.html)

**Who uses it:** Enterprise procurement leaders and advisory clients.

**Strengths:** Direct overlap with post-signature reconciliation, where CivicTrace expects to compare transactions, invoices, and obligations.

**Weaknesses:** The reviewed source positions it as an advisory-backed enterprise offering. Public pricing, implementation access, and suitability for civil-society users are not established.

**What it does not demonstrably solve:** Open-data investigations or multimodal site-evidence review are not documented on the reviewed page.

**Overlap:** High for contract-to-transaction analysis; medium for evidence review; low or unknown for public visual evidence.

### Coupa, SAP Ariba, GEP, Ivalua, JAGGAER and similar suites

**What they do:** These categories cover sourcing, purchasing, supplier management, contract management, invoicing, and spend analytics. The market is established, and multiple suites include AI-assisted analytics. [Procurement software market overview](https://www.viewpointanalysis.com/post/procurement-ai-software-options-2026)

**Who uses them:** Mid-sized and large organizations with formal procurement operations.

**Strengths:** Deep workflow integration and access to transaction data.

**Weaknesses:** Suite analytics are often strongest within their own data environments; cross-source public evidence and visually rich legacy documents are a different problem. This limitation is partly an inference and should be validated product by product.

**Overlap:** Medium to high for procurement workflows and spend analytics; lower for open evidence and multimodal investigation.

### ProcureForce

**What it does:** ProcureForce describes a government-focused platform in beta that covers requisition, solicitation, evaluation, award, contract management, compliance tracking, and a time-stamped audit trail. [ProcureForce](https://www.procureforce.net/software.html)

**Who uses it:** Intended for government procurement teams.

**Strengths:** Public-procurement workflow specialization, structured evaluation, and auditability.

**Weaknesses:** The product is explicitly described as in beta or active development, so market maturity and delivered scope remain uncertain.

**What it does not demonstrably solve:** The reviewed page does not establish multimodal retrieval over legacy project records or visual validation of infrastructure progress.

**Overlap:** High in public-procurement workflow; medium in audit trails; uncertain in post-award multimodal evidence.

## 2.2 Fraud, integrity, and red-flag analytics

### SAS procurement integrity analytics

**What it does:** SAS describes data and AI approaches for detecting procurement fraud, waste, and abuse patterns such as duplicate invoices, ghost vendors, fake invoices, and overbilling. [SAS procurement integrity paper](https://www.sas.com/content/dam/sasdam/documents/20250124/public-procurement-integrity-at-risk-data-and-ai-can-strengthen-the-procure-to-pay-life-cycle.pdf)

**Who uses it:** Government and public-health organizations are named in the source.

**Strengths:** Transactional analytics, risk detection, and enterprise scale.

**Weaknesses:** The source is vendor-authored. Independent performance, false-positive rates, and visual-document capabilities are not established.

**Overlap:** High for risk detection; medium for cross-system analysis; unknown for citation-backed multimodal evidence.

### OCP red flags and OCDS workflows

**What they do:** OCP provides the OCDS common data model, a global data registry, and a methodology containing 73 red-flag indicators with formulas and examples. [OCDS](https://standard.open-contracting.org/latest/en/) [OCP Red Flags](https://www.open-contracting.org/resources/red-flags-in-public-procurement-a-guide-to-using-data-to-detect-and-mitigate-risks/) [OCP Data Registry](https://data.open-contracting.org/)

**Who uses them:** Governments, civil society, journalists, policymakers, auditors, researchers, and software developers.

**Strengths:** Open standard, transparent methodology, reproducibility, global ecosystem, and explicit treatment of red flags as potential risks.

**Weaknesses:** OCDS coverage and data quality vary. It does not by itself interpret every attached scan, photograph, or unstructured implementation record.

**Overlap:** Very high for data model, risk indicators, and transparency. CivicTrace should not claim originality for those capabilities.

### Bluetail and Silvereye

The Open Contracting Digital Buying Guide describes Silvereye as a web tool and API for creating and storing OCDS notices. It describes Bluetail as an example combining contracting, beneficial-ownership, and people data to flag situations for investigation. [Open Contracting Digital Buying Guide](https://digitalbuying.open-contracting.org/en/resources/software-and-standards/)

**Overlap:** High for structured data integration and relationship-based flags; low for multimodal page retrieval.

## 2.3 Visual-document RAG and open-source building blocks

### ColPali and ColVision models

ColPali constructs multivector representations of document images and queries for late-interaction retrieval. Its repository now recommends Sentence Transformers for new work because the original ColPali Engine package is deprecated. [ColPali repository](https://github.com/illuin-tech/colpali)

**Strengths:** Direct processing of visual document pages and avoidance of some brittle layout-parsing pipelines.

**Weaknesses:** Retrieval is not auditing. It does not provide domain semantics, legal supersession, calculations, access control, or adjudication.

**Overlap:** Very high at the retrieval layer; low at the full product layer.

### VDocRAG and ViDoRAG

VDocRAG proposes retrieval and generation directly over varied document images and reports stronger performance than conventional text RAG on its benchmark. ViDoRAG adds hybrid retrieval and iterative multi-agent reasoning over visually rich documents. [VDocRAG paper](https://arxiv.org/abs/2504.09795) [ViDoRAG paper](https://arxiv.org/abs/2502.18017) [ViDoRAG code](https://github.com/Alibaba-NLP/ViDoRAG)

**Strengths:** Research-backed multimodal retrieval and relevant benchmark resources.

**Weaknesses:** Research frameworks are not complete procurement products. Reported benchmark gains do not establish accuracy on noisy public infrastructure records.

**Overlap:** High for core multimodal RAG and agents. CivicTrace cannot claim that combining visual retrieval with agents is novel.

### visual-rag-toolkit

This open-source project supports PDF-to-image ingestion, ColPali-family embeddings, Qdrant indexing, multistage retrieval, retries, and evaluation scripts. [visual-rag-toolkit](https://github.com/Ara-Yeroyan/visual-rag-toolkit)

**Overlap:** High for a proposed technical pipeline; low for procurement-domain workflows.

## 2.4 Data platforms and APIs

### Open Contracting Data Registry

OCP makes OCDS datasets from more than 100 publishers discoverable and downloadable in JSON, Excel, and CSV, while documenting coverage and known quality issues. [OCP Data Registry](https://data.open-contracting.org/)

### TED APIs and Open Data

The European Union's TED Search API supports searching and retrieving published procurement notices and bulk XML downloads without authentication. TED also provides validation, publication, visualization, and developer resources. Its Open Data Service publishes procurement information as a knowledge graph accessible through SPARQL. [TED Search API](https://docs.ted.europa.eu/api/latest/search.html) [TED API overview](https://docs.ted.europa.eu/api/latest/intro.html) [TED Open Data Service](https://data.ted.europa.eu/)

### Government e-Marketplace, India

GeM is India's national public procurement portal and exposes public bid and contract browsing through its web portal. The reviewed official source did not document a general public developer API. Therefore, automated bulk acquisition from GeM must not be assumed. [GeM official portal](https://gem.gov.in/)

**Inference:** For a portfolio implementation, TED and OCDS provide clearer lawful, documented machine-access paths than relying on scraping GeM.

---

# 3. Opportunity Gap

## 3.1 What is already solved

The following are established capabilities:

- Contract extraction, clause search, summaries, playbook comparison, obligations, and renewals
- Source-to-pay workflow, approvals, supplier management, invoice processing, and spend analytics
- Rules-based procurement red flags and standardized OCDS analysis
- Entity and relationship linking across structured procurement data
- Visual document retrieval and multimodal RAG
- Table extraction and document question answering
- Audit logs and human approval workflows
- Procurement notice APIs and open-data knowledge graphs in some jurisdictions

A product that merely combines these labels is not defensibly novel.

## 3.2 What appears poorly solved

**Evidence-supported gap:** Structured data standards do not eliminate paper, spreadsheets, scans, and unstructured evidence. Visual-document research proves that diagrams, tables, and layout require methods beyond conventional text retrieval. [OCDS guidance](https://standard.open-contracting.org/latest/en/guidance/design/) [Hugging Face Visual Document Retrieval](https://huggingface.co/docs/transformers/v5.14.0/en/tasks/visual_document_retrieval)

**Inference requiring validation:** Smaller oversight teams may lack a tool that combines open procurement data with attached project documents, visual evidence, exact reconciliation, reproducible citations, and a low-cost review workflow.

## 3.3 What remains genuinely unresolved

The research supports a potential unresolved problem, not a proven empty market:

- Reliable comparison of **contractual claims, payment records, inspections, and visual execution evidence** across poorly digitized public project files
- Reproducible, claim-level evidence packs usable by non-enterprise oversight teams
- Robust multilingual and low-quality-scan handling with calibrated abstention
- Transparent distinction between data-quality errors, contractual exceptions, administrative delay, and suspicious patterns
- Cross-document supersession, such as amendments replacing earlier terms, with source-exact proof
- Evaluation datasets grounded in real procurement evidence rather than generic DocVQA benchmarks

## 3.4 Underserved users

The strongest hypothesized underserved segment is:

> Small public-interest oversight teams that investigate post-award project execution using public records but lack integrated access to enterprise procurement systems.

Examples include civil-society monitors, investigative research teams, local audit units, and development-project monitors.

**Unknown:** Budget, procurement authority, acceptable false-positive rate, and whether evidence access is sufficient to make the product useful.

## 3.5 Potential differentiation

Meaningful differentiation is plausible only if demonstrated through evidence:

1. **Post-award, multimodal execution evidence** rather than generic contract review.
2. **Claim-level provenance and reproducibility** rather than opaque risk scores.
3. **Open-data plus unstructured-document fusion** rather than dependence on one enterprise suite.
4. **Deterministic reconciliation** for money, quantity, dates, and units.
5. **Human-review workflow and calibrated abstention** rather than automated allegation.
6. **Measured performance on a real procurement benchmark** rather than generic RAG claims.

If these are not delivered and evaluated, the idea collapses into an existing document-intelligence or procurement-analytics category.

---

# 4. Technical Feasibility

## 4.1 Feasible components

### Data acquisition

- OCDS publishers and OCP bulk datasets provide structured releases and linked documents where available. [OCP Data Registry](https://data.open-contracting.org/)
- TED Search API supports expert search and bulk XML retrieval without authentication. [TED Search API](https://docs.ted.europa.eu/api/latest/search.html)
- TED Open Data supports RDF knowledge-graph queries through SPARQL. [TED Open Data](https://data.ted.europa.eu/)
- User-supplied files can be imported where the user has legal access and authority.

### Document retrieval

Hugging Face documents ColPali-based visual document retrieval and recommends vector databases for large-scale cases. [Hugging Face](https://huggingface.co/docs/transformers/v5.14.0/en/tasks/visual_document_retrieval)

Qdrant supports multivector representations suitable for ColPali, ColQwen, and ColBERT-style retrieval. Its own scaling guide warns that these representations are computationally intensive and require optimization. [Qdrant multivector guide](https://qdrant.tech/documentation/tutorials-search-engineering/pdf-retrieval-at-scale/)

### Document QA and structured extraction

Document QA, OCR, table detection, token classification, image captioning, and visual QA models are available through Hugging Face and other open-source ecosystems. These capabilities make a bounded prototype feasible. They do not guarantee domain accuracy.

### Infrastructure

A practical implementation can use object storage, PostgreSQL, a lexical index, a vector database, GPU-backed workers, an API layer, and an observability platform. Authentication can use OpenID Connect and role-based access control. These are engineering recommendations, not facts derived from a specific procurement requirement.

## 4.2 Hidden constraints

### Acquisition rights and platform restrictions

An accessible website is not automatically a licensed bulk-data API. GeM's official portal was found, but a public developer API was not verified in the reviewed source. Scraping must therefore remain out of scope unless terms, robots policy, rate limits, and legal authority are reviewed.

### Missing implementation evidence

Procurement notices may be public while invoices, inspection reports, payment records, or photographs are absent, delayed, redacted, or stored in different systems. The tool cannot reconcile evidence it cannot legally access.

### Document quality

Scans may be rotated, handwritten, multilingual, low resolution, or contain complex tables. OCR confidence is not equivalent to correctness, and layout models can fail on unfamiliar templates.

### Cross-document identity

Project names, contract IDs, vendor names, line items, units, and dates can vary. Entity resolution needs deterministic identifiers where possible and probabilistic matching only with review.

### Legal and contractual semantics

Determining which amendment controls, whether a deviation is permitted, or whether a payment is improper may require legal interpretation and jurisdiction-specific rules. The system should retrieve and compare evidence, not issue binding conclusions.

### Multivector cost

Qdrant notes that visual retrieval models can generate hundreds to more than one thousand vectors per page, making naïve index construction expensive. [Qdrant](https://qdrant.tech/documentation/tutorials-search-engineering/pdf-retrieval-at-scale/)

### Evaluation-data scarcity

Generic DocVQA and visual-document benchmarks do not represent procurement-specific supersession, invoice reconciliation, or site-evidence tasks. A manually labeled corpus is required.

### One-engineer scope

**Feasible in one to three months:** A narrow data source, one project type, ingestion, hybrid retrieval, citation viewer, several deterministic checks, an evaluation set, and traceable agent execution.

**Not credible in one to three months:** General fraud detection, nationwide coverage, production legal compliance across jurisdictions, enterprise integrations, broad multilingual reliability, high-stakes automated decisions, or independently validated audit-grade accuracy.

---

# 5. AI Opportunity

## 5.1 Where AI genuinely adds value

- Visual retrieval over scans, tables, maps, stamps, and mixed-layout pages
- OCR correction and layout-aware evidence extraction
- Semantic matching where procurement terminology varies
- Query routing among text, image, table, and metadata evidence
- Entity extraction and candidate record linkage
- Summarizing a bounded evidence set with citations
- Identifying possible contradictions for human review
- Captioning and retrieving site photographs, subject to domain validation
- Prioritizing review candidates when transparent rules alone have insufficient recall

Research on VDocRAG and ViDoRAG supports the premise that visually rich documents benefit from multimodal retrieval and reasoning beyond conventional text RAG. [VDocRAG](https://arxiv.org/abs/2504.09795) [ViDoRAG](https://arxiv.org/abs/2502.18017)

## 5.2 Where deterministic software is better

- Arithmetic and totals
- Date differences and deadline calculations
- Currency and unit normalization
- Exact duplicate detection
- Three-way matching where structured keys exist
- Threshold-based red flags defined by OCP or policy
- Authorization and access control
- Document hashes and chain of custody
- Version and supersession rules when explicit fields exist
- Audit logging
- Final enforcement or legal determinations

The right architecture is not “an agent decides everything.” AI should propose evidence and structured candidates; deterministic code should calculate; authorized humans should decide consequential outcomes.

## 5.3 Accuracy and reliability limitations

- Retrieval can omit the controlling page.
- OCR can corrupt names, values, decimal points, dates, and units.
- Generative models can cite an irrelevant page or synthesize an unsupported connection.
- Table extraction can shift headers or merge cells incorrectly.
- Image captions can overstate what is visible.
- A newer amendment may supersede apparently relevant evidence.
- Risk models can encode historical bias or data-quality artifacts.
- High benchmark performance does not establish field reliability.

Therefore, evaluation must separately measure retrieval recall, extraction accuracy, calculation accuracy, citation correctness, unsupported-claim rate, abstention quality, and human review outcomes.

## 5.4 Cost and latency

Visual embeddings are heavier than single-vector text embeddings. Qdrant documents the scale challenge of hundreds of vectors per page and warns against naïve multivector indexing. [Qdrant](https://qdrant.tech/documentation/tutorials-search-engineering/pdf-retrieval-at-scale/)

**Implications:** Batch offline ingestion, pooled first-stage retrieval, exact reranking on a smaller candidate set, caching, and query routing are likely necessary. These are engineering inferences to be benchmarked, not guaranteed solutions.

## 5.5 Risks of incorrect AI decisions

Incorrect flags can harm vendors, officials, and institutions. Missed evidence can create false assurance. An unsupported allegation can create legal and reputational exposure. The product should use terms such as “potential discrepancy” or “evidence gap,” expose the underlying sources, and require human confirmation.

---

# 6. Security, Privacy, and Legal

## 6.1 Security risks

- Indirect prompt injection embedded in tenders or uploaded PDFs
- Malicious file uploads, archive bombs, and parser exploits
- Cross-tenant data leakage
- Unauthorized retrieval of confidential bids or personal data
- Poisoned documents designed to alter risk analysis
- Citation spoofing or source replacement
- Model-provider retention of sensitive content
- Secrets or personal information appearing in traces
- Excessive agent permissions
- Supply-chain risks in OCR, model, and parsing dependencies

Minimum controls should include sandboxed parsing, file-type validation, malware scanning, content hashing, immutable source references, least-privilege roles, tenant isolation, encrypted storage and transit, provider data-processing reviews, redaction in logs, tool allow-lists, and audit trails. These are security recommendations requiring threat modeling and implementation verification.

## 6.2 Privacy

Public procurement records can still contain personal data such as names, signatures, contact details, bank information, or identification numbers. “Publicly accessible” does not mean unrestricted reuse for every purpose.

India's Digital Personal Data Protection Act, 2023 governs processing of digital personal data and establishes obligations for data fiduciaries and rights for data principals. The Act's applicability, commencement of particular provisions, exemptions, and implementing rules must be checked for the intended deployment. [Official DPDP Act PDF](https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf)

For the EU, GDPR can apply to personal-data processing. The EU AI Act uses a risk-based framework and entered into force on 1 August 2024, with obligations depending on system classification and use. [European Commission AI Act overview](https://digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai) [EDPS AI Act overview](https://www.edps.europa.eu/artificial-intelligence/artificial-intelligence-act_en)

## 6.3 Legal and policy concerns

- Copyright and database rights for documents and compiled datasets
- Website terms governing scraping and automated access
- Procurement confidentiality and bid-secrecy rules
- Records-retention and public-record obligations
- Defamation and reputational harm from unsupported allegations
- Evidence admissibility and chain-of-custody requirements
- Cross-border transfers to hosted model providers
- Government cloud and data-residency requirements
- Accessibility and language obligations
- Automated-decision and human-oversight requirements where outputs materially affect people or organizations

**Requires professional verification:** Exact legal classification, lawful basis for processing, retention limits, disclosure rules, and whether a deployment is subject to sector or jurisdiction-specific procurement law. This report is not legal advice.

## 6.4 Abuse cases

- Targeting a vendor or official with selectively framed evidence
- Mass profiling of individuals from procurement records
- Fabricating “audit findings” using altered source documents
- Competitive intelligence using confidential bids
- Automated blacklisting based on noisy risk signals
- Political misuse of unverified allegations
- Denial-of-service through oversized document ingestion

The product should never convert a model score directly into sanctions, exclusion, accusation, or publication without authorized human review.

---

# 7. Product and User Research

## 7.1 Strongest target-user hypothesis

The strongest initial hypothesis is a **small oversight or investigative team reviewing post-award public infrastructure projects from fragmented public or lawfully obtained records**.

This group is stronger than a generic procurement buyer because enterprise buyers already have mature source-to-pay and CLM alternatives. It is stronger than the general public because the workflow requires domain knowledge and sustained investigation.

## 7.2 User motivations

- Reduce time spent locating and cross-referencing evidence
- Avoid missing an amendment, invoice, inspection, or contradictory record
- Reproduce findings for supervisors, editors, auditors, or legal review
- Prioritize a large corpus for limited human attention
- Preserve a transparent record of how a finding was assembled
- Work across scans, tables, and images without specialist data engineering

These are hypotheses grounded in the documented stakeholder goals of tracking value, integrity, competition, and service delivery, but they need interviews. [OCDS design guidance](https://standard.open-contracting.org/latest/en/guidance/design/)

## 7.3 Existing behavior

Likely current behavior includes portal search, downloading files, spreadsheets, manual highlighting, shared folders, BI tools, and expert review. The specific frequency and frustration of each behavior were not established in the reviewed sources.

## 7.4 Adoption barriers

- Lack of access to complete execution evidence
- Distrust of AI-generated findings
- High consequence of false positives
- Requirement to explain every conclusion
- Security review and procurement cycles
- Need for local-language and local-law support
- Integration with existing records systems
- Training and change-management burden
- Limited budgets among civil-society users
- Fear that a tool will replace professional judgment
- Vendor concern about due process and correction mechanisms

OECD's documented barriers around skills and resistance to change reinforce the organizational side of this risk. [OECD](https://www.oecd.org/en/publications/digital-transformation-of-public-procurement_79651651-en.html)

## 7.5 Potential value proposition

A research-level value proposition is:

> Find and reconcile the evidence behind a public project's contractual, financial, inspection, and visual claims, with every conclusion traceable to its source.

This is more defensible than “detect procurement fraud with AI.” Fraud detection is already an established category, and automated accusation would create severe trust and legal risks.

## 7.6 Reasons users might reject it

- “The necessary records are not available.”
- “Our ERP or CLM already does enough.”
- “The system creates more false leads than it resolves.”
- “We cannot upload this data to an external model provider.”
- “The citations look precise but are semantically wrong.”
- “Our findings must be legally defensible, not merely plausible.”
- “The project uses unfamiliar terms, languages, or document formats.”
- “Integration and annotation cost exceed saved review time.”

---

# 8. Hackathon Evaluation

## Problem quality

Strong. Public-procurement oversight is consequential, and the fragmentation of systems and documents is supported by OECD and OCP sources.

## Novelty

Moderate to weak at the feature level. Contract intelligence, procurement analytics, risk flags, knowledge graphs, multimodal RAG, and agents all exist. Novelty depends on a narrow combination of post-award public infrastructure evidence, full provenance, and real-data evaluation.

## Differentiation

Potentially moderate, but unproven. A generic demo would overlap heavily with Icertis, KPMG Contract IQ, SAS, ProcureForce, OCDS dashboards, and visual-RAG frameworks.

## Technical depth

High if the demo includes hybrid visual and textual retrieval, page-region citations, deterministic reconciliation, amendment supersession, agent traces, an evaluation harness, and security controls. Low if it is only a document upload plus chat interface.

## User impact

Potentially high, but dependent on data access and workflow fit. No user study was found to establish time savings or adoption.

## Demo potential

High. A compelling demo can show a contract amendment, invoice table, inspection record, and photograph converging into one reproducible evidence finding. The demo must not claim wrongdoing.

## Judge appeal

Likely strong for AI-engineering judges because it visibly combines multimodal retrieval, tool use, evaluation, and observability. Domain judges may challenge legal interpretation, false positives, and access to real implementation data.

## Honest verdict

The idea deserves a **narrow research prototype**, not immediate broad product investment. The problem is stronger than the initial solution claim. Pursuit is justified only if early evidence shows that target users possess enough accessible records and that multimodal reconciliation materially outperforms their current workflow.

---

# 9. Opportunity Directions

These are research findings, not product redesigns.

## 9.1 Post-award execution evidence

Most established procurement suites emphasize sourcing, contracting, spend, and transactions. The less clearly documented space is linking contract obligations to inspection artifacts, public progress records, and visual evidence.

## 9.2 Evidence quality and missingness

A valuable finding may be that a required artifact is absent, inconsistent, superseded, or untraceable. Missing-evidence analysis may be safer and more defensible than “fraud detection.”

## 9.3 Open-data normalization

OCDS and TED provide structured foundations, but linked documents and execution evidence still vary. Tools that measure completeness, normalize identifiers, and expose provenance could create value even before generative AI is added.

## 9.4 Procurement-specific evaluation

There is a research gap between generic visual-document benchmarks and real procurement jobs such as amendment precedence, invoice-to-schedule reconciliation, and evidence sufficiency. A high-quality evaluation corpus could itself become a meaningful open-source contribution.

## 9.5 Human-centered investigation

The strongest workflow may be assisting an expert to construct, challenge, and reproduce a finding rather than asking an agent to complete an investigation autonomously.

## 9.6 Multilingual, low-quality records

Public-sector records often contain scans and varied formats. A well-measured capability for a specific jurisdiction or language pair could be more meaningful than broad but shallow support.

## 9.7 Interoperability over replacement

The market already has procurement and contract systems. An evidence layer that consumes open standards and exports findings into existing workflows may face less resistance than a replacement platform. This remains an inference requiring buyer interviews.

---

# Final Synthesis

## What We Know

1. Public procurement is economically significant and internationally recognized as vulnerable to waste, abuse, inefficiency, and corruption risk. [OCP](https://www.open-contracting.org/wp-content/uploads/2024/12/OCP2024-RedFlagProcurement-1.pdf)
2. Procurement digitization remains constrained by siloed systems, outdated infrastructure, limited digital skills, and resistance to change. [OECD](https://www.oecd.org/en/publications/digital-transformation-of-public-procurement_79651651-en.html)
3. Structured standards and risk methodologies already exist. OCDS supports publication and analysis across contracting stages, and OCP documents 73 red-flag indicators. [OCDS](https://standard.open-contracting.org/latest/en/) [OCP Red Flags](https://www.open-contracting.org/resources/red-flags-in-public-procurement-a-guide-to-using-data-to-detect-and-mitigate-risks/)
4. Enterprise platforms already perform contract intelligence, procurement workflow, spend analytics, transaction matching, and risk analysis. [Icertis](https://www.icertis.com/solutions/departmental-solutions/procurement/) [KPMG](https://kpmg.com/us/en/capabilities-services/advisory-services/procurement/kpmg-contract-iq.html)
5. Visual-document retrieval and agentic multimodal RAG already exist in research and open source. [VDocRAG](https://arxiv.org/abs/2504.09795) [ViDoRAG](https://arxiv.org/abs/2502.18017)
6. A bounded multimodal evidence prototype is technically feasible with current models, vector databases, open datasets, and APIs.
7. The system must support human review and must not treat a risk signal as proof of misconduct.

## What We Don't Know

- Which user segment has the strongest unmet need and budget
- How often reviewers perform the proposed cross-artifact investigations
- Whether target users can legally access enough invoices, inspections, photographs, and amendments
- Which jurisdictions provide sufficient post-award data
- Baseline time, error rate, and cost of current workflows
- Acceptable false-positive and false-negative rates
- Accuracy on local languages, scans, handwritten notes, and complex tables
- Whether users trust AI-assisted evidence packs
- Whether operational savings justify ingestion, annotation, integration, and security costs
- Which outputs are admissible or useful in formal audit procedures

## What Already Exists

- End-to-end procurement and source-to-pay suites
- AI contract review and contract lifecycle management
- Contract-to-transaction performance monitoring
- Procurement fraud and anomaly analytics
- OCDS data, red-flag methodologies, and data registries
- Beneficial-ownership and procurement relationship analysis
- Visual document retrieval, multimodal RAG, and document QA
- Government procurement APIs, bulk downloads, and knowledge graphs in some regions
- Audit trails, workflow approvals, and human-in-the-loop controls

## The Genuine Opportunity

The strongest unresolved opportunity appears to be a **transparent, evidence-first investigation workflow for post-award public infrastructure records that combines structured procurement data with scans, tables, amendments, inspections, and visual evidence while preserving claim-level provenance and deterministic calculations**.

This is a hypothesis, not a validated market gap. Its credibility depends on proving three things:

1. The required evidence is accessible.
2. Target users repeatedly perform this reconciliation work.
3. Multimodal retrieval and structured assistance improve accuracy or review time without creating unacceptable false confidence.

## Major Risks

1. **Capability overlap:** Much of the product already exists across enterprise tools and open-source frameworks.
2. **Data access:** Missing or legally restricted execution records can make the core promise impossible.
3. **Reliability:** OCR, retrieval, table extraction, and generation failures can produce persuasive but wrong findings.
4. **Legal exposure:** Incorrect allegations, personal-data processing, and unauthorized scraping can create serious risk.
5. **Adoption:** Auditors and governments may reject a system that is difficult to validate or integrate.
6. **Scope:** A one-engineer prototype can prove a narrow flow but not broad fraud detection or general public-sector deployment.
7. **Economics:** Visual retrieval and model inference may be expensive at large page volumes.
8. **Evaluation:** Generic benchmarks are inadequate, and domain annotation is costly.
9. **Institutional context:** A discrepancy may have a lawful explanation that is absent from the data.
10. **Security:** Uploaded documents can contain sensitive information or adversarial instructions.

## Preliminary Assessment

| Dimension | Rating | Rationale |
|---|---:|---|
| Problem quality | **8/10** | The domain is significant, fragmented, and recognized by OECD and OCP as an integrity and digital-transformation challenge. |
| User value | **7/10** | Evidence reconciliation could save substantial expert effort, but user frequency, access, and willingness to adopt remain unvalidated. |
| Novelty | **4/10** | Nearly every individual capability already exists. Novelty depends on a narrow domain combination and measured execution. |
| Differentiation | **5/10** | Post-award multimodal evidence and reproducibility may differentiate it, but this has not been proven against enterprise and public-sector tools. |
| Technical feasibility | **7/10** | A bounded prototype is feasible. Reliable, cross-jurisdiction, audit-grade deployment is much harder. |
| AI opportunity | **8/10** | Visual retrieval, semantic linking, and citation-backed synthesis are legitimate AI uses, while deterministic controls can reduce avoidable risk. |
| Hackathon potential | **8/10** | The demo can be visually strong and technically deep if it uses real data, evaluation, and traceable evidence rather than a generic chatbot. |

### Overall preliminary assessment: **6.7/10**

**Recommendation at the research stage:** Pursue only as a narrowly scoped validation prototype. Do not position it as an AI fraud detector. First validate evidence availability, one target user group, one jurisdiction or dataset, and one recurring cross-document investigation job. The underlying problem is strong; the broad original solution is currently under-differentiated and over-scoped.

---

# Source Register

## Public procurement, standards, and policy

- [OECD: Digital transformation of public procurement](https://www.oecd.org/en/publications/digital-transformation-of-public-procurement_79651651-en.html)
- [OECD: AI in public procurement](https://www.oecd.org/en/publications/governing-with-artificial-intelligence_795de142-en/full-report/ai-in-public-procurement_2e095543.html)
- [Open Contracting Data Standard](https://standard.open-contracting.org/latest/en/)
- [OCDS design guidance](https://standard.open-contracting.org/latest/en/guidance/design/)
- [OCP Red Flags in Public Procurement](https://www.open-contracting.org/resources/red-flags-in-public-procurement-a-guide-to-using-data-to-detect-and-mitigate-risks/)
- [OCP Data Registry](https://data.open-contracting.org/)
- [Open Contracting Digital Buying Guide](https://digitalbuying.open-contracting.org/en/resources/software-and-standards/)
- [TED Search API](https://docs.ted.europa.eu/api/latest/search.html)
- [TED API overview](https://docs.ted.europa.eu/api/latest/intro.html)
- [TED Open Data Service](https://data.ted.europa.eu/)
- [Government e-Marketplace official portal](https://gem.gov.in/)

## Existing products

- [Icertis platform](https://www.icertis.com/)
- [Icertis procurement solution](https://www.icertis.com/solutions/departmental-solutions/procurement/)
- [KPMG Contract IQ](https://kpmg.com/us/en/capabilities-services/advisory-services/procurement/kpmg-contract-iq.html)
- [ProcureForce](https://www.procureforce.net/software.html)
- [SAS public procurement integrity paper](https://www.sas.com/content/dam/sasdam/documents/20250124/public-procurement-integrity-at-risk-data-and-ai-can-strengthen-the-procure-to-pay-life-cycle.pdf)

## Technical feasibility

- [Hugging Face Visual Document Retrieval](https://huggingface.co/docs/transformers/v5.14.0/en/tasks/visual_document_retrieval)
- [ColPali repository](https://github.com/illuin-tech/colpali)
- [VDocRAG paper](https://arxiv.org/abs/2504.09795)
- [ViDoRAG paper](https://arxiv.org/abs/2502.18017)
- [ViDoRAG repository](https://github.com/Alibaba-NLP/ViDoRAG)
- [visual-rag-toolkit](https://github.com/Ara-Yeroyan/visual-rag-toolkit)
- [Qdrant multivector document retrieval](https://qdrant.tech/documentation/tutorials-search-engineering/pdf-retrieval-at-scale/)

## Privacy and AI governance

- [India Digital Personal Data Protection Act, 2023](https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf)
- [European Commission AI Act overview](https://digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai)
- [European Data Protection Supervisor AI Act overview](https://www.edps.europa.eu/artificial-intelligence/artificial-intelligence-act_en)
- [EUR-Lex: Regulation (EU) 2024/1689](https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng/)
