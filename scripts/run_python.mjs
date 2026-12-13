#!/usr/bin/env node
/**
 * Cross-platform Python launcher for MARBLES npm scripts.
 * Probes direct Python 3.10+ interpreters (skipping Windows Store stubs)
 * and falls back to `uv run --project backend python`.
 */

import { spawnSync } from "node:child_process";
import process from "node:process";

const scriptArgs = process.argv.slice(2);
if (scriptArgs.length === 0) {
  console.error("Usage: node scripts/run_python.mjs <script.py> [args...]");
  process.exit(1);
}

const candidates =
  process.platform === "win32"
    ? [
        ["python", []],
        ["py", ["-3"]],
        ["python3", []],
      ]
    : [
        ["python3", []],
        ["python", []],
      ];

const probeCode =
  "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)";

const tried = [];

for (const [cmd, prefixArgs] of candidates) {
  tried.push([cmd, ...prefixArgs].join(" "));
  const probe = spawnSync(cmd, [...prefixArgs, "-c", probeCode], {
    stdio: "ignore",
  });
  if (!probe.error && probe.status === 0) {
    const result = spawnSync(cmd, [...prefixArgs, ...scriptArgs], {
      stdio: "inherit",
    });
    if (result.error) {
      console.error(`Failed to execute ${cmd}: ${result.error.message}`);
      process.exit(1);
    }
    process.exit(result.status ?? 1);
  }
}

tried.push("uv run --project backend python");
const uvProbe = spawnSync("uv", ["--version"], { stdio: "ignore" });
if (!uvProbe.error && uvProbe.status === 0) {
  const result = spawnSync(
    "uv",
    ["run", "--project", "backend", "python", ...scriptArgs],
    { stdio: "inherit" }
  );
  if (result.error) {
    console.error(`Failed to execute uv: ${result.error.message}`);
    process.exit(1);
  }
  process.exit(result.status ?? 1);
}

console.error(
  `No suitable Python (>=3.10) or uv installation found. Tried: ${tried.join(", ")}`
);
process.exit(1);
