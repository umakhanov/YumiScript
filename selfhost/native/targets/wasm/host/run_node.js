#!/usr/bin/env node
// Run a YumiScript WebAssembly module under node:   node run_node.js PROGRAM.wasm [argument ...]
// The program runs in a worker thread with a large stack (YUMI_WASM_STACK_MB, default 256): the engine's own stack, not the module, limits recursion, and the
// default of the main thread (about 1 MB) allows only a few thousand nested YumiScript calls where a native program has millions of bytes (docs/PLATFORMS.md section 6.3).
// Standard input is read completely before the program starts (not interactive).  The environment passed to the program is the YUMI_* variables of this
// process plus those named in YUMI_WASM_ENV (comma separated): the program's argument area is 16 KiB.  Exit status = the program's.
"use strict";
const { Worker, isMainThread, workerData } = require("node:worker_threads");
const fs = require("node:fs");
const path = require("node:path");

function writeAll(fd, chunk) {
  let at = 0;
  while (at < chunk.length) {
    try { at += fs.writeSync(fd, chunk, at, chunk.length - at); }
    catch (e) { if (e.code !== "EAGAIN") throw e; }
  }
}

if (isMainThread) {
  if (process.argv.length < 3) { console.error("usage: node run_node.js PROGRAM.wasm [argument ...]"); process.exit(2); }
  let stdin = Buffer.alloc(0);
  if (!process.stdin.isTTY) { try { stdin = fs.readFileSync(0); } catch (e) { /* closed stdin reads as empty */ } }
  const env = {};
  const allowed = (process.env.YUMI_WASM_ENV || "").split(",").filter(Boolean);
  for (const k of Object.keys(process.env)) if (k.startsWith("YUMI_") || allowed.includes(k)) env[k] = process.env[k];
  const stack = Number(process.env.YUMI_WASM_STACK_MB || 256);
  const worker = new Worker(__filename, { workerData: { file: process.argv[2], args: process.argv.slice(2), env, stdin }, resourceLimits: { stackSizeMb: stack, maxOldGenerationSizeMb: 4096 } });
  worker.on("error", (e) => { console.error("run_node: " + (e && e.message)); process.exitCode = 1; });
  worker.on("exit", (code) => { if (process.exitCode === undefined) process.exitCode = code; });
} else {
  const host = require(path.join(__dirname, "yumiscript_host.js"));
  (async () => {
    const bytes = fs.readFileSync(workerData.file);
    const result = await host.run(bytes, { args: workerData.args, env: workerData.env, stdin: new Uint8Array(workerData.stdin),
      stdout: (c) => writeAll(1, c), stderr: (c) => writeAll(2, c) });
    process.exit(result.code);
  })().catch((e) => { console.error("run_node: " + (e && e.stack || e)); process.exit(1); });
}
