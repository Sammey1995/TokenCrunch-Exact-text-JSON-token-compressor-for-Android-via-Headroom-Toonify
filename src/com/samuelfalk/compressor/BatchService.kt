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

    private fun buildNotification(text: String, done: Int, total: Int): Notification {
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
            .setOngoing(true)
            .build()
    }

    private fun notifyProgress(text: String, done: Int, total: Int) {
        val mgr = getSystemService(NotificationManager::class.java)
        mgr.notify(NOTIF_ID, buildNotification(text, done, total))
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
                if (item.sizeBytes > 100L * 1024 * 1024) {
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
                    val suffix = when (request.mode) {
                        "headroom" -> ".headroom.json"
                        "toon" -> ".toon"
                        else -> if (result.toonVerified) ".compressed.toon" else ".headroom.json"
                    }
                    val base = item.displayName.substringBeforeLast('.', item.displayName)
                    val held = File(workDir, "held-$index.tmp")
                    if (held.exists()) held.delete()
                    // renameTo is a same-directory move here (both
                    // files live in batch-out); fall back to copy +
                    // delete if a filesystem ever refuses it.
                    if (!tempOut.renameTo(held)) {
                        tempOut.copyTo(held, overwrite = true)
                        tempOut.delete()
                    }
                    result = result.copy(
                        autoName = base + suffix,
                        heldPath = held.absolutePath,
                        relativePath = item.relativePath
                    )
                }
                BatchState.addResult(result)
            }
            // Debug log: metadata only, written when Samuel's setting is
            // on — including for NO-GAIN files (their only artifact).
            // The debug log is the one write COMPRESS still performs
            // (v1.5): it is a metadata-only diagnostic Samuel opted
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
            // Leave the final notification up briefly as the summary.
            val okCount = BatchState.snapshotResults().count { it.status == "OK" }
            notifyProgress("Done — $okCount of ${request.items.size} files compressed", request.items.size, request.items.size)
            val mgr = getSystemService(NotificationManager::class.java)
            mgr.cancel(NOTIF_ID)
            stopForeground(true)
            stopSelf()
        }
    }
}
