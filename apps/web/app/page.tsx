import Link from "next/link";

export default function StatusPage() {
  return (
    <section className="space-y-5">
      <h1 className="font-display text-4xl">CivicTrace Cases</h1>
      <p>Select your workspace in the header, then <Link href="/cases" className="underline">open the case register</Link> to inspect sources, claims and review state.</p>
      <p>
        API health: <a href="/api/v1/health/live" target="_blank" rel="noopener noreferrer" className="underline">liveness</a> · <a href="/api/v1/health/ready" target="_blank" rel="noopener noreferrer" className="underline">manual-workbench readiness</a>
      </p>
      <p data-testid="status">boot: ok (UI loaded; verify API readiness separately)</p>
    </section>
  );
}
