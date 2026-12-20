package com.samuelfalk.compressor

import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.Charset
import java.nio.charset.CodingErrorAction

/**
 * Strict text admission for UI estimates (Dec 19, 2026; the author + Helium
 * Low: BOM-only UTF-16, reject BOM-less garbage loud).
 *
 * Why this exists: the compression engines already decode BOM-marked
 * UTF-16 strictly (Dec 17 Safe UTF-16), but the estimate line used
 * File.readText(UTF_8), which REPLACES malformed bytes -- a PowerShell
 * UTF-16 export or a binary got a confident, nonsense token count
 * (issue 0310). An estimate that lies is worse than no estimate.
 *
 * Rules, deliberately identical in spirit to the engines so the UI can
 * never promise what admission will refuse:
 *  - UTF-16 only on an explicit BOM (FF FE = LE, FE FF = BE). No
 *    content guessing: BOM-less UTF-16 carries NULs and is refused as
 *    binary, exactly as the engine refuses it. Guessing encodings is
 *    how a tool silently mangles a file that was never text.
 *  - UTF-32 BOMs are named refusals, checked FIRST because UTF-32LE
 *    (FF FE 00 00) starts with the UTF-16LE BOM.
 *  - Strict decoders (REPORT, never REPLACE): lone surrogates, odd
 *    byte counts and invalid UTF-8 throw instead of becoming U+FFFD.
 *  - Re-encode byte-proof for UTF-16, mirroring the engine: a decode
 *    that normalized anything cannot pass, whatever the codec claimed.
 *  - Binary sniff on the decoded text's UTF-8 prefix (NUL definitive,
 *    >30% non-printable backstop), so UTF-16-wrapped binary is still
 *    binary. Bounded prefix only: estimates must stay cheap.
 * Pure JVM on purpose, so it is unit-tested without Android.
 */
object InputDecode {
    class Refused(val code: String, message: String) : IllegalArgumentException(message)

    private const val SNIFF = 8192

    private fun startsWith(raw: ByteArray, vararg sig: Int): Boolean =
        raw.size >= sig.size && sig.indices.all { (raw[it].toInt() and 0xFF) == sig[it] }

    private fun strict(raw: ByteArray, offset: Int, charset: Charset, label: String): String =
        try {
            charset.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(raw, offset, raw.size - offset)).toString()
        } catch (e: CharacterCodingException) {
            // Loud and named: caller shows "not counted", never a number
            // derived from replacement characters.
            throw Refused("invalid-${label.lowercase()}",
                "$label text is not strictly valid (${e.message}); refused, never replaced")
        }

    private fun looksBinary(prefix: ByteArray): Boolean {
        if (prefix.any { it.toInt() == 0 }) return true
        if (prefix.isEmpty()) return false
        val np = prefix.count { val b = it.toInt() and 0xFF; b < 9 || (b in 14..31) }
        return np.toDouble() / prefix.size > 0.30
    }

    /** 0362-0001: EXACT signatures only. The caller once tested the
     *  first byte, so every U+F000-U+FFFF start (EF...) got a spurious
     *  U+FEFF in its count. */
    fun hadBom(raw: ByteArray): Boolean =
        startsWith(raw, 0xEF, 0xBB, 0xBF) || startsWith(raw, 0xFF, 0xFE) ||
        startsWith(raw, 0xFE, 0xFF)

    /** Decoded text (BOM stripped; caller may count BOM separately), or Refused. */
    fun decode(raw: ByteArray): String {
        if (startsWith(raw, 0xFF, 0xFE, 0, 0) || startsWith(raw, 0, 0, 0xFE, 0xFF))
            throw Refused("unsupported-encoding", "UTF-32 text (BOM-marked), not binary")
        val le = startsWith(raw, 0xFF, 0xFE); val be = startsWith(raw, 0xFE, 0xFF)
        if (le || be) {
            val cs = Charset.forName(if (le) "UTF-16LE" else "UTF-16BE")
            val text = strict(raw, 2, cs, if (le) "UTF-16LE" else "UTF-16BE")
            // Byte-proof: BOM + re-encode must be the original file.
            val bom = if (le) byteArrayOf(0xFF.toByte(), 0xFE.toByte())
                      else byteArrayOf(0xFE.toByte(), 0xFF.toByte())
            if (!(bom + text.toByteArray(cs)).contentEquals(raw))
                throw Refused("invalid-utf16", "UTF-16 re-encoding is not byte-identical; refusing")
            if (looksBinary(text.toByteArray(Charsets.UTF_8).take(SNIFF).toByteArray()))
                throw Refused("binary-content", "content sniffs as binary, not text")
            return text
        }
        // No UTF-16 BOM: BOM-less UTF-16/binary hits the sniff (NULs);
        // anything else must be strict UTF-8. Never guessed.
        if (looksBinary(raw.take(SNIFF).toByteArray()))
            throw Refused("binary-content", "content sniffs as binary, not text (BOM-less UTF-16 is not guessed)")
        val utf8Bom = startsWith(raw, 0xEF, 0xBB, 0xBF)
        return strict(raw, if (utf8Bom) 3 else 0, Charsets.UTF_8, "UTF-8")
    }
}
