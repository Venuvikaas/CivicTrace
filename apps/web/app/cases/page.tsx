const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export default async function CasesPage() {
  const res = await fetch(`${base}/workspaces/demo/cases`, { cache: "no-store" }).catch(() => null);
  const data = res && res.ok ? await res.json() : { items: [] };
  return (
    <main>
      <h1>Cases</h1>
      <p data-testid="cases-empty">
        {data.items.length === 0
          ? "No cases visible to your principal (Phase 1: membership-gated)."
          : `${data.items.length} case(s)`}
      </p>
      <ul>
        {data.items.map((c: { id: string; title: string; status: string }) => (
          <li key={c.id}>
            {c.title} — {c.status}
          </li>
        ))}
      </ul>
      <a href="/cases/new">New case</a>
    </main>
  );
}
