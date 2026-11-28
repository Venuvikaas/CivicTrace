/** Presentation-only API fixtures. These never authorize a real command or
 * verify cryptography; the disposable P1/secure-export runners exercise real APIs. */
export function reviewMetadata(snapshot: { id: string; status: string } | null = null) {
  return {
    material_digest: "1".repeat(64), snapshot_id: snapshot?.id ?? null,
    snapshot_status: snapshot?.status ?? "none",
    quorum: { required: 1, eligible: snapshot?.status === "decided" ? 1 : 0,
      reviewers: snapshot?.status === "decided" ? ["tester"] : [] },
  };
}

export const valueProof = {
  id: "proof-1", source_version_id: "sv-1", target_type: "region", target_id: "reg-1",
  confirmed_value: "1260 m", visually_verified: true, reviewer_id: "tester",
  created_at: "2026-01-01T00:00:00Z", current: true,
};

const signer = { signer_id: "synthetic-presentation-signer", key_id: "synthetic-key",
  fingerprint: "a".repeat(64), public_key_hex: "b".repeat(64) };
export const presentationSignature = {
  schema: "civictrace-disclosure-signature-v2", alg: "Ed25519",
  value: "presentation-only-not-a-cryptographic-signature", manifest_digest: "manifestdigest", signer,
};
export const presentationVerificationResult = {
  ok: true, status: "cryptographically_consistent", trusted: false, signer,
  checks: [{ name: "zip_parse", pass: true, detail: "stubbed presentation" },
    { name: "layout", pass: true, detail: "stubbed presentation" }],
  errors: [], warnings: [], disclaimer: "verification attests integrity, never claim truth",
};
