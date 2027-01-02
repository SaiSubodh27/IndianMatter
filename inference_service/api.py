"""
Thin Flask REST API following the drugparadigm/sample-project contract.
Run with:
    gunicorn api:app -b 0.0.0.0:5000 --workers=1 --threads=5 --access-logfile -
"""

import json
import os
import shutil
import traceback
from pathlib import Path
from flask import Flask, jsonify, request

from src.inference import run_inference

app = Flask(__name__)

INPUT_ROOT = Path(__file__).resolve().parent / "src" / "data" / "input"
INPUT_ROOT.mkdir(parents=True, exist_ok=True)


def _safe_req_id(raw: str | None) -> str:
    req_id = (raw or "").strip()
    if not req_id:
        raise ValueError("Missing required form field 'reqId'.")
    cleaned = "".join(ch for ch in req_id if ch.isalnum() or ch in "-_")
    if not cleaned:
        raise ValueError("Invalid 'reqId': must contain alphanumeric characters, '-', or '_'.")
    return cleaned


@app.route("/health/hi", methods=["POST", "GET"])
def health_hi():
    return jsonify({
        "status": "ok",
        "service": "indianmatter-inference",
        "checkpoints_dir": str(Path(__file__).resolve().parent / "src" / "checkpoints"),
    }), 200


@app.route("/score", methods=["POST"])
def score():
    req_id = None
    has_files = bool(request.files)
    req_dir = None
    formula = (request.form.get("formula") or "").strip() or None
    temperature_k = request.form.get("temperature_k", "300")
    selected_properties = (request.form.get("properties") or "").strip() or None

    try:
        req_id = _safe_req_id(request.form.get("reqId"))

        if not formula and not has_files:
            raise ValueError("Provide either a 'formula' form field or a 'cif_file' upload.")

        cif_path = None
        if has_files:
            uploaded = request.files.get("cif_file") or next(iter(request.files.values()))
            filename = os.path.basename(uploaded.filename or "")
            if not filename.lower().endswith(".cif"):
                raise ValueError("Uploaded file must have a .cif extension.")
            req_dir = INPUT_ROOT / req_id
            req_dir.mkdir(parents=True, exist_ok=True)
            cif_path = req_dir / filename
            uploaded.save(str(cif_path))

        temp_val = float(temperature_k)
        if not (50.0 <= temp_val <= 2000.0):
            raise ValueError("'temperature_k' must be between 50 and 2000 K.")

        result = run_inference(
            req_id=req_id,
            formula=formula,
            cif_path=str(cif_path) if cif_path else None,
            temperature_k=temp_val,
            properties=selected_properties.split(",") if selected_properties else None,
        )

        # Success: delete input files and intermediate directory
        if req_dir and req_dir.exists():
            shutil.rmtree(req_dir, ignore_errors=True)

        return jsonify({"reqId": req_id, "status": "success", "result": result}), 200

    except ValueError as err:
        _log_failure(req_id, has_files, req_dir, {"reqId": req_id, "formula": formula, "temperature_k": temperature_k}, str(err))
        return jsonify({"reqId": req_id, "status": "error", "error": str(err)}), 400
    except FileNotFoundError as err:
        _log_failure(req_id, has_files, req_dir, {"reqId": req_id, "formula": formula, "temperature_k": temperature_k}, str(err))
        return jsonify({"reqId": req_id, "status": "error", "error": str(err)}), 503
    except Exception as err:
        detail = f"{type(err).__name__}: {err}"
        _log_failure(req_id, has_files, req_dir, {"reqId": req_id, "formula": formula, "temperature_k": temperature_k}, detail + "\n" + traceback.format_exc())
        return jsonify({"reqId": req_id, "status": "error", "error": detail}), 500


def _log_failure(req_id: str | None, has_files: bool, req_dir: Path | None, inputs: dict, error_text: str) -> None:
    safe_id = req_id or "unknown"
    try:
        if has_files and req_dir is not None:
            # Keep uploaded files for debugging and write an error log inside reqId folder
            req_dir.mkdir(parents=True, exist_ok=True)
            (req_dir / "error.log").write_text(error_text, encoding="utf-8")
        else:
            # String input failure: write {reqId}_log.json in src/data/input
            payload = dict(inputs)
            payload["error"] = error_text
            (INPUT_ROOT / f"{safe_id}_log.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=False)
