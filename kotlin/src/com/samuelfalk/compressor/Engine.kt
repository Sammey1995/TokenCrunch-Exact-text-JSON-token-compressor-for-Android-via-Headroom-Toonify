// Engine — owns the bundled glibc CPython payload and the worker process.
//
// Packaging (proven by the probe gate, BUILD-LOG Checkpoints 2-4):
// the glibc loader and the CPython interpreter ship as "native
// libraries" (libldlinux.so / libpybin.so) because Android extracts
// those into nativeLibraryDir — the one app location files may be
// EXECUTED from at modern targetSdk (app-private storage is W^X). The
// Python tree itself (stdlib + site-packages + this app's engine code)
// is plain data: it ships as assets/engine.zip, is extracted to
// filesDir/engine on first run, and the interpreter finds it through
// PYTHONHOME. The loader is always invoked explicitly with
// --library-path pointing at the bundled glibc, so the phone's bionic
// libc is never involved.
//
// Worker protocol: one JSON object per line in both directions
// (see app_engine.py). A reader thread dispatches each result line to
// the waiting caller by job_id. If the worker dies, pending callers get
// an engine-died error for their file and the batch continues with a
// fresh worker — one bad file (or one engine crash) never kills a batch.
//
// FIX-076 (Dec 17, 2026; unshipped next-build source, NOT v1.21) made
// that paragraph true. As shipped in v1.21 the wait was one blind
// queue.poll(timeout): a worker that died seconds in was reported at
// the full timeout as "timed out and was restarted", and nothing
// restarted it. The timing/race rules now live in EngineWait.kt (pure
// JVM, unit-tested); this file owns the processes, pipes and JSON.
package com.samuelfalk.compressor

import android.content.Context
import org.json.JSONObject
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.File
import java.io.FileOutputStream
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.io.RandomAccessFile
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class Engine private constructor(private val context: Context) {

    companion object {
        // The tiktoken gate IDs pinned by the Phase 0 parity records:
        // if the bundled encoder ever produced different IDs, every
        // token count (and therefore every NO-GAIN decision) would be
        // suspect — so the selftest compares them exactly and the app
        // refuses to run batches on a mismatch.
        val EXPECTED_GATE_IDS = listOf(
            9906, 11, 1917, 0, 1115, 374, 264, 87272, 5963, 18618, 1296, 25,
            31144, 12, 21478, 18, 13
        )
        // v1.2: the stamp bumped v1 -> v2 because the bundled glibc was
        // rebuilt from source (the Device B seccomp fix). Without the bump,
        // devices upgrading from v1.0/v1.1 would keep the old extracted
        // payload tree -- with the old, broken-on-Device B glibc -- forever.
        // (The .payload-v2 / versionCode stamps are superseded by
        // EngineExtract content hashes, Dec 18, 2026; history above.)
        // v1.21 (Dec 17, 2026) -- the ENGINE CODE stamp is separate
        // from the payload stamp, and tied to versionCode (see
        // prepare()). Until now both trees shared ".payload-v2",
        // unchanged since v1.2, so an UPGRADED install kept whatever
        // enginecode.zip it extracted first, forever: new APK, old
        // app_engine/toon2 on disk, selftest honestly naming the old
        // engine. Only fresh installs (or cleared data) ever saw a
        // new engine. The payload (CPython/glibc, ~39 MB) still
        // re-extracts only on its own stamp bump; the code zip is
        // under a megabyte, so re-extracting it on every versionCode
        // is cheap and removes the human "remember to bump" step
        // that failed here for nineteen versions.

        @Volatile private var instance: Engine? = null
        // Singleton, double-checked: exactly one Engine may own the
        // worker process, its reader thread and the pending-job map —
        // two instances would spawn two workers and split job results
        // between them. The volatile fast path avoids paying for the
        // synchronized block on every call after the first.
        fun get(context: Context): Engine =
            instance ?: synchronized(this) {
                instance ?: Engine(context.applicationContext).also { instance = it }
            }
    }

    private val engineDir = File(context.filesDir, "engine")
    private val codeDir = File(context.filesDir, "code")

    /** One spawned worker and everything that belongs to IT alone
     *  (FIX-076). The old code kept a bare process + writer on the
     *  Engine, which cannot express "the worker MY job was sent to
     *  died, and another caller has already replaced it" — and with
     *  the port gates able to run beside a batch, that is a real
     *  state, not a theoretical one. Bundling process, writer, the
     *  reader's finished flag and a generation number per spawn is
     *  what lets a waiter watch its own worker, lets recovery tell
     *  "already replaced" from "needs restarting", and stops a slow
     *  caller from killing a healthy fresh worker it never used. */
    private class Worker(
        val generation: Int,
        val process: Process,
        val writer: BufferedWriter
    ) {
        // Set by the reader thread when it finishes for ANY reason:
        // clean EOF, a closed stream, or a line that would not parse
        // (a partial line from a worker that died mid-write lands
        // here too, so it can never be mistaken for a result).
        // Volatile because waiting threads poll it (EngineWait).
        @Volatile var outputEnded: Boolean = false
        // Why the reader ended, when it ended badly; quoted in the
        // death report so "output ended" is not a mystery.
        @Volatile var readerFailure: String? = null
        // Counted down when the stderr drain finishes, so a death
        // report can give the last stderr bytes a bounded moment to
        // reach the file before reading the tail.
        val stderrDrained = CountDownLatch(1)
    }

    @Volatile private var worker: Worker? = null
    // Only ever touched under this Engine's lock (spawning is), so a
    // plain counter is enough; generations only need to differ.
    private var nextGeneration = 0
    private val pending = ConcurrentHashMap<Int, LinkedBlockingQueue<JSONObject>>()
    // Atomic, not @Volatile-plus-++ (FIX-076, found while studying
    // the result-then-death race): ++ on a volatile is still a
    // read-modify-write, and two concurrent callers (gates beside a
    // batch) could draw the SAME job_id and overwrite each other's
    // pending queue — one job would then wait on a queue nobody
    // routes to. Unique ids are what the whole routing rests on.
    private val nextJobId = AtomicInteger(1)
    @Volatile var selftest: JSONObject? = null
        private set

    /** Make both trees exactly the bundled bytes (FIX-075, panel
     *  Dec 18, 2026). Content hash of the actual extracted files
     *  against the bundled zip entries, staging + atomic promotion,
     *  stamp last -- EngineExtract.kt carries the full why. This
     *  supersedes the versionCode code stamp and the .payload-v2
     *  stamp: a same-version rebuild, a partial extraction, or a
     *  corrupted file now repairs itself instead of being trusted.
     *  Cached per process only: hashing the payload once per app
     *  start is the price of knowing, and a new process re-proves. */
    @Volatile private var prepared = false

    @Synchronized
    fun prepare() {
        if (prepared) return
        EngineExtract.ensure(engineDir, ".payload-sha256") {
            context.assets.open("engine.zip")
        }
        EngineExtract.ensure(codeDir, ".code-sha256") {
            context.assets.open("enginecode.zip")
        }
        prepared = true
    }

    /** Start the worker if needed and run the selftest gate.
     *
     *  FIX-076: a worker that DIES during startup is retried exactly
     *  once. Startup is the one place a blind retry is clearly right:
     *  the selftest is read-only (versions plus pinned gate IDs), no
     *  user file is involved, and the observed failure was an
     *  intermittent early death on a translated emulator that a
     *  fresh spawn simply did not repeat. Once, not in a loop — a
     *  second death is a real condition of the device or payload and
     *  is reported as itself. A startup TIMEOUT is not retried here:
     *  the worker stayed alive for the whole 120 s, and immediately
     *  spending another 120 s the same way helps nobody. */
    @Synchronized
    fun startWorker(): JSONObject = startWorkerLocked(allowDeathRetry = true)

    /** [startWorker] with the lock already held. Recovery after a
     *  job death calls this with [allowDeathRetry] false, so one
     *  job's whole recovery is ONE restart — the job death must not
     *  quietly buy two more spawns through the startup retry. */
    private fun startWorkerLocked(allowDeathRetry: Boolean): JSONObject {
        selftest?.let { cached ->
            val w = worker
            if (w != null && w.process.isAlive && !w.outputEnded) return cached
            // The worker that earned this selftest is gone (it died
            // while idle, say). A cached pass must never vouch for a
            // process that no longer exists — fall through and make
            // a new worker prove itself. (v1.21 returned the cache
            // unconditionally, and cached FAILED selftests too, so a
            // dead-at-startup engine stayed dead until the app died.)
            retireWorker(w)
            selftest = null
        }
        val first = spawnAndSelftestLocked()
        if (!allowDeathRetry || first.optString("reason_code") != "engine-died") return first
        return spawnAndSelftestLocked()
    }

    /** Spawn one worker and gate it on the selftest. Lock held by the
     *  caller: spawning is exactly the thing two threads must never
     *  do at once (two interpreters, one pending map). Holding the
     *  lock across the selftest also means a concurrent job's write
     *  waits for a proven worker instead of racing the spawn — the
     *  write side re-reads the current worker under the same lock. */
    private fun spawnAndSelftestLocked(): JSONObject {
        // No leftover may survive into a spawn: a previous worker
        // that is still somehow current here has no valid selftest
        // (the caller checked), and two live interpreters would both
        // be draining pipes into the same pending map.
        retireWorker(worker)
        selftest = null
        prepare()
        val nativeLib = context.applicationInfo.nativeLibraryDir
        val loader = File(nativeLib, "libldlinux.so").absolutePath
        val pybin = File(nativeLib, "libpybin.so").absolutePath
        val glibcDir = File(engineDir, "glibc").absolutePath
        val pyHome = File(engineDir, "python").absolutePath
        val enginePy = File(codeDir, "app_engine.py").absolutePath
        val pb = ProcessBuilder(
            loader, "--library-path", "$glibcDir:$pyHome/lib", pybin, enginePy
        ).redirectErrorStream(false)
        // Environment the payload needs: PYTHONHOME locates the stdlib in
        // the extracted tree; the tiktoken cache ships in the code zip so
        // the encoder works offline (the app has no network permission);
        // GCONV_PATH points at the bundled glibc's encoding modules.
        pb.environment().apply {
            put("PYTHONHOME", pyHome)
            put("PYTHONDONTWRITEBYTECODE", "1")
            put("HOME", context.filesDir.absolutePath)
            put("TMPDIR", context.cacheDir.absolutePath)
            put("GCONV_PATH", "$glibcDir/gconv")
            put("TIKTOKEN_CACHE_DIR", File(codeDir, "tiktoken_cache").absolutePath)
        }
        // Empty the stderr evidence file BEFORE the spawn, under the
        // lock (FIX-076): the drain thread used to truncate it
        // whenever it got scheduled, so a worker that died instantly
        // could have the PREVIOUS worker's stderr quoted as its own
        // death evidence. Same file name as always — diagnostics and
        // the author's records know engine-stderr.txt.
        val errFile = File(context.cacheDir, "engine-stderr.txt")
        try { errFile.writeText("") } catch (_: Exception) {}
        val proc = try {
            pb.start()
        } catch (e: Exception) {
            // The interpreter could not even be spawned. That is not
            // a death (nothing lived) and not a timeout; say so, and
            // do not throw through a warmup thread that would die
            // silently and leave the status line lying.
            return JSONObject()
                .put("status", "ERROR")
                .put("reason_code", "engine-io")
                .put("reason", "engine worker could not start: " +
                    "${e.javaClass.simpleName}: ${e.message}")
        }
        val w = Worker(
            generation = ++nextGeneration,
            process = proc,
            writer = BufferedWriter(OutputStreamWriter(proc.outputStream, "UTF-8"))
        )
        worker = w
        // Reader thread: one result JSON per line, routed by job_id.
        Thread {
            try {
                BufferedReader(InputStreamReader(proc.inputStream, "UTF-8")).use { reader ->
                    while (true) {
                        val line = reader.readLine() ?: break
                        if (line.isBlank()) continue
                        val obj = JSONObject(line)
                        val id = obj.optInt("job_id", -1)
                        // No waiter for this id (e.g. a result that
                        // arrived after its caller timed out): drop it.
                        // Queueing it would only leak it — nobody can
                        // ever claim a result for a finished job.
                        pending[id]?.offer(obj)
                    }
                }
            } catch (e: Exception) {
                // The stream closed under us, or a line would not
                // parse — including the partial line a worker leaves
                // when it dies mid-write. Either way this reader can
                // never deliver another result, so the worker is dead
                // for protocol purposes even if the process lingers;
                // the finally below is what waiting jobs watch. The
                // failure is kept for the death report instead of
                // being swallowed the way v1.21 swallowed it.
                w.readerFailure = "${e.javaClass.simpleName}: ${e.message}"
            } finally {
                // Set LAST, after every parsed line has been queued:
                // that ordering is what lets EngineWait treat
                // "output ended + empty queue" as proof, with no
                // grace period and no lost result-then-death race.
                w.outputEnded = true
            }
        }.apply { isDaemon = true; name = "engine-reader" }.start()
        // Drain stderr to a file so a worker crash leaves evidence
        // (metadata only — the engine never prints file contents).
        Thread {
            try {
                proc.errorStream.bufferedReader().use { r ->
                    // Append, not truncate: the file was emptied
                    // before the spawn (above), and this thread must
                    // not be able to erase evidence by starting late.
                    FileOutputStream(errFile, true).use { out ->
                        val buf = CharArray(4096)
                        while (true) {
                            val n = r.read(buf)
                            if (n < 0) break
                            out.write(String(buf, 0, n).toByteArray())
                        }
                    }
                }
            } catch (_: Exception) {
                // A broken stderr pipe is not itself a job failure;
                // the reader/process watch decides death, and the
                // tail is simply whatever reached the file.
            } finally {
                w.stderrDrained.countDown()
            }
        }.apply { isDaemon = true; name = "engine-stderr" }.start()

        // runJobOnce, not runJob: startup recovery is the caller's
        // one explicit retry above, and routing the selftest through
        // the job recovery as well would stack retries inside
        // retries. The 120 s timeout is unchanged (FIX-076: never
        // raise it — a healthy selftest runs ~10x under it, and a
        // dead one is now caught in well under a second).
        val st = runJobOnce(JSONObject().put("selftest", true), timeoutSec = 120)
        if (st.optString("status") == "SELFTEST") {
            // Only a real selftest is cached — including one whose
            // gate IDs mismatch, because respawning will not change
            // the bundled encoder and batches must stay disabled.
            // An ERROR is never cached: v1.21 cached it, which made
            // one bad startup permanent for the life of the process.
            selftest = st
        } else {
            // Death and timeout already retired this worker; an
            // engine-exception selftest leaves it alive but unproven,
            // and an unproven worker must not stay current for the
            // next job to find.
            retireWorker(w)
            selftest = null
        }
        return st
    }

    /** True when the selftest's pinned tiktoken gate IDs match exactly. */
    fun selftestOk(): Boolean {
        val st = selftest ?: return false
        if (st.optString("status") != "SELFTEST") return false
        val ids = st.optJSONArray("gate_ids") ?: return false
        if (ids.length() != EXPECTED_GATE_IDS.size) return false
        for (i in EXPECTED_GATE_IDS.indices) {
            if (ids.optInt(i) != EXPECTED_GATE_IDS[i]) return false
        }
        return true
    }

    fun versionsLine(): String {
        val st = selftest ?: return "engine not started"
        // FIX-026 finished in the UI (v1.21): the selftest has named
        // the vendored toon2 actually running since v1.20, but this
        // line still showed only the stock toonify reference, so two
        // builds with different engines looked identical on screen.
        // toon2 leads; the stock alias stays beside it because the
        // sweep/canary checks and the author's records read this line.
        // An engine too old to report toon2_version shows "?" rather
        // than a blank that looks like a version.
        val toon2 = st.optString("toon2_version").ifEmpty { "?" }
        return "python ${st.optString("python")} · headroom ${st.optString("headroom_version")} · " +
            "toon2 $toon2 · toonify ${st.optString("toonify_version")} · tiktoken ${st.optString("tiktoken_version")}"
    }

    /**
     * Send one job and wait for its result, watching the worker the
     * whole time (FIX-076).
     *
     * On death the worker is restarted ONCE so the app recovers, and
     * the job itself is resent only when that is provably safe
     * (EngineWait.jobMayBeResentAfterDeath has the reasoning: never
     * sent, or read-only selftest/gate/count work — never a sent
     * file job, whose partial output and possible file-caused crash
     * make a silent re-run the wrong call). A second death is
     * reported as-is; there is no spawn loop anywhere in this path.
     * On a real timeout — worker alive for the caller's whole
     * timeout, which is never raised or shortened here — the wedged
     * worker is stopped and the timeout is reported as a timeout.
     * Every ending is a synthetic ERROR result rather than a throw,
     * because the batch must go on.
     */
    fun runJob(job: JSONObject, timeoutSec: Long = 1800): JSONObject {
        // The job's shape, read before job_id is stamped on it: the
        // resend rule keys off what the CALLER asked for.
        val jobKeys = job.keys().asSequence().toSet()
        val outcome = EngineWait.runWithSingleRecovery(
            // Each attempt draws a fresh job_id inside runJobOnce, so
            // a result the dead worker somehow produced late can
            // never be routed to the resent job's queue.
            attempt = { runJobOnce(job, timeoutSec) },
            isDeath = { it.optString("reason_code") == "engine-died" },
            mayResend = {
                EngineWait.jobMayBeResentAfterDeath(
                    jobKeys, jobSent = it.optBoolean("job_sent", true)
                )
            },
            restart = { restartAfterDeath(it.optInt("worker_generation", -1)) }
        )
        val result = outcome.result
        if (outcome.restartAttempted) {
            // Say what recovery actually did, in fields a report can
            // read and — when the job was not resent — in the reason
            // the author sees. v1.21's message claimed a restart that
            // never happened; this one is only written from facts.
            result.put("worker_restart_attempted", true)
            result.put("worker_restart_succeeded", outcome.restartSucceeded)
            result.put("job_resent_after_death", outcome.jobResent)
            if (!outcome.jobResent) {
                val note = if (outcome.restartSucceeded)
                    "The worker was restarted; this job was not re-run."
                else
                    "Restarting the worker also failed; this job was not re-run."
                result.put("reason", "${result.optString("reason")} $note".trim())
            }
        }
        return result
    }

    /** The one restart after a job death. [deadGeneration] is the
     *  generation that died: if a concurrent caller has already put
     *  a different, living worker in place, that IS the recovery and
     *  restarting again would kill a healthy worker (and any job
     *  already sent to it). Success requires a selftest that also
     *  passes the pinned gate — a restarted worker the app would not
     *  trust for a batch is not a recovery to resend work to. */
    private fun restartAfterDeath(deadGeneration: Int): Boolean {
        synchronized(this) {
            val w = worker
            if (w != null && w.generation != deadGeneration &&
                w.process.isAlive && !w.outputEnded
            ) {
                return selftestOk()
            }
            val st = try {
                startWorkerLocked(allowDeathRetry = false)
            } catch (_: Exception) {
                // prepare()/extraction trouble during recovery: the
                // death result already in hand is the honest answer
                // for this job, with restart_succeeded=false beside it.
                return false
            }
            return st.optString("status") == "SELFTEST" && selftestOk()
        }
    }

    /** One send and one death-aware wait; no recovery in here, so
     *  startup and job recovery can each own exactly one retry
     *  without nesting. */
    private fun runJobOnce(job: JSONObject, timeoutSec: Long): JSONObject {
        val id = nextJobId.getAndIncrement()
        job.put("job_id", id)
        val queue = LinkedBlockingQueue<JSONObject>()
        pending[id] = queue
        try {
            // The current worker is read, judged and written to under
            // the lock, as one unit. Spawning holds the same lock, so
            // this can never capture a half-started worker, nor a
            // worker that a startup retry replaced while this caller
            // was waiting to write — the captured-worker race that
            // would send a file job into a dead pipe and then, quite
            // correctly, refuse to resend it.
            var sentTo: Worker? = null
            var deadBeforeSend: Worker? = null
            var noWorker = false
            try {
                synchronized(this) {
                    val w = worker
                    when {
                        w == null -> noWorker = true
                        !w.process.isAlive || w.outputEnded -> deadBeforeSend = w
                        else -> {
                            // Recorded BEFORE the write: if the pipe
                            // breaks halfway, the job may have partly
                            // arrived, so it counts as sent and the
                            // resend rule treats it with full caution.
                            sentTo = w
                            // The three writes are one protocol unit:
                            // job JSON, its newline terminator and the
                            // flush must not interleave with another
                            // caller's job, or the worker would read
                            // two jobs spliced into one unparseable line.
                            w.writer.write(job.toString())
                            w.writer.write("\n")
                            w.writer.flush()
                        }
                    }
                }
            } catch (e: Exception) {
                // A write that throws is a broken pipe until proven
                // otherwise — the worker died between the liveness
                // check and the flush. Reporting it as the death it
                // is (with exit code and stderr) beats v1.21's bare
                // engine-io, and it lets recovery restart the worker.
                val w = sentTo
                if (w != null) {
                    return deathResult(id, w, jobSent = true, cause = null,
                        detail = "writing to it failed " +
                            "(${e.javaClass.simpleName}: ${e.message})")
                }
                throw e
            }
            if (noWorker) {
                // Nothing was sent anywhere, so recovery may start a
                // worker and send this job whatever it is — this is
                // also what makes the job after a timeout work, where
                // v1.21 left every remaining file "not running".
                return JSONObject()
                    .put("job_id", id).put("status", "ERROR")
                    .put("reason_code", "engine-died")
                    .put("reason", "engine worker is not running")
                    .put("job_sent", false)
                    .put("worker_generation", -1)
            }
            deadBeforeSend?.let { w ->
                return deathResult(id, w, jobSent = false,
                    cause = if (w.outputEnded) EngineDeathCause.OUTPUT_ENDED
                    else EngineDeathCause.PROCESS_EXITED,
                    detail = "it was already dead before this job was sent")
            }
            val w = sentTo!!
            return when (val outcome = EngineWait.awaitResult(
                queue = queue,
                // Seconds stay the callers' unit (120 selftest/gates,
                // 300 fixtures, 1800 files); only the looking is new.
                timeoutMs = timeoutSec * 1000,
                isAlive = { w.process.isAlive },
                outputEnded = { w.outputEnded }
            )) {
                is EngineWaitOutcome.Result -> outcome.value
                is EngineWaitOutcome.Died ->
                    deathResult(id, w, jobSent = true, cause = outcome.cause, detail = null)
                is EngineWaitOutcome.TimedOut -> {
                    // Alive for the WHOLE timeout and still silent:
                    // assume wedged and stop it, so the next job starts
                    // clean instead of queueing behind it. No eager
                    // restart — a job that just burned its full timeout
                    // has earned a report, not another spawn; the next
                    // job's not-running path starts the fresh worker.
                    retireWorker(w)
                    JSONObject()
                        .put("job_id", id).put("status", "ERROR")
                        .put("reason_code", "engine-timeout")
                        .put("reason", "engine worker timed out after ${timeoutSec}s " +
                            "while still alive and was stopped; " +
                            "the next job starts a fresh worker")
                        .put("job_sent", true)
                        .put("worker_generation", w.generation)
                }
            }
        } catch (e: InterruptedException) {
            // Restore the flag: swallowing an interrupt would make
            // this thread un-cancellable for whoever asked it to stop.
            Thread.currentThread().interrupt()
            return JSONObject()
                .put("job_id", id).put("status", "ERROR")
                .put("reason_code", "engine-io")
                .put("reason", "interrupted while waiting for the engine worker")
        } catch (e: Exception) {
            return JSONObject()
                .put("job_id", id).put("status", "ERROR")
                .put("reason_code", "engine-io")
                .put("reason", "${e.javaClass.simpleName}: ${e.message}")
        } finally {
            pending.remove(id)
        }
    }

    /** Build the honest death report for [w] and retire it.
     *
     *  Exit code when there is one: a process whose output ended may
     *  still be finishing its exit, so it gets a bounded half second
     *  to produce a code before it is stopped — half a second of
     *  evidence-gathering against the 120 s v1.21 spent learning
     *  nothing. A process STILL alive after that closed its output
     *  and hung; it is stopped by us, and the report says so instead
     *  of quoting the exit code of our own kill as if the worker had
     *  chosen it. The stderr tail is bounded and sanitized in
     *  EngineWait; it is read under the lock, and only while [w] is
     *  still current (or nothing is), so a concurrent restart can
     *  never have its fresh stderr file quoted as this death. */
    private fun deathResult(
        id: Int,
        w: Worker,
        jobSent: Boolean,
        cause: EngineDeathCause?,
        detail: String?
    ): JSONObject {
        var exitCode: Int? = null
        var stoppedByUs = false
        try {
            if (w.process.isAlive) w.process.waitFor(500, TimeUnit.MILLISECONDS)
            if (w.process.isAlive) stoppedByUs = true
            else exitCode = w.process.exitValue()
        } catch (_: Exception) {
            // No code obtainable; the report says "unknown" by
            // leaving the field null rather than inventing one.
        }
        // Bounded moment for the drain thread to land the last bytes.
        try { w.stderrDrained.await(500, TimeUnit.MILLISECONDS) } catch (_: Exception) {}
        var tail = ""
        synchronized(this) {
            val current = worker
            if (current == null || current === w) tail = readStderrTail()
            retireWorkerLocked(w)
        }
        closeAndDestroy(w)

        val what = when (cause) {
            EngineDeathCause.PROCESS_EXITED -> "engine worker died (process exited" +
                (exitCode?.let { ", exit code $it" } ?: "") + ")"
            EngineDeathCause.OUTPUT_ENDED -> "engine worker died (its output ended" +
                (exitCode?.let { ", exit code $it" } ?: "") + ")"
            null -> "engine worker died" +
                (exitCode?.let { " (exit code $it)" } ?: "")
        }
        val reason = buildString {
            append(what)
            append(if (jobSent) " before answering this job" else "")
            detail?.let { append("; ").append(it) }
            w.readerFailure?.let { append("; reader: ").append(it) }
            if (stoppedByUs) {
                append("; the process was still alive with its output " +
                    "closed, so it was stopped")
            }
            if (tail.isNotEmpty()) append("\nengine stderr (tail): ").append(tail)
        }
        return JSONObject()
            .put("job_id", id).put("status", "ERROR")
            .put("reason_code", "engine-died")
            .put("reason", reason)
            .put("job_sent", jobSent)
            .put("worker_generation", w.generation)
            .put("death_cause", cause?.name ?: "WRITE_FAILED")
            .put("exit_code", exitCode ?: JSONObject.NULL)
            .put("engine_stderr_tail", tail)
    }

    /** Only the end of engine-stderr.txt is ever read (4 KB, then
     *  EngineWait bounds it further): a worker that spewed megabytes
     *  before dying must not make the death report read them all. */
    private fun readStderrTail(): String {
        return try {
            val f = File(context.cacheDir, "engine-stderr.txt")
            if (!f.exists()) return ""
            RandomAccessFile(f, "r").use { raf ->
                val keep = minOf(raf.length(), 4096L)
                raf.seek(raf.length() - keep)
                val bytes = ByteArray(keep.toInt())
                raf.readFully(bytes)
                EngineWait.boundedStderrTail(bytes)
            }
        } catch (_: Exception) {
            "" // evidence is best-effort; the death itself is the fact
        }
    }

    /** Drop [w] if it is still the current worker, then stop it.
     *  The identity check is the whole point (FIX-076): a caller
     *  finishing late must never retire the fresh worker another
     *  caller already recovered to. */
    private fun retireWorker(w: Worker?) {
        if (w == null) return
        synchronized(this) { retireWorkerLocked(w) }
        closeAndDestroy(w)
    }

    private fun retireWorkerLocked(w: Worker) {
        if (worker === w) {
            worker = null
            // Clearing the selftest is deliberate: a restarted worker
            // is a NEW process and must re-prove itself through the
            // gate before any batch trusts it — a cached pass from
            // the dead worker would vouch for binaries that may have
            // died for a reason.
            selftest = null
        }
    }

    private fun closeAndDestroy(w: Worker) {
        try { w.writer.close() } catch (_: Exception) {}
        try { w.process.destroy() } catch (_: Exception) {}
    }

    @Synchronized
    fun stopWorker() {
        val w = worker
        worker = null
        // See retireWorkerLocked: no cached pass outlives its worker.
        selftest = null
        if (w != null) closeAndDestroy(w)
    }
}
