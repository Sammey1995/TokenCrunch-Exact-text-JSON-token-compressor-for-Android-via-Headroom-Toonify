// Ports — the Kotlin reimplementations of Toonify's encoder and the
// cl100k_base token counter, each admitted ONLY through its parity gate.
//
// The rule (plan + the author's standing instruction): a port that has not
// proven byte-for-byte / count-for-count equality with the embedded
// reference implementation is NOT used — the embedded engine does that
// work instead, and the port's status line says so honestly. The gates
// run at app start against the live engine (Engine.runJob gate hooks):
//   * TOON: a corpus of JSON values covering every encoder branch is
//     encoded by both implementations; every output must be identical.
//   * Counter: a corpus of texts is counted by both; every count must
//     match exactly.
// Even when admitted, the ports serve estimates/previews only — the
// write path always runs the embedded engine's full verification chain,
// and result token counts always come from the engine's encoder.
package com.samuelfalk.compressor

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.util.Locale
import java.util.PriorityQueue
import java.util.regex.Pattern
import kotlin.math.abs

// ---------------------------------------------------------------------
// MiniJson — a minimal JSON value model with Python-compatible parsing
// and writing, just enough for the TOON port. Objects keep insertion
// order (Python dicts do; Android's JSONObject does not), numbers keep
// the int/float distinction Python's json makes (2 vs 2.0 encode
// differently in TOON), and the writer mirrors json.dumps with
// separators=(",", ":") and ensure_ascii=False.
// ---------------------------------------------------------------------
object MiniJson {

    class Obj(val pairs: List<Pair<String, Any?>>) {
        fun keys(): List<String> = pairs.map { it.first }
        fun get(key: String): Any? = pairs.firstOrNull { it.first == key }?.second
    }

    fun parse(text: String): Any? {
        val p = Parser(text)
        val v = p.value()
        p.skipWs()
        if (!p.atEnd()) throw IllegalArgumentException("trailing characters")
        return v
    }

    private class Parser(val s: String) {
        var i = 0
        fun atEnd() = i >= s.length
        fun skipWs() {
            while (i < s.length && (s[i] == ' ' || s[i] == '\t' || s[i] == '\n' || s[i] == '\r')) i++
        }

        fun value(): Any? {
            skipWs()
            if (i >= s.length) throw IllegalArgumentException("unexpected end")
            return when (s[i]) {
                '{' -> obj()
                '[' -> arr()
                '"' -> string()
                't' -> { expect("true"); true }
                'f' -> { expect("false"); false }
                'n' -> { expect("null"); null }
                'N' -> { expect("NaN"); Double.NaN }
                'I' -> { expect("Infinity"); Double.POSITIVE_INFINITY }
                '-' -> {
                    if (s.startsWith("-Infinity", i)) {
                        i += "-Infinity".length; Double.NEGATIVE_INFINITY
                    } else number()
                }
                else -> number()
            }
        }

        private fun expect(lit: String) {
            if (!s.startsWith(lit, i)) throw IllegalArgumentException("bad literal at $i")
            i += lit.length
        }

        private fun obj(): Obj {
            i++ // {
            val pairs = mutableListOf<Pair<String, Any?>>()
            skipWs()
            if (i < s.length && s[i] == '}') { i++; return Obj(pairs) }
            while (true) {
                skipWs()
                val key = string()
                skipWs()
                if (i >= s.length || s[i] != ':') throw IllegalArgumentException("expected :")
                i++
                pairs.add(key to value())
                skipWs()
                if (i >= s.length) throw IllegalArgumentException("unterminated object")
                if (s[i] == ',') { i++; continue }
                if (s[i] == '}') { i++; break }
                throw IllegalArgumentException("expected , or }")
            }
            return Obj(pairs)
        }

        private fun arr(): List<Any?> {
            i++ // [
            val out = mutableListOf<Any?>()
            skipWs()
            if (i < s.length && s[i] == ']') { i++; return out }
            while (true) {
                out.add(value())
                skipWs()
                if (i >= s.length) throw IllegalArgumentException("unterminated array")
                if (s[i] == ',') { i++; continue }
                if (s[i] == ']') { i++; break }
                throw IllegalArgumentException("expected , or ]")
            }
            return out
        }

        private fun string(): String {
            // Precondition: s[i] == '"'
            i++
            val sb = StringBuilder()
            while (i < s.length) {
                val c = s[i]
                when {
                    c == '"' -> { i++; return sb.toString() }
                    c == '\\' -> {
                        i++
                        if (i >= s.length) break
                        when (s[i]) {
                            '"' -> sb.append('"')
                            '\\' -> sb.append('\\')
                            '/' -> sb.append('/')
                            'b' -> sb.append('\b')
                            'f' -> sb.append('\u000C')
                            'n' -> sb.append('\n')
                            'r' -> sb.append('\r')
                            't' -> sb.append('\t')
                            'u' -> {
                                val hex = s.substring(i + 1, minOf(i + 5, s.length))
                                sb.append(hex.toInt(16).toChar())
                                i += 4
                            }
                            else -> throw IllegalArgumentException("bad escape")
                        }
                        i++
                    }
                    else -> { sb.append(c); i++ }
                }
            }
            throw IllegalArgumentException("unterminated string")
        }

        private fun number(): Any {
            val start = i
            if (i < s.length && s[i] == '-') i++
            while (i < s.length && s[i].isDigit()) i++
            var isFloat = false
            if (i < s.length && s[i] == '.') {
                isFloat = true; i++
                while (i < s.length && s[i].isDigit()) i++
            }
            if (i < s.length && (s[i] == 'e' || s[i] == 'E')) {
                isFloat = true; i++
                if (i < s.length && (s[i] == '+' || s[i] == '-')) i++
                while (i < s.length && s[i].isDigit()) i++
            }
            val text = s.substring(start, i)
            if (text.isEmpty() || text == "-") throw IllegalArgumentException("bad number")
            return if (isFloat) text.toDouble()
            else text.toLongOrNull() ?: text.toDouble()
        }
    }

    /** Python json.dumps(..., separators=(",",":"), ensure_ascii=False). */
    fun write(value: Any?): String {
        val sb = StringBuilder()
        writeInto(value, sb)
        return sb.toString()
    }

    private fun writeInto(value: Any?, sb: StringBuilder) {
        when (value) {
            null -> sb.append("null")
            is Boolean -> sb.append(if (value) "true" else "false")
            is Long -> sb.append(value.toString())
            is Int -> sb.append(value.toString())
            is Double -> sb.append(pyFloatRepr(value))
            is String -> writeString(value, sb)
            is Obj -> {
                sb.append('{')
                value.pairs.forEachIndexed { idx, (k, v) ->
                    if (idx > 0) sb.append(',')
                    writeString(k, sb)
                    sb.append(':')
                    writeInto(v, sb)
                }
                sb.append('}')
            }
            is List<*> -> {
                sb.append('[')
                value.forEachIndexed { idx, v ->
                    if (idx > 0) sb.append(',')
                    writeInto(v, sb)
                }
                sb.append(']')
            }
            else -> throw IllegalArgumentException("unwritable value: $value")
        }
    }

    private fun writeString(value: String, sb: StringBuilder) {
        sb.append('"')
        for (c in value) {
            when (c) {
                '"' -> sb.append("\\\"")
                '\\' -> sb.append("\\\\")
                '\n' -> sb.append("\\n")
                '\r' -> sb.append("\\r")
                '\t' -> sb.append("\\t")
                '\b' -> sb.append("\\b")
                '\u000C' -> sb.append("\\f")
                else -> {
                    if (c < ' ') sb.append(String.format(Locale.US, "\\u%04x", c.code))
                    else sb.append(c)
                }
            }
        }
        sb.append('"')
    }

    /**
     * Python's float repr (str(float)): shortest round-trip digits,
     * fixed notation for decimal exponents in [-4, 16), scientific
     * outside that, exponent always signed and at least two digits.
     * Kotlin's Double.toString produces the same shortest digits with
     * different presentation, so this re-renders from those digits.
     */
    fun pyFloatRepr(v: Double): String {
        if (v.isNaN()) return "NaN"
        if (v == Double.POSITIVE_INFINITY) return "Infinity"
        if (v == Double.NEGATIVE_INFINITY) return "-Infinity"
        if (v == 0.0) return if (v.toBits() < 0) "-0.0" else "0.0"
        val neg = v < 0
        val raw = abs(v).toString() // e.g. "1.0E16", "0.0001", "123.45"
        // Normalize to (digits, exp) with value = d1.d2... * 10^exp.
        val digits: String
        val exp: Int
        val ePos = raw.indexOf('E')
        if (ePos >= 0) {
            val mant = raw.substring(0, ePos)
            val e = raw.substring(ePos + 1).toInt()
            val dot = mant.indexOf('.')
            val all = mant.replace(".", "")
            var lead = 0
            while (lead < all.length && all[lead] == '0') lead++
            val intDigits = if (dot < 0) mant.length else dot
            digits = all.substring(lead).trimEnd('0').ifEmpty { "0" }
            exp = e + intDigits - 1 - lead
        } else {
            val dot = raw.indexOf('.')
            val ip = if (dot < 0) raw else raw.substring(0, dot)
            val fp = if (dot < 0) "" else raw.substring(dot + 1)
            if (ip != "0") {
                digits = (ip + fp).trimEnd('0').ifEmpty { "0" }
                exp = ip.length - 1
            } else {
                var z = 0
                while (z < fp.length && fp[z] == '0') z++
                digits = fp.substring(z).trimEnd('0').ifEmpty { "0" }
                exp = -(z + 1)
            }
        }
        val sb = StringBuilder()
        if (neg) sb.append('-')
        if (exp in -4..15) {
            // Fixed notation; Python always shows a fractional part.
            if (exp >= 0) {
                val intLen = exp + 1
                if (digits.length > intLen) {
                    sb.append(digits.substring(0, intLen)).append('.')
                        .append(digits.substring(intLen))
                } else {
                    sb.append(digits)
                    repeat(intLen - digits.length) { sb.append('0') }
                    sb.append(".0")
                }
            } else {
                sb.append("0.")
                repeat(-exp - 1) { sb.append('0') }
                sb.append(digits)
            }
        } else {
            // Scientific: d1[.rest]e±XX (at least two exponent digits).
            sb.append(digits[0])
            if (digits.length > 1) sb.append('.').append(digits.substring(1))
            sb.append('e').append(if (exp >= 0) '+' else '-')
            val ae = abs(exp)
            if (ae < 10) sb.append('0')
            sb.append(ae)
        }
        return sb.toString()
    }
}

// ---------------------------------------------------------------------
// ToonEncoder — a line-for-line port of toonify 1.6.0's encoder with
// default options (comma delimiter, indent 2, key folding off), built
// from the package's own encoder.py / utils.py so the port tracks the
// reference exactly, including its quirks:
//   * needs_quoting's float check is a no-op in the reference (kept
//     out here too — quoting is decided by emptiness, edge whitespace,
//     literal look-alikes, and the special-character set alone);
//   * tabular rows are indented with the level indent + two literal
//     spaces, not the indent option;
//   * floats go through format_float (scientific-notation suppression
//     with Python's exact thresholds and precisions).
// ---------------------------------------------------------------------
object ToonEncoder {

    fun encode(value: Any?): String = encodeValue(value, 0)

    private fun indent(level: Int) = " ".repeat(level * 2)

    private fun encodeValue(value: Any?, level: Int): String = when (value) {
        null -> "null"
        is Boolean -> if (value) "true" else "false"
        is Long -> value.toString()
        is Int -> value.toString()
        is Double -> formatFloatOrNull(value)
        is String -> if (needsQuoting(value)) quote(value) else value
        is MiniJson.Obj -> encodeObject(value, level)
        is List<*> -> encodeArray(value, level, null)
        else -> throw IllegalArgumentException("unsupported value: $value")
    }

    private fun formatFloatOrNull(v: Double): String {
        // The reference maps NaN and both infinities to null.
        if (v.isNaN() || v.isInfinite()) return "null"
        return formatFloat(v)
    }

    /** toonify.utils.format_float, mirrored step for step. */
    fun formatFloat(v: Double): String {
        if (v == 0.0) return "0"
        val s = MiniJson.pyFloatRepr(v)
        if (!s.contains('e')) {
            return if (s.contains('.')) s.trimEnd('0').trimEnd('.') else s
        }
        val a = abs(v)
        if (a < 1e-100 || a >= 1e100) return s
        val fixed = if (a >= 1) String.format(Locale.US, "%.10f", v)
        else String.format(Locale.US, "%.15f", v)
        return fixed.trimEnd('0').trimEnd('.')
    }

    private val SPECIAL_CHARS = setOf(',', ':', '\n', '"', '\t', '|', '\\', '[', ']', '{', '}')

    private fun needsQuoting(value: String): Boolean {
        if (value.isEmpty()) return true
        if (value != value.trim()) return true
        val lower = value.lowercase()
        if (lower == "true" || lower == "false" || lower == "null") return true
        if (value.any { it in SPECIAL_CHARS }) return true
        return false
    }

    private fun quote(value: String): String {
        val escaped = value
            .replace("\\", "\\\\")
            .replace("\"", "\\\"")
            .replace("\n", "\\n")
            .replace("\t", "\\t")
            .replace("\r", "\\r")
        return "\"$escaped\""
    }

    private fun isPrimitive(value: Any?): Boolean =
        value == null || value is String || value is Long || value is Int ||
            value is Double || value is Boolean

    private fun encodePrimitiveValue(value: Any?): String = when (value) {
        null -> "null"
        is Boolean -> if (value) "true" else "false"
        is Long -> value.toString()
        is Int -> value.toString()
        is Double -> formatFloatOrNull(value)
        is String -> if (needsQuoting(value)) quote(value) else value
        else -> "null" // the reference returns null for non-primitives here
    }

    /** Fields of a uniform tabular array, or null (reference semantics:
     *  first object's keys in order, all values primitive everywhere,
     *  identical key sets; empty first object is NOT tabular). */
    private fun uniformFields(arr: List<*>): List<String>? {
        if (arr.isEmpty()) return null
        val first = arr[0] as? MiniJson.Obj ?: return null
        val fields = mutableListOf<String>()
        for ((k, v) in first.pairs) {
            if (!isPrimitive(v)) return null
            fields.add(k)
        }
        if (fields.isEmpty()) return null
        val fieldSet = fields.toSet()
        for (item in arr.drop(1)) {
            val obj = item as? MiniJson.Obj ?: return null
            if (obj.keys().toSet() != fieldSet) return null
            for ((_, v) in obj.pairs) if (!isPrimitive(v)) return null
        }
        return fields
    }

    private fun encodeObject(obj: MiniJson.Obj, level: Int): String {
        if (obj.pairs.isEmpty()) return "{}"
        val ind = indent(level)
        val lines = mutableListOf<String>()
        for ((key, value) in obj.pairs) {
            when (value) {
                is List<*> -> {
                    val encoded = encodeArray(value, level, key)
                    if (encoded.contains('\n')) lines.add(encoded)
                    else lines.add("$ind$key: $encoded")
                }
                is MiniJson.Obj -> {
                    if (value.pairs.isEmpty()) {
                        lines.add("$ind$key: {}")
                    } else {
                        lines.add("$ind$key:")
                        lines.add(encodeValue(value, level + 1))
                    }
                }
                else -> lines.add("$ind$key: ${encodeValue(value, level + 1)}")
            }
        }
        return lines.joinToString("\n")
    }

    private fun encodeArray(arr: List<*>, level: Int, key: String?): String {
        if (arr.isEmpty()) return "[]"
        val fields = uniformFields(arr)
        if (fields != null) return encodeTabular(arr, fields, level, key)
        if (arr.all { isPrimitive(it) }) {
            return "[" + arr.joinToString(",") { encodePrimitiveValue(it) } + "]"
        }
        return encodeList(arr, level, key)
    }

    private fun encodeTabular(arr: List<*>, fields: List<String>, level: Int, key: String?): String {
        val ind = indent(level)
        val header = if (key != null)
            "$ind$key[${arr.size}]{${fields.joinToString(",")}}:"
        else
            "[${arr.size}]{${fields.joinToString(",")}}:"
        val lines = mutableListOf(header)
        for (item in arr) {
            val obj = item as MiniJson.Obj
            val row = fields.joinToString(",") { f -> encodePrimitiveValue(obj.get(f)) }
            lines.add("$ind  $row")
        }
        return lines.joinToString("\n")
    }

    private fun encodeList(arr: List<*>, level: Int, key: String?): String {
        val ind = indent(level)
        val header = if (key != null) "$ind$key[${arr.size}]:" else "[${arr.size}]:"
        val lines = mutableListOf(header)
        for (item in arr) {
            if (item is MiniJson.Obj && item.pairs.isNotEmpty()) {
                val encoded = encodeValue(item, level + 2)
                val el = encoded.split("\n")
                lines.add("$ind  - ${el[0].trimStart()}")
                for (extra in el.drop(1)) lines.add(extra)
            } else {
                lines.add("$ind  - ${encodeValue(item, level + 1)}")
            }
        }
        return lines.joinToString("\n")
    }
}

// ---------------------------------------------------------------------
// Cl100k — the cl100k_base BPE counter. Ranks ship as an asset (the
// exact .tiktoken file the reference encoder downloads); splitting
// uses tiktoken's regex (Java-regex rendering); merging uses a
// priority-queue BPE so multi-megabyte texts stay fast. Only the
// token COUNT is produced — that is all an estimate needs.
// ---------------------------------------------------------------------
object Cl100k {

    private var ranks: HashMap<String, Int>? = null

    // tiktoken's cl100k split pattern, translated to Android regex
    // syntax. NOTE: Android's ICU regex engine rejects the JVM's
    // UNICODE_CHARACTER_CLASS flag (it crashed the first build with
    // ExceptionInInitializerError) — on Android the \p{L}/\p{N}
    // classes are Unicode-aware by default, so no flag is needed.
    private val PATTERN: Pattern = Pattern.compile(
        "(?i:'s|'t|'re|'ve|'m|'ll|'d)" +
            "|[^\\r\\n\\p{L}\\p{N}]?\\p{L}+" +
            "|\\p{N}{1,3}" +
            "| ?[^\\s\\p{L}\\p{N}]+[\\r\\n]*" +
            "|\\s*[\\r\\n]+" +
            "|\\s+(?!\\S)" +
            "|\\s+"
    )

    @Synchronized
    fun load(context: Context) {
        // Load-once: the rank table holds ~110k entries and never
        // changes at runtime, so re-reading the asset on every count
        // would be pure startup cost; @Synchronized keeps two first
        // callers from building two tables and racing the assignment.
        if (ranks != null) return
        val map = HashMap<String, Int>(110_000)
        context.assets.open("cl100k_ranks.tiktoken").bufferedReader().useLines { lines ->
            for (line in lines) {
                if (line.isBlank()) continue
                val sp = line.indexOf(' ')
                val b64 = line.substring(0, sp)
                val rank = line.substring(sp + 1).toInt()
                val bytes = java.util.Base64.getDecoder().decode(b64)
                // Byte-string key: one char per byte (ISO-8859-1 keeps
                // bytes 1:1 in a String, so substring == byte slice).
                map[String(bytes, Charsets.ISO_8859_1)] = rank
            }
        }
        ranks = map
    }

    fun count(text: String): Int {
        // Fail closed instead of counting with an empty table: a
        // silent 0 (or a partial count) would feed the NO-GAIN math a
        // fabricated number; a loud throw surfaces the misuse at once.
        val table = ranks ?: throw IllegalStateException("ranks not loaded")
        if (text.isEmpty()) return 0
        var total = 0
        val matcher = PATTERN.matcher(text)
        while (matcher.find()) {
            val chunk = matcher.group()
            if (chunk.isEmpty()) continue
            total += countChunk(chunk.toByteArray(Charsets.UTF_8), table)
        }
        return total
    }

    /** BPE-merge one regex chunk and return its final piece count. */
    private fun countChunk(bytes: ByteArray, table: HashMap<String, Int>): Int {
        val n = bytes.size
        if (n == 0) return 0
        if (n == 1) return 1
        // Parts form a doubly linked list over byte positions; part i
        // spans bytes [i, next[i]) (or [i, n) for the last part).
        val next = IntArray(n) { if (it + 1 < n) it + 1 else -1 }
        val prev = IntArray(n) { it - 1 }
        val alive = BooleanArray(n) { true }

        fun pairRank(i: Int): Int {
            val j = next[i]
            if (j < 0) return Int.MAX_VALUE
            val end = if (next[j] < 0) n else next[j]
            val key = String(bytes, i, end - i, Charsets.ISO_8859_1)
            return table[key] ?: Int.MAX_VALUE
        }

        // Min-heap of (rank, partIndex). The tie-break matters:
        // tiktoken's reference merges the LEFTMOST of the equal-rank
        // pairs first, and on runs of one repeated byte (the gate's
        // "aaa…" case) any other order segments differently and the
        // count diverges — so the heap orders by (rank, index), never
        // by rank alone. Entries go stale as merges happen, so each
        // pop revalidates before merging.
        val heap = PriorityQueue<Pair<Int, Int>>(compareBy({ it.first }, { it.second }))
        for (i in 0 until n - 1) {
            val r = pairRank(i)
            if (r != Int.MAX_VALUE) heap.add(r to i)
        }
        var parts = n
        while (heap.isNotEmpty()) {
            val (rank, i) = heap.poll() ?: break
            if (!alive[i] || next[i] < 0) continue
            if (pairRank(i) != rank) continue // stale entry
            // Merge part next[i] into part i.
            val j = next[i]
            val after = next[j]
            next[i] = after
            if (after >= 0) prev[after] = i
            alive[j] = false
            parts--
            val p = prev[i]
            if (p >= 0) {
                val r = pairRank(p)
                if (r != Int.MAX_VALUE) heap.add(r to p)
            }
            val r2 = pairRank(i)
            if (r2 != Int.MAX_VALUE) heap.add(r2 to i)
        }
        return parts
    }
}

// ---------------------------------------------------------------------
// Ports — gate runners and the admitted/not-admitted status the UI
// shows. Gates compare against the live reference engine, so a port is
// trusted only on the exact build it will run beside.
// ---------------------------------------------------------------------
object Ports {

    @Volatile var toonReady: Boolean = false
        private set
    @Volatile var counterReady: Boolean = false
        private set
    @Volatile var toonStatus: String = "not checked yet"
        private set
    @Volatile var counterStatus: String = "not checked yet"
        private set

    // Fail closed on an unadmitted counter: check() throws rather
    // than returning a count from a port that has not proven parity
    // with the reference engine — a wrong estimate shown to the user
    // would be worse than no estimate at all.
    fun countTokens(text: String): Int {
        check(counterReady) { "counter not admitted" }
        return Cl100k.count(text)
    }

    fun runGates(context: Context, engine: Engine) {
        // Throwable, not Exception: a port defect (including class-init
        // Errors like the Android regex-flag crash) must degrade to
        // "not admitted", never take the app down with it.
        try {
            runToonGate(engine)
        } catch (t: Throwable) {
            toonReady = false
            toonStatus = "NOT admitted — gate crashed (${t.javaClass.simpleName}: ${t.message}); the embedded encoder does this work"
        }
        try {
            runCounterGate(context, engine)
        } catch (t: Throwable) {
            counterReady = false
            counterStatus = "NOT admitted — gate crashed (${t.javaClass.simpleName}: ${t.message}); estimates are hidden and the engine's measured counts rule"
        }
    }

    private fun runToonGate(engine: Engine) {
        var passed = 0
        var firstMismatch: String? = null
        for ((idx, json) in TOON_GATE_CORPUS.withIndex()) {
            try {
                val value = MiniJson.parse(json)
                val mine = ToonEncoder.encode(value)
                val ref = engine.runJob(
                    JSONObject().put("gate_toon", true).put("json", json), timeoutSec = 120
                )
                val reference = ref.optString("toon", "<no result>")
                if (mine == reference) passed++
                else if (firstMismatch == null) {
                    firstMismatch = "case ${idx + 1}: mine=${mine.take(80)} ref=${reference.take(80)}"
                }
            } catch (e: Exception) {
                if (firstMismatch == null) firstMismatch = "case ${idx + 1}: ${e.message}"
            }
        }
        toonReady = passed == TOON_GATE_CORPUS.size
        toonStatus = if (toonReady)
            "passed its parity gate (${TOON_GATE_CORPUS.size}/${TOON_GATE_CORPUS.size} cases byte-identical) — used for previews"
        else
            "NOT admitted — parity gate failed ($passed/${TOON_GATE_CORPUS.size} cases${firstMismatch?.let { "; first mismatch: $it" } ?: ""}); the embedded encoder does this work"
    }

    private fun runCounterGate(context: Context, engine: Engine) {
        try {
            Cl100k.load(context)
        } catch (e: Exception) {
            counterReady = false
            counterStatus = "NOT admitted — rank table failed to load (${e.message})"
            return
        }
        var passed = 0
        var firstMismatch: String? = null
        // The engine's count hook is path-based (count_path in the
        // worker protocol), so each corpus text is materialized to a
        // file for the reference count — there is no stdin-text variant
        // to call instead.
        val dir = File(context.cacheDir, "gate-counts").apply { mkdirs() }
        for ((idx, text) in COUNTER_GATE_CORPUS.withIndex()) {
            try {
                val f = File(dir, "case-$idx.txt")
                f.writeText(text)
                val ref = engine.runJob(
                    JSONObject().put("count_path", f.absolutePath), timeoutSec = 120
                )
                val reference = ref.optInt("tokens", -1)
                val mine = Cl100k.count(text)
                if (mine == reference) passed++
                else if (firstMismatch == null) {
                    firstMismatch = "case ${idx + 1}: mine=$mine ref=$reference"
                }
            } catch (e: Exception) {
                if (firstMismatch == null) firstMismatch = "case ${idx + 1}: ${e.message}"
            }
        }
        counterReady = passed == COUNTER_GATE_CORPUS.size
        counterStatus = if (counterReady)
            "passed its parity gate (${COUNTER_GATE_CORPUS.size}/${COUNTER_GATE_CORPUS.size} texts counted identically) — used for estimates"
        else
            "NOT admitted — parity gate failed ($passed/${COUNTER_GATE_CORPUS.size} texts${firstMismatch?.let { "; first mismatch: $it" } ?: ""}); estimates are hidden and the engine's measured counts rule"
    }

    // The TOON gate corpus: JSON texts chosen to walk every encoder
    // branch — scalars, quoting triggers, float formatting edges,
    // primitive/uniform/list arrays, nesting, key order, unicode.
    // (The Dec 2 converter suite's original fixture files were not in
    // the workspace; this corpus is generated against the reference
    // encoder itself, which is the stricter comparison — see BUILD-LOG.)
    private val TOON_GATE_CORPUS: List<String> = listOf(
        "null", "true", "false", "0", "-17", "123456789",
        "2.0", "2.5", "0.1", "0.0001", "0.00001", "1000000000000000.0",
        "10000000000000000.0", "1e100", "1.5e-101", "-0.0",
        "0.30000000000000004", "3.141592653589793", "123.456",
        "\"plain\"", "\"with,comma\"", "\"with:colon\"", "\"true\"",
        "\"False\"", "\"null\"", "\"123\"", "\"12a\"", "\" lead\"",
        "\"trail \"", "\"\"", "\"a\\nb\"", "\"tab\\there\"",
        "\"back\\\\slash\"", "\"say \\\"hi\\\"\"", "\"brackets [x]\"",
        "\"pipe|x\"", "\"café ☕\"", "\"123.45\"",
        "[]", "[1,2,3]", "[\"a\",\"b\"]", "[1,\"two\",true,null,2.5]",
        "[[]]", "[[1,2],[3]]", "[{\"a\":1},{\"a\":2}]",
        "[{\"a\":1,\"b\":\"x\"},{\"a\":2,\"b\":\"y\"}]",
        "[{\"a\":1},{\"b\":2}]", "[{\"a\":1},{\"a\":2,\"b\":3}]",
        "[{\"a\":{\"n\":1}},{\"a\":{\"n\":2}}]",
        "[{\"a\":[1]},{\"a\":[2]}]", "[{\"a\":null},{\"a\":null}]",
        "[{\"a\":1},{\"a\":null}]", "[{\"a\":1},5]",
        "{}",
        "{\"a\":1}", "{\"a\":1,\"b\":2}", "{\"z\":1,\"a\":2}",
        "{\"a\":{}}", "{\"a\":{\"b\":{}}}",
        "{\"a\":{\"b\":1,\"c\":[1,2]}}",
        "{\"list\":[1,2,3]}", "{\"list\":[]}",
        "{\"rows\":[{\"id\":1,\"name\":\"Al\"},{\"id\":2,\"name\":\"Bo\"}]}",
        "{\"mixed\":[{\"a\":1},{\"a\":2},{\"b\":1}]}",
        "{\"deep\":{\"l1\":{\"l2\":{\"l3\":[true,false]}}}}",
        "{\"arr\":[[{\"x\":1}],[{\"x\":2}]]}",
        "{\"n\":null,\"t\":true,\"f\":false,\"s\":\"x\"}",
        "{\"items\":[{\"sku\":\"A-1\",\"qty\":2,\"price\":2.0},{\"sku\":\"B-2\",\"qty\":1,\"price\":3.5}]}",
        "{\"log\":[{\"ts\":\"2026-01-01\",\"msg\":\"a,b\"},{\"ts\":\"2026-01-02\",\"msg\":\"c\"}]}",
        // FIX-044/049/051/053 (Dec 17, 2026, v1.20): the embedded
        // engine changed its bytes for these inputs — a numeric string
        // in an inline array (list form now, quoting alone is stripped
        // by the CSV splitter), a comma in a tabular key (table
        // declined), numeric-grammar strings ("1e999", "1."), a CR
        // inside a string (escaped), and a float too small for the old
        // fixed-point format. The Kotlin encoder has not been ported
        // to those fixes yet, and a gate that never asks would keep
        // admitting it for previews it would render wrong. These cases
        // make the gate ask: until the port matches the reference on
        // them too, previews stay with the embedded encoder.
        "[\"42\",\"x\"]",
        "[{\"a,b\":1},{\"a,b\":2}]",
        "{\"s\":\"1e999\"}",
        "{\"s\":\"1.\"}",
        "{\"s\":\"a\\rb\"}",
        "{\"x\":1.23e-07}",
        // FIX-063 tag 8 + FIX-054 JSONL (Dec 17, 2026, v1.21; the author:
        // "Ship tag-8 in the next build"). The embedded engine now
        // tables SPARSE arrays -- rows that do not all carry the same
        // keys -- as union-column v2 tables whose @tags line marks an
        // absent key with tag 8, when simulation proves that lossless
        // and worth it. This Kotlin encoder is still the stock v1 port:
        // it has no v2 tags at all, and there is NO Kotlin TOON decoder
        // anywhere in this app, so nothing here can misread tag 8 --
        // the only risk is this encoder being ADMITTED and previewing
        // list form where the engine writes a tag-8 table. These four
        // cases close that: each was proven against toon2
        // 1.6.0+fix001.4 to really emit tag 8 (a small sparse array
        // would not -- the 85% gate declines it, and a case both sides
        // render as a list proves nothing). In order: an occasional
        // "error" field in log rows; absent vs null vs "" in one
        // column (three different things, tags 8/5/6); the document
        // LIST a strict .jsonl file becomes under FIX-054 (JSONL text
        // itself cannot be a gate case -- gate_toon and MiniJson both
        // parse one JSON value, and the list is exactly what the
        // pipeline encodes); and a sparse table nested under a key.
        // Until a real port matches the reference on these too, the
        // gate keeps this encoder unadmitted and the embedded engine
        // does every encode -- which the write path always used anyway.
        // Do not delete these to make the gate pass.
        "[{\"ts\":\"2026-01-01\",\"level\":\"error\",\"msg\":\"event 0\",\"error\":\"boom\"},{\"ts\":\"2026-01-02\",\"level\":\"info\",\"msg\":\"event 1\"},{\"ts\":\"2026-01-03\",\"level\":\"info\",\"msg\":\"event 2\"},{\"ts\":\"2026-01-04\",\"level\":\"info\",\"msg\":\"event 3\"},{\"ts\":\"2026-01-05\",\"level\":\"info\",\"msg\":\"event 4\"},{\"ts\":\"2026-01-06\",\"level\":\"error\",\"msg\":\"event 5\",\"error\":\"boom\"},{\"ts\":\"2026-01-07\",\"level\":\"info\",\"msg\":\"event 6\"},{\"ts\":\"2026-01-08\",\"level\":\"info\",\"msg\":\"event 7\"},{\"ts\":\"2026-01-09\",\"level\":\"info\",\"msg\":\"event 8\"},{\"ts\":\"2026-01-10\",\"level\":\"info\",\"msg\":\"event 9\"},{\"ts\":\"2026-01-11\",\"level\":\"error\",\"msg\":\"event 10\",\"error\":\"boom\"},{\"ts\":\"2026-01-12\",\"level\":\"info\",\"msg\":\"event 11\"},{\"ts\":\"2026-01-13\",\"level\":\"info\",\"msg\":\"event 12\"},{\"ts\":\"2026-01-14\",\"level\":\"info\",\"msg\":\"event 13\"},{\"ts\":\"2026-01-15\",\"level\":\"info\",\"msg\":\"event 14\"},{\"ts\":\"2026-01-16\",\"level\":\"error\",\"msg\":\"event 15\",\"error\":\"boom\"},{\"ts\":\"2026-01-17\",\"level\":\"info\",\"msg\":\"event 16\"},{\"ts\":\"2026-01-18\",\"level\":\"info\",\"msg\":\"event 17\"},{\"ts\":\"2026-01-19\",\"level\":\"info\",\"msg\":\"event 18\"},{\"ts\":\"2026-01-20\",\"level\":\"info\",\"msg\":\"event 19\"}]",
        "[{\"id\":0,\"name\":\"n0\"},{\"id\":1,\"name\":\"n1\",\"note\":null},{\"id\":2,\"name\":\"n2\",\"note\":\"\"},{\"id\":3,\"name\":\"n3\"},{\"id\":4,\"name\":\"n4\",\"note\":null},{\"id\":5,\"name\":\"n5\",\"note\":\"\"},{\"id\":6,\"name\":\"n6\"},{\"id\":7,\"name\":\"n7\",\"note\":null},{\"id\":8,\"name\":\"n8\",\"note\":\"\"},{\"id\":9,\"name\":\"n9\"},{\"id\":10,\"name\":\"n10\",\"note\":null},{\"id\":11,\"name\":\"n11\",\"note\":\"\"},{\"id\":12,\"name\":\"n12\"},{\"id\":13,\"name\":\"n13\",\"note\":null},{\"id\":14,\"name\":\"n14\",\"note\":\"\"},{\"id\":15,\"name\":\"n15\"},{\"id\":16,\"name\":\"n16\",\"note\":null},{\"id\":17,\"name\":\"n17\",\"note\":\"\"}]",
        "[{\"id\":0,\"qty\":0,\"rush\":true},{\"id\":1,\"city\":\"Exampleton\",\"qty\":1},{\"id\":2,\"city\":\"Exampleton\",\"qty\":2},{\"id\":3,\"city\":\"Exampleton\",\"qty\":3},{\"id\":4,\"qty\":4,\"rush\":true},{\"id\":5,\"city\":\"Exampleton\",\"qty\":5},{\"id\":6,\"city\":\"Exampleton\",\"qty\":6},{\"id\":7,\"city\":\"Exampleton\",\"qty\":7},{\"id\":8,\"qty\":8,\"rush\":true},{\"id\":9,\"city\":\"Exampleton\",\"qty\":9},{\"id\":10,\"city\":\"Exampleton\",\"qty\":10},{\"id\":11,\"city\":\"Exampleton\",\"qty\":11},{\"id\":12,\"qty\":12,\"rush\":true},{\"id\":13,\"city\":\"Exampleton\",\"qty\":13},{\"id\":14,\"city\":\"Exampleton\",\"qty\":14},{\"id\":15,\"city\":\"Exampleton\",\"qty\":15}]",
        "{\"rows\":[{\"a\":0,\"b\":\"xxx\",\"c\":0},{\"a\":1,\"b\":\"xxx\"},{\"a\":2,\"b\":\"xxx\"},{\"a\":3,\"b\":\"xxx\"},{\"a\":4,\"b\":\"xxx\",\"c\":8},{\"a\":5,\"b\":\"xxx\"},{\"a\":6,\"b\":\"xxx\"},{\"a\":7,\"b\":\"xxx\"},{\"a\":8,\"b\":\"xxx\",\"c\":16},{\"a\":9,\"b\":\"xxx\"},{\"a\":10,\"b\":\"xxx\"},{\"a\":11,\"b\":\"xxx\"},{\"a\":12,\"b\":\"xxx\",\"c\":24},{\"a\":13,\"b\":\"xxx\"},{\"a\":14,\"b\":\"xxx\"},{\"a\":15,\"b\":\"xxx\"}]}",
        // Quoted keys (Dec 17, 2026, v1.22; the author's 23:25 CST pick).
        // The embedded engine now carries colon / newline / edge-
        // whitespace keys as JSON-quoted keys behind one document
        // marker (@toon-quoted-keys[0]{@v3}:) that shipped fix001.4
        // decoders refuse loudly with unknown_version, never misread.
        // This stock-v1 Kotlin encoder has no quoting and no marker,
        // and there is still NO Kotlin TOON decoder, so nothing here
        // can misread a quoted document -- the only risk is admission
        // and a wrong preview. Each case below was proven against
        // toon2 1.6.0+fix001.5 to really emit the marker before it was
        // added (a plain-rendered case would prove nothing): a colon
        // key, a newline key, an edge-whitespace key, timestamp keys,
        // and a quoted key owning a table. UTF-16 has no case here on
        // purpose: gate_toon and MiniJson parse one JSON text, while
        // UTF-16 is a file-bytes layer in the embedded engine only --
        // the fixture hook proves it through a real file job. Do not
        // delete these to make the gate pass.
        "{\"a:b\":1,\"c\":2}",
        "{\"a\\nb\":1,\"c\":2}",
        "{\" a \":1,\"c\":2}",
        "{\"10:30\":\"standup\",\"11:45\":\"review\"}",
        // fix001.6 (Dec 18, 2026): -0.0 keeps its sign in the embedded
        // engine and control keys ride the quoted marker; the stock
        // Kotlin preview does neither, so these keep it unadmitted
        // until a real port proves them. Do not delete to pass.
        "{\"a\":-0.0,\"b\":0}",
        "{\"\\u0001k\":1,\"c\":2}",
        // 0518-0001: header-bait key rides the quoted marker in the
        // embedded engine; the stock preview must stay unadmitted.
        "{\"x[2]\":{\"a\":1,\"b\":2}}",
        "{\"svc:eu\":[{\"id\":0,\"name\":\"n0\",\"qty\":0},{\"id\":1,\"name\":\"n1\",\"qty\":1},{\"id\":2,\"name\":\"n2\",\"qty\":2},{\"id\":3,\"name\":\"n3\",\"qty\":3},{\"id\":4,\"name\":\"n4\",\"qty\":4},{\"id\":5,\"name\":\"n5\",\"qty\":5},{\"id\":6,\"name\":\"n6\",\"qty\":6},{\"id\":7,\"name\":\"n7\",\"qty\":7},{\"id\":8,\"name\":\"n8\",\"qty\":8},{\"id\":9,\"name\":\"n9\",\"qty\":9},{\"id\":10,\"name\":\"n10\",\"qty\":10},{\"id\":11,\"name\":\"n11\",\"qty\":11}]}"
    )

    // The counter gate corpus: prose, code, JSON, unicode, whitespace
    // and contraction edges for the cl100k regex + BPE.
    private val COUNTER_GATE_CORPUS: List<String> = listOf(
        "Hello, world! This is a tiktoken gate test: PG-5523.",
        // 0309-0001: literal special-token text counts as ordinary
        // characters on every engine (encode_ordinary parity).
        "the literal <|endoftext|> and <|fim_prefix|> in prose",
        "The quick brown fox jumps over the lazy dog.",
        "I don't think we'll've finished by Friday; it's late.",
        "def compress(x):\n    return [i for i in x if i > 0]  # filter\n",
        "{\"key\": \"value\", \"list\": [1, 2, 3], \"nested\": {\"a\": true}}",
        "123 4567 89012 345678 9.99 1,000,000",
        "café résumé naïve — über cool ☕ emoji 🎉 test",
        "日本語のテキストと中文文本の混合",
        "line one\nline two\r\nline three\n\n\nline six",
        "trailing spaces   \n  leading spaces",
        "tabs\tseparate\tthese\twords",
        "https://example.com/path?q=1&r=2#frag",
        "user@example.com and (555) 123-4567",
        "a".repeat(500),
        "word ".repeat(200),
        "The the the the the",
        "  ",
        " ",
        "x",
        "PG-5523 PG-5523 PG-5523",
        "MixedCASE Text WITH UPPER and lower",
        "Symbols !@#$%^&*()_+-=[]{}|;':\",./<>?",
        "Numbers123and456letters789",
        "e.g. i.e. etc. Dr. Smith went to Washington, D.C.",
        "ünïcödé ßœæ ŵŷẑ",
        "emoji sequences 👨‍👩‍👧‍👦 and flags 🇺🇸🇨🇦",
        "Mathematical ∑∫√π ≈ 3.14159",
        "Final gate case: everything 123 mixed together, don't stop!"
    )
}
