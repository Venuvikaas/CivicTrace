export default function StatusPage() {
  return (
    <section className="space-y-5">
      <h1 className="font-display text-4xl">CivicTrace Cases</h1>
      <p>Select your workspace in the header, then <a href="/cases" className="underline">open the case register</a> to inspect sources, claims and review state.</p>
      <p>
        API health: <a href="/api/v1/health/live" className="underline">liveness</a> · <a href="/api/v1/health/ready" className="underline">manual-workbench readiness</a>
      </p>
      <p data-testid="status">boot: ok (UI loaded; verify API readiness separately)</p>
    </section>
  );
}
