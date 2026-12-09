# Changelog

## 0.2.0

- Add optional `json_select: last_line` to success and failure rules for JSON following log lines. The default `whole` preserves v0.1.0 behavior.
- Add `--run -- command args...` with separate stream capture, timeout, output bounds, and no shell expansion.
- Add a runnable mixed-stderr example and 15 regression tests (44 total).

## 0.1.0

- Validate captured CLI JSON streams, required pointers, stable error codes, and exit codes.
