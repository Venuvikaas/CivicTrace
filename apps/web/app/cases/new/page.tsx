"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export default function NewCasePage() {
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  async function submit() {
    const res = await fetch(`${base}/workspaces/demo/cases`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    setMessage(res.ok ? "created" : `failed: ${res.status}`);
  }
  return (
    <main>
      <h1>New case</h1>
      <label>
        Title <input value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <button onClick={submit}>Create</button>
      <p data-testid="new-case-message">{message}</p>
    </main>
  );
}
