# cli-contract-check

Check a CLI's JSON output, error codes, and exit codes against an explicit contract. Python 3.9+, standard library only.

## 30-second quick start

```bash
curl -fsSL https://github.com/emptygpt/cli-contract-check/archive/refs/tags/v0.2.0.tar.gz | tar -xz
cd cli-contract-check-0.2.0
python3 -B cli_contract_check.py --contract examples/mixed-contract.json --run -- python3 examples/mixed_cli.py
```

The example command writes a log line followed by a JSON error to stderr and exits `2`. The checker returns `status: pass` and exits `0`: an application failure can satisfy its contract.

To check a previously captured output:

```bash
python3 -B cli_contract_check.py --capture examples/mixed-stderr.json --contract examples/mixed-contract.json
python3 -B cli_contract_check.py --capture examples/fail-code.json --contract examples/contract.json
```

The second command exits `1` with `ERROR_CODE_UNKNOWN`: the fixture reports `VALIDATION_ERROR` where the contract requires `INVALID_ARGUMENT`.

## Contract and capture format

A capture is a JSON object containing exactly `stdout` (string), `stderr` (string), and `returncode` (integer). See [a success](examples/pass-success.json) and [an application failure](examples/pass-failure.json).

Start with [the example contract](examples/contract.json). Contract `version` remains `1`.

* `success.returncodes` selects success mode; all other application exit codes select failure mode.
* `json_stream`: `stdout` or `stderr`.
* `json_select` (optional): `whole` (default, compatible with v0.1.0) parses the entire stream. `last_line` parses only its last nonblank LF-delimited line, allowing preceding logs and trailing blank lines. CRLF is supported. It does not search backwards for valid JSON or accept a trailing log after JSON. Pretty-printed multiline JSON needs `whole`.
* `other_stream`: `empty`, `nonempty`, or `allow`. Selection does not change this policy.
* `required`: JSON Pointers that must exist. Presence includes null; this is not a JSON Schema validator.
* Failure rules also specify `code_pointer` and `code_exit_map`, mapping nonempty string codes to allowed application exit codes.

JSON parsing rejects duplicate keys, nonfinite numbers, and malformed JSON. Unknown contract fields are rejected. Failure categories and business meaning are defined by the caller.

## Execute a command directly

```bash
python3 -B cli_contract_check.py --contract contract.json --timeout 5 --run -- command arg1 arg2
```

Options precede `--`; everything after it is the command's argument list. No shell is used. stdin is closed. The contract is validated before starting the command. Default timeout: 10 seconds. Each captured stream is limited to 1 MiB; streams must be UTF-8. Timeout, startup errors, invalid output encoding, or an exceeded limit return checker exit `2`. Run only commands you intend to execute. On POSIX the command runs in its own process group; remaining processes in that group are stopped when collection ends. Windows stops the direct child only.

`--capture` and `--run` are mutually exclusive. Capture mode never executes captured text, resolves includes, or discovers files. Explicit JSON input files must be regular UTF-8 files, not symlinks or stdin, at most 1 MiB each. Run mode uses temporary output files; the size check is polled, so a fast writer can briefly exceed the cap before being stopped.

## Report

One JSON report is printed to stdout, including for argument errors and `--help`. Captured command output is not forwarded.

| Checker exit | Meaning |
| --- | --- |
| `0` | Contract satisfied, including an expected application failure. |
| `1` | Contract violation: invalid JSON, missing field, unknown code, incorrect exit, or stream policy violation. |
| `2` | Invalid arguments, input, or command collection failure. |

## Existing CLI captures

```bash
python3 -B cli_contract_check.py --capture examples/xy-fleet-success.json --contract examples/xy-fleet-contract.json
python3 -B cli_contract_check.py --capture examples/xy-fleet-failure.json --contract examples/xy-fleet-contract.json
```

These read-only CLI captures preserve output streams and exit codes. Task details were omitted and IDs replaced with sample values. Both pass. The failure uses JSON on stdout, code `no_task`, application exit `1`.

## Tests

```bash
python3 -B demo.py
python3 -B -m unittest -v
```

The mixed-stderr selection follows the last-line error-envelope convention discussed in [MCP Inspector #3138](https://github.com/modelcontextprotocol/inspector/issues/3138). Capture streams and status together, as test frameworks do with [subprocess captures](https://docs.pytest.org/en/stable/how-to/capture-stdout-stderr.html). Unlike a general [jq stream filter](https://jqlang.org/manual/), this tool applies a caller-specified code/exit contract.

[MIT License](LICENSE).
