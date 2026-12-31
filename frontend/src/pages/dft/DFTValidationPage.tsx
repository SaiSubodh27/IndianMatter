import { useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { workflow } from "../../lib/workflows";

type RequestRecord = {
  _id?: string;
  delivery: string;
  created_at: string;
  details: { formula: string; cif_filename?: string };
};

export default function DFTValidationPage() {
  const [formula, setFormula] = useState("");
  const [functional, setFunctional] = useState("PBE");
  const [cutoff, setCutoff] = useState(520);
  const [kpoints, setKpoints] = useState("4x4x4");
  const [notes, setNotes] = useState("");
  const [cifFilename, setCifFilename] = useState("");
  const [cifContent, setCifContent] = useState("");
  const [message, setMessage] = useState("");
  const [records, setRecords] = useState<RequestRecord[]>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void workflow<RequestRecord[]>("/dft").then(setRecords).catch(() => {});
  }, []);

  const handleCifFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) {
      setCifFilename("");
      setCifContent("");
      return;
    }
    if (!file.name.toLowerCase().endsWith(".cif")) {
      setMessage("Please attach a valid .cif file.");
      event.target.value = "";
      return;
    }
    if (file.size > 2_000_000) {
      setMessage("CIF file must be 2 MB or smaller.");
      event.target.value = "";
      return;
    }
    const text = await file.text();
    setCifFilename(file.name);
    setCifContent(text);
    setMessage("");
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      const r = await workflow<{ id: string }>("/dft", {
        formula,
        functional,
        cutoff_ev: cutoff,
        kpoints,
        notes,
        cif_filename: cifFilename,
        cif_content: cifContent,
      });
      setMessage(
        "DFT validation request sent to the IndianMatter team. Reference: " +
          r.id +
          (cifFilename ? ` (attached ${cifFilename}).` : ".")
      );
      setCifFilename("");
      setCifContent("");
      setRecords(await workflow<RequestRecord[]>("/dft"));
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Request failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-3xl p-4 sm:p-8 space-y-6">
      <h1 className="text-3xl font-bold">DFT validation requests</h1>
      <p>
        Submit parameters and attach your <code>.cif</code> file to email the
        IndianMatter team for DFT review.
      </p>
      <form onSubmit={submit} className="bg-white rounded-2xl border p-4 sm:p-6 grid gap-4">
        <label>
          Formula or material ID
          <input required maxLength={200} value={formula} onChange={e => setFormula(e.target.value)} className="block w-full border rounded-lg p-2" />
        </label>
        <label>
          Functional
          <select value={functional} onChange={e => setFunctional(e.target.value)} className="block w-full border rounded-lg p-2">
            {["PBE", "PBEsol", "SCAN", "HSE06"].map(v => <option key={v}>{v}</option>)}
          </select>
        </label>
        <label>
          Cutoff (eV)
          <input required type="number" min="1" max="10000" value={cutoff} onChange={e => setCutoff(Number(e.target.value))} className="block w-full border rounded-lg p-2" />
        </label>
        <label>
          k-point mesh
          <input required value={kpoints} onChange={e => setKpoints(e.target.value)} className="block w-full border rounded-lg p-2" />
        </label>
        <label>
          Attach CIF file (.cif, max 2 MB)
          <input type="file" accept=".cif" onChange={handleCifFile} className="block w-full border rounded-lg p-2" />
          {cifFilename && <span className="text-xs text-emerald-700 mt-1 block">Attached: {cifFilename}</span>}
        </label>
        <label>
          Additional details
          <textarea value={notes} maxLength={3000} onChange={e => setNotes(e.target.value)} className="block w-full border rounded-lg p-2" />
        </label>
        <button disabled={busy} className="bg-orange-700 text-white rounded-lg p-3 disabled:opacity-50">
          {busy ? "Sending request..." : "Submit DFT request"}
        </button>
        {message && <p role="status">{message}</p>}
      </form>
      <section>
        <h2 className="font-bold">Request history</h2>
        {records.map((r, i) => (
          <p key={i}>
            {r.details.formula}
            {r.details.cif_filename ? ` · ${r.details.cif_filename}` : ""} · {r.delivery} · {r.created_at}
          </p>
        ))}
      </section>
    </div>
  );
}
