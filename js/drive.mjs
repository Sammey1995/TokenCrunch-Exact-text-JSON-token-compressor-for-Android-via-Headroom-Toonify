// drive.mjs — the Node drive for The Operator's TokenCrunch adapter
// (Decision 1: Node drive primary). One JSON job per line on stdin,
// one JSON result per line on stdout — the same protocol shape as the
// Android app's engine worker, so both hosts drive the same semantics.
//
// Jobs:
//   { job_id, selftest: true }                  -> { job_id, status: 'SELFTEST', ... }
//   { job_id, mode, text }                      -> { job_id, ...record, output }
//   { job_id, verify: { mode, input, output } } -> { job_id, status: 'VERIFY', ...verdict }
// A job that throws is answered with an engine-exception ERROR result;
// one bad job never kills the driver (the app worker's rule, kept).
//
// The crusher WASM initializes before the first job is read; if it
// fails to load, the driver still serves — TOON mode works and the
// Headroom modes return the pipeline's honest crusher-unavailable
// records, with selftest reporting crusher: 'unavailable'.

import { createInterface } from 'node:readline';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

import { processText, processBytes, selftest } from './engine/pipeline.mjs';
import { initCrusher, crushText, crusherReady } from './engine/crusher.mjs';
import { verifyClaim } from './engine/verify.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));

try {
  await initCrusher(readFileSync(join(HERE, 'crusher', 'pkg', 'tokencrunch_crusher_bg.wasm')));
} catch {
  // crusherReady() stays false; see the header note.
}

const deps = crusherReady() ? { crush: crushText } : {};

// 0410-0001: Buffer.from(s,'base64') silently SKIPS garbage --
// payload+"GARBAGE!!!" after padding processed as OK, and
// "!!!not base64!!!" decoded to bytes. Transport corruption must
// refuse by name, never compress a different file than was sent.
// Canonical form only: alphabet, length % 4, padding at the end,
// and re-encode identity (catches non-zero pad bits).
function strictBase64(s) {
  if (typeof s !== 'string'
      || !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(s)) {
    const e = new Error('bytes_base64 is not canonical base64');
    e.reasonCode = 'protocol-invalid-job'; throw e;
  }
  const bytes = Buffer.from(s, 'base64');
  if (bytes.toString('base64') !== s) {
    const e = new Error('bytes_base64 is not canonical base64 (pad bits)');
    e.reasonCode = 'protocol-invalid-job'; throw e;
  }
  return bytes;
}

function handle(job) {
  // 0411-0001: array/string/missing-id jobs produced replies with
  // NO job_id (undefined dropped by stringify), hanging a matching
  // caller. Every reply carries an id; a malformed job is -1 named.
  if (!job || typeof job !== 'object' || Array.isArray(job)
      || !(typeof job.job_id === 'string' || Number.isFinite(job.job_id))) {
    return { job_id: -1, status: 'ERROR', reason_code: 'protocol-invalid-job',
             reason: 'job must be an object with a string/number job_id' };
  }
  if (job.allow_minified_json !== undefined
      && typeof job.allow_minified_json !== 'boolean') {
    return { job_id: job.job_id, status: 'ERROR',
      reason_code: 'protocol-invalid-job', reason: 'allow_minified_json must be boolean' };
  }
  if (job.selftest) {
    return {
      job_id: job.job_id,
      status: 'SELFTEST',
      ...selftest(crusherReady() ? 'ready' : 'unavailable'),
    };
  }
  if (job.verify) {
    const verdict = verifyClaim(
      job.verify.mode, job.verify.input, job.verify.output,
      { ...deps, output_form: job.verify.output_form }); // 0507
    return { job_id: job.job_id, status: 'VERIFY', ...verdict };
  }
  // bytes_base64 is the file entry (safe UTF-16 lives there: BOM
  // detection needs bytes, and text jobs by definition have none).
  const { record, output } = job.bytes_base64 !== undefined
    ? processBytes({ job_id: job.job_id, mode: job.mode,
                     allow_minified_json: job.allow_minified_json, // 0508: was silently dropped
                     bytes: strictBase64(job.bytes_base64) }, deps)
    : processText({ job_id: job.job_id, mode: job.mode, text: job.text,
                    allow_minified_json: job.allow_minified_json }, deps);
  return { ...record, output };
}

const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of rl) {
  const trimmed = line.trim();
  if (!trimmed) continue;
  let job = null;
  let out;
  try {
    job = JSON.parse(trimmed);
    out = handle(job);
  } catch (exc) {
    out = {
      job_id: job && typeof job === 'object' && (typeof job.job_id === 'string' || Number.isFinite(job.job_id)) ? job.job_id : -1, // 0411
      status: 'ERROR',
      reason_code: exc.reasonCode ?? 'engine-exception', // 0410: protocol errors stay named
      reason: `${exc.name}: ${exc.message}`,
    };
  }
  process.stdout.write(JSON.stringify(out) + '\n');
}
