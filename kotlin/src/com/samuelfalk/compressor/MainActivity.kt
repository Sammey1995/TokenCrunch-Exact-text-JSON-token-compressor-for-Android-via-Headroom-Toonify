// MainActivity — the whole UI, built with programmatic views (no
// androidx, no layout XML): three panels (setup / progress / results)
// in one scrolling column, exactly the flow the plan describes:
// pick inputs → choose mode → choose output folder in the Compress
// flow → watch progress → read per-file results with honest statuses.
//
// Text input (added Dec 5, 2026 at the author's request): section 1 also
// carries a paste/type box, right under Add files / Add folder. Typed
// text is staged to a cache file and run through the SAME engine job
// as a picked file — same modes, same verification, same honest
// NO-GAIN rule — and its result renders in place.
//
// Custom output file name (added Dec 6, 2026 at the author's request):
// section 3 carries an optional name field; when it is filled, files
// saved to the chosen output folder use that name instead of the
// automatic one. The rules (sanitize / naming / collision) live in
// OutputNaming (Shared.kt) and SafIO.writeOutput, shared by every save
// path so they can never drift apart.
//
// Save-workflow rework (Dec 6, 2026, v1.5, the author's spec): the bottom
// COMPRESS button is the ONLY compression trigger — it compresses the
// typed text and/or the picked files/folders, and it NEVER writes to
// the output folder. Results are held (batch outputs as cache files,
// the text result in memory) until the user taps a save button in the
// unified action grid, which is also where copy/share now live for
// both result kinds. The old per-panel action rows are gone. (In
// v1.5–v1.9 the four output-saving buttons were LABELLED "Save
// report"; v1.10 renamed them "Save result" and gave the Save report
// name back to the metadata report — see the v1.10 note below.)
//
// Button grid (Dec 6, 2026, v1.6, the author's request): the six action
// buttons sit in a 2x3 grid — two rows of three equal-width buttons —
// instead of a full-width vertical stack, purely to save vertical
// space. Layout only: same labels, same order, same handlers, same
// show-only-when-a-result-exists visibility. (v1.10 grows the grid
// to 3x3 — nine buttons — under the same construction; see below.)
//
// Row 1 top alignment (Dec 6, 2026, v1.7, the author's request): in the
// grid's first row, the two-line "Save report (JSON)" button sat lower
// than its one-line row mates (see the note at actionRow1 below for
// why). Row 1 now shares one top edge. Row 2 is deliberately left
// exactly as v1.6 built it — the author said its buttons already line up
// with each other as they are.
//
// Renames (the author's picks): the app was renamed to TokenPress in
// v1.9 (Dec 6, 2026 — the author chose the name from a list of
// suggestions) and then to TokenCrunch in v1.11 (Dec 7, 2026). The
// manifest label and the title at the top of this screen both say
// "TokenCrunch" now (see buildUi below). Only the VISIBLE
// name changed: the package name (com.samuelfalk.compressor) is
// untouched on purpose, because Android keys an installed app's
// identity — and with it the in-place updates — to the package name,
// not the label; renaming the package would have made v1.9 a
// separate app and stranded the installed one. The Licenses & About
// screen gained a matching name + version header in the same
// version (see LicensesActivity).
//
// Save split (Dec 7, 2026, v1.10, the author's spec): the grid now keeps
// the two meanings of "save" apart, because the author wants both. The
// four SAVE RESULT buttons write the compressed OUTPUT itself — the
// saveCompressed behavior the buttons had carried since v1.5 under
// the "Save report" label — custom-name field and collision policy
// included. The three SAVE REPORT buttons write the ReportBuilder
// METADATA report instead: their original, pre-v1.5 function,
// restored. There is deliberately no Save report (CUSTOM): a report's
// file name is the fixed timestamped "compressor-report-…" the
// pre-v1.5 app used, so a custom name has nothing to attach to —
// CUSTOM lives only on the Result side, where the name names the
// user's own output file. Grid order (the author's, corrected by him the
// same day so the output saves sit closest to Copy/Share and the
// reports come last):
//   Row 1: Copy result | Share result | Save result (CSV)
//   Row 2: Save result (JSON) | Save result (TXT) | Save result (Custom)
//   Row 3: Save report (JSON) | Save report (CSV) | Save report (TXT)
// Row 1 keeps the v1.7 top-alignment treatment; Rows 2 and 3 keep the
// plain v1.6 treatment, exactly as before. (What the TXT report
// contains is the author's separate open question at build time; the
// JSON and CSV reports are the pre-v1.5 pair, restored exactly.)
//
// Deliberate choices:
//  * The 10 MB warning is a confirm dialog at pick time; the 100 MB
//    hard stop is enforced in BatchService (flagged here too, so the
//    user sees it before starting).
//  * Token estimates come from the Kotlin cl100k_base counter ONLY
//    after it passes its differential parity gate at runtime; until
//    then the estimate line says counts appear in the results (the
//    engine's measured counts are always authoritative).
//  * Nothing here claims a stage was verified — the results render the
//    engine's booleans verbatim.
package com.samuelfalk.compressor

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.content.SharedPreferences
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.DocumentsContract
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.Locale

class MainActivity : Activity() {

    companion object {
        private const val REQ_FILES = 101
        private const val REQ_FOLDER = 102
        private const val REQ_OUTPUT = 103
        private const val TEN_MB = 10L * 1024 * 1024
        private const val HUNDRED_MB = 100L * 1024 * 1024
    }

    private lateinit var prefs: SharedPreferences
    private val handler = Handler(Looper.getMainLooper())

    // Setup panel widgets
    private lateinit var engineStatus: TextView
    private lateinit var selectionList: LinearLayout
    private lateinit var estimateLine: TextView
    private lateinit var modeGroup: RadioGroup
    private lateinit var preserveCheck: CheckBox
    private lateinit var collisionSpinner: Spinner
    private lateinit var outputLabel: TextView
    private lateinit var customNameInput: EditText
    private lateinit var compressButton: Button

    // Text-input widgets (section 1, under Add files / Add folder)
    private lateinit var textInput: EditText
    private lateinit var textResultPanel: LinearLayout
    private lateinit var textResultStats: TextView
    private lateinit var textOutput: TextView
    // The text the copy/share/save actions act on: the compressed
    // output on OK, the untouched original on NO-GAIN (the stats line
    // above it states the no-gain verdict, so what gets copied is never
    // a mystery), null when the run failed and there is no result text.
    private var lastTextResult: String? = null
    // Automatic save name for the text result, chosen at render time
    // from the mode + verification exactly like BatchService names
    // outputs; the SAVE RESULT buttons resolve the final name from it
    // (and from the custom-name field) via OutputNaming.saveName.
    private var lastTextSaveName: String = "pasted-text.txt"

    // The text run's FileResult (metrics, hashes, stage log — never
    // file contents), kept alongside lastTextResult so the SAVE REPORT
    // buttons can cover a text result as a single-entry metadata
    // report (v1.10). ReportBuilder works on FileResults; the batch
    // keeps its own in BatchState, but the text result lives only
    // here, so without this field a report on a text-only run would
    // have nothing to describe.
    private var lastTextFileResult: FileResult? = null

    // The batch results rendered as one text block (totals + per-file
    // lines, exactly as displayed) — what Copy/Share act on when the
    // current result is a file batch and no text result exists.
    private var lastBatchSummary: String? = null

    // The unified action grid (Copy / Share / the four SAVE RESULT
    // buttons / the three SAVE REPORT buttons), shown only while a
    // current result exists.
    private lateinit var actionPanel: LinearLayout

    // How many parts of the current COMPRESS run are still working
    // (typed text and/or the file batch). The action row appears when
    // the count reaches zero — never for a half-finished result set.
    private var pendingRunParts = 0

    // 0395-0001: one save at a time. Buttons were never guarded, so
    // a double tap (or JSON+CSV) ran concurrent threads through
    // shared temp files and the same SAF names.
    private val saveInFlight = java.util.concurrent.atomic.AtomicBoolean(false)

    private fun beginSave(): Boolean {
        if (saveInFlight.compareAndSet(false, true)) return true
        Toast.makeText(this, "A save is already running.", Toast.LENGTH_SHORT).show()
        return false
    }

    // 0308-0001: staged copies are the app's own cache; deleting the
    // exact file when its selection leaves stops sensitive picks
    // accumulating forever. Guarded to the staging dir so this can
    // never touch anything else.
    private fun discardStaged(item: SelectionItem) {
        try {
            val dir = File(cacheDir, "staging").canonicalFile
            val f = item.stagedFile.canonicalFile
            if (f.parentFile == dir) f.delete()
        } catch (_: Exception) { }
    }

    /** One output waiting for a SAVE RESULT tap: either the text
     *  result (text != null, written from memory) or a held batch
     *  output (file != null, the engine's verified bytes in the
     *  cache). autoBase / autoFull are the automatic names from
     *  OutputNaming.saveName; heldPath identifies the batch result in
     *  BatchState so a landed save can be marked on its line. */
    private data class HeldSave(
        val text: String?,
        val file: File?,
        val autoBase: String,
        val autoFull: String,
        val relativePath: String,
        val heldPath: String?
    )

    // Progress + results panels
    private lateinit var progressPanel: LinearLayout
    private lateinit var progressBar: ProgressBar
    private lateinit var progressLabel: TextView
    private lateinit var resultsPanel: LinearLayout
    private lateinit var resultsList: LinearLayout
    private lateinit var resultsTotals: TextView

    private val selection = mutableListOf<SelectionItem>()
    // Estimate-thread race guard (0310-0001): selection is UI-thread
    // confined, so background counters get a snapshot + generation
    // from here and never touch the live list. See EstimateGuard.kt.
    private val estimateGuard = EstimateGuard()
    // 0364-0001: ONE estimate thread, ever -- rapid taps queued a
    // raw thread per render, each reading a whole file concurrently.
    private val estimateExecutor = java.util.concurrent.Executors.newSingleThreadExecutor()
    private var outputTree: Uri? = null
    @Volatile private var portsChecked = false

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences("compressor", MODE_PRIVATE)
        buildUi()
        restoreOutputTree()
        restoreUiState(savedInstanceState) // 0332
        // Sweep hook first: an emulator run should not need the UI.
        // 0312-0001: exported hooks never run over a live batch/run
        // (unique temps below remove the clobber; this removes the
        // contention). Built-in samples only, as before.
        val hooksIdle = !BatchState.running && pendingRunParts == 0
        if (hooksIdle && intent?.getStringExtra("run_fixture_test") == "true") {
            runFixtureTestHook()
        }
        // Text-path hook (Dec 5, 2026): exercises the exact function the
        // "Compress text" button calls, on built-in samples, so the
        // emulator smoke test can verify typed-text compression without
        // synthesizing keystrokes into the UI.
        if (hooksIdle && intent?.getStringExtra("run_text_test") == "true") {
            runTextTestHook()
        }
        // Warm the engine in the background so the self-check result is
        // ready before the user starts a batch; the status line reports
        // the gate honestly.
        Thread {
            val engine = Engine.get(this)
            val st = engine.startWorker()
            val line = when {
                st.optString("status") != "SELFTEST" ->
                    "Engine failed to start: ${st.optString("reason", "?")}"
                engine.selftestOk() ->
                    "Engine ready — ${engine.versionsLine()}"
                else ->
                    "Engine self-check FAILED (token gate) — batches are disabled."
            }
            handler.post {
                engineStatus.text = line
                // The one COMPRESS button gates everything — typed
                // text and files alike run on this engine, so nothing
                // is trusted to it until the self-check has passed.
                compressButton.isEnabled = engine.selftestOk()
            }
            // Kotlin port gates run once the engine is up; the verdict
            // decides whether estimates / the fast TOON path switch on.
            if (engine.selftestOk()) {
                Ports.runGates(this, engine)
                portsChecked = true
                handler.post { updateEstimate() } // 0363: picks made during warmup get counts
            }
        }.apply { name = "engine-warmup" }.start()
    }

    // 0332-0001: rotation/recreation wiped pasted text (possibly the
    // only copy), selection, settings, and hid held batch results.
    // Bundle carries settings + staged paths + text up to a Binder-
    // safe cap (larger text is stated, not silently truncated: it is
    // written to the app cache and the path carried instead).
    override fun onSaveInstanceState(out: Bundle) {
        super.onSaveInstanceState(out)
        val text = textInput.text.toString()
        if (text.length <= 100_000) out.putString("text", text) else {
            val f = File(cacheDir, "recreate-text.txt")
            try { f.writeText(text); out.putString("textPath", f.absolutePath) }
            catch (_: Exception) { }
        }
        out.putString("custom", customNameInput.text.toString())
        out.putString("mode", selectedMode())
        out.putBoolean("preserve", preserveCheck.isChecked)
        out.putInt("collision", collisionSpinner.selectedItemPosition)
        out.putStringArrayList("selection", ArrayList(selection.map {
            listOf(it.displayName, it.sizeBytes.toString(),
                it.stagedFile.absolutePath, it.relativePath).joinToString("\u0001")
        }))
        out.putString("lastText", lastTextResult?.takeIf { it.length <= 100_000 })
        out.putString("lastTextName", lastTextSaveName)
    }

    private fun restoreUiState(s: Bundle?) {
        // Held batch results survive in BatchState either way; show
        // them again instead of leaving panels GONE until a new run.
        if (s != null) {
            val text = s.getString("text") ?: s.getString("textPath")?.let {
                try { File(it).readText() } catch (_: Exception) { null } }
            text?.let { textInput.setText(it) }
            customNameInput.setText(s.getString("custom") ?: "")
            preserveCheck.isChecked = s.getBoolean("preserve")
            collisionSpinner.setSelection(s.getInt("collision"))
            val mode = s.getString("mode")
            for (i in 0 until modeGroup.childCount) {
                val rb = modeGroup.getChildAt(i) as RadioButton
                if (rb.tag == mode) modeGroup.check(rb.id)
            }
            selection.clear()
            for (row in s.getStringArrayList("selection") ?: arrayListOf()) {
                val f = row.split("\u0001")
                if (f.size == 4 && File(f[2]).exists()) selection.add(
                    SelectionItem(f[0], f[1].toLongOrNull() ?: File(f[2]).length(), File(f[2]), f[3]))
            }
            lastTextResult = s.getString("lastText")
            lastTextSaveName = s.getString("lastTextName") ?: lastTextSaveName
            if (lastTextResult != null) {
                textResultPanel.visibility = View.VISIBLE
                textOutput.text = lastTextResult
                actionPanel.visibility = View.VISIBLE
            }
            renderSelection()
        }
        if (BatchState.snapshotResults().isNotEmpty() && !BatchState.running) {
            showResults(); actionPanel.visibility = View.VISIBLE
        }
    }

    // ------------------------------------------------------------ UI build

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        val scroll = ScrollView(this).apply { addView(root) }
        applySystemBarInsets(scroll)
        setContentView(scroll)

        root.addView(TextView(this).apply {
            text = "TokenCrunch"
            textSize = 22f
        })
        engineStatus = TextView(this).apply {
            text = "Starting engine…"
            textSize = 13f
            setPadding(0, dp(4), 0, dp(12))
        }
        root.addView(engineStatus)

        // --- Selection ---
        root.addView(sectionLabel("1 · Files to compress"))
        selectionList = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(selectionList)
        val pickRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        pickRow.addView(Button(this).apply {
            text = "Add files"
            setOnClickListener {
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                }
                startActivityForResult(intent, REQ_FILES)
            }
        })
        pickRow.addView(Button(this).apply {
            text = "Add folder"
            setOnClickListener {
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
                startActivityForResult(intent, REQ_FOLDER)
            }
        })
        root.addView(pickRow)
        estimateLine = TextView(this).apply {
            textSize = 13f
            setPadding(0, dp(4), 0, dp(8))
        }
        root.addView(estimateLine)

        // --- Text input (the author, Dec 5, 2026) ---
        // Sits directly under Add files / Add folder, where the author
        // asked for it: not every input worth compressing exists as a
        // file (a copied log chunk, a JSON snippet, notes). The typed
        // text runs through the same engine job as a picked file, in
        // whatever mode section 2 has selected.
        root.addView(TextView(this).apply {
            text = "Or type / paste text to compress:"
            textSize = 14f
            setPadding(0, dp(6), 0, dp(4))
        })
        textInput = EditText(this).apply {
            hint = "Type or paste text here…"
            // Multi-line with the cursor starting at the top: pasted
            // payloads are usually several lines, and a single-line box
            // would make reviewing them miserable.
            minLines = 4
            maxLines = 8
            gravity = Gravity.TOP or Gravity.START
            inputType = android.text.InputType.TYPE_CLASS_TEXT or
                android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE
        }
        root.addView(textInput)
        // No "Compress text" button (removed Dec 6, 2026, v1.5): the
        // bottom COMPRESS button compresses this text together with —
        // or instead of — the picked files, so there is exactly one
        // compression trigger and one result/action flow.

        // Text result area: hidden until the first text run finishes.
        // Mirrors the file Results panel's honesty rules — the stats
        // line renders the engine's verdict verbatim (status, sizes,
        // token counts, verification proofs), and the output box shows
        // exactly the text the unified action row will copy/share/save.
        // (The panel is only ATTACHED to the layout further down, next
        // to the file Results panel, so every result and the action
        // row live in one place at the bottom of the screen.)
        textResultPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }
        textResultPanel.addView(TextView(this).apply {
            text = "Text result"
            textSize = 15f
            setPadding(0, dp(10), 0, dp(4))
        })
        textResultStats = TextView(this).apply { textSize = 13f }
        textResultPanel.addView(textResultStats)
        textOutput = TextView(this).apply {
            textSize = 13f
            setPadding(0, dp(6), 0, dp(6))
            // Selectable so the author can long-press and grab part of the
            // output by hand, not only via the Copy button.
            setTextIsSelectable(true)
        }
        textResultPanel.addView(textOutput)
        // No action row of its own (removed Dec 6, 2026, v1.5): the
        // unified action grid under the Results panel carries Copy /
        // Share / Save result / Save report for text and file results
        // alike, in the one order the author specified.

        // --- Mode ---
        root.addView(sectionLabel("2 · Mode"))
        modeGroup = RadioGroup(this)
        modeGroup.addView(RadioButton(this).apply {
            text = "Pipeline — Headroom, then TOON (recommended)"
            tag = "pipeline"
        })
        modeGroup.addView(RadioButton(this).apply {
            text = "Headroom only"
            tag = "headroom"
        })
        modeGroup.addView(RadioButton(this).apply {
            text = "TOON only"
            tag = "toon"
        })
        modeGroup.check(modeGroup.getChildAt(0).id)
        root.addView(modeGroup)
        preserveCheck = CheckBox(this).apply {
            text = "Preserve folder structure in the output"
        }
        root.addView(preserveCheck)

        // --- Output + options ---
        root.addView(sectionLabel("3 · Output"))
        val outRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        outRow.addView(Button(this).apply {
            text = "Choose output folder"
            setOnClickListener {
                startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), REQ_OUTPUT)
            }
        })
        outputLabel = TextView(this).apply {
            textSize = 13f
            setPadding(dp(8), dp(8), 0, 0)
            text = "No folder chosen"
        }
        outRow.addView(outputLabel)
        root.addView(outRow)

        // --- Custom output name (the author, Dec 6, 2026) ---
        // Optional field directly under the output-folder row: the
        // SAVE RESULT buttons name their files from it instead of the
        // automatic name. It is read when a save button is TAPPED (not
        // when COMPRESS runs — nothing is saved then), so editing it
        // after compressing renames the pending save. Blank leaves the
        // automatic naming completely untouched; sanitizing and the
        // per-button naming rules live in OutputNaming (Shared.kt).
        root.addView(TextView(this).apply {
            text = "Custom output file name (optional):"
            textSize = 14f
            setPadding(0, dp(6), 0, dp(4))
        })
        customNameInput = EditText(this).apply {
            hint = "Leave blank for the automatic name"
            // Single line on purpose: a file name is one short token,
            // and a multi-line box would invite pasted text that can
            // never be a name.
            maxLines = 1
            inputType = android.text.InputType.TYPE_CLASS_TEXT
        }
        root.addView(customNameInput)
        val collRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        collRow.addView(TextView(this).apply { text = "If an output name is taken: " })
        collisionSpinner = Spinner(this).apply {
            adapter = ArrayAdapter(
                this@MainActivity, android.R.layout.simple_spinner_dropdown_item,
                listOf("Auto-rename", "Skip", "Overwrite")
            )
            setSelection(0)
        }
        collRow.addView(collisionSpinner)
        root.addView(collRow)

        compressButton = Button(this).apply {
            text = "Compress"
            isEnabled = false
            setPadding(0, dp(16), 0, dp(8))
            setOnClickListener { startCompression() }
        }
        root.addView(compressButton)

        // --- Progress ---
        progressPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }
        progressPanel.addView(sectionLabel("Progress"))
        progressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(12))
        }
        progressPanel.addView(progressBar)
        progressLabel = TextView(this).apply { textSize = 13f }
        progressPanel.addView(progressLabel)
        progressPanel.addView(Button(this).apply {
            text = "Stop after current file"
            setOnClickListener { BatchHandoff.cancelRequested = true }
        })
        root.addView(progressPanel)

        // --- Results ---
        resultsPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }
        // The text result panel is attached HERE, beside the file
        // Results panel (it was built up in section 1): every result —
        // typed text and files alike — renders in one place, directly
        // above the unified action row that acts on it.
        root.addView(textResultPanel)
        resultsPanel.addView(sectionLabel("Results"))
        resultsTotals = TextView(this).apply { textSize = 14f }
        resultsPanel.addView(resultsTotals)
        resultsList = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        resultsPanel.addView(resultsList)
        resultsPanel.addView(Button(this).apply {
            text = "Compress more files"
            setOnClickListener {
                resultsPanel.visibility = View.GONE
                selection.forEach { discardStaged(it) } // 0308
                selection.clear()
                renderSelection()
                // Retire the batch's held outputs too: they stop being
                // the current result set, so the save buttons must not
                // keep offering them. (If a text result is still
                // current, the action row stays for it.)
                BatchState.clearResults()
                lastBatchSummary = null
                if (lastTextResult == null) actionPanel.visibility = View.GONE
            }
        })
        root.addView(resultsPanel)

        // --- Unified result actions (Dec 6, 2026, v1.5; grid v1.6;
        //     save split v1.10) ---
        // The exact button set the author specified, in his order, shown
        // for text and file results alike once a result exists. Two
        // families share the grid, and the distinction is the whole
        // point of the v1.10 spec (the author, Dec 7, 2026):
        //  * SAVE RESULT (four buttons) writes the compressed OUTPUT
        //    itself into the chosen folder — saveCompressed, the only
        //    path that lands output files. CUSTOM belongs to this
        //    family alone: it spends the custom-name field on the
        //    user's own output file.
        //  * SAVE REPORT (three buttons, last by the author's corrected
        //    order) writes the ReportBuilder METADATA report about
        //    the run — saveReport, the pre-v1.5 function restored.
        //    No CUSTOM here: report names are the fixed timestamped
        //    "compressor-report-…" form, so there is no name for a
        //    custom field to supply.
        // Order (the author, Dec 7, 2026, as corrected the same day — the
        // output saves sit closest to Copy/Share, the reports last):
        //   Row 1: Copy result | Share result | Save result (CSV)
        //   Row 2: Save result (JSON) | Save result (TXT) |
        //          Save result (Custom)
        //   Row 3: Save report (JSON) | Save report (CSV) |
        //          Save report (TXT)
        // Layout history: v1.5 stacked the buttons full-width; v1.6
        // (the author, Dec 6, 2026) folded them into a grid of equal-width
        // rows purely to save vertical space, and v1.10 grows that
        // grid from 2x3 to 3x3 under the same construction.
        // actionPanel remains the vertical container, so the
        // show/hide logic that drives its visibility (shown only
        // while a current result exists) is untouched; the grid lives
        // entirely inside it.
        actionPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }
        val actionRow1 = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            // v1.7 (the author, Dec 6, 2026): pin this row's buttons to a
            // shared top edge. A horizontal LinearLayout lines its
            // children up by their text baselines by default, and a
            // button centers its text block vertically — so when the
            // two-line "Save report (JSON)" button sat in this row
            // (the v1.6/v1.7 order), its first baseline sat deeper
            // inside its taller body, and baseline alignment pushed
            // the whole button down until its top edge sat below Copy
            // result's and Share result's. Turning baseline alignment
            // off for THIS row and asking for TOP gravity makes all
            // three buttons start at the row's top. the author's alignment
            // rule keeps this treatment on Row 1 in the v1.10 order
            // too, even though the two-line label moved to Row 3 —
            // and Rows 2 and 3 intentionally get NEITHER setting:
            // the author said their buttons already line up with each
            // other as they are, so their v1.6 alignment stays
            // untouched.
            setBaselineAligned(false)
            gravity = Gravity.TOP
        }
        val actionRow2 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val actionRow3 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        // Builds one grid button. Width 0 + weight 1 makes the three
        // buttons in a row divide the row's full width into equal
        // shares (the same weighted-slot pattern renderSelection uses
        // for its file rows). Horizontal padding is trimmed from the
        // stock 16dp a side to 8dp so the longest label, "Save result
        // (Custom)", gets the most text room a third-width slot can
        // give it; label text, text size, and vertical padding stay
        // exactly as the stock button renders them.
        fun actionGridButton(label: String, onClick: () -> Unit): Button =
            Button(this).apply {
                text = label
                layoutParams = LinearLayout.LayoutParams(
                    0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
                )
                setPadding(dp(8), paddingTop, dp(8), paddingBottom)
                setOnClickListener { onClick() }
            }
        // Row 1: Copy result | Share result | Save result (CSV)
        actionRow1.addView(actionGridButton("Copy result") { copyResult() })
        actionRow1.addView(actionGridButton("Share result") { shareResult() })
        actionRow1.addView(actionGridButton("Save result (CSV)") { saveCompressed("csv") })
        // Row 2: Save result (JSON) | Save result (TXT) | Save result (Custom)
        actionRow2.addView(actionGridButton("Save result (JSON)") { saveCompressed("json") })
        actionRow2.addView(actionGridButton("Save result (TXT)") { saveCompressed("txt") })
        actionRow2.addView(actionGridButton("Save result (Custom)") { saveCompressed("custom") })
        // Row 3: Save report (JSON) | Save report (CSV) | Save report (TXT)
        actionRow3.addView(actionGridButton("Save report (JSON)") { saveReport("json") })
        actionRow3.addView(actionGridButton("Save report (CSV)") { saveReport("csv") })
        actionRow3.addView(actionGridButton("Save report (TXT)") { saveReport("txt") })
        actionPanel.addView(actionRow1)
        actionPanel.addView(actionRow2)
        actionPanel.addView(actionRow3)
        root.addView(actionPanel)

        // --- Settings ---
        root.addView(sectionLabel("Settings"))
        val debugSwitch = Switch(this).apply {
            text = "Debug logging (metadata only, no file contents)"
            isChecked = prefs.getBoolean("debug_log", false)
            setOnCheckedChangeListener { _, on ->
                prefs.edit().putBoolean("debug_log", on).apply()
            }
        }
        root.addView(debugSwitch)
        val settingsRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        settingsRow.addView(Button(this).apply {
            text = "Licenses & about"
            setOnClickListener {
                startActivity(Intent(this@MainActivity, LicensesActivity::class.java))
            }
        })
        settingsRow.addView(Button(this).apply {
            text = "Compression engine details"
            setOnClickListener { showPortStatus() }
        })
        root.addView(settingsRow)

        renderSelection()
    }

    // Applies the system-bar window insets (status bar at the top,
    // navigation bar at the bottom) as padding on the app's outermost
    // view, so no part of the UI can render underneath either bar.
    //
    // Why this exists (fix, Dec 6, 2026): at targetSdk 35, Android
    // enforces edge-to-edge layout — the app window extends behind the
    // system bars whether the app asks for that or not. This app never
    // handled window insets, so on the author's Device A the navigation bar drew
    // straight over the bottom settings row (Licenses & About /
    // Compression engine details), leaving those buttons half-covered
    // and hard to tap. Padding the ScrollView by the system-bar insets
    // shrinks the scrollable area to the space between the bars, which
    // keeps the whole UI reachable; the root column keeps its own
    // 16 dp breathing room inside that padded area.
    //
    // API notes: WindowInsets.Type.systemBars() needs API 30, and the
    // app still runs on API 29, where the legacy systemWindowInset*
    // values report the same numbers. The listener returns the insets
    // unconsumed — the padding lives on the outermost view only and no
    // child view reads insets, so there is nothing to double-apply.
    @Suppress("DEPRECATION") // for the API 29 systemWindowInset* fallback below
    private fun applySystemBarInsets(view: View) {
        view.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars())
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            } else {
                v.setPadding(
                    insets.systemWindowInsetLeft,
                    insets.systemWindowInsetTop,
                    insets.systemWindowInsetRight,
                    insets.systemWindowInsetBottom
                )
            }
            insets
        }
        // The first inset dispatch normally arrives when the view is
        // attached; request one explicitly as well so the padding is
        // never left at zero if this is ever called on a live view.
        view.requestApplyInsets()
    }

    private fun sectionLabel(text: String): TextView = TextView(this).apply {
        this.text = text
        textSize = 16f
        setPadding(0, dp(14), 0, dp(6))
    }

    // --------------------------------------------------------- picking

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (resultCode != RESULT_OK || data == null) return
        when (requestCode) {
            REQ_FILES -> {
                // 0398-0001: clip items may be null and data.data may
                // repeat the first clip item (provider-dependent) --
                // distinct non-null only, or a file stages twice / a
                // null kills the staging thread silently.
                val uris = linkedSetOf<Uri>()
                data.clipData?.let { clip ->
                    for (i in 0 until clip.itemCount) clip.getItemAt(i).uri?.let { uris.add(it) }
                }
                data.data?.let { uris.add(it) }
                Thread { stagePickedFiles(uris.toList()) }.start()
            }
            REQ_FOLDER -> {
                val tree = data.data ?: return
                // Folder and output picks take PERSISTABLE grants
                // because they are revisited (the output tree is even
                // restored across launches — see restoreOutputTree).
                // Loose-file picks above deliberately don't: staging
                // copies their bytes into the cache immediately, so no
                // grant needs to outlive the pick.
                try {
                    contentResolver.takePersistableUriPermission(
                        tree, Intent.FLAG_GRANT_READ_URI_PERMISSION
                    )
                } catch (_: Exception) {
                }
                Thread { stagePickedFolder(tree) }.start()
            }
            REQ_OUTPUT -> {
                val tree = data.data ?: return
                try {
                    contentResolver.takePersistableUriPermission(
                        tree, Intent.FLAG_GRANT_READ_URI_PERMISSION or
                            Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                    )
                } catch (_: Exception) {
                }
                outputTree = tree
                prefs.edit().putString("output_tree", tree.toString()).apply()
                outputLabel.text = "Chosen"
            }
        }
    }

    /** True when the folder behind a tree URI can no longer be
     *  reached — it was deleted or renamed after being picked. A
     *  persisted URI grant OUTLIVES the folder it points at: the grant
     *  list still shows the grant after the folder is gone, so a
     *  grant-only check happily restores a tree every write into which
     *  then throws inside the provider. That is exactly what bit
     *  the author on Dec 8, 2026: the last-used folder (a "TokenPress"
     *  folder from the app's old-name era) had been deleted, Save
     *  Report (CSV) failed with only the generic "could not be saved"
     *  toast, and re-picking a folder was the unstated cure. Probing
     *  the root document is the only way to tell a live tree from a
     *  dead one before it is offered as chosen. */
    private fun outputTreeRootGone(tree: Uri): Boolean {
        val rootUri = try {
            DocumentsContract.buildDocumentUriUsingTree(
                tree, DocumentsContract.getTreeDocumentId(tree)
            )
        } catch (_: Exception) {
            return true
        }
        return try {
            contentResolver.query(
                rootUri,
                arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID),
                null, null, null
            )?.use { it.moveToFirst() } != true
        } catch (_: Exception) {
            true
        }
    }

    /** Drop a dead last-used tree everywhere it is remembered, and
     *  say at the label why the folder must be picked again (see
     *  outputTreeRootGone for the failure this prevents). */
    private fun clearStaleOutputTree() {
        outputTree = null
        prefs.edit().remove("output_tree").apply()
        outputLabel.text = "Last-used folder is gone — choose a folder"
    }

    private fun restoreOutputTree() {
        val saved = prefs.getString("output_tree", null) ?: return
        val uri = Uri.parse(saved)
        // Only reuse it while the persisted grant is still ours.
        val stillGranted = contentResolver.persistedUriPermissions.any {
            it.uri == uri && it.isWritePermission
        }
        if (!stillGranted) return
        // The grant check alone is not enough: the grant survives the
        // folder itself being deleted, and a restored dead tree makes
        // every save fail with no hint why (Dec 8, 2026 — see
        // outputTreeRootGone). Restore only a tree whose root still
        // answers; clear the stale one so the user re-picks instead.
        if (outputTreeRootGone(uri)) {
            clearStaleOutputTree()
            return
        }
        outputTree = uri
        outputLabel.text = "Chosen (last used)"
    }

    /** Copy picked documents into the app cache so the engine can read
     *  them as plain files; then refresh the selection UI. */
    private fun stagePickedFiles(uris: List<Uri>) {
        val staged = mutableListOf<SelectionItem>()
        val stageDir = File(cacheDir, "staging").apply { mkdirs() }
        for ((i, uri) in uris.withIndex()) {
          try {
            val (name, _) = SafIO.queryMeta(contentResolver, uri) // 0308: provider size never trusted
            // nanoTime prefix: two picks can share a display name (the
            // same file picked twice, or same-named files from
            // different folders) and must never overwrite each other's
            // staged copy — the engine reads exactly this path later.
            val target = File(stageDir, FileGuards.stagingName(i, name)) // 0396
            // 0308-0001: cap at limit+1 and size from bytes actually
            // copied -- a lying/growing provider can neither fill
            // the cache nor smuggle an over-limit file to the engine.
            val copied = contentResolver.openInputStream(uri)?.use { input ->
                FileGuards.copyCapped(input, target, HUNDRED_MB + 1)
            } ?: continue
            staged.add(SelectionItem(name, copied, target))
          } catch (_: Exception) {
            // Unreadable pick: skipped, and the count check below
            // lets the user notice a missing file.
          }
        }
        // 0396-0001: the claimed count check now exists.
        val failed = uris.size - staged.size
        handler.post {
            addToSelection(staged)
            if (failed > 0) Toast.makeText(this,
                "$failed of ${uris.size} picked file(s) could not be read and were not added.",
                Toast.LENGTH_LONG).show()
        }
    }

    private fun stagePickedFolder(tree: Uri) {
        val entries = try {
            SafIO.listTreeFiles(this, tree)
        } catch (e: Exception) {
            // 0331-0001: a too-deep/huge/looping tree refuses by name
            // instead of crashing the staging thread or truncating.
            handler.post { Toast.makeText(this, "Folder not added: ${e.message}", Toast.LENGTH_LONG).show() }
            return
        }
        val staged = mutableListOf<SelectionItem>()
        val stageDir = File(cacheDir, "staging").apply { mkdirs() }
        for ((i, entry) in entries.withIndex()) {
            // Same nanoTime-prefix rule as stagePickedFiles: tree
            // entries from different subfolders routinely share a
            // display name and must not collide in staging.
            val target = File(stageDir, FileGuards.stagingName(i, entry.name)) // 0396
            try {
                val copied = contentResolver.openInputStream(entry.docUri)?.use { input ->
                    FileGuards.copyCapped(input, target, HUNDRED_MB + 1) // 0308
                } ?: continue
                staged.add(SelectionItem(entry.name, copied, target, entry.relativePath))
            } catch (_: Exception) {
            }
        }
        val failed = entries.size - staged.size
        handler.post {
            addToSelection(staged)
            if (failed > 0) Toast.makeText(this,
                "$failed of ${entries.size} folder file(s) could not be read and were not added.",
                Toast.LENGTH_LONG).show()
        }
    }

    private fun addToSelection(items: List<SelectionItem>) {
        selection.addAll(items)
        renderSelection()
        // 10 MB warn + confirm (plan section 3): name the big files and
        // let the user back out before anything runs.
        val big = items.filter { it.sizeBytes in (TEN_MB + 1)..HUNDRED_MB }
        val huge = items.filter { it.sizeBytes > HUNDRED_MB }
        if (big.isNotEmpty() || huge.isNotEmpty()) {
            val msg = StringBuilder()
            if (big.isNotEmpty()) {
                msg.append("Large files (over 10 MB) — these can take a while:\n")
                for (f in big) msg.append("• ${f.displayName} — ${humanSize(f.sizeBytes)}\n")
            }
            if (huge.isNotEmpty()) {
                msg.append("\nOver the 100 MB limit — these will be skipped:\n")
                for (f in huge) msg.append("• ${f.displayName} — ${humanSize(f.sizeBytes)}\n")
            }
            AlertDialog.Builder(this)
                .setTitle("Large files selected")
                .setMessage(msg.toString())
                .setPositiveButton("Keep them") { _, _ -> }
                .setNegativeButton("Remove them") { _, _ ->
                    // 0394-0001: "them" is the big+huge files the
                    // dialog names, not every file in this pick.
                    val drop = (big + huge).toSet()
                    selection.removeAll(drop)
                    drop.forEach { discardStaged(it) }
                    renderSelection()
                }
                .show()
        }
    }

    private fun renderSelection() {
        selectionList.removeAllViews()
        if (selection.isEmpty()) {
            selectionList.addView(TextView(this).apply {
                text = "No files selected yet."
                textSize = 13f
            })
        }
        for ((idx, item) in selection.withIndex()) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            row.addView(TextView(this).apply {
                text = "${item.displayName} — ${humanSize(item.sizeBytes)}" +
                    if (item.sizeBytes > HUNDRED_MB) " (over 100 MB limit)" else ""
                textSize = 13f
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            })
            row.addView(Button(this).apply {
                text = "Remove"
                setOnClickListener {
                    discardStaged(selection.removeAt(idx)) // 0308 cache cleanup
                    renderSelection()
                }
            })
            selectionList.addView(row)
        }
        updateEstimate()
    }

    /** Token estimate line: exact Kotlin-counter counts when the counter
     *  passed its parity gate; otherwise a plain note. Estimates never
     *  gate anything (plan section 5). */
    private fun updateEstimate() {
        // Begin FIRST, before every early return (0310-0001): this
        // retires any in-flight counter thread, so clearing the
        // selection or losing the counter can never be painted over
        // by a slow thread counting files that are no longer picked.
        // The snapshot is copied here on the UI thread, which owns
        // selection; the worker below never sees the live list, so a
        // Remove tap mid-count cannot ConcurrentModification-kill it.
        val run = estimateGuard.begin(selection)
        val items = run.snapshot
        if (items.isEmpty()) {
            estimateLine.text = ""
            return
        }
        // Totals come from the snapshot, never re-read from selection:
        // one run must describe one moment, not a new file count
        // paired with old token totals.
        val totalBytes = items.sumOf { it.sizeBytes }
        if (!Ports.counterReady) {
            estimateLine.text = "${items.size} file(s), ${humanSize(totalBytes)} total. " +
                "Token counts are measured during compression."
            return
        }
        // 0363: paint THIS snapshot now; old numbers must not stand
        // for a new selection while counting (or forever on a death).
        estimateLine.text = "${items.size} file(s), ${humanSize(totalBytes)} total · counting…"
        estimateExecutor.execute {
            var tokens = 0L
            var counted = 0
            for (item in items) {
                // A newer selection already retired this run: stop
                // paying to count files nobody will see a number for.
                if (!estimateGuard.isCurrent(run)) return@execute
                if (item.sizeBytes > TEN_MB || item.stagedFile.length() > TEN_MB) continue // 0364: actual length too
                try {
                    // Strict BOM-only admission (InputDecode, Dec 19):
                    // readText(UTF_8) replaced malformed bytes, so UTF-16
                    // and binary got nonsense counts (0310-0001). Refused
                    // files are simply not counted, and the line below
                    // says how many were. BOM counted, as the engine does.
                    val raw = item.stagedFile.readBytes()
                    val hadBom = InputDecode.hadBom(raw) // 0362 exact signature
                    tokens += Ports.countTokens((if (hadBom) "\uFEFF" else "") + InputDecode.decode(raw))
                    counted++
                } catch (_: Throwable) { // 0363: an Error must not strand the line
                    // Non-text file: no estimate for it; results will
                    // carry the engine's measured verdict.
                }
            }
            // Cheap pre-post check, then the check that actually
            // closes the race INSIDE the runnable: post() only queues,
            // so a newer selection can render between queueing and
            // running. In-runnable we are back on the UI thread that
            // mints generations, so isCurrent there is decisive --
            // only the newest selection ever paints (0310-0001).
            if (!estimateGuard.isCurrent(run)) return@execute
            handler.post {
                if (estimateGuard.isCurrent(run)) {
                    estimateLine.text = "${items.size} file(s), ${humanSize(totalBytes)} total" +
                        // Partial is labelled, never presented as the total:
                        // >10MB, binary and invalid files are not in the number.
                        if (counted > 0) " · ≈ ${"%,d".format(tokens)} tokens (estimate, $counted of ${items.size} counted)" else ""
                }
            }
        }
    }

    override fun onDestroy() {
        // 0364: retire the guard + executor so no thread retains a
        // dead Activity or paints a detached line.
        estimateGuard.begin(emptyList<SelectionItem>())
        estimateExecutor.shutdownNow()
        super.onDestroy()
    }

    // ------------------------------------------------------------ batch

    private fun selectedMode(): String {
        for (i in 0 until modeGroup.childCount) {
            val rb = modeGroup.getChildAt(i) as RadioButton
            if (rb.isChecked) return rb.tag as String
        }
        return "pipeline"
    }

    /** The unified COMPRESS entry point (Dec 6, 2026, v1.5): runs the
     *  typed text when the box is non-blank AND the file/folder
     *  selection when it is non-empty — both when both are present —
     *  and ONLY compresses: nothing is written to the output folder
     *  here (no folder is even required), results are held for the
     *  unified action row. A fresh run retires the previous result set
     *  up front, so the action row can never act on stale outputs. */
    private fun startCompression() {
        val text = textInput.text.toString()
        val hasText = text.isNotBlank()
        val hasFiles = selection.isNotEmpty()
        if (!hasText && !hasFiles) {
            Toast.makeText(
                this, "Type or paste text, or pick at least one file first.",
                Toast.LENGTH_SHORT
            ).show()
            return
        }
        textResultPanel.visibility = View.GONE
        resultsPanel.visibility = View.GONE
        actionPanel.visibility = View.GONE
        lastTextResult = null
        lastTextFileResult = null
        lastBatchSummary = null
        pendingRunParts = (if (hasText) 1 else 0) + (if (hasFiles) 1 else 0)
        compressButton.isEnabled = false
        if (hasText && text.toByteArray(Charsets.UTF_8).size > HUNDRED_MB) {
            Toast.makeText(this, "Typed text is over the 100 MB limit.", Toast.LENGTH_LONG).show()
            compressButton.isEnabled = true; pendingRunParts = 0; return // 0334
        }
        // 0333-0001: ask once, at the moment a batch needs it; refusal
        // just means in-app Stop only, never a blocked batch.
        if (hasFiles && Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) !=
                android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 104)
        }
        if (hasFiles) startFileBatch()
        if (hasText) runTextPart(text)
    }

    /** Start the file/folder half of a COMPRESS run. No output folder
     *  is required anymore (v1.5): the service only compresses and
     *  holds the outputs; the folder matters when a save button is
     *  tapped. The tree is still handed over for the one write the
     *  service performs — the opt-in debug log. */
    private fun startFileBatch() {
        val request = BatchRequest(
            items = selection.toList(),
            mode = selectedMode(),
            outputTree = outputTree,
            preserveStructure = preserveCheck.isChecked,
            debugLog = prefs.getBoolean("debug_log", false)
        )
        progressPanel.visibility = View.VISIBLE
        BatchService.start(this, request)
        pollProgress()
    }

    /** One part of a COMPRESS run finished (text or batch). When the
     *  last part lands, COMPRESS re-enables and the unified action row
     *  appears if the run produced a current result — a text result,
     *  or any batch results (even an all-NO-GAIN batch: its summary is
     *  copyable, and the save buttons will say plainly there is
     *  nothing to save). */
    private fun onRunPartFinished() {
        pendingRunParts--
        if (pendingRunParts > 0) return
        compressButton.isEnabled = Engine.get(this).selftestOk()
        if (lastTextResult != null || BatchState.snapshotResults().isNotEmpty()) {
            actionPanel.visibility = View.VISIBLE
        }
    }

    // Polling is the link to the batch, by design: BatchService is
    // started, not bound (its onBind returns null), and publishes
    // progress only through the shared BatchState singleton — so this
    // activity samples that state on the main-thread handler. The
    // runnable re-posts itself ONLY while the batch is running; the
    // first sample that sees it finished shows the results and lets
    // the loop die, so no polling survives the batch it watches.
    private fun pollProgress() {
        handler.postDelayed(object : Runnable {
            override fun run() {
                val total = BatchState.total
                val done = BatchState.done
                progressBar.max = if (total > 0) total else 1
                progressBar.progress = done
                progressLabel.text = when {
                    BatchState.fatalError != null -> "Failed: ${BatchState.fatalError}"
                    BatchState.running ->
                        "Working on ${BatchState.currentName} — $done of $total done"
                    else -> "Finished — $done of $total files processed"
                }
                if (BatchState.running) {
                    handler.postDelayed(this, 500)
                } else {
                    progressPanel.visibility = View.GONE
                    showResults()
                    onRunPartFinished()
                }
            }
        }, 300)
    }

    private fun showResults() {
        val results = BatchState.snapshotResults()
        resultsPanel.visibility = View.VISIBLE
        resultsList.removeAllViews()
        val fatal = BatchState.fatalError
        if (fatal != null) {
            resultsTotals.text = "The batch stopped early: $fatal"
            lastBatchSummary = resultsTotals.text.toString()
            return
        }
        val ok = results.filter { it.status == "OK" }
        val inTok = ok.sumOf { it.inTokens }
        val outTok = ok.sumOf { it.outTokens }
        val savedPct = if (inTok > 0) 100.0 * (1.0 - outTok.toDouble() / inTok) else 0.0
        resultsTotals.text = "Files: ${results.size} · Compressed: ${ok.size} · " +
            "No gain: ${results.count { it.status == "NO-GAIN" }} · " +
            "Failed: ${results.count { it.status.startsWith("FAILED") || it.status == "ERROR" }}\n" +
            "Tokens: ${"%,d".format(inTok)} → ${"%,d".format(outTok)} " +
            "(${String.format(Locale.US, "%.1f", savedPct)}% saved on compressed files)"
        // The same text the panel displays, kept as one block: it is
        // what Copy/Share act on for a batch result (v1.5).
        val summary = StringBuilder(resultsTotals.text.toString())
        for (r in results) {
            val line = StringBuilder()
            line.append(r.name).append(" — ").append(statusLabel(r.status))
            if (r.status == "OK") {
                line.append("\n  ${humanSize(r.inBytes)} → ${humanSize(r.outBytes)} · ")
                    .append("${"%,d".format(r.inTokens)} → ${"%,d".format(r.outTokens)} tokens")
                val proofs = mutableListOf<String>()
                if (r.headroomVerified) proofs.add("Headroom recovery verified")
                if (r.toonVerified) proofs.add("TOON round-trip verified" +
                    (r.toonVerifyHow?.let { " ($it)" } ?: ""))
                if (proofs.isNotEmpty()) line.append("\n  ✓ ").append(proofs.joinToString(" · "))
                // Honest save state (v1.5): COMPRESS held the output
                // instead of writing it, so until a SAVE RESULT tap
                // lands, the line names the automatic name it WILL be
                // saved under — never "Saved as" before its time.
                when {
                    r.outputName != null -> line.append("\n  Saved as: ").append(r.outputName)
                    r.autoName != null -> line.append("\n  Not saved yet — will save as: ").append(r.autoName)
                }
            } else if (r.reason.isNotEmpty()) {
                line.append("\n  ").append(r.reason)
            }
            summary.append("\n").append(line.toString())
            resultsList.addView(TextView(this).apply {
                text = line.toString()
                textSize = 13f
                setPadding(0, dp(6), 0, dp(6))
            })
        }
        lastBatchSummary = summary.toString()
    }

    private fun statusLabel(status: String): String = when (status) {
        "OK" -> "compressed"
        "NO-GAIN" -> "no gain — skipped (no output written)"
        "FAILED-VERIFY-HEADROOM" -> "FAILED — Headroom output could not be recovery-verified"
        "FAILED-VERIFY-TOON" -> "FAILED — TOON output failed its round-trip check"
        // FIX-066 (v1.21): unreachable while minified JSON stays
        // opt-in and unsent, labelled anyway so a future switch can
        // never surface a raw status code as if it were a verdict.
        "FAILED-VERIFY-MINIFIED" -> "FAILED — minified JSON failed its final-bytes check"
        "SKIPPED-TOO-LARGE" -> "skipped — over 100 MB"
        "CANCELLED" -> "not run — batch stopped"
        else -> status
    }

    // ------------------------------------------------------- text input

    /** Outcome of one typed-text run: the engine's verbatim result plus
     *  the result text (compressed output, or the original on NO-GAIN),
     *  null when the run failed and there is nothing honest to show. */
    private data class TextOutcome(
        val result: FileResult,
        val outputText: String?
    )

    /** The typed-text half of a COMPRESS run (started by
     *  startCompression — the "Compress text" button is gone in v1.5).
     *  The mode is read NOW, on the UI thread, so what runs is the
     *  mode selected at click time even if the user flips the radio
     *  group while the engine works. */
    private fun runTextPart(text: String) {
        // Same self-check gate as the file flow (COMPRESS is only
        // enabled once it passes, but a click can race the warmup —
        // refuse plainly rather than queue work on an unproven engine,
        // and still count the part as finished so the run can settle).
        val engine = Engine.get(this)
        if (!engine.selftestOk()) {
            Toast.makeText(this, "Engine is not ready yet.", Toast.LENGTH_SHORT).show()
            onRunPartFinished()
            return
        }
        val mode = selectedMode()
        Thread {
            val outcome = runTextCompression(text, mode)
            handler.post {
                renderTextResult(outcome, mode)
                onRunPartFinished()
            }
        }.apply { name = "text-compress" }.start()
    }

    /** Run typed text through the engine exactly like a picked file:
     *  stage it to a cache file, one engine job, read the output file
     *  back. The engine only speaks in file paths (that is what keeps
     *  typed text on the identical, fixture-proven pipeline instead of
     *  a second, divergent code path). Runs on a background thread. */
    private fun runTextCompression(text: String, mode: String): TextOutcome {
        val engine = Engine.get(this)
        val workDir = File(cacheDir, "text-input").apply { mkdirs() }
        // 0312: unique per run -- the test hook and the user's typed
        // run shared fixed names and could swap results.
        val input = File.createTempFile("input-", ".txt", workDir)
        val output = File(workDir, "output-${System.nanoTime()}.tmp")
        input.writeText(text, Charsets.UTF_8)
        val resultJson = engine.runJob(
            JSONObject()
                .put("input_path", input.absolutePath)
                .put("output_path", output.absolutePath)
                .put("mode", mode)
        )
        val result = FileResult.fromEngineJson("Typed text", resultJson)
        val outputText = when (result.status) {
            // The engine wrote + verified the output file; show it.
            "OK" -> try { output.readText(Charsets.UTF_8) } catch (_: Exception) { null }
            // NO-GAIN: the engine wrote nothing (same rule as files).
            // The honest "result" is the original text itself, and the
            // stats line says plainly that there was no gain — copying
            // it can never silently pass off uncompressed text as a win.
            "NO-GAIN" -> text
            else -> null
        }
        // 0308-0001: typed text is the user's words; the cache copy
        // does not outlive the run that needed it.
        try { input.delete(); output.delete() } catch (_: Exception) { }
        return TextOutcome(result, outputText)
    }

    private fun renderTextResult(outcome: TextOutcome, mode: String) {
        val r = outcome.result
        lastTextResult = outcome.outputText
        lastTextFileResult = r
        // Save-name mirrors BatchService's suffix chain so a saved text
        // result is named exactly like the same content saved from a
        // file; a NO-GAIN save keeps the plain .txt name because no
        // compression stage produced it.
        lastTextSaveName = when {
            r.status != "OK" -> "pasted-text.txt"
            // Same FIX-066 guard as BatchService: bytes that are JSON
            // are named .json, whatever mode was requested.
            r.outputForm == "minified-json" -> "pasted-text.minified.json"
            mode == "headroom" -> "pasted-text.headroom.json"
            mode == "toon" -> "pasted-text.toon"
            r.toonVerified -> "pasted-text.compressed.toon"
            else -> "pasted-text.headroom.json"
        }
        val line = StringBuilder()
        line.append("Typed text — ").append(statusLabel(r.status))
        if (r.status == "OK") {
            line.append("\n  ${humanSize(r.inBytes)} → ${humanSize(r.outBytes)} · ")
                .append("${"%,d".format(r.inTokens)} → ${"%,d".format(r.outTokens)} tokens")
            val proofs = mutableListOf<String>()
            if (r.headroomVerified) proofs.add("Headroom recovery verified")
            if (r.toonVerified) proofs.add("TOON round-trip verified" +
                (r.toonVerifyHow?.let { " ($it)" } ?: ""))
            if (proofs.isNotEmpty()) line.append("\n  ✓ ").append(proofs.joinToString(" · "))
        } else if (r.status == "NO-GAIN") {
            // Sizes/tokens still shown: "no gain" is a measured verdict,
            // not a guess, and the author should see the numbers behind it.
            line.append("\n  ${humanSize(r.inBytes)} · ")
                .append("${"%,d".format(r.inTokens)} tokens — the compressed form was not smaller, ")
                .append("so the text below is your original, unchanged.")
            if (r.reason.isNotEmpty()) line.append("\n  ").append(r.reason)
        } else if (r.reason.isNotEmpty()) {
            line.append("\n  ").append(r.reason)
        }
        textResultStats.text = line.toString()
        textOutput.text = outcome.outputText ?: "(no output — the run did not produce a result)"
        textResultPanel.visibility = View.VISIBLE
    }

    /** What Copy/Share act on (v1.5): the text result when one exists
     *  (the compressed output, or the original on NO-GAIN — its stats
     *  line states the verdict); otherwise the batch results summary,
     *  the totals + per-file lines exactly as displayed. A text result
     *  wins over a batch summary because it is actual content, while a
     *  batch's outputs are files — its honest textual form is the
     *  summary. (Before v1.5, copy/share existed only for text.) */
    private fun currentCopyShareText(): String? = lastTextResult ?: lastBatchSummary

    // 0334-0001: Binder (~1 MB transaction) -- a multi-MB result
    // crashed Copy/Share instead of saying save to file.
    private fun tooLargeToSend(text: String): Boolean {
        if (text.length <= 200_000) return false
        Toast.makeText(this, "Result is too large to copy/share — save it to a file instead.",
            Toast.LENGTH_LONG).show()
        return true
    }

    private fun copyResult() {
        val text = currentCopyShareText() ?: run {
            Toast.makeText(this, "No result to copy yet.", Toast.LENGTH_SHORT).show()
            return
        }
        if (tooLargeToSend(text)) return
        val cm = getSystemService(CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("Compressed result", text))
        Toast.makeText(this, "Result copied.", Toast.LENGTH_SHORT).show()
    }

    private fun shareResult() {
        val text = currentCopyShareText() ?: run {
            Toast.makeText(this, "No result to share yet.", Toast.LENGTH_SHORT).show()
            return
        }
        if (tooLargeToSend(text)) return
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, text)
        }
        startActivity(Intent.createChooser(intent, "Share compressed result"))
    }

    /** The four SAVE RESULT buttons land here — the ONLY path that
     *  writes compressed output into the chosen folder. (The buttons
     *  were born in v1.5, Dec 6, 2026, under the "Save report" label;
     *  v1.10 renamed them to Save result when the Save report name
     *  went back to the metadata report — saveReport below.) One tap
     *  saves the whole current result set: the text
     *  result (when one exists) plus every held batch output, each
     *  under the name OutputNaming.saveName resolves for this button's
     *  format from the custom-name field AS IT STANDS NOW (read at tap
     *  time, like the collision policy) — editing the field after
     *  compressing renames the pending save. Content is the engine's
     *  output verbatim for every button; only the name differs.
     *  Batch outputs keep their preserve-structure placement (the
     *  setting captured when the batch ran). The collision policy is
     *  the section-3 spinner's, enforced inside SafIO.writeOutput for
     *  every file, so a multi-output save under one custom name is
     *  separated by Auto-rename exactly like same-named inputs. When
     *  no folder is chosen the user is told where to pick one instead
     *  of the save silently landing somewhere they did not choose. */
    private fun saveCompressed(format: String) {
        val outputs = mutableListOf<HeldSave>()
        lastTextResult?.let { text ->
            // The text result's automatic base is its save name minus
            // the suffix chain (the name's first dot starts it:
            // "pasted-text.headroom.json" -> "pasted-text").
            val dot = lastTextSaveName.indexOf('.')
            val base = if (dot >= 0) lastTextSaveName.substring(0, dot) else lastTextSaveName
            outputs.add(HeldSave(text, null, base, lastTextSaveName, "", null))
        }
        for (r in BatchState.snapshotResults()) {
            val held = r.heldPath ?: continue
            val full = r.autoName ?: continue
            if (r.status != "OK") continue
            // The batch automatic base is the input's display name
            // minus its last extension — the same base BatchService
            // built the automatic name from.
            val base = OutputNaming.automaticBase(r.name) // 0289
            outputs.add(HeldSave(null, File(held), base, full, r.relativePath, held))
        }
        if (outputs.isEmpty()) {
            Toast.makeText(this, "No compressed result to save yet.", Toast.LENGTH_SHORT).show()
            return
        }
        val out = outputTree ?: run {
            Toast.makeText(
                this, "Choose an output folder first (section 3).", Toast.LENGTH_LONG
            ).show()
            return
        }
        val collision = when (collisionSpinner.selectedItem as String) {
            "Skip" -> "skip"
            "Overwrite" -> "overwrite"
            else -> "rename"
        }
        val custom = OutputNaming.sanitizeCustomName(customNameInput.text.toString())
        val preserve = BatchState.preserveStructure
        if (!beginSave()) return // 0395
        // 0287-0001: names resolved for the WHOLE save at once, so
        // no two outputs in one directory can share a name.
        val names = FileGuards.uniqueSaveNames(custom, format, outputs.map {
            Triple(it.autoBase, it.autoFull,
                if (preserve) it.relativePath else "")
        })
        Thread {
          try {
            val savedNames = mutableListOf<String>()
            var skipped = 0; var failed = 0; var firstError: String? = null
            for ((o, name) in outputs.zip(names)) {
                var errored = false
                val written = try {
                    val dirId = if (preserve && o.relativePath.isNotEmpty())
                        SafIO.ensureDir(this, out, o.relativePath)
                    else
                        DocumentsContract.getTreeDocumentId(out)
                    // 0395: unique temp, never a shared save-tmp.
                    val src = o.file ?: File.createTempFile("save-", ".txt", cacheDir).apply {
                        writeText(o.text ?: "")
                    }
                    SafIO.writeOutput(this, out, dirId, name, src, collision)
                } catch (e: Exception) {
                    // 0289: a provider error is not "name taken".
                    errored = true; failed++; if (firstError == null) firstError = e.message
                    null
                }
                if (written != null) {
                    savedNames.add(written)
                    // Flip the batch line to "Saved as:" right away.
                    o.heldPath?.let { BatchState.markSaved(it, written) }
                } else if (!errored && collision == "skip") {
                    skipped++ // writeOutput null = skip; errors counted above
                }
            }
            // Same stale-tree trap as saveReport: when nothing at all
            // could be written, check whether the output folder itself
            // is gone before blaming name collisions — a dead tree
            // fails every write the same way, and "every name was
            // taken" would send the user chasing the wrong cause
            // (see outputTreeRootGone; the author, Dec 8, 2026).
            val treeGone = savedNames.isEmpty() && outputTreeRootGone(out)
            handler.post {
                if (treeGone) clearStaleOutputTree()
                val msg = when {
                    treeGone -> "Nothing was saved — the output folder no longer exists. Choose the output folder again."
                    savedNames.size == 1 && skipped == 0 -> "Saved as ${savedNames[0]}"
                    savedNames.isNotEmpty() -> "Saved ${savedNames.size} file(s)" +
                        (if (skipped > 0) " — $skipped skipped (name taken, rule is Skip)" else "") +
                        (if (failed > 0) " — $failed failed: $firstError" else "")
                    failed > 0 -> "Nothing was saved — $failed save(s) failed: $firstError"
                    else -> "Nothing was saved — every name was taken and the rule is Skip."
                }
                Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                // Re-render so saved batch lines flip to "Saved as:".
                if (resultsPanel.visibility == View.VISIBLE &&
                    BatchState.snapshotResults().isNotEmpty()) showResults()
            }
          } finally { saveInFlight.set(false) } // 0395: released even on throw
        }.start()
    }

    /** The SAVE REPORT buttons land here (restored Dec 7, 2026,
     *  v1.10, the author's spec) — the pre-v1.5 saveReport, brought back:
     *  it writes the ReportBuilder METADATA report about the current
     *  result set into the chosen folder, under the fixed timestamped
     *  name the pre-v1.5 app used. It never writes compressed output —
     *  that is the Save result buttons' job (saveCompressed above);
     *  keeping the two apart is the point of the v1.10 split. The
     *  JSON/CSV behavior follows the pre-v1.5 implementation exactly
     *  (the "compressor-report-<yyyyMMdd-HHmmss>" name pattern,
     *  SafIO.writeTextAtRoot with the "rename" collision rule, the
     *  same toasts). TXT is new in v1.10 (the pre-v1.5 app had no
     *  TXT report button): it writes the JSON report's content under
     *  a .txt name, per the author's decision — see the branch below.
     *  One widening, per the v1.10 spec: the pre-v1.5
     *  report read BatchState only, because a file batch was the only
     *  result its panel served; the unified grid also serves the
     *  typed-text result, so a current text result is included as a
     *  single entry (its FileResult is kept in lastTextFileResult at
     *  render time for exactly this) — a report about a text-only run
     *  must not come out empty. */
    private fun saveReport(format: String) {
        val out = outputTree ?: run {
            Toast.makeText(this, "No output folder chosen.", Toast.LENGTH_SHORT).show()
            return
        }
        val results = mutableListOf<FileResult>()
        lastTextFileResult?.let { results.add(it) }
        results.addAll(BatchState.snapshotResults())
        if (!beginSave()) return // 0395: reports share the save gate
        Thread {
          try {
            val stamp = java.text.SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US)
                .format(java.util.Date())
            val text: String
            val name: String
            if (format == "json") {
                val version = try {
                    packageManager.getPackageInfo(packageName, 0).versionName ?: "?"
                } catch (_: Exception) { "?" }
                text = ReportBuilder.toJson(version, BatchState.engineInfo, results)
                name = "compressor-report-$stamp.json"
            } else if (format == "csv") {
                text = ReportBuilder.toCsv(results)
                name = "compressor-report-$stamp.csv"
            } else {
                // TXT: the author's decision (Dec 7, 2026) — the TXT
                // report carries the JSON report's content under a
                // .txt file name, deliberately identical to what
                // the JSON button writes. (The pre-v1.5 app had
                // only JSON and CSV report buttons; ReportBuilder
                // has no separate TXT form, and none was invented.)
                // The button exists so the report can be opened as
                // plain text anywhere — any text editor or viewer
                // shows it directly, no JSON tooling needed — while
                // the app keeps a single canonical report format to
                // maintain and to compare across runs.
                val version = try {
                    packageManager.getPackageInfo(packageName, 0).versionName ?: "?"
                } catch (_: Exception) { "?" }
                text = ReportBuilder.toJson(version, BatchState.engineInfo, results)
                name = "compressor-report-$stamp.txt"
            }
            val written = try {
                SafIO.writeTextAtRoot(this, out, name, text, "rename")
            } catch (_: Exception) {
                null
            }
            // A failed write into the last-used tree usually means the
            // folder behind it is gone (deleted since it was picked —
            // the grant outlives it; see outputTreeRootGone). Say so
            // and clear the stale tree instead of leaving a bare
            // "could not be saved" the user cannot act on (the author,
            // Dec 8, 2026: re-picking the folder was the cure, and
            // nothing in the app pointed at it).
            val stale = written == null && outputTreeRootGone(out)
            handler.post {
                if (written != null) {
                    Toast.makeText(this, "Report saved as $written", Toast.LENGTH_LONG).show()
                } else if (stale) {
                    clearStaleOutputTree()
                    Toast.makeText(
                        this,
                        "Report could not be saved — the output folder no longer exists. Choose the output folder again.",
                        Toast.LENGTH_LONG
                    ).show()
                } else {
                    Toast.makeText(this, "Report could not be saved.", Toast.LENGTH_LONG).show()
                }
            }
          } finally { saveInFlight.set(false) }
        }.start()
    }

    private fun showPortStatus() {
        val text = buildString {
            append("Compression runs on the embedded engine (the same code that passed the desktop parity fixtures).\n\n")
            append("Kotlin helpers, each admitted only by its parity gate:\n")
            append("• TOON encoder: ").append(Ports.toonStatus).append('\n')
            append("• Token counter: ").append(Ports.counterStatus).append('\n')
            append("\nA helper that has not passed its gate is not used for your files — the embedded engine does that work instead. ")
            append("Token counts in results always come from the engine's measured encoder, never from an estimate.")
        }
        AlertDialog.Builder(this)
            .setTitle("Compression engine details")
            .setMessage(text)
            .setPositiveButton("OK") { _, _ -> }
            .show()
    }

    // ------------------------------------------------------- test hooks

    /** Text-path smoke hook (Dec 5, 2026): runs two built-in samples
     *  through runTextCompression — the exact function the "Compress
     *  text" button calls — and writes a machine-readable result next
     *  to the fixture hook's, so an emulator run can verify the typed-
     *  text path end to end (engine job, verdict, output text) without
     *  synthesized keystrokes. Sample 1 is a repetitive JSON array,
     *  the shape TOON compresses hard; sample 2 is one short plain
     *  sentence, the classic NO-GAIN shape. The report records what
     *  the engine actually returned for each — no expected verdict is
     *  baked in, so a changed engine cannot pass by construction. */
    private fun runTextTestHook() {
        Thread {
            val outDir = getExternalFilesDir(null) ?: filesDir
            val report = JSONObject()
            try {
                val engine = Engine.get(this)
                val st = engine.startWorker()
                report.put("selftest_status", st.optString("status"))
                report.put("selftest_ok", engine.selftestOk())
                val row = "{\"name\":\"alpha\",\"value\":123,\"ok\":true}"
                val compressible = (1..30).joinToString(",", "[", "]") { row }
                val samples = listOf(
                    "json_array" to compressible,
                    "plain_sentence" to "Hello world."
                )
                val arr = JSONArray()
                for ((name, sample) in samples) {
                    val outcome = runTextCompression(sample, "pipeline")
                    val r = outcome.result
                    val entry = JSONObject()
                    entry.put("name", name)
                    entry.put("status", r.status)
                    entry.put("reason", r.reason)
                    entry.put("in_bytes", r.inBytes)
                    entry.put("out_bytes", r.outBytes)
                    entry.put("in_tokens", r.inTokens)
                    entry.put("out_tokens", r.outTokens)
                    entry.put("headroom_verified", r.headroomVerified)
                    entry.put("toon_verified", r.toonVerified)
                    entry.put("output_text", outcome.outputText ?: JSONObject.NULL)
                    arr.put(entry)
                }
                report.put("samples", arr)
            } catch (e: Exception) {
                report.put("error", "${e.javaClass.simpleName}: ${e.message}")
            }
            File(outDir, "text_test_result.json").writeText(report.toString(2))
        }.apply { name = "text-test-hook" }.start()
    }

    /** Emulator-sweep hook: runs the bundled fixtures through the engine
     *  and writes a machine-readable result where the sweep script can
     *  read it (the app's external files dir). Same fixtures and same
     *  comparison as the Device A probe gate. */
    private fun runFixtureTestHook() {
        Thread {
            val outDir = getExternalFilesDir(null) ?: filesDir
            val report = JSONObject()
            try {
                val engine = Engine.get(this)
                val st = engine.startWorker()
                report.put("selftest_status", st.optString("status"))
                report.put("selftest_ok", engine.selftestOk())
                report.put("versions", engine.versionsLine())
                val fixturesDir = File(filesDir, "code/fixtures")
                val workDir = File(cacheDir, "fixture-test").apply { mkdirs() }
                val arr = JSONArray()
                val names = listOf("logs.json", "nested.json", "prose.txt", "records.json", "rows.jsonl")
                for (name in names) {
                    val input = File(fixturesDir, name)
                    val output = File(workDir, "$name.out")
                    val r = engine.runJob(
                        JSONObject()
                            .put("input_path", input.absolutePath)
                            .put("output_path", output.absolutePath)
                            .put("mode", "pipeline"),
                        timeoutSec = 300
                    )
                    val entry = JSONObject()
                    entry.put("name", name)
                    entry.put("status", r.optString("status"))
                    entry.put("reason", r.optString("reason"))
                    // FIX-054 (v1.21): out_sha256 is an explicit JSON
                    // null when nothing was written, and optString
                    // would report that as the string "null" -- a
                    // sweep comparing hashes must see a real null.
                    // input_format/output_form ride along so the
                    // rows.jsonl fixture proves JSONL admission and
                    // the written form, not just a status word.
                    entry.put("out_sha256",
                        if (r.isNull("out_sha256")) JSONObject.NULL else r.optString("out_sha256"))
                    entry.put("input_format",
                        if (r.isNull("input_format")) JSONObject.NULL else r.optString("input_format"))
                    // v1.22: same null-safe rule for the encoding the
                    // engine actually read (see FileResult).
                    entry.put("input_encoding",
                        if (r.isNull("input_encoding")) JSONObject.NULL else r.optString("input_encoding"))
                    entry.put("output_form",
                        if (r.isNull("output_form")) JSONObject.NULL else r.optString("output_form"))
                    entry.put("out_bytes", r.optLong("out_bytes"))
                    entry.put("out_tokens", r.optInt("out_tokens"))
                    arr.put(entry)
                }
                report.put("fixtures", arr)
                // v1.22 generated file jobs (test hook only): quoted
                // keys and UTF-16 cannot be proven by the bundled
                // fixtures or the text parity gate -- UTF-16 is a
                // file-bytes layer, and no fixture carries a quoted
                // key -- so the hook writes both inputs itself and
                // runs them through the SAME embedded-engine file job
                // a picked file takes (mode "toon", so the verdict is
                // about TOON, not whichever form pipeline preferred).
                // Nothing expected is baked in: status, encoding and
                // the output's first lines are reported as returned,
                // so a changed engine cannot pass by construction.
                // The UTF-16 case claims data + encoding only, never
                // exact original formatting (not in the TOON).
                val gen = JSONArray()
                val quotedRows = (0 until 20).joinToString(",") {
                    "{\"id\":$it,\"name\":\"node$it\",\"qty\":${it * 3},\"ok\":true}"
                }
                val utf16Rows = (0 until 30).joinToString(",", "[", "]") {
                    "{\"id\":$it,\"city\":\"Exampleton\",\"note\":\"caf\u00e9 $it\",\"qty\":$it}"
                }
                val generated = listOf(
                    "quoted-owner.json" to
                        "{\"svc:eu\":[$quotedRows],\"10:30\":\"standup\"}"
                            .toByteArray(Charsets.UTF_8),
                    // BOM first, then UTF-16LE: Charsets.UTF_16 would
                    // add its own BOM and pick the order for us; the
                    // explicit bytes are exactly a PowerShell-style
                    // UTF-16LE file.
                    "utf16le.json" to
                        (byteArrayOf(0xFF.toByte(), 0xFE.toByte()) +
                            utf16Rows.toByteArray(Charsets.UTF_16LE))
                )
                for ((name, bytes) in generated) {
                    val input = File(workDir, name); input.writeBytes(bytes)
                    val output = File(workDir, "$name.out")
                    val r = engine.runJob(
                        JSONObject()
                            .put("input_path", input.absolutePath)
                            .put("output_path", output.absolutePath)
                            .put("mode", "toon"),
                        timeoutSec = 300
                    )
                    val entry = JSONObject()
                    entry.put("name", name)
                    entry.put("status", r.optString("status"))
                    entry.put("reason", r.optString("reason"))
                    entry.put("input_encoding",
                        if (r.isNull("input_encoding")) JSONObject.NULL else r.optString("input_encoding"))
                    entry.put("input_format",
                        if (r.isNull("input_format")) JSONObject.NULL else r.optString("input_format"))
                    entry.put("output_form",
                        if (r.isNull("output_form")) JSONObject.NULL else r.optString("output_form"))
                    entry.put("toon_verified", r.optBoolean("toon_verified", false))
                    entry.put("in_tokens", r.optInt("in_tokens"))
                    entry.put("out_tokens", r.optInt("out_tokens"))
                    entry.put("out_sha256",
                        if (r.isNull("out_sha256")) JSONObject.NULL else r.optString("out_sha256"))
                    // First lines only: enough to see the quoted-keys
                    // marker (or its absence) without dumping outputs.
                    entry.put("output_head",
                        if (output.exists())
                            output.readText().lines().take(4).joinToString("\n")
                        else JSONObject.NULL)
                    gen.put(entry)
                }
                report.put("generated_v122", gen)
                // Port-gate verdicts, for the emulator sweep record:
                // poll briefly since the warmup thread runs them async.
                var waited = 0
                while (!portsChecked && waited < 120_000) {
                    Thread.sleep(2000); waited += 2000
                }
                report.put("toon_port", Ports.toonStatus)
                report.put("counter_port", Ports.counterStatus)
            } catch (e: Exception) {
                report.put("error", "${e.javaClass.simpleName}: ${e.message}")
            }
            File(outDir, "fixture_test_result.json").writeText(report.toString(2))
        }.apply { name = "fixture-test-hook" }.start()
    }

    private fun humanSize(bytes: Long): String = when {
        bytes < 1024 -> "$bytes B"
        bytes < 1024 * 1024 -> String.format(Locale.US, "%.1f KB", bytes / 1024.0)
        bytes < 1024 * 1024 * 1024 -> String.format(Locale.US, "%.1f MB", bytes / (1024.0 * 1024))
        else -> String.format(Locale.US, "%.2f GB", bytes / (1024.0 * 1024 * 1024))
    }
}
