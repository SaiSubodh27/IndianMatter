import { useEffect, useState } from "react";
import { Sparkles, X } from "lucide-react";

const STORAGE_KEY = "indianmatter_ny2027_dismissed";

function isNewYearWindow(): boolean {
  const now = new Date();
  // Show on Jan 1 and Jan 2, 2027 (local time)
  return now.getFullYear() === 2027 && now.getMonth() === 0 && (now.getDate() === 1 || now.getDate() === 2);
}

export default function NewYearPopup() {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!isNewYearWindow()) return;
    try {
      if (window.localStorage.getItem(STORAGE_KEY) === "1") return;
    } catch {
      /* ignore storage errors */
    }
    setOpen(true);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") dismiss();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  const dismiss = () => {
    try {
      window.localStorage.setItem(STORAGE_KEY, "1");
    } catch {
      /* ignore storage errors */
    }
    setOpen(false);
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ny2027-title"
      onClick={dismiss}
    >
      <div
        className="relative w-full max-w-md rounded-3xl bg-white border border-[#F0E5D9] shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="bg-gradient-to-br from-[#FAF4EE] via-white to-[#FFF1E6] px-8 pt-8 pb-6 text-center">
          <button
            type="button"
            onClick={dismiss}
            aria-label="Close greeting"
            className="absolute right-4 top-4 rounded-full p-1.5 text-[#8C929C] hover:bg-[#F0E5D9]/60 hover:text-[#1E2227] transition-colors"
          >
            <X size={18} />
          </button>

          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-[#E8590C]/10 text-[#E8590C]">
            <Sparkles size={28} />
          </div>

          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-[#E8590C]">
            Welcome to 2027
          </p>
          <h2
            id="ny2027-title"
            className="mt-2 font-headline text-3xl font-bold tracking-tight text-[#1E2227]"
          >
            Happy New Year!
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-[#5F6771]">
            Wishing you a year filled with breakthroughs, discoveries, and great
            science — from all of us at{" "}
            <span className="font-semibold text-[#1E2227]">
              Indian<span className="text-[#E8590C]">Matter</span>
            </span>
            .
          </p>
        </div>

        <div className="bg-white px-8 py-5 text-center border-t border-[#F0E5D9]/60">
          <button
            type="button"
            onClick={dismiss}
            className="w-full rounded-xl bg-[#E8590C] py-3 text-sm font-semibold text-white hover:bg-[#d94f08] transition-colors active:scale-[0.99]"
          >
            Explore IndianMatter
          </button>
          <p className="mt-3 text-[10px] font-bold uppercase tracking-[0.2em] text-[#9EA4AD]">
            Materials for a Brighter Tomorrow
          </p>
        </div>
      </div>
    </div>
  );
}
