// BatchService — runs a compression batch in a foreground service so a
// long batch survives the UI being backgrounded (plan section 3).
//
// The activity hands the service a BatchRequest (static handoff — the
// items reference cache-staged files, which intents cannot carry), the
// service drives the engine one file at a time, and every outcome is
// recorded in BatchState exactly as the engine reported it. The service
// never invents a result: if the engine says a stage was not verified,
// the recorded result says so.
package com.samuelfalk.compressor

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.IBinder
import org.json.JSONObject
import java.io.File

/** Everything a batch needs, handed from the activity to the service.
 *  v1.5 (Dec 6, 2026): the request no longer carries an output name or
 *  a collision policy — COMPRESS only compresses and holds the outputs
 *  (see runBatch), so naming and collisions are save-time concerns the
 *  activity resolves when a SAVE RESULT button is tapped. outputTree
 *  is nullable for the same reason: the only thing the service still
 *  writes is the opt-in debug log, and only when a folder is chosen. */
class BatchRequest(
    val items: List<SelectionItem>,
    val mode: String,
    val outputTree: Uri?,
    val preserveStructure: Boolean,
    val debugLog: Boolean
)

// @Volatile on both fields: the activity writes the request and the
// notification's Stop action flips the cancel flag, while the service
// and its batch thread read them — without volatile visibility, the
// batch thread could legally never see a stop request arrive.
object BatchHandoff {
    @Volatile var request: BatchRequest? = null
    @Volatile var cancelRequested: Boolean = false
}

class BatchService : Service() {

    companion object {
        private const val CHANNEL_ID = "compressor-batch"
        private const val NOTIF_ID = 7
        const val ACTION_STOP = "com.samuelfalk.compressor.STOP"

        fun start(context: Context, request: BatchRequest) {
            // Clear any stale cancel flag BEFORE the service starts:
            // a Stop tapped against the previous batch must not be
            // mistaken for a stop aimed at this one.
            BatchHandoff.request = request
            BatchHandoff.cancelRequested = false
            val intent = Intent(context, BatchService::class.java)
            if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(intent)
            else context.startService(intent)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            // Only set the flag: the batch thread checks it between
            // files and records CANCELLED for everything not yet run.
            // Killing the service here instead would strand the
            // in-flight file mid-write and lose its real result.
            BatchHandoff.cancelRequested = true
            if (!BatchState.running) stopSelf() // 0333: no idle service left behind
            return START_NOT_STICKY
        }
        val request = BatchHandoff.request
        if (request == null) {
            stopSelf()
            return START_NOT_STICKY
        }
        createChannel()
        startForeground(NOTIF_ID, buildNotification("Preparing engine…", 0, request.items.size))
        Thread { runBatch(request) }.apply { name = "batch-runner" }.start()
        return START_NOT_STICKY
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val mgr = getSystemService(NotificationManager::class.java)
            if (mgr.getNotificationChannel(CHANNEL_ID) == null) {
                mgr.createNotificationChannel(
                    NotificationChannel(CHANNEL_ID, "Compression batches", NotificationManager.IMPORTANCE_LOW)
                )
            }
        }
    }

    private fun buildNotification(text: String, done: Int, total: Int, finished: Boolean = false): Notification {
        val openIntent = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val stopIntent = PendingIntent.getService(
            this, 1, Intent(this, BatchService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val builder = if (Build.VERSION.SDK_INT >= 26)
            Notification.Builder(this, CHANNEL_ID) else Notification.Builder(this)
        return builder
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle("Compressing files")
            .setContentText(text)
            .setContentIntent(openIntent)
            .setProgress(total, done, total == 0)
            .addAction(Notification.Action.Builder(0, "Stop", stopIntent).build())
            .setOngoing(!finished) // 0333: Done is dismissible
            .build()
    }

    private fun notifyProgress(text: String, done: Int, total: Int, finished: Boolean = false) {
        val mgr = getSystemService(NotificationManager::class.java)
        mgr.notify(NOTIF_ID, buildNotification(text, done, total, finished))
    }

    private fun runBatch(request: BatchRequest) {
        val engine = Engine.get(this)
        // Retire the previous batch's held outputs before the state
        // reset forgets their paths: held files live in the cache
        // until the next batch starts (or the cache is cleared), and
        // leaving them behind would leak one full output set per run.
        for (old in BatchState.snapshotResults()) {
            old.heldPath?.let { try { File(it).delete() } catch (_: Exception) {} }
        }
        BatchState.reset(request.mode, request.items.size)
        BatchState.preserveStructure = request.preserveStructure
        try {
            // Engine selftest gate: the pinned tiktoken IDs must match
            // before ANY file is trusted to the engine (see Engine).
            val st = engine.startWorker()
            BatchState.engineInfo = engine.versionsLine()
            if (st.optString("status") != "SELFTEST" || !engine.selftestOk()) {
                BatchState.fatalError =
                    "Engine self-check failed (${st.optString("reason", st.toString())}). No files were processed."
                return
            }
            val workDir = File(cacheDir, "batch-out").apply { mkdirs() }
            var index = 0
            for (item in request.items) {
                index++
              // 0400-0001: per-item guard. One file's post-engine
              // exception (atomic-move refusal, notify, runtime)
              // used to kill the whole batch: remaining files got
              // no results and the fatal branch hid held outputs.
              try {
                if (BatchHandoff.cancelRequested) {
                    BatchState.addResult(
                        FileResult(item.displayName, "CANCELLED", reasonCode = "cancelled",
                            reason = "batch stopped by user")
                    )
                    continue
                }
                BatchState.currentName = item.displayName
                notifyProgress("${item.displayName} ($index of ${request.items.size})",
                    BatchState.done, request.items.size)

                // 100 MB hard stop (plan section 3): never sent to the
                // engine at all — the size is the whole check.
                // 0308 defence in depth: the staged file's real
                // length, not only the recorded size.
                if (maxOf(item.sizeBytes, item.stagedFile.length()) > 100L * 1024 * 1024) {
                    BatchState.addResult(
                        FileResult(item.displayName, "SKIPPED-TOO-LARGE",
                            reasonCode = "too-large",
                            reason = "file is over the 100 MB limit",
                            inBytes = item.sizeBytes)
                    )
                    continue
                }

                val tempOut = File(workDir, "out-$index.tmp")
                if (tempOut.exists()) tempOut.delete()
                val job = JSONObject()
                    .put("input_path", item.stagedFile.absolutePath)
                    .put("output_path", tempOut.absolutePath)
                    .put("mode", request.mode)
                val resultJson = engine.runJob(job)
                var result = FileResult.fromEngineJson(item.displayName, resultJson)

                if (result.status == "OK") {
                    // v1.5 (Dec 6, 2026): COMPRESS no longer saves.
                    // The engine wrote + verified the temp file; move
                    // it to a held name and record where it waits,
                    // under the automatic name it will be saved with.
                    // Nothing touches the user's output folder here —
                    // writing happens only when a SAVE RESULT button is
                    // tapped, under the naming + collision rules in
                    // force at that moment (MainActivity.saveCompressed
                    // via OutputNaming.saveName).
                    // Base name: strip the last extension only — the
                    // suffix chain carries the mode (plan section 5).
                    // FIX-066 guard (v1.21): minified JSON is opt-in in
                    // the engine and this UI never asks for it, so this
                    // branch cannot fire today -- it exists so that if
                    // the flag is ever sent, the result is named for
                    // what it IS (.json) and never wears .toon because
                    // the mode said toon. output_form, not the mode, is
                    // the truth about the bytes.
                    val suffix = if (result.outputForm == "minified-json") ".minified.json"
                    else when (request.mode) {
                        "headroom" -> ".headroom.json"
                        "toon" -> ".toon"
                        else -> if (result.toonVerified) ".compressed.toon" else ".headroom.json"
                    }
                    val base = OutputNaming.automaticBase(item.displayName) // 0289
                    val held = File(workDir, "held-$index.tmp")
                    if (held.exists()) held.delete()
                    // Atomic same-directory rename (panel Dec 18,
                    // 2026): the engine already published tempOut by
                    // temp+replace, and a copy fallback here would
                    // reintroduce exactly the partial-held-file a
                    // kill mid-copy leaves. Both files live in
                    // batch-out, so a rename refusal is a real error
                    // to surface, never a reason to copy.
                    java.nio.file.Files.move(
                        tempOut.toPath(), held.toPath(),
                        java.nio.file.StandardCopyOption.ATOMIC_MOVE
                    )
                    result = result.copy(
                        autoName = base + suffix,
                        heldPath = held.absolutePath,
                        relativePath = item.relativePath
                    )
                }
                BatchState.addResult(result)
              } catch (e: Exception) {
                BatchState.addResult(
                    FileResult(item.displayName, "ERROR",
                        reasonCode = "item-exception",
                        reason = "${e.javaClass.simpleName}: ${e.message}",
                        inBytes = item.sizeBytes)
                )
              }
            }
            // Debug log: metadata only, written when the author's setting is
            // on — including for NO-GAIN files (their only artifact).
            // The debug log is the one write COMPRESS still performs
            // (v1.5): it is a metadata-only diagnostic the author opted
            // into with his own Settings switch, not a compressed
            // output — and it can only land when a folder is chosen.
            val outTree = request.outputTree
            if (request.debugLog && outTree != null) {
                try {
                    SafIO.writeTextAtRoot(
                        this, outTree, "compressor-log.txt",
                        DebugLog.render(BatchState.snapshotResults(), BatchState.engineInfo),
                        "rename"
                    )
                } catch (_: Exception) {
                    // A failed log write never fails the batch.
                }
            }
        } catch (e: Exception) {
            BatchState.fatalError = "${e.javaClass.simpleName}: ${e.message}"
        } finally {
            BatchState.running = false
            BatchState.currentName = ""
            // 0333-0001: the Done summary was cancelled the same
            // instant it posted. Detach (not remove) so it stays as
            // the summary the user can tap/dismiss.
            val okCount = BatchState.snapshotResults().count { it.status == "OK" }
            notifyProgress("Done — $okCount of ${request.items.size} files compressed", request.items.size, request.items.size, finished = true)
            if (Build.VERSION.SDK_INT >= 24) stopForeground(STOP_FOREGROUND_DETACH)
            else stopForeground(false)
            stopSelf()
        }
    }
}
