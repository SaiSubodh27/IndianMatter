export interface CrystalViewer {
  addModel(text: string, format: string): void;
  setStyle(selection: object, style: object): void;
  addUnitCell(): void;
  zoomTo(): void;
  render(): void;
  clear(): void;
}

interface ThreeDMol {
  createViewer(container: HTMLElement, options: object): CrystalViewer;
}

declare global {
  interface Window {
    $3Dmol?: ThreeDMol;
  }
}

let pending: Promise<ThreeDMol> | undefined;

export function loadThreeDMol(): Promise<ThreeDMol> {
  if (window.$3Dmol) return Promise.resolve(window.$3Dmol);
  if (pending) return pending;

  pending = new Promise((resolve, reject) => {
    const script = document.createElement("script");
    const fail = () => {
      script.remove();
      pending = undefined;
      reject(new Error("Failed to load 3Dmol.js"));
    };
    script.src = "https://3Dmol.org/build/3Dmol-min.js";
    script.async = true;
    script.onload = () => window.$3Dmol ? resolve(window.$3Dmol) : fail();
    script.onerror = fail;
    document.body.appendChild(script);
  });
  return pending;
}
