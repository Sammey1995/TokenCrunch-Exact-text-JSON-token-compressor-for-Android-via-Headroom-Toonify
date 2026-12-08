// Shared models and batch state for the compressor app.
//
// The batch runs in BatchService (a foreground service) while the UI
// lives in MainActivity; this file is the meeting point: the service
// writes progress/results into BatchState, the activity renders it.
// Keeping the state in one boring singleton (instead of intents flying
// back and forth) makes the results screen trivially consistent with
// what the engine actually reported — the service never paraphrases
// engine results, it stores them.
package com.samuelfalk.compressor

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** One selected input file, staged to a real path for the engine. */
data class SelectionItem(
    val displayName: String,
    val sizeBytes: Long,
    val stagedFile: File,
    // Path of this file relative to the picked folder root ("" for
    // loose files) — used only when "preserve folder structure" is on.
    val relativePath: String = "",
)

/** One file's outcome, mirroring the engine's result JSON verbatim. */
data class FileResult(
    val name: String,
    val status: String, // OK | NO-GAIN | FAILED-VERIFY-HEADROOM | FAILED-VERIFY-TOON | ERROR | SKIPPED-TOO-LARGE | CANCELLED
    val reasonCode: String = "",
    val reason: String = "",
    val inBytes: Long = 0,
    val outBytes: Long = 0,
    val inTokens: Int = 0,
    val outTokens: Int = 0,
    val inSha256: String = "",
    val outSha256: String = "",
    val headroomVerified: Boolean = false,
    val toonVerified: Boolean = false,
    val toonVerifyHow: String? = null,
    val outputName: String? = null, // final name in the output folder, once the user saves it
    // v1.5 (Dec 6, 2026): COMPRESS no longer writes outputs — it HOLDS
    // them. autoName is the full automatic name this result's output
    // will be saved under (automatic base + mode suffix chain);
    // heldPath is where the verified output bytes wait in the app
    // cache until a save button writes them into the chosen folder;
    // relativePath is the input's path under the picked folder root,
    // needed at save time for the preserve-structure option.
    val autoName: String? = null,
    val heldPath: String? = null,
    val relativePath: String = "",

    val stages: List<String> = emptyList()
) {
    companion object {
        /** Build from the engine worker's result JSON (single source of truth). */
        fun fromEngineJson(name: String, j: JSONObject): FileResult {
            val stages = mutableListOf<String>()
            val arr = j.optJSONArray("stages")
            if (arr != null) for (i in 0 until arr.length()) stages.add(arr.optString(i))
            return FileResult(
                name = name,
                status = j.optString("status", "ERROR"),
                reasonCode = j.optString("reason_code", ""),
                reason = j.optString("reason", ""),
                inBytes = j.optLong("in_bytes", 0),
                outBytes = j.optLong("out_bytes", 0),
                inTokens = j.optInt("in_tokens", 0),
                outTokens = j.optInt("out_tokens", 0),
                inSha256 = j.optString("in_sha256", ""),
                outSha256 = j.optString("out_sha256", ""),
                headroomVerified = j.optBoolean("headroom_verified", false),
                toonVerified = j.optBoolean("toon_verified", false),
                toonVerifyHow = if (j.has("toon_verify_how") && !j.isNull("toon_verify_how"))
                    j.optString("toon_verify_how") else null,
                stages = stages
            )
        }
    }

    /** Percent saved on a measure; negative when it grew (shown honestly). */
    fun pctSaved(before: Long, after: Long): Double =
        if (before <= 0) 0.0 else 100.0 * (1.0 - after.toDouble() / before.toDouble())
}

/** Live batch state shared between the service and the UI. */
object BatchState {
    @Volatile var running: Boolean = false
    @Volatile var mode: String = "pipeline"
    @Volatile var total: Int = 0
    @Volatile var done: Int = 0
    @Volatile var currentName: String = ""
    val results: MutableList<FileResult> = mutableListOf()
    @Volatile var engineInfo: String = "" // versions line from the engine selftest
    @Volatile var fatalError: String? = null
    // The preserve-structure choice captured when the batch STARTED
    // (v1.5): saving happens later, when a save button is tapped, and
    // the held outputs must land where the run promised, not wherever
    // the checkbox happens to sit by then.
    @Volatile var preserveStructure: Boolean = false

    fun reset(mode: String, total: Int) {
        synchronized(results) { results.clear() }
        this.mode = mode
        this.total = total
        this.done = 0
        this.currentName = ""
        this.fatalError = null
        this.running = true
    }

    fun addResult(r: FileResult) {
        synchronized(results) { results.add(r) }
        done++
    }

    fun snapshotResults(): List<FileResult> = synchronized(results) { results.toList() }

    /** Record that the held output at heldPath was saved into the
     *  output folder under finalName, so the results panel can flip
     *  that file's line from "Not saved yet" to "Saved as:". Matching
     *  is by heldPath because it is unique per output, unlike display
     *  names (two picked files can share one). */
    fun markSaved(heldPath: String, finalName: String) {
        synchronized(results) {
            val idx = results.indexOfFirst { it.heldPath == heldPath }
            if (idx >= 0) results[idx] = results[idx].copy(outputName = finalName)
        }
    }

    /** Retire the current results (the "Compress more files" button):
     *  the held outputs stop being the current result set. The held
     *  files themselves are deleted when the next batch starts. */
    fun clearResults() {
        synchronized(results) { results.clear() }
        total = 0
        done = 0
        fatalError = null
    }
}

/** Build the run report from the results — plan section 5:
 *  reproducible reports carry SHA-256 of every input AND output, the app
 *  version, the engine route, library versions, and per-file stage logs
 *  with reason codes. Nothing in the report claims "verified" for a
 *  stage that was not actually verified (the booleans come straight
 *  from the engine). Two forms exist — machine JSON and spreadsheet
 *  CSV — carrying the same facts in different layouts. The UI's Save
 *  report buttons write these reports: their original pre-v1.5 job,
 *  restored in v1.10 after v1.5–v1.9 spent the button names on saving
 *  the compressed output instead (that job now belongs to the Save
 *  result buttons). The Save report (TXT) button (new in v1.10; the
 *  pre-v1.5 app never had one) writes the JSON form under a .txt
 *  file name, per Samuel's decision (Dec 7, 2026): the button
 *  exists so the report opens as plain text anywhere, and no
 *  separate TXT rendering is maintained — the JSON form stays the
 *  single canonical report layout. */
object ReportBuilder {
    fun toJson(appVersion: String, engineInfo: String, results: List<FileResult>): String {
        val root = JSONObject()
        // Report stamp uses the app's current public name (Samuel's rule,
        // Dec 7, 2026: the stamp carries the app's public name). The app
        // was renamed TokenPress in v1.9 (Dec 6, 2026) and TokenCrunch in
        // v1.11 (Dec 7, 2026) — both Samuel's decisions — so the stamp
        // reads "TokenCrunch" from v1.11 on. Reports generated by older
        // builds still carry the name those builds shipped with; that is
        // expected.
        root.put("app", "TokenCrunch")
        root.put("app_version", appVersion)
        root.put("engine_route", "embedded glibc CPython (Option D hybrid)")
        root.put("engine_info", engineInfo)
        root.put("mode", BatchState.mode)
        root.put("generated_epoch_ms", System.currentTimeMillis())
        val files = JSONArray()
        for (r in results) {
            val f = JSONObject()
            f.put("name", r.name)
            f.put("status", r.status)
            f.put("reason_code", r.reasonCode)
            f.put("reason", r.reason)
            f.put("in_bytes", r.inBytes)
            f.put("out_bytes", r.outBytes)
            f.put("in_tokens", r.inTokens)
            f.put("out_tokens", r.outTokens)
            f.put("in_sha256", r.inSha256)
            f.put("out_sha256", r.outSha256)
            f.put("headroom_verified", r.headroomVerified)
            f.put("toon_verified", r.toonVerified)
            f.put("toon_verify_how", r.toonVerifyHow ?: JSONObject.NULL)
            f.put("output_name", r.outputName ?: JSONObject.NULL)
            f.put("stages", JSONArray(r.stages))
            files.put(f)
        }
        root.put("files", files)
        val ok = results.filter { it.status == "OK" }
        val totals = JSONObject()
        totals.put("files", results.size)
        totals.put("ok", ok.size)
        totals.put("no_gain", results.count { it.status == "NO-GAIN" })
        totals.put("failed_or_error", results.count { it.status.startsWith("FAILED") || it.status == "ERROR" })
        totals.put("in_bytes", ok.sumOf { it.inBytes })
        totals.put("out_bytes", ok.sumOf { it.outBytes })
        totals.put("in_tokens", ok.sumOf { it.inTokens.toLong() })
        totals.put("out_tokens", ok.sumOf { it.outTokens.toLong() })
        root.put("totals", totals)
        return root.toString(2)
    }

    fun toCsv(results: List<FileResult>): String {
        fun esc(s: String): String =
            if (s.contains(',') || s.contains('"') || s.contains('\n'))
                "\"" + s.replace("\"", "\"\"") + "\"" else s
        val sb = StringBuilder()
        sb.append("name,status,reason_code,in_bytes,out_bytes,in_tokens,out_tokens,headroom_verified,toon_verified,toon_verify_how,in_sha256,out_sha256,output_name\n")
        for (r in results) {
            sb.append(
                listOf(
                    esc(r.name), r.status, r.reasonCode, r.inBytes.toString(),
                    r.outBytes.toString(), r.inTokens.toString(), r.outTokens.toString(),
                    r.headroomVerified.toString(), r.toonVerified.toString(),
                    r.toonVerifyHow ?: "", r.inSha256, r.outSha256, r.outputName ?: ""
                ).joinToString(",")
            ).append('\n')
        }
        return sb.toString()
    }
}

/** Debug log writer (Samuel's setting): when ON, one metadata-only log
 *  per run — metrics and error traces, NEVER file contents or secrets —
 *  size-capped and deletable from Settings. Logs are the one exception
 *  to the NO-GAIN no-output rule: a NO-GAIN file still writes no
 *  compressed output, but its log lines appear when logging is on. */
object DebugLog {
    private const val CAP_BYTES = 512 * 1024
    fun render(results: List<FileResult>, engineInfo: String): String {
        val sb = StringBuilder()
        sb.append("compressor debug log — metadata only, no file contents\n")
        sb.append("engine: ").append(engineInfo).append('\n')
        for (r in results) {
            sb.append("---- ").append(r.name).append(" -> ").append(r.status)
                .append(" (").append(r.reasonCode).append(")\n")
            for (s in r.stages) sb.append("  ").append(s).append('\n')
            if (r.reason.isNotEmpty()) sb.append("  reason: ").append(r.reason).append('\n')
            if (sb.length > CAP_BYTES) {
                sb.append("... (log capped)\n")
                break
            }
        }
        return sb.toString()
    }
}

/** Custom output naming (Samuel, Dec 6, 2026; reworked the same day
 *  for v1.5): section 3 of the UI carries an optional "custom output
 *  file name" field. Since v1.5, COMPRESS never saves — the four
 *  output buttons do, and every name they write is resolved through
 *  here, so the text save and the batch saves can never drift apart.
 *  (Those buttons were labelled SAVE REPORT in v1.5–v1.9 and are SAVE
 *  RESULT since v1.10; the metadata-report buttons never come through
 *  here — their names are fixed and timestamped.):
 *
 *   * sanitizeCustomName makes the typed text safe to use as a file
 *     name (or null when nothing usable remains).
 *   * saveName applies ONE button's naming rule to the sanitized name:
 *     the format buttons (JSON / CSV / TXT) append only their own
 *     extension; CUSTOM uses the name exactly as typed. The v1.4 rule
 *     that appended the run's mode suffix chain to a custom name is
 *     GONE — it must not leak into these buttons, or a TXT save of
 *     "headroom.exe" would land as "headroom.exe.compressed.toon"
 *     instead of the "headroom.exe.txt" Samuel specified.
 *   * A blank field falls back to the automatic name: the format
 *     buttons use the automatic BASE name (so a batch file whose
 *     automatic name is "logs.headroom.json" saves as "logs.json"),
 *     and CUSTOM uses the full automatic name including its suffix
 *     chain — exactly the name the pre-v1.5 app wrote on its own. */
object OutputNaming {

    // Characters that must never reach a file name. The path separators
    // (/ and \) are the dangerous ones: left in, a "name" like
    // "../evil" or "sub/dir" stops being a plain name inside the chosen
    // folder and becomes a path — SAF providers do not all defend
    // against that, so the name is made separator-free here, at the one
    // choke point every save flows through. The rest (: * ? " < > |)
    // are invalid on common providers (Windows-backed shares, some SD
    // stacks) and control characters are invalid everywhere; stripping
    // them all beats failing the save with a provider error the user
    // cannot act on.
    private val INVALID_CHARS = charArrayOf('/', '\\', ':', '*', '?', '"', '<', '>', '|')

    // Cap the typed name well under the 255-byte file-name limit that
    // filesystems and SAF providers enforce, leaving room for the
    // appended extension and a possible " (2)" collision counter.
    private const val MAX_NAME_CHARS = 100

    /**
     * Turn raw field text into a safe file name, or null when nothing
     * usable remains (blank, whitespace only, or only stripped
     * characters) — null is the caller's signal to use the automatic
     * name, unchanged.
     */
    fun sanitizeCustomName(raw: String?): String? {
        if (raw == null) return null
        val cleaned = raw.filter { ch ->
            ch !in INVALID_CHARS && !ch.isISOControl()
        }.trim()
        // Leading dots are stripped too: ".name" would be a hidden file
        // on Linux/Android, and a name of only dots ("..", "...") is a
        // path fragment, not a name.
        val noLeadingDots = cleaned.trimStart('.').trim()
        if (noLeadingDots.isEmpty() || noLeadingDots.all { it == '.' }) return null
        return noLeadingDots.take(MAX_NAME_CHARS)
    }

    /**
     * Resolve the file name one SAVE RESULT button writes under.
     *
     * @param customName the sanitized custom name, or null when the
     *   field was blank/unusable.
     * @param automaticBase the automatic name WITHOUT its suffix chain
     *   (a batch input's name minus its last extension; "pasted-text"
     *   for typed text).
     * @param automaticFullName the full automatic name, suffix chain
     *   included — the name the pre-v1.5 app wrote on its own.
     * @param format "json", "csv", "txt", or "custom".
     *
     * Format buttons append ONLY their own extension to the custom
     * name (or to the automatic base when the field is blank) — the
     * spec's example: custom "headroom.exe" + TXT -> "headroom.exe.txt".
     * CUSTOM appends nothing: the custom name is used exactly as typed
     * ("headroom.exe" -> "headroom.exe"), and a blank field yields the
     * full automatic name, suffix chain and all.
     */
    fun saveName(
        customName: String?, automaticBase: String, automaticFullName: String, format: String
    ): String {
        return if (format == "custom") {
            customName ?: automaticFullName
        } else {
            (customName ?: automaticBase) + "." + format
        }
    }
}
