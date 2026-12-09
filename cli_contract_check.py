#!/usr/bin/env python3
"""Validate explicit captures or explicitly requested commands; captured data stays inert."""

import argparse
import json
import math
import os
import re
import stat
import signal
import subprocess
import tempfile
import time
import sys
from pathlib import Path

MAX_FILE_BYTES = 1024 * 1024
STREAMS = {"stdout", "stderr"}
OTHER_STREAM_POLICIES = {"empty", "nonempty", "allow"}


class InvalidJSON(ValueError):
    pass


class InputError(ValueError):
    def __init__(self, source, message):
        super().__init__(message)
        self.source = source


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidJSON("duplicate JSON object key")
        result[key] = value
    return result


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise InvalidJSON("non-finite JSON number")
    return value


def _reject_constant(_text):
    raise InvalidJSON("non-standard JSON numeric constant")


def parse_json(text):
    """Reject duplicate keys, NaN/Infinity and trailing or prefixed log text."""
    try:
        return json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_float=_finite_float,
            parse_constant=_reject_constant,
        )
    except json.JSONDecodeError as exc:
        raise InvalidJSON(
            f"invalid JSON at line {exc.lineno}, column {exc.colno}"
        ) from None
    except RecursionError:
        raise InvalidJSON("JSON nesting exceeds parser capacity") from None
    except ValueError as exc:
        if isinstance(exc, InvalidJSON):
            raise
        raise InvalidJSON("JSON value exceeds parser capacity") from None


def read_explicit_json(filename, source):
    """Read a bounded regular file. No stdin, discovery, includes or file URLs."""
    if filename == "-":
        raise InputError(source, "stdin is unsupported; provide an explicit file")
    path = Path(filename)
    try:
        if path.is_symlink():
            raise InputError(source, "input file must not be a symbolic link")
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise InputError(source, "input must be a regular file")
            if info.st_size > MAX_FILE_BYTES:
                raise InputError(source, f"file exceeds {MAX_FILE_BYTES} bytes")
            raw = handle.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise InputError(source, f"file exceeds {MAX_FILE_BYTES} bytes")
        text = raw.decode("utf-8", errors="strict")
    except UnicodeError:
        raise InputError(source, "file must be UTF-8 without a BOM") from None
    except OSError as exc:
        raise InputError(source, f"cannot read regular file (errno={exc.errno})") from None
    except ValueError:
        raise InputError(source, "invalid file path") from None
    try:
        return parse_json(text)
    except InvalidJSON as exc:
        raise InputError(source, str(exc)) from None


def exact_keys(value, expected, source, label):
    if type(value) is not dict or set(value) != set(expected):
        raise InputError(source, f"{label} must contain exactly: {', '.join(sorted(expected))}")


def integer_list(value, source, label):
    if (
        type(value) is not list
        or not value
        or any(type(item) is not int for item in value)
        or len(set(value)) != len(value)
    ):
        raise InputError(source, f"{label} must be a nonempty list of distinct integers")


def pointer_tokens(pointer):
    if type(pointer) is not str:
        raise InputError("contract", "JSON pointers must be strings")
    if pointer == "":
        return []
    if not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        raise InputError("contract", "JSON pointers must be empty or start with /; escapes are ~0 and ~1")
    return [token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/")]


def lookup_pointer(document, pointer):
    current = document
    for token in pointer_tokens(pointer):
        if isinstance(current, dict) and token in current:
            current = current[token]
        elif isinstance(current, list) and re.fullmatch(r"0|[1-9][0-9]*", token):
            # Bound conversion as well as access for unusually long index strings.
            if len(token) > len(str(len(current))):
                return False, None
            index = int(token)
            if index >= len(current):
                return False, None
            current = current[index]
        else:
            return False, None
    return True, current


def validate_capture(capture):
    exact_keys(capture, {"stdout", "stderr", "returncode"}, "capture", "capture")
    if type(capture["stdout"]) is not str or type(capture["stderr"]) is not str:
        raise InputError("capture", "stdout and stderr must be strings")
    if type(capture["returncode"]) is not int:
        raise InputError("capture", "returncode must be an integer, not a boolean")


def validate_contract(contract):
    exact_keys(contract, {"version", "success", "failure"}, "contract", "contract")
    if type(contract["version"]) is not int or contract["version"] != 1:
        raise InputError("contract", "version must be integer 1")
    common = {"json_stream", "other_stream", "required"}
    for mode in ("success", "failure"):
        extra = {"returncodes"} if mode == "success" else {"code_pointer", "code_exit_map"}
        rule = contract[mode]
        exact_keys(rule, common | extra | ({"json_select"} if type(rule) is dict and "json_select" in rule else set()), "contract", mode)
        if type(rule.get("json_select", "whole")) is not str or rule.get("json_select", "whole") not in {"whole", "last_line"}:
            raise InputError("contract", f"{mode}.json_select must be whole or last_line")
        if type(rule["json_stream"]) is not str or rule["json_stream"] not in STREAMS:
            raise InputError("contract", f"{mode}.json_stream must be stdout or stderr")
        if type(rule["other_stream"]) is not str or rule["other_stream"] not in OTHER_STREAM_POLICIES:
            raise InputError("contract", f"{mode}.other_stream must be empty, nonempty or allow")
        required = rule["required"]
        if type(required) is not list:
            raise InputError("contract", f"{mode}.required must be a list of JSON pointers")
        for pointer in required:
            pointer_tokens(pointer)
        if len(set(required)) != len(required):
            raise InputError("contract", f"{mode}.required contains duplicate pointers")
    integer_list(contract["success"]["returncodes"], "contract", "success.returncodes")
    failure = contract["failure"]
    pointer_tokens(failure["code_pointer"])
    mapping = failure["code_exit_map"]
    if type(mapping) is not dict or not mapping:
        raise InputError("contract", "failure.code_exit_map must be a nonempty object")
    successes = set(contract["success"]["returncodes"])
    for code, returncodes in mapping.items():
        if type(code) is not str or not code.strip():
            raise InputError("contract", "error codes must be nonempty strings")
        integer_list(returncodes, "contract", "code_exit_map entry")
        if successes.intersection(returncodes):
            raise InputError("contract", "failure returncodes must not overlap success.returncodes")


def result(status, exit_code, mode=None, capture_returncode=None, violations=None, errors=None):
    return {
        "schema_version": 1,
        "status": status,
        "exit_code": exit_code,
        "mode": mode,
        "capture_returncode": capture_returncode,
        "violations": violations or [],
        "errors": errors or [],
    }


def check(capture, contract):
    validate_capture(capture)
    validate_contract(contract)
    returncode = capture["returncode"]
    mode = "success" if returncode in contract["success"]["returncodes"] else "failure"
    rule = contract[mode]
    stream = rule["json_stream"]
    other = "stderr" if stream == "stdout" else "stdout"
    violations = []
    policy = rule["other_stream"]
    if policy == "empty" and capture[other] != "":
        violations.append({"kind": "STREAM_NOT_EMPTY", "stream": other, "characters": len(capture[other])})
    elif policy == "nonempty" and capture[other] == "":
        violations.append({"kind": "STREAM_EMPTY", "stream": other})
    try:
        selected = capture[stream]
        if rule.get("json_select", "whole") == "last_line":
            selected = next((line for line in reversed(selected.split("\n")) if line.strip()), "")
        document = parse_json(selected)
    except InvalidJSON as exc:
        violations.append({"kind": "JSON_INVALID", "stream": stream, "message": str(exc)})
    else:
        missing = set()
        for pointer in rule["required"]:
            found, _ = lookup_pointer(document, pointer)
            if not found:
                missing.add(pointer)
                violations.append({"kind": "REQUIRED_FIELD_MISSING", "stream": stream, "pointer": pointer})
        if mode == "failure":
            pointer = rule["code_pointer"]
            found, code = lookup_pointer(document, pointer)
            context = {"stream": stream, "pointer": pointer}
            if not found:
                if pointer not in missing:
                    violations.append({"kind": "ERROR_CODE_MISSING", **context})
            elif type(code) is not str or not code.strip():
                violations.append({"kind": "ERROR_CODE_TYPE", **context})
            elif code not in rule["code_exit_map"]:
                violations.append({"kind": "ERROR_CODE_UNKNOWN", **context, "observed_code": code})
            elif returncode not in rule["code_exit_map"][code]:
                violations.append({
                    "kind": "RETURN_CODE_MISMATCH", **context, "observed_code": code,
                    "expected_returncodes": rule["code_exit_map"][code], "actual_returncode": returncode,
                })
    return result("violation" if violations else "pass", 1 if violations else 0, mode, returncode, violations)


def run_capture(command, timeout):
    """Run an argv list without a shell, bounding time and each output stream."""
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        try:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stdout,
                                    stderr=stderr, start_new_session=(os.name == "posix"))
        except (OSError, ValueError):
            raise InputError("run", "cannot start executable") from None
        deadline = time.monotonic() + timeout
        try:
            while True:
                if any(os.fstat(handle.fileno()).st_size > MAX_FILE_BYTES for handle in (stdout, stderr)):
                    raise InputError("run", f"output stream exceeds {MAX_FILE_BYTES} bytes")
                if proc.poll() is not None:
                    break
                if time.monotonic() >= deadline:
                    raise InputError("run", "command timed out")
                time.sleep(0.01)
        finally:
            # Also stop descendants that inherited the capture handles on POSIX.
            if os.name == "posix":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            elif proc.poll() is None:
                proc.kill()
            proc.wait()
        streams = []
        for handle in (stdout, stderr):
            handle.seek(0)
            raw = handle.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                raise InputError("run", f"output stream exceeds {MAX_FILE_BYTES} bytes")
            try:
                streams.append(raw.decode("utf-8"))
            except UnicodeError:
                raise InputError("run", "command output must be UTF-8") from None
        return {"stdout": streams[0], "stderr": streams[1], "returncode": proc.returncode}


class JSONArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise InputError("arguments", message)


def main(argv=None):
    parser = JSONArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--capture")
    parser.add_argument("--contract")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--help", action="store_true")
    try:
        arguments = list(sys.argv[1:] if argv is None else argv)
        separator = arguments.index("--") if "--" in arguments else len(arguments)
        command = arguments[separator + 1:]
        args = parser.parse_args(arguments[:separator])
        if args.help:
            output = result("help", 0)
            output["usage"] = "python3 cli_contract_check.py --contract contract.json (--capture capture.json | --run [--timeout 10] -- command [args...])"
            output["exit_codes"] = {"0": "contract satisfied", "1": "contract violation", "2": "invalid input"}
        else:
            if args.contract is None or (args.capture is not None) == args.run:
                raise InputError("arguments", "--contract and exactly one of --capture or --run are required")
            if not math.isfinite(args.timeout) or args.timeout <= 0:
                raise InputError("arguments", "--timeout must be a positive finite number")
            if args.run != bool(command) or (args.run and separator == len(arguments)):
                raise InputError("arguments", "--run requires -- followed by a command; capture mode takes no command")
            contract = read_explicit_json(args.contract, "contract")
            validate_contract(contract)
            capture = run_capture(command, args.timeout) if args.run else read_explicit_json(args.capture, "capture")
            output = check(capture, contract)
    except InputError as exc:
        output = result("invalid_input", 2, errors=[{"source": exc.source, "message": str(exc)}])
    # ASCII escaping also keeps output valid on terminals with non-UTF-8 encodings.
    sys.stdout.write(json.dumps(output, ensure_ascii=True, allow_nan=False, sort_keys=True) + "\n")
    return output["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
