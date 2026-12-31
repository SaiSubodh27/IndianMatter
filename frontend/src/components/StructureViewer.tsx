import { API_BASE_URL } from "../lib/api";
import { useEffect, useRef, useState } from "react";
import { Layers } from "lucide-react";

import { loadThreeDMol, type CrystalViewer } from "./threeDMol";

export default function StructureViewer({ cifText }: { cifText: string | null }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<CrystalViewer | null>(null);
  const [status, setStatus] = useState<"idle" | "loading" | "ready" | "error">(
    "idle",
  );

  const [periodic, setPeriodic] = useState(true);
  const [viewCif, setViewCif] = useState<string | null>(null);
  const [expandError, setExpandError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    setViewCif(null);
    setExpandError("");
    if (!cifText) return () => controller.abort();
    if (!periodic) { setViewCif(cifText); return () => controller.abort(); }
    const form = new FormData();
    form.append("file", new Blob([cifText], { type: "chemical/x-cif" }), "structure.cif");
    void fetch(API_BASE_URL + "/api/cif/expand", { method: "POST", body: form, signal: controller.signal })
      .then(async r => { if (!r.ok) throw new Error("Periodic expansion unavailable. Showing the unit cell."); return r.json(); })
      .then(data => setViewCif(data.cif))
      .catch(e => { if (!controller.signal.aborted) { setExpandError(e.message); setViewCif(cifText); } });
    return () => controller.abort();
  }, [cifText, periodic]);

  useEffect(() => {
    if (!viewCif || !containerRef.current) {
      setStatus("idle");
      return;
    }

    let cancelled = false;
    setStatus("loading");

    loadThreeDMol()
      .then(($3Dmol) => {
        if (cancelled || !containerRef.current) return;
        containerRef.current.innerHTML = "";

        const viewer = $3Dmol.createViewer(containerRef.current, {
          backgroundColor: "white",
        });
        viewerRef.current = viewer;

        viewer.addModel(viewCif, "cif");
        viewer.setStyle(
          {},
          { sphere: { scale: 0.28 }, stick: { radius: 0.1 } },
        );
        try {
          viewer.addUnitCell();
        } catch {
          // unit-cell overlay is best-effort; some CIFs omit full symmetry
        }
        viewer.zoomTo();
        viewer.render();
        if (!cancelled) setStatus("ready");
      })
      .catch(() => {
        if (!cancelled) setStatus("error");
      });

    return () => {
      cancelled = true;
      if (viewerRef.current) {
        try {
          viewerRef.current.clear();
        } catch {
          // no-op
        }
        viewerRef.current = null;
      }
    };
  }, [viewCif]);

  if (!cifText) {
    return (
      <div className="text-center space-y-2 p-4 h-full flex flex-col items-center justify-center">
        <Layers className="mx-auto text-[#F1641D]" size={32} />
        <p className="text-xs font-medium text-[#1E2227]">
          Upload a CIF file to preview the 3D crystal structure.
        </p>
      </div>
    );
  }

  return (
    <div className="w-full h-full relative min-h-[400px]">
      <button type="button" onClick={() => setPeriodic(!periodic)} className="absolute top-2 left-2 z-10 bg-white border rounded-lg px-2 py-1 text-xs">{periodic ? "View unit cell" : "View 2 × 2 × 2 crystal"}</button>
      {expandError && <p role="status" className="absolute bottom-2 left-2 right-2 z-10 bg-white text-xs">{expandError}</p>}
      <div ref={containerRef} className="w-full h-full absolute inset-0" />
      {status === "loading" && (
        <div className="absolute inset-0 flex items-center justify-center text-xs text-[#6C737E] bg-white/70">
          Loading structure viewer…
        </div>
      )}
      {status === "error" && (
        <div className="absolute inset-0 flex items-center justify-center text-xs text-red-600 bg-white/90 px-4 text-center">
          Couldn't load the 3D structure viewer. Check your network
          connection and try again.
        </div>
      )}
    </div>
  );
}
