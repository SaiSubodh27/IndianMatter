"""HTTP smoke tests for all five added/existing request flags (Phase 0 close).

Fast, non-generating checks against the live API:
- health + OpenAPI schema shows all five flags on the request models
- parse-formula round trip (Mode F smoke)
- /api/generate fails fast (no parent lookup, no generation) for:
  undoped input + representation, unknown representation value
- /api/doped-cif fails fast (no network) for: unknown representation,
  spinel host + representation
"""
import json
import sys

import requests

BASE = "http://127.0.0.1:8000"


def _post(path, payload, timeout=60):
    r = requests.post(BASE + path, json=payload, timeout=timeout)
    try:
        body = r.json()
    except Exception:
        body = r.text[:400]
    return r.status_code, body


def main():
    import time
    t0 = time.perf_counter()
    r = requests.get(BASE + "/api/health", timeout=60)
    print(f"health: HTTP {r.status_code} {r.text[:120]!r} "
          f"({time.perf_counter()-t0:.1f}s)", flush=True)
    assert r.status_code == 200, r.status_code

    r = requests.get(BASE + "/openapi.json", timeout=60)
    spec = r.json()
    gen = spec["components"]["schemas"]["GenerationRequest"]["properties"]
    dop = spec["components"]["schemas"]["DopedCifRequest"]["properties"]
    need_gen = ["disable_db_search", "seed", "polymorph_policy",
                "representation", "n_configs"]
    need_dop = ["seed", "representation"]
    missing = [f for f in need_gen if f not in gen] + \
              [f for f in need_dop if f not in dop]
    assert not missing, missing
    print(f"schema: all 5 flags present on GenerationRequest "
          f"({', '.join(need_gen)}); DopedCifRequest has "
          f"seed + representation", flush=True)

    code, body = _post("/api/parse-formula", {"formula": "LLZO"})
    print(f"parse-formula LLZO: HTTP {code} -> "
          f"{json.dumps(body)[:200]}", flush=True)
    assert code == 200 and body.get("success", True), (code, body)

    code, body = _post("/api/generate",
                       {"formula": "NaCl", "representation": "sqs"})
    print(f"generate undoped+representation: HTTP {code} source="
          f"{body.get('source')} notes={str(body.get('notes'))[:110]}", flush=True)
    assert code == 200 and body.get("source") == "failed", (code, body)

    code, body = _post("/api/generate",
                       {"formula": "La0.75Sr0.25MnO3",
                        "representation": "no_such_rep"})
    print(f"generate unknown representation: HTTP {code} source="
          f"{body.get('source')} notes={str(body.get('notes'))[:110]}", flush=True)
    assert code == 200 and body.get("source") == "failed", (code, body)
    assert "no_such_rep" in json.dumps(body), body

    base_dop = {"host_formula": "BaTiO3", "dopant_element": "Sr",
                "dopant_fraction": 0.5, "host_site_species": "Ba"}
    code, body = _post("/api/doped-cif",
                       {**base_dop, "representation": "no_such_rep"})
    print(f"doped-cif unknown representation: HTTP {code} status="
          f"{body.get('status')} notes={str(body.get('notes'))[:110]}", flush=True)
    assert code == 200 and body.get("status") == "unsupported", (code, body)

    code, body = _post("/api/doped-cif",
                       {**base_dop, "base_family": "spinel",
                        "representation": "sqs"})
    print(f"doped-cif spinel+representation: HTTP {code} status="
          f"{body.get('status')} notes={str(body.get('notes'))[:110]}", flush=True)
    assert code == 200 and body.get("status") == "unsupported", (code, body)

    print("ALL HTTP SMOKE TESTS PASS")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print(f"SMOKE FAILURE: {e}")
        sys.exit(1)
