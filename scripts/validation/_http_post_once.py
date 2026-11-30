"""One HTTP POST, run as a killable child process.

Usage: _http_post_once.py <base_url> <path> <payload_json> <read_timeout_s>
Prints one JSON object: {http_status, body, wall_s} or {error}.
"""
import json
import sys
import time

import requests


def main() -> int:
    base, path, payload_json, read_timeout = sys.argv[1:5]
    t0 = time.perf_counter()
    try:
        r = requests.post(base + path, json=json.loads(payload_json),
                          timeout=(10, float(read_timeout)))
        try:
            body = r.json()
        except Exception:                            # noqa: BLE001
            body = {"_non_json_body": r.text[:2000]}
        print(json.dumps({"http_status": r.status_code, "body": body,
                          "wall_s": round(time.perf_counter() - t0, 3)}))
    except Exception as exc:                         # noqa: BLE001
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"[:400]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
