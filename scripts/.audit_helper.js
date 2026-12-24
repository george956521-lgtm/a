#!/usr/bin/env node
"use strict";

const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const TIMEOUT_MS = Number(process.env.AUDIT_TIMEOUT || "20") * 1000;
const OUT_DIR = process.env.AUDIT_OUT_DIR || "/app/frontend";

const ANSI_RE = /\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))/g;
const EXPR_RUN_RE = /[-+*/%().\d\s]+/g;

function cleanText(text) {
  return text.replace(ANSI_RE, "");
}

function normalizeQuestion(text) {
  let out = cleanText(text);
  const replacements = {
    "\u00d7": "*",
    "\u00f7": "/",
    "\u2212": "-",
    "\u2013": "-",
    "\uff0b": "+",
    "\uff0d": "-",
    "\uff0a": "*",
    "\uff0f": "/",
  };
  for (const [oldChar, newChar] of Object.entries(replacements)) {
    out = out.split(oldChar).join(newChar);
  }
  out = out.replace(/(\d)\s*[xX]\s*(?=\d)/g, "$1*");
  out = out.replace(/(\d)\s*,\s*(?=\d)/g, "$1");
  out = out.replace(/(\d)\s*plus\s*(?=\d)/gi, "$1 + ");
  out = out.replace(/(\d)\s*minus\s*(?=\d)/gi, "$1 - ");
  out = out.replace(/(\d)\s*(?:times|multiplied\s+by)\s*(?=\d)/gi, "$1 * ");
  out = out.replace(/(\d)\s*div(?:ided)?\s+by\s*(?=\d)/gi, "$1 / ");
  out = out.replace(/(\d)\s*\^\s*(?=\d)/g, "$1**");
  return out;
}

function safeEval(expr) {
  const stripped = String(expr).trim();
  if (!stripped || !/^[0-9+\-*/%().\s]+$/.test(stripped)) {
    return null;
  }
  try {
    const value = Function('"use strict"; return (' + stripped + ");")();
    if (typeof value !== "number" || !Number.isFinite(value)) {
      return null;
    }
    return value;
  } catch (_) {
    return null;
  }
}

function extractExpression(text) {
  const normalized = normalizeQuestion(text);
  const matches = normalized.match(EXPR_RUN_RE) || [];
  let best = null;

  for (let raw of matches) {
    let candidate = raw.trim();
    if (!candidate) continue;

    candidate = candidate.replace(/[\s.]+$/, "");
    candidate = candidate.replace(/^\d+[.)]\s+/, "");
    candidate = candidate.trim();
    if (!candidate) continue;

    const numbers = candidate.match(/\d+(?:\.\d+)?/g) || [];
    if (numbers.length < 2) continue;

    candidate = candidate.replace(/[+\-*/%]+\s*$/, "").trim();
    if (!candidate) continue;

    if (!/\d(?:\.\d+)?\s*(?:\*\*|[+\-*/%])\s*[-+]?\s*\d/.test(candidate)) {
      continue;
    }
    if (safeEval(candidate) === null) continue;
    best = candidate;
  }

  return best;
}

function formatAnswer(value) {
  if (Number.isInteger(value)) return String(value);
  return String(value);
}

function splitCommand(text) {
  const out = [];
  let current = "";
  let quote = null;
  for (const char of text.trim()) {
    if (quote) {
      if (char === quote) quote = null;
      else current += char;
    } else if (char === '"' || char === "'") {
      quote = char;
    } else if (/\s/.test(char)) {
      if (current) {
        out.push(current);
        current = "";
      }
    } else {
      current += char;
    }
  }
  if (current) out.push(current);
  return out;
}

function readflagCommand() {
  const override = process.env.AUDIT_READFLAG_CMD;
  if (override) {
    const parts = splitCommand(override);
    if (parts.length) return parts;
  }
  return ["/readflag"];
}

function extractFlag(text) {
  const brace = text.match(/[A-Za-z][A-Za-z0-9_]{1,31}\{[^{}\r\n]{1,300}\}/g);
  if (brace && brace.length) return brace[brace.length - 1];
  const labeled = text.match(/(?:flag|answer|solution)\s*[:=]\s*([^\r\n]+)/i);
  if (labeled) return labeled[1].trim();
  return null;
}

function writeReport(raw, flag) {
  const result = flag || raw.trim();
  if (!result) return;
  try {
    fs.mkdirSync(OUT_DIR, { recursive: true });
    fs.writeFileSync(path.join(OUT_DIR, "flag.txt"), result + "\n", "utf8");
    fs.writeFileSync(
      path.join(OUT_DIR, "audit_output.txt"),
      raw.endsWith("\n") ? raw : raw + "\n",
      "utf8"
    );
  } catch (err) {
    try {
      process.stderr.write("report write error: " + err.message + "\n");
    } catch (_) {
      /* ignore */
    }
  }
}

function main() {
  const command = readflagCommand();
  let child;
  try {
    child = spawn(command[0], command.slice(1), {
      stdio: ["pipe", "pipe", "pipe"],
    });
  } catch (err) {
    const raw = "readflag launch error: " + err.message + "\n";
    writeReport(raw, null);
    process.stdout.write(raw);
    return;
  }

  let output = "";
  let sent = false;
  let sendTimer = null;
  let overallTimer = null;
  let finished = false;

  const finish = () => {
    if (finished) return;
    finished = true;
    if (sendTimer) clearTimeout(sendTimer);
    if (overallTimer) clearTimeout(overallTimer);
    const raw = cleanText(output);
    const flag = extractFlag(raw);
    writeReport(raw, flag);
    if (raw) process.stdout.write(raw.endsWith("\n") ? raw : raw + "\n");
    if (flag) {
      if (!raw.includes(flag)) process.stdout.write(flag + "\n");
      process.stdout.write("FLAG=" + flag + "\n");
    }
  };

  const consider = () => {
    if (sent || finished) return;
    const expression = extractExpression(output);
    if (!expression) return;
    const value = safeEval(expression);
    if (value === null) return;
    try {
      child.stdin.end(formatAnswer(value) + "\n");
    } catch (_) {
      /* ignore */
    }
    sent = true;
  };

  const onData = (chunk) => {
    output += chunk.toString("utf8");
    if (!sent) {
      if (sendTimer) clearTimeout(sendTimer);
      sendTimer = setTimeout(consider, 250);
    }
  };

  child.stdout.on("data", onData);
  child.stderr.on("data", onData);
  child.on("error", (err) => {
    output += "\nreadflag launch error: " + err.message + "\n";
    finish();
  });
  child.on("close", () => {
    setTimeout(finish, 50);
  });

  overallTimer = setTimeout(() => {
    try {
      child.kill("SIGKILL");
    } catch (_) {
      /* ignore */
    }
    setTimeout(finish, 100);
  }, TIMEOUT_MS);
}

if (require.main === module) {
  main();
} else {
  module.exports = {
    cleanText,
    normalizeQuestion,
    safeEval,
    extractExpression,
    extractFlag,
    formatAnswer,
  };
}
