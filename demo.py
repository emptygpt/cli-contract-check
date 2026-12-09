#!/usr/bin/env python3
"""Run only the bundled checker against fixed synthetic files; never capture commands."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
CASES = [
    ("pass-success.json", 0, None),
    ("pass-failure.json", 0, None),
    ("fail-code.json", 1, "ERROR_CODE_UNKNOWN"),
    ("fail-exit.json", 1, "RETURN_CODE_MISMATCH"),
    ("fail-non-json.json", 1, "JSON_INVALID"),
    ("fail-stream.json", 1, "JSON_INVALID"),
    ("fail-other-stream.json", 1, "STREAM_NOT_EMPTY"),
    ("invalid-capture.json", 2, None),
]


def main():
    all_ok = True
    for name, expected, kind in CASES:
        proc = subprocess.run(
            [sys.executable, "-B", str(ROOT / "cli_contract_check.py"),
             "--capture", str(ROOT / "examples" / name),
             "--contract", str(ROOT / "examples" / "contract.json")],
            capture_output=True, text=True, timeout=10, check=False,
        )
        try:
            report = json.loads(proc.stdout)
        except ValueError:
            report = {}
        ok = (
            proc.returncode == expected
            and proc.stderr == ""
            and report.get("exit_code") == expected
            and (kind is None or kind in [v["kind"] for v in report.get("violations", [])])
        )
        all_ok = all_ok and ok
        print(json.dumps({"case": name, "expected_exit": expected,
                          "actual_exit": proc.returncode, "verified": ok,
                          "checker_report": report}, sort_keys=True))
    print(json.dumps({"demo_passed": all_ok, "cases": len(CASES), "covered_exit_codes": [0, 1, 2]}))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
