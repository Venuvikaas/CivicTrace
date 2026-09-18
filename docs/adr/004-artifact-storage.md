# ADR 004 — S3-compatible immutable artifact storage

**Implementation decision:** content-addressed originals at
`originals/sha256/<prefix>/<hash>`, conditional create + Object Lock/WORM.
DB stores hashes, keys, media facts, lineage, authorization scope. Browser
never receives credentials — server-mediated short-TTL single-object
pre-signed URLs only. Deduplicated bytes never collapse distinct acquisition
provenance.

Alternative: AWS S3 only (rejected: MinIO keeps local/private parity).
