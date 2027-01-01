import { useEffect, useRef, useState, type FormEvent } from "react";
import { Atom, CheckCircle2, ClipboardList, FileUp, FlaskConical, Mail, X } from "lucide-react";
import { workflow } from "../../lib/workflows";

type RequestRecord = { created_at: string; delivery: string; details: { formula: string }; attachment?: { filename: string } };
const inputClass = "mt-1.5 block w-full rounded-xl border border-[#E5DAD0] bg-[#FAF8F5] px-3 py-2.5 text-sm focus:outline-orange-600";

export default function DFTValidationPage() {
  const [formula, setFormula] = useState("");
  const [functional, setFunctional] = useState("PBE");
  const [cutoff, setCutoff] = useState("520");
  const [kpoints, setKpoints] = useState("4x4x4");
  const [notes, setNotes] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [records, setRecords] = useState<RequestRecord[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const refresh = () => workflow<RequestRecord[]>("/dft").then(rows => setRecords(Array.isArray(rows) ? rows : []));
  useEffect(() => { void refresh().catch(() => setError("Request history is currently unavailable.")); }, []);

  const selectFile = (selected?: File) => {
    setError("");
    if (!selected) return;
    if (!selected.name.toLowerCase().endsWith(".cif") || selected.size > 2_000_000) {
      setError("Select a .cif file up to 2 MB.");
      if (fileRef.current) fileRef.current.value = "";
      return;
    }
    setFile(selected);
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true); setError(""); setMessage("");
    try {
      const content = file ? await file.text() : undefined;
      const result = await workflow<{ id: string }>("/dft", {
        formula: formula.trim(), functional, cutoff_ev: Number(cutoff), kpoints, notes,
        cif_filename: file?.name, cif_content: content,
      });
      setMessage("Request " + result.id + " submitted for review. Check delivery status below.");
      setFile(null); if (fileRef.current) fileRef.current.value = "";
      setFormula(""); setNotes("");
      await refresh().catch(() => {});
    } catch (e) { setError(e instanceof Error ? e.message : "Submission failed."); }
    finally { setBusy(false); }
  };
  return <div className="mx-auto max-w-6xl px-4 sm:px-8 py-6 sm:py-9 space-y-7">
    <header className="space-y-2">
      <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] text-orange-700"><FlaskConical size={15}/> Computational validation</p>
      <h1 className="font-headline text-3xl sm:text-4xl font-bold text-[#1E2227]">DFT validation requests</h1>
      <p className="max-w-2xl text-sm leading-relaxed text-[#6C737E]">Send a structure and calculation parameters to the validation team for scientific review.</p>
    </header>
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(240px,1fr)]">
      <form onSubmit={submit} className="rounded-3xl border border-[#E9DFD4] bg-white p-4 sm:p-7 space-y-5">
        <h2 className="flex items-center gap-2 text-xl font-bold"><ClipboardList size={20} className="text-orange-700"/> Request details</h2>
        <label className="block text-sm font-semibold">Formula or material ID
          <input required maxLength={200} value={formula} onChange={e => setFormula(e.target.value)} placeholder="e.g. LiFePO4" className={inputClass}/>
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="text-sm font-semibold">Exchange-correlation functional
            <select value={functional} onChange={e => setFunctional(e.target.value)} className={inputClass}>{["PBE","PBEsol","SCAN","HSE06"].map(v => <option key={v}>{v}</option>)}</select>
          </label>
          <label className="text-sm font-semibold">Plane-wave cutoff (eV)
            <input required type="number" min="1" max="10000" value={cutoff} onChange={e => setCutoff(e.target.value)} className={inputClass}/>
          </label>
        </div>
        <label className="block text-sm font-semibold">k-point mesh
          <input required maxLength={30} value={kpoints} onChange={e => setKpoints(e.target.value)} placeholder="4x4x4" className={inputClass}/>
        </label>
        <div className="space-y-2">
          <label htmlFor="dft-cif" className="text-sm font-semibold">Structure file <span className="font-normal text-[#6C737E]">· Optional</span></label>
          <div className="rounded-2xl border border-dashed border-[#D9BDA7] bg-[#FAF6F1] p-4">
            <div className="flex flex-wrap items-center gap-3">
              <FileUp size={22} className="text-orange-700"/>
              <div className="min-w-0 flex-1"><p className="break-all text-sm font-medium">{file?.name || "Attach a CIF file"}</p><p className="text-xs text-[#6C737E]">.cif · up to 2 MB · sent to the validation team</p></div>
              {file ? <button type="button" aria-label="Remove CIF" onClick={() => {setFile(null); if(fileRef.current) fileRef.current.value = "";}}><X size={18}/></button>
                : <button type="button" className="rounded-lg border bg-white px-3 py-2 text-sm" onClick={() => fileRef.current?.click()}>Browse</button>}
            </div>
            <input ref={fileRef} id="dft-cif" type="file" accept=".cif" className="sr-only" onChange={e => selectFile(e.target.files?.[0])}/>
          </div>
        </div>
        <label className="block text-sm font-semibold">Additional details
          <textarea maxLength={3000} rows={4} value={notes} onChange={e => setNotes(e.target.value)} placeholder="Describe the property, convergence criteria or reference data to review." className={inputClass}/>
        </label>
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        {message && <p role="status" className="flex gap-2 text-sm text-green-700"><CheckCircle2 size={18} className="shrink-0"/>{message}</p>}
        <button disabled={busy} className="rounded-full bg-orange-600 px-6 py-3 text-sm font-semibold text-white disabled:opacity-60">{busy ? "Submitting…" : "Submit validation request"}</button>
      </form>
      <aside className="space-y-4">
        <section className="rounded-3xl border border-[#E9DFD4] bg-[#FAF4EE] p-5 space-y-3">
          <h2 className="flex items-center gap-2 font-bold"><Atom size={20} className="text-orange-700"/> What happens next</h2>
          <p className="text-sm leading-relaxed text-[#5F6771]">The team receives your parameters and attached CIF by email when SMTP is configured. A reviewer can assess the structure and proposed calculation settings.</p>
          <p className="text-sm leading-relaxed text-[#5F6771]">This request does not launch a DFT calculation. Include the target property and convergence requirements in your notes.</p>
        </section>
        <section className="rounded-3xl border border-[#E9DFD4] bg-white p-5 space-y-3">
          <h2 className="flex items-center gap-2 font-bold"><Mail size={19} className="text-orange-700"/> Request history</h2>
          {!records.length && <p className="text-sm text-[#6C737E]">No requests yet.</p>}
          {records.map((r, i) => <div key={i} className="border-t border-[#E9DFD4] pt-2 text-sm">
            <strong>{r.details?.formula || "Request"}</strong>
            <p className="text-xs text-[#6C737E]">{new Date(r.created_at).toLocaleDateString()} · {r.delivery.split("_").join(" ")}</p>
          </div>)}
        </section>
      </aside>
    </div>
  </div>;
}
