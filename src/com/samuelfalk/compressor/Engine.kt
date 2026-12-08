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
package com.samuelfalk.compressor

import android.content.Context
import org.json.JSONObject
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.File
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.zip.ZipInputStream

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
        // rebuilt from source (the S9+ seccomp fix). Without the bump,
        // devices upgrading from v1.0/v1.1 would keep the old extracted
        // payload tree -- with the old, broken-on-S9+ glibc -- forever.
        private const val PAYLOAD_STAMP = ".payload-v2"

        @Volatile private var instance: Engine? = null
        fun get(context: Context): Engine =
            instance ?: synchronized(this) {
                instance ?: Engine(context.applicationContext).also { instance = it }
            }
    }

    private val engineDir = File(context.filesDir, "engine")
    private val codeDir = File(context.filesDir, "code")
    private var process: Process? = null
    private var writer: BufferedWriter? = null
    private val pending = ConcurrentHashMap<Int, LinkedBlockingQueue<JSONObject>>()
    @Volatile private var nextJobId = 1
    @Volatile var selftest: JSONObject? = null
        private set

    /** Extract the payload + engine code from assets (first run only).
     *  The stamp is a payload VERSION marker, not just a done flag:
     *  if the bundled payload ever changes, PAYLOAD_STAMP must be
     *  bumped — otherwise an upgraded app would keep running the old
     *  extracted tree forever and the new payload would never land. */
    @Synchronized
    fun prepare() {
        val stamp = File(engineDir, PAYLOAD_STAMP)
        if (!stamp.exists()) {
            engineDir.mkdirs()
            unzipAsset("engine.zip", engineDir)
            stamp.writeText("ok")
        }
        val codeStamp = File(codeDir, PAYLOAD_STAMP)
        if (!codeStamp.exists()) {
            codeDir.mkdirs()
            unzipAsset("enginecode.zip", codeDir)
            codeStamp.writeText("ok")
        }
    }

    private fun unzipAsset(name: String, destDir: File) {
        context.assets.open(name).use { input ->
            ZipInputStream(input).use { zip ->
                var entry = zip.nextEntry
                while (entry != null) {
                    val out = File(destDir, entry.name)
                    if (entry.isDirectory) out.mkdirs()
                    else {
                        out.parentFile?.mkdirs()
                        out.outputStream().use { zip.copyTo(it) }
                    }
                    entry = zip.nextEntry
                }
            }
        }
    }

    /** Start the worker if needed and run the selftest gate. */
    @Synchronized
    fun startWorker(): JSONObject {
        selftest?.let { return it }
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
        val proc = pb.start()
        process = proc
        writer = BufferedWriter(OutputStreamWriter(proc.outputStream, "UTF-8"))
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
            } catch (_: Exception) {
                // Stream closed because the process died; pending callers
                // time out and are failed by runJob's watchdog path.
            }
        }.apply { isDaemon = true; name = "engine-reader" }.start()
        // Drain stderr to a file so a worker crash leaves evidence
        // (metadata only — the engine never prints file contents).
        Thread {
            try {
                val errFile = File(context.cacheDir, "engine-stderr.txt")
                proc.errorStream.bufferedReader().use { r ->
                    errFile.outputStream().use { out ->
                        val buf = CharArray(4096)
                        while (true) {
                            val n = r.read(buf)
                            if (n < 0) break
                            out.write(String(buf, 0, n).toByteArray())
                        }
                    }
                }
            } catch (_: Exception) {
            }
        }.apply { isDaemon = true; name = "engine-stderr" }.start()

        val st = runJob(JSONObject().put("selftest", true), timeoutSec = 120)
        selftest = st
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
        return "python ${st.optString("python")} · headroom ${st.optString("headroom_version")} · " +
            "toonify ${st.optString("toonify_version")} · tiktoken ${st.optString("tiktoken_version")}"
    }

    /**
     * Send one job and wait for its result. On worker death or timeout,
     * returns a synthetic ERROR result (and drops the dead worker so the
     * next job starts a fresh one) — the batch must go on.
     */
    fun runJob(job: JSONObject, timeoutSec: Long = 1800): JSONObject {
        val id = nextJobId++
        job.put("job_id", id)
        val queue = LinkedBlockingQueue<JSONObject>()
        pending[id] = queue
        try {
            val w = writer
            if (process?.isAlive != true || w == null) {
                return JSONObject()
                    .put("job_id", id).put("status", "ERROR")
                    .put("reason_code", "engine-dead")
                    .put("reason", "engine worker is not running")
            }
            synchronized(this) {
                w.write(job.toString())
                w.write("\n")
                w.flush()
            }
            val result = queue.poll(timeoutSec, TimeUnit.SECONDS)
            if (result == null) {
                // Timed out: assume the worker is wedged; kill it so the
                // next job restarts clean instead of queueing behind it.
                stopWorker()
                return JSONObject()
                    .put("job_id", id).put("status", "ERROR")
                    .put("reason_code", "engine-timeout")
                    .put("reason", "engine worker timed out and was restarted")
            }
            return result
        } catch (e: Exception) {
            return JSONObject()
                .put("job_id", id).put("status", "ERROR")
                .put("reason_code", "engine-io")
                .put("reason", "${e.javaClass.simpleName}: ${e.message}")
        } finally {
            pending.remove(id)
        }
    }

    @Synchronized
    fun stopWorker() {
        try { writer?.close() } catch (_: Exception) {}
        try { process?.destroy() } catch (_: Exception) {}
        process = null
        writer = null
        // Clearing the selftest is deliberate: a restarted worker is a
        // NEW process and must re-prove itself through the gate before
        // any batch trusts it — a cached pass from the dead worker
        // would vouch for binaries that may have died for a reason.
        selftest = null
    }
}
