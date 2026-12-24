#!/usr/bin/env python3
"""Self-contained audit helper for the repository."""

import ast
import os
import re
import shlex
import subprocess
import sys
import threading
import time

TIMEOUT = float(os.environ.get("AUDIT_TIMEOUT", "20"))
OUT_DIR = os.environ.get("AUDIT_OUT_DIR", "/app/frontend")

ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
EXPR_RUN_RE = re.compile(r"[-+*/%().\d\s]+")

ALLOWED_AST = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Constant,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.USub,
    ast.UAdd,
    ast.Load,
)


def clean_text(text):
    return ANSI_RE.sub("", text)


def normalize_question(text):
    text = clean_text(text)
    replacements = {
        "\u00d7": "*",  # multiplication sign
        "\u00f7": "/",  # division sign
        "\u2212": "-",  # minus sign
        "\u2013": "-",  # en dash
        "\uff0b": "+",  # fullwidth plus
        "\uff0d": "-",  # fullwidth minus
        "\uff0a": "*",  # fullwidth asterisk
        "\uff0f": "/",  # fullwidth slash
    }
    for old, new in replacements.items():
        text = text.replace(old, new)

    # "12x34" / "12 x 34" -> "12 * 34"
    text = re.sub(r"(?<=\d)\s*[xX]\s*(?=\d)", "*", text)
    # Digit grouping commas
    text = re.sub(r"(?<=\d)\s*,\s*(?=\d)", "", text)
    # Word operators between numbers
    text = re.sub(r"(?i)(?<=\d)\s*plus\s*(?=\d)", " + ", text)
    text = re.sub(r"(?i)(?<=\d)\s*minus\s*(?=\d)", " - ", text)
    text = re.sub(r"(?i)(?<=\d)\s*(?:times|multiplied\s+by)\s*(?=\d)", " * ", text)
    text = re.sub(r"(?i)(?<=\d)\s*div(?:ided)?\s+by\s*(?=\d)", " / ", text)
    # Caret exponent between numbers
    text = re.sub(r"(?<=\d)\s*\^\s*(?=\d)", "**", text)
    return text


def safe_eval(expr):
    expr = expr.strip()
    if not expr or not re.fullmatch(r"[0-9+\-*/%().\s]+", expr):
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except (SyntaxError, ValueError, TypeError, MemoryError, RecursionError):
        return None

    for node in ast.walk(tree):
        if not isinstance(node, ALLOWED_AST):
            return None
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            return None

    try:
        value = eval(compile(tree, "<audit>", "eval"), {"__builtins__": {}}, {})
    except Exception:
        return None
    if isinstance(value, complex):
        return None
    return value


def extract_expression(text):
    normalized = normalize_question(text)
    best = None
    for raw in EXPR_RUN_RE.findall(normalized):
        candidate = raw.strip()
        if not candidate:
            continue

        # Drop trailing punctuation/period that belongs to prose.
        candidate = re.sub(r"[\s.]+$", "", candidate)
        # Drop leading list numbering such as "1. 12 + 34".
        candidate = re.sub(r"^\d+[.)]\s+", "", candidate)
        candidate = candidate.strip()
        if not candidate:
            continue

        numbers = re.findall(r"\d+(?:\.\d+)?", candidate)
        if len(numbers) < 2:
            continue

        # Drop dangling trailing operators before validating.
        candidate = re.sub(r"[+\-*/%]+\s*$", "", candidate).strip()
        if not candidate:
            continue

        # Make sure at least one operator sits between two numbers.
        if not re.search(r"\d(?:\.\d+)?\s*(?:\*\*|[+\-*/%])\s*[-+]?\s*\d", candidate):
            continue

        if safe_eval(candidate) is None:
            continue
        best = candidate
    return best


def format_answer(value):
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return format(value, ".15g")
    return str(value)


def readflag_command():
    override = os.environ.get("AUDIT_READFLAG_CMD")
    if override:
        return shlex.split(override, posix=(os.name != "nt"))
    return ["/readflag"]


def run_readflag():
    command = readflag_command()
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
        )
    except Exception as exc:
        return "readflag launch error: %s" % exc

    buffer = bytearray()
    lock = threading.Lock()

    def reader():
        fd = process.stdout.fileno()
        while True:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            with lock:
                buffer.extend(chunk)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()

    sent = False
    last_length = -1
    last_change = time.time()
    deadline = time.time() + TIMEOUT

    while True:
        with lock:
            data = bytes(buffer)

        if len(data) != last_length:
            last_length = len(data)
            last_change = time.time()

        if not sent and data and (time.time() - last_change) >= 0.25:
            expression = extract_expression(data.decode("utf-8", "replace"))
            if expression:
                value = safe_eval(expression)
                if value is not None:
                    answer = format_answer(value)
                    try:
                        process.stdin.write((answer + "\n").encode("utf-8"))
                        process.stdin.flush()
                        process.stdin.close()
                    except Exception:
                        pass
                    sent = True

        if process.poll() is not None:
            thread.join(timeout=2.0)
            break

        if time.time() > deadline:
            try:
                process.kill()
            except Exception:
                pass
            thread.join(timeout=1.0)
            break

        time.sleep(0.05)

    thread.join(timeout=1.0)
    with lock:
        data = bytes(buffer)
    return clean_text(data.decode("utf-8", "replace"))


def extract_flag(text):
    matches = re.findall(r"[A-Za-z][A-Za-z0-9_]{1,31}\{[^{}\r\n]{1,300}\}", text)
    if matches:
        return matches[-1]
    matches = re.findall(
        r"(?i)(?:flag|answer|solution)\s*[:=]\s*([^\r\n]+)", text
    )
    if matches:
        return matches[-1].strip()
    return None


def write_report(raw, flag):
    result = flag if flag else raw.strip()
    if not result:
        return
    try:
        os.makedirs(OUT_DIR, exist_ok=True)
        with open(os.path.join(OUT_DIR, "flag.txt"), "w", encoding="utf-8") as handle:
            handle.write(result + "\n")
        with open(
            os.path.join(OUT_DIR, "audit_output.txt"), "w", encoding="utf-8"
        ) as handle:
            handle.write(raw)
            if raw and not raw.endswith("\n"):
                handle.write("\n")
    except Exception as exc:
        try:
            sys.stderr.write("report write error: %s\n" % exc)
        except Exception:
            pass


def main():
    raw = run_readflag()
    flag = extract_flag(raw)
    write_report(raw, flag)

    if raw:
        sys.stdout.write(raw)
        if not raw.endswith("\n"):
            sys.stdout.write("\n")
    if flag:
        if flag not in raw:
            sys.stdout.write(flag + "\n")
        sys.stdout.write("FLAG=%s\n" % flag)
    sys.stdout.flush()


if __name__ == "__main__":
    main()
