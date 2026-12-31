import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { workflow, type Job } from "../../lib/workflows";

type Saved = { id: string; formula: string; created_at: string; result: unknown };
export default function SavedResultsPage() {
  const [saved, setSaved] = useState<Saved[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    void Promise.all([workflow<Saved[]>("/saved"), workflow<Job[]>("/generation")])
      .then(([s, j]) => { setSaved(s); setJobs(j); })
      .catch(e => setError(e instanceof Error ? e.message : "Could not load results."));
  }, []);
  const remove = async (id: string) => {
    if (!window.confirm("Delete this saved result?")) return;
    try {
      const { API_BASE_URL } = await import("../../lib/api");
      const { getAccessToken } = await import("../../lib/session");
      const response = await fetch(API_BASE_URL + "/api/workflows/saved/" + encodeURIComponent(id), {
        method: "DELETE", headers: { Authorization: "Bearer " + getAccessToken() },
      });
      if (!response.ok) throw new Error("Could not delete result.");
      setSaved(items => items.filter(item => item.id !== id));
    } catch (e) { setError(e instanceof Error ? e.message : "Delete failed."); }
  };
  return <div className="max-w-4xl mx-auto p-4 sm:p-8 space-y-6">
    <h1 className="text-3xl font-bold">Your saved results</h1>
    <p>Results and generation history belong to your signed-in account.</p>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    <section className="space-y-3"><h2 className="text-xl font-bold">Saved predictions</h2>
      {!saved.length && <p>No saved predictions yet.</p>}
      {saved.map(s => <article key={s.id} className="bg-white p-4 rounded-xl border">
        <div className="flex justify-between gap-2"><strong>{s.formula}</strong>
          <button onClick={() => void remove(s.id)} className="text-red-700">Delete</button></div>
        <details><summary>View prediction details</summary><pre className="overflow-auto text-xs">{JSON.stringify(s.result, null, 2)}</pre></details>
      </article>)}
    </section>
    <section className="space-y-3"><h2 className="text-xl font-bold">Model pipeline</h2>
      {!jobs.length && <p>No generation jobs yet.</p>}
      {jobs.map(j => <Link key={j.id} to={(j.kind === "prediction" ? "/app/predict?job=" : "/app/cif-gen?job=") + encodeURIComponent(j.id)}
        className="block bg-white rounded-xl border p-4 hover:bg-slate-50">{j.formula} · {j.status}</Link>)}
    </section>
  </div>;
}
