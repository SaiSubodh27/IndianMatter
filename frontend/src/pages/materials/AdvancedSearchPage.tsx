import { useState } from "react";
import { SlidersHorizontal, Search, RotateCcw, X } from "lucide-react";
import { Link } from "react-router-dom";
import PeriodicTable from "../../components/PeriodicTable";

export default function AdvancedSearchPage() {
  const [includeElements, setIncludeElements] = useState<string[]>([]);
  const [excludeElements, setExcludeElements] = useState<string[]>([]);
  const [selectionMode, setSelectionMode] = useState<
    "include" | "exclude" | "both"
  >("include");
  const [crystalSystem, setCrystalSystem] = useState("All");
  const [materialType, setMaterialType] = useState("Cathode");
  const [minBandGap, setMinBandGap] = useState("1.0");
  const [maxBandGap, setMaxBandGap] = useState("3.5");

  const handleElementClick = (symbol: string) => {
    if (selectionMode === "both") {
      if (includeElements.includes(symbol)) {
        setIncludeElements(
          includeElements.filter((element) => element !== symbol),
        );
        setExcludeElements([...excludeElements, symbol]);
      } else if (excludeElements.includes(symbol)) {
        setExcludeElements(
          excludeElements.filter((element) => element !== symbol),
        );
      } else {
        setIncludeElements([...includeElements, symbol]);
      }
      return;
    }
    if (selectionMode === "include") {
      if (includeElements.includes(symbol)) {
        setIncludeElements(includeElements.filter((e) => e !== symbol));
      } else {
        setExcludeElements(excludeElements.filter((e) => e !== symbol));
        setIncludeElements([...includeElements, symbol]);
      }
    } else {
      if (excludeElements.includes(symbol)) {
        setExcludeElements(excludeElements.filter((e) => e !== symbol));
      } else {
        setIncludeElements(includeElements.filter((e) => e !== symbol));
        setExcludeElements([...excludeElements, symbol]);
      }
    }
  };

  const removeChip = (symbol: string, type: "include" | "exclude") => {
    if (type === "include") {
      setIncludeElements(includeElements.filter((e) => e !== symbol));
    } else {
      setExcludeElements(excludeElements.filter((e) => e !== symbol));
    }
  };

  return (
    <div className="w-full max-w-[1550px] mx-auto space-y-8 px-4 sm:px-8 py-6">
      {/* Header */}
      <div>
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.2em] text-accent font-headline mb-1">
          <SlidersHorizontal size={14} /> Multi-Criteria Search Engine
        </div>
        <h1 className="text-3xl sm:text-4xl font-headline font-bold text-[#1E2227]">
          Advanced Periodic Search
        </h1>
        <p className="text-sm text-[#6C737E] max-w-2xl mt-1">
          Filter crystallographic databases by stoichiometric composition, IUPAC
          element constraints, space group symmetries, and property thresholds.
        </p>
      </div>

      {/* Selected Elements Active Chips Row */}
      <div className="bg-white rounded-2xl p-4 shadow-sm border border-[#EFE5DC] flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-semibold text-[#1E2227]">
            Active Filter Constraints:
          </span>

          {includeElements.map((el) => (
            <span
              key={el}
              className="px-2.5 py-1 bg-accent-soft text-accent rounded-lg font-bold flex items-center gap-1 text-xs"
            >
              +{el}
              <X
                size={12}
                className="cursor-pointer hover:opacity-75"
                onClick={() => removeChip(el, "include")}
              />
            </span>
          ))}

          {excludeElements.map((el) => (
            <span
              key={el}
              className="px-2.5 py-1 bg-[#ECEFF1] text-[#374151] rounded-lg font-bold flex items-center gap-1 text-xs"
            >
              -{el}
              <X
                size={12}
                className="cursor-pointer hover:opacity-75"
                onClick={() => removeChip(el, "exclude")}
              />
            </span>
          ))}

          {includeElements.length === 0 && excludeElements.length === 0 && (
            <span className="text-xs text-[#8C929C] italic">
              No elements selected
            </span>
          )}
        </div>

        {/* Mode Switcher */}
        <div className="flex items-center gap-2">
          <span className="text-xs text-[#8C929C]">Mode:</span>
          <button
            onClick={() => setSelectionMode("include")}
            className={`px-3 py-1 rounded-xl text-xs font-semibold transition-all ${
              selectionMode === "include"
                ? "bg-accent text-white shadow-sm"
                : "bg-[#FAF4EE] text-[#5F6771]"
            }`}
          >
            + Include Element
          </button>
          <button
            onClick={() => setSelectionMode("both")}
            className={`px-3 py-1 rounded-xl text-xs font-semibold transition-all ${selectionMode === "both" ? "bg-[#5B636E] text-white shadow-sm" : "bg-[#FAF4EE] text-[#5F6771]"}`}
          >
            Both
          </button>
          <button
            onClick={() => setSelectionMode("exclude")}
            className={`px-3 py-1 rounded-xl text-xs font-semibold transition-all ${
              selectionMode === "exclude"
                ? "bg-[#374151] text-white shadow-sm"
                : "bg-[#FAF4EE] text-[#5F6771]"
            }`}
          >
            − Exclude Element
          </button>
        </div>
      </div>

      {/* Interactive Periodic Table Container */}
      <div className="bg-white rounded-[2.5rem] p-6 sm:p-8 shadow-card border border-[#EFE5DC] space-y-4">
        <div className="flex justify-between items-center text-xs text-[#8C929C]">
          <span>Click any element to add to active query filter</span>
          <span className="flex items-center gap-3">
            <span className="flex items-center gap-1">
              <span className="w-2.5 h-2.5 bg-accent rounded-full" />{" "}
              Included
            </span>
            <span className="flex items-center gap-1">
              <span className="w-2.5 h-2.5 bg-[#374151] rounded-full" />{" "}
              Excluded
            </span>
          </span>
        </div>

        <PeriodicTable
          includeElements={includeElements}
          excludeElements={excludeElements}
          onElementClick={handleElementClick}
        />
      </div>

      {/* Multi-Criteria Filters & Query Trigger */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="bg-white rounded-2xl p-6 shadow-card border border-[#EFE5DC] space-y-3">
          <label className="block text-xs font-bold text-[#1E2227]">
            Crystal System
          </label>
          <select
            value={crystalSystem}
            onChange={(e) => setCrystalSystem(e.target.value)}
            className="w-full bg-[#FAF4EE] border border-[#E9DFD4] rounded-xl px-3 py-2 text-xs text-[#1E2227] outline-none"
          >
            <option value="All">All Crystal Systems</option>
            <option value="Cubic">Cubic</option>
            <option value="Tetragonal">Tetragonal</option>
            <option value="Orthorhombic">Orthorhombic</option>
            <option value="Trigonal">Trigonal / Rhombohedral</option>
            <option value="Hexagonal">Hexagonal</option>
            <option value="Monoclinic">Monoclinic</option>
          </select>
        </div>

        <div className="bg-white rounded-2xl p-6 shadow-card border border-[#EFE5DC] space-y-3">
          <label className="block text-xs font-bold text-[#1E2227]">
            Material Application
          </label>
          <select
            value={materialType}
            onChange={(e) => setMaterialType(e.target.value)}
            className="w-full bg-[#FAF4EE] border border-[#E9DFD4] rounded-xl px-3 py-2 text-xs text-[#1E2227] outline-none"
          >
            <option value="Cathode">Cathode Material</option>
            <option value="Anode">Anode Material</option>
            <option value="Electrolyte">Solid Electrolyte</option>
            <option value="Oxide">Oxide</option>
            <option value="Sulfide">Sulfide</option>
            <option value="Phosphate">Phosphate</option>
          </select>
        </div>

        <div className="bg-white rounded-2xl p-6 shadow-card border border-[#EFE5DC] space-y-3">
          <label className="block text-xs font-bold text-[#1E2227]">
            Band Gap Range (eV)
          </label>
          <div className="grid grid-cols-2 gap-2">
            <input
              type="number"
              value={minBandGap}
              onChange={(e) => setMinBandGap(e.target.value)}
              placeholder="Min"
              className="w-full bg-[#FAF4EE] border border-[#E9DFD4] rounded-xl px-3 py-2 text-xs outline-none"
            />
            <input
              type="number"
              value={maxBandGap}
              onChange={(e) => setMaxBandGap(e.target.value)}
              placeholder="Max"
              className="w-full bg-[#FAF4EE] border border-[#E9DFD4] rounded-xl px-3 py-2 text-xs outline-none"
            />
          </div>
        </div>
      </div>

      <div className="flex justify-end gap-3 pt-2">
        <button
          onClick={() => {
            setIncludeElements([]);
            setExcludeElements([]);
          }}
          className="px-5 py-2.5 border border-[#E9DFD4] rounded-xl text-xs font-medium text-[#5F6771] hover:bg-[#FAF4EE] flex items-center gap-1.5"
        >
          <RotateCcw size={13} /> Reset Constraints
        </button>
        <Link
          to={`/materials-search?${includeElements.map((element) => `elements=${encodeURIComponent(element)}`).join("&")}${excludeElements.length && includeElements.length ? "&" : ""}${excludeElements.map((element) => `exclude_elements=${encodeURIComponent(element)}`).join("&")}`}
          className="px-6 py-2.5 bg-accent text-white rounded-xl text-xs font-semibold hover:bg-accent-hover flex items-center gap-2 shadow-soft"
        >
          Query Databases <Search size={14} />
        </Link>
      </div>
    </div>
  );
}
