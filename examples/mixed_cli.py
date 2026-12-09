"""A CLI with logs before its JSON error envelope."""
import json
import sys

print("log line", file=sys.stderr)
print(json.dumps({"error": {"code": "INVALID_ARGUMENT", "message": "bad input"}}), file=sys.stderr)
raise SystemExit(2)
