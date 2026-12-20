// FileGuards — pure-JVM file/save safety (Dec 19, 2026, 0308/0287).
// Why a separate file: these rules decide data loss, so they must be
// provable in JVM tests without Android/SAF; MainActivity and SafIO
// only wire them to providers.
package com.samuelfalk.compressor

import java.io.File
import java.io.InputStream

object FileGuards {

    /** Copy at most [cap] bytes; returns bytes copied.
     *
     * 0308-0001: the 100 MB hard stop trusted the SAF provider's
     * reported size and the staging copy was uncapped, so a provider
     * saying 1 KB for a 150 MB file (or a file growing between query
     * and copy) filled the cache and reached the engine whole.
     * Callers pass limit+1: enough to prove "over", never more. */
    fun copyCapped(input: InputStream, target: File, cap: Long): Long {
        var total = 0L
        val buf = ByteArray(64 * 1024)
        target.outputStream().use { out ->
            while (total < cap) {
                val want = minOf(buf.size.toLong(), cap - total).toInt()
                val n = input.read(buf, 0, want)
                if (n <= 0) break
                out.write(buf, 0, n)
                total += n
            }
        }
        return total
    }

    /** One save's names, unique per directory.
     *
     * 0287-0001: a custom name + several outputs resolved EVERY
     * output to the identical name; under Overwrite each write
     * "succeeded", only the last survived, and the toast said
     * "Saved N". Multi-output custom names now carry the source base
     * (custom-base), and ANY remaining same-directory duplicate in
     * one save (same-named inputs included, whatever the collision
     * policy) gets a counter — the policy governs names already on
     * disk, never outputs of the same save destroying each other. */
    fun uniqueSaveNames(
        custom: String?, format: String,
        outputs: List<Triple<String, String, String>>, // base, full, dir
    ): List<String> {
        val multi = outputs.size > 1
        val used = mutableSetOf<Pair<String, String>>()
        return outputs.map { (base, full, dir) ->
            var name = if (custom != null && multi) {
                val safeBase = OutputNaming.sanitizeCustomName(base) ?: "file"
                val stem = OutputNaming.capBytes("$custom-$safeBase", 200) // 0289 bytes
                if (format == "custom") stem else "$stem.$format"
            } else {
                OutputNaming.saveName(custom, base, full, format)
            }
            if ((dir to name) in used) {
                var n = 2
                while ((dir to counter(name, n)) in used) n++
                name = counter(name, n)
            }
            used.add(dir to name)
            name
        }
    }

    /** 0396-0001: provider display names can carry '/' or 255 bytes;
     *  the staging path must be our own safe name (display name is
     *  kept separately in SelectionItem). */
    fun stagingName(index: Int, displayName: String): String {
        val safe = OutputNaming.sanitizeCustomName(displayName) ?: "file"
        return "${System.nanoTime()}-$index-" + OutputNaming.capBytes(safe, 120)
    }

    // Counter before the first dot, matching SafIO.insertCounter so
    // in-save and on-disk renames read the same way.
    private fun counter(fileName: String, n: Int): String {
        val dot = fileName.indexOf('.')
        return if (dot < 0) "$fileName ($n)"
        else fileName.substring(0, dot) + " ($n)" + fileName.substring(dot)
    }
}
