export default function StatusPage() {
  return (
    <main>
      <h1>CivicTrace Cases — Phase 0</h1>
      <p>
        API health: <a href="http://localhost:8000/api/v1/health/live">/api/v1/health/live</a>
      </p>
      <p data-testid="status">boot: ok (UI shell, no case workflow yet)</p>
    </main>
  );
}
