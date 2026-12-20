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
    // FIX-054/066 (v1.21): what the engine actually read ("json",
    // "jsonl", or null for non-JSON) and what form the verified output
    // is in ("toon", "headroom", "minified-json", "original", or null
    // when nothing was written). Carried verbatim, never inferred from
    // the mode: the mode says what was asked for, output_form says
    // what exists, and naming a file from the request instead of the
    // result is how minified JSON would end up wearing a .toon name.
    // minifiedVerified stays false in this build -- FIX-066 is opt-in
    // in the engine (job allow_minified_json) and this UI never sends
    // that flag, per the author's not-yet-decided default -- but the field
    // is read honestly so the day a switch exists, nothing here lies.
    val inputFormat: String? = null,
    // Safe UTF-16 (v1.22): "utf-8" / "utf-8-bom" / "utf-16le-bom" /
    // "utf-16be-bom", or null from an older engine. The TOON wire did
    // not change for UTF-16, so this record is the ONLY place the
    // original encoding survives -- dropping it would make a later
    // byte-exact-encoding restore impossible. Honest limit: exact
    // original formatting (whitespace, CRLF, number spellings) is not
    // in the TOON and is never claimed.
    val inputEncoding: String? = null,
    val outputForm: String? = null,
    val minifiedVerified: Boolean = false,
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
            // FIX-054 explicit nulls (v1.21): every file result now
            // carries the whole schema, with JSON null where a field
            // does not apply (out_sha256 on NO-GAIN, reason_code
            // before it is set, and so on) instead of omitting the key.
            // Android's JSONObject.optString does NOT return the
            // fallback for a JSON null -- JSONObject.NULL stringifies
            // to the four characters "null" -- so the old direct reads
            // would show a hash of "null" and a reason code of "null"
            // in the UI and reports. str() is the one null-safe read:
            // absent or JSON-null becomes the fallback, a real string
            // (including a genuine "null" a file could contain in a
            // stage line) passes through. optInt/optLong/optBoolean
            // already return their fallback for JSONObject.NULL, so
            // the numeric reads below need no guard.
            fun str(key: String, fallback: String = ""): String =
                if (j.has(key) && !j.isNull(key)) j.optString(key, fallback) else fallback
            fun strOrNull(key: String): String? =
                if (j.has(key) && !j.isNull(key)) j.optString(key) else null
            return FileResult(
                name = name,
                status = str("status", "ERROR"),
                reasonCode = str("reason_code"),
                reason = str("reason"),
                inBytes = j.optLong("in_bytes", 0),
                outBytes = j.optLong("out_bytes", 0),
                inTokens = j.optInt("in_tokens", 0),
                outTokens = j.optInt("out_tokens", 0),
                inSha256 = str("in_sha256"),
                outSha256 = str("out_sha256"),
                headroomVerified = j.optBoolean("headroom_verified", false),
                toonVerified = j.optBoolean("toon_verified", false),
                toonVerifyHow = strOrNull("toon_verify_how"),
                inputFormat = strOrNull("input_format"),
                inputEncoding = strOrNull("input_encoding"),
                outputForm = strOrNull("output_form"),
                minifiedVerified = j.optBoolean("minified_verified", false),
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

    // A copy, taken under the same lock addResult uses: the service
    // thread keeps appending while the UI iterates, and handing the
    // UI the live list would invite a concurrent-modification crash
    // (or a torn read) exactly when a batch is busiest.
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
 *  file name, per the author's decision (Dec 7, 2026): the button
 *  exists so the report opens as plain text anywhere, and no
 *  separate TXT rendering is maintained — the JSON form stays the
 *  single canonical report layout. */
object ReportBuilder {
    fun toJson(appVersion: String, engineInfo: String, results: List<FileResult>): String {
        val root = JSONObject()
        // Report stamp uses the app's current public name (the author's rule,
        // Dec 7, 2026: the stamp carries the app's public name). The app
        // was renamed TokenPress in v1.9 (Dec 6, 2026) and TokenCrunch in
        // v1.11 (Dec 7, 2026) — both the author's decisions — so the stamp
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
            // v1.21: the engine's own account of what it read and
            // wrote, nulls preserved as nulls (see FileResult).
            f.put("input_format", r.inputFormat ?: JSONObject.NULL)
            f.put("input_encoding", r.inputEncoding ?: JSONObject.NULL)
            f.put("output_form", r.outputForm ?: JSONObject.NULL)
            f.put("minified_verified", r.minifiedVerified)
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
        // Spreadsheet formula-injection guard, applied inside esc()
        // BEFORE the CSV quoting: a cell whose text starts with =, +,
        // -, or @ is executed as a formula by Excel/Sheets, and the
        // names in this report are user-picked file names --
        // semi-untrusted data. The check must look PAST leading
        // whitespace, not only at the first character: spreadsheets
        // trim leading spaces/tabs before deciding a cell is a
        // formula, so a name like " =SUM(...)" would otherwise slip
        // past a first-character-only guard and still execute on
        // open. Prefixing "'" forces text interpretation while the
        // original characters stay visible after it. This mirrors
        // the identical fix in Media Dedup Hunter's _csv_safe
        // (Dec 7, 2026), so both programs guard the same bypass the
        // same way.
        fun esc(s: String): String {
            val head = s.take(1)
            val lead = s.trimStart { it.isWhitespace() }.take(1)
            val guarded =
                if (head in listOf("=", "+", "-", "@", "\t", "\r", "\n") ||
                    lead in listOf("=", "+", "-", "@")
                ) "'" + s else s
            return if (guarded.contains(',') || guarded.contains('"') || guarded.contains('\n') || guarded.contains('\r')) // 0399: CR splits rows too
                "\"" + guarded.replace("\"", "\"\"") + "\"" else guarded
        }
        val sb = StringBuilder()
        sb.append("name,status,reason_code,reason,input_format,input_encoding,output_form,minified_verified,in_bytes,out_bytes,in_tokens,out_tokens,headroom_verified,toon_verified,toon_verify_how,in_sha256,out_sha256,output_name,stages\n") // 0311: same facts as JSON, encoding included
        for (r in results) {
            // EVERY field of the row goes through esc(), not just the
            // name. This loop originally wrote toonVerifyHow and
            // outputName raw, and outputName is user-derived (the
            // final save name in the output folder), so the formula
            // guard above was bypassed by a field a crafted value can
            // actually reach. The rest are engine-JSON strings,
            // numbers, booleans, and hex digests, for which esc() is a
            // byte-identical pass-through -- routing them too keeps
            // ONE rule for the whole row, so no field added later can
            // slip past the guard by being appended raw.
            sb.append(
                listOf(
                    esc(r.name), esc(r.status), esc(r.reasonCode), esc(r.reason),
                    esc(r.inputFormat ?: ""), esc(r.inputEncoding ?: ""),
                    esc(r.outputForm ?: ""), esc(r.minifiedVerified.toString()),
                    esc(r.inBytes.toString()),
                    esc(r.outBytes.toString()), esc(r.inTokens.toString()), esc(r.outTokens.toString()),
                    esc(r.headroomVerified.toString()), esc(r.toonVerified.toString()),
                    esc(r.toonVerifyHow ?: ""), esc(r.inSha256), esc(r.outSha256), esc(r.outputName ?: ""), esc(r.stages.joinToString(" | "))
                ).joinToString(",")
            ).append('\n')
        }
        return sb.toString()
    }
}

/** Debug log writer (the author's setting): when ON, one metadata-only log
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
            // 0290: cap is BYTES; chars-after-append let one CJK
            // result reach 3x cap. Check cheaply per result, then
            // hard-truncate on a code-point boundary below.
            if (sb.length > CAP_BYTES) break
        }
        var out = sb.toString()
        if (out.toByteArray(Charsets.UTF_8).size > CAP_BYTES) {
            val tail = "\n... (log capped)\n"
            var end = minOf(out.length, CAP_BYTES)
            while (end > 0 && out.substring(0, end).toByteArray(Charsets.UTF_8).size
                    > CAP_BYTES - tail.length) end -= 1024
            if (end > 0 && Character.isHighSurrogate(out[end - 1])) end--
            out = out.substring(0, end) + tail
        }
        return out
    }
}

/** Custom output naming (the author, Dec 6, 2026; reworked the same day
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
 *     instead of the "headroom.exe.txt" the author specified.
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
    private const val MAX_NAME_BYTES = 180 // 0289: bytes, not UTF-16 units

    /** Truncate to a UTF-8 byte budget on a code-point boundary
     *  (0289: 100 CJK chars = 300 bytes; take(100) could also split
     *  a surrogate pair). */
    fun capBytes(s: String, maxBytes: Int): String {
        if (s.toByteArray(Charsets.UTF_8).size <= maxBytes) return s
        val sb = StringBuilder(); var used = 0; var i = 0
        while (i < s.length) {
            val cp = Character.codePointAt(s, i)
            val n = String(Character.toChars(cp)).toByteArray(Charsets.UTF_8).size
            if (used + n > maxBytes) break
            sb.appendCodePoint(cp); used += n; i += Character.charCount(cp)
        }
        return sb.toString()
    }

    /** Automatic base (0289): never empty/hidden ('.json' -> 'file'),
     *  byte-capped leaving room for suffix + counter. */
    fun automaticBase(displayName: String): String {
        val base = displayName.substringBeforeLast('.', displayName)
            .filter { it !in INVALID_CHARS && !it.isISOControl() }
            .trim().trimStart('.').trim()
        return capBytes(base.ifEmpty { "file" }, 180)
    }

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
        return capBytes(noLeadingDots, MAX_NAME_BYTES).ifEmpty { return null }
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
