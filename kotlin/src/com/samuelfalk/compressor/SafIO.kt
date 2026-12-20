// SafIO — Storage Access Framework helpers (no androidx; raw
// DocumentsContract, so the app needs no dependency downloads).
//
// Everything the app touches outside its own sandbox goes through SAF:
// picked files/folders come in as document URIs, outputs go out to a
// user-picked tree. The engine itself needs real filesystem paths, so
// inputs are staged into the app cache (see MainActivity.stageItem) and
// outputs are copied from the engine's verified temp file into the tree.
package com.samuelfalk.compressor

import android.content.ContentResolver
import android.content.Context
import android.database.Cursor
import android.net.Uri
import android.provider.DocumentsContract
import java.io.File

object SafIO {

    /** Display name + size for a single document URI (best effort).
     *  The defaults are fallbacks, not errors: some providers omit one
     *  or both columns, and -1 size means "unknown" — callers then use
     *  the staged copy's real length instead of trusting the provider. */
    fun queryMeta(resolver: ContentResolver, docUri: Uri): Pair<String, Long> {
        var name = "file"
        var size = -1L
        val cols = arrayOf(
            DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_SIZE
        )
        resolver.query(docUri, cols, null, null, null)?.use { c: Cursor ->
            if (c.moveToFirst()) {
                name = c.getString(0) ?: name
                if (!c.isNull(1)) size = c.getLong(1)
            }
        }
        return name to size
    }

    data class TreeEntry(val docUri: Uri, val name: String, val relativePath: String, val size: Long)

    /** Recursively list every FILE under a picked tree, with paths
     *  relative to the tree root (for the preserve-structure option). */
    fun listTreeFiles(context: Context, treeUri: Uri): List<TreeEntry> {
        val resolver = context.contentResolver
        val rootId = DocumentsContract.getTreeDocumentId(treeUri)
        val out = mutableListOf<TreeEntry>()
            // Depth-first recursion is forced by SAF itself: it only
            // offers per-directory child listings, never a flat tree
            // walk. `prefix` accumulates each ancestor's display name
            // so a file's relative path is already known the moment
            // it is found — that path is what preserve-structure saves
            // under, and it cannot be rebuilt afterwards from the
            // document URI alone.
        // 0331-0001: bounded walk -- a deep/looping/huge provider
        // tree must refuse by name, not stack-overflow or stage
        // forever. Limits are far past any real picked folder.
        val visited = mutableSetOf<String>()
        fun walk(dirId: String, prefix: String, depth: Int = 0) {
            if (depth > 64) throw IllegalStateException("folder nested over 64 levels")
            if (!visited.add(dirId)) throw IllegalStateException("folder tree loops back on itself")
            if (out.size > 10000) throw IllegalStateException("folder has over 10,000 files")
            val childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, dirId)
            val cols = arrayOf(
                DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                DocumentsContract.Document.COLUMN_MIME_TYPE,
                DocumentsContract.Document.COLUMN_SIZE
            )
            resolver.query(childrenUri, cols, null, null, null)?.use { c ->
                while (c.moveToNext()) {
                    val id = c.getString(0)
                    val name = c.getString(1) ?: "file"
                    val mime = c.getString(2) ?: ""
                    val size = if (c.isNull(3)) -1L else c.getLong(3)
                    if (mime == DocumentsContract.Document.MIME_TYPE_DIR) {
                        walk(id, if (prefix.isEmpty()) name else "$prefix/$name", depth + 1)
                    } else {
                        val docUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, id)
                        out.add(TreeEntry(docUri, name, prefix, size))
                    }
                }
            }
        }
        walk(rootId, "")
        return out
    }

    /** Find a child document (file or dir) by display name, or null. */
    fun findChild(context: Context, treeUri: Uri, parentId: String, name: String): String? {
        val resolver = context.contentResolver
        val childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, parentId)
        val cols = arrayOf(
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME
        )
        resolver.query(childrenUri, cols, null, null, null)?.use { c ->
            while (c.moveToNext()) {
                if (c.getString(1) == name) return c.getString(0)
            }
        }
        return null
    }

    /** Child id + MIME type, or null (0331: ensureDir must know a
     *  hit is really a directory, not a file posing as one). */
    fun findChildWithMime(context: Context, treeUri: Uri, parentId: String, name: String): Pair<String, String>? {
        val resolver = context.contentResolver
        val childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, parentId)
        val cols = arrayOf(
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_MIME_TYPE
        )
        resolver.query(childrenUri, cols, null, null, null)?.use { c ->
            while (c.moveToNext()) {
                if (c.getString(1) == name) return c.getString(0) to (c.getString(2) ?: "")
            }
        }
        return null
    }

    /** The name the provider ACTUALLY gave a document (0331: the
     *  requested name can be truncated/renamed behind our back, and
     *  the toast must name a file that exists). */
    fun actualName(context: Context, docUri: Uri, fallback: String): String =
        try { queryMeta(context.contentResolver, docUri).first } catch (_: Exception) { fallback }

    /** Find-or-create a subdirectory chain under the tree root; returns
     *  the final directory's document ID. Used by preserve-structure. */
    fun ensureDir(context: Context, treeUri: Uri, relativeDir: String): String {
        var currentId = DocumentsContract.getTreeDocumentId(treeUri)
        if (relativeDir.isEmpty()) return currentId
        for (segment in relativeDir.split("/")) {
            if (segment.isEmpty()) continue
            val existing = findChildWithMime(context, treeUri, currentId, segment)
            if (existing != null) {
                if (existing.second != DocumentsContract.Document.MIME_TYPE_DIR) {
                    throw IllegalStateException(
                        "a file named $segment blocks the folder of that name")
                }
                currentId = existing.first
            } else {
                val parentUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, currentId)
                val created = DocumentsContract.createDocument(
                    context.contentResolver, parentUri,
                    DocumentsContract.Document.MIME_TYPE_DIR, segment
                ) ?: throw IllegalStateException("could not create folder $segment")
                currentId = DocumentsContract.getDocumentId(created)
            }
        }
        return currentId
    }

    /**
     * Write `source` file's bytes into the output tree as `fileName`
     * inside directory `dirId`, honoring the collision policy:
     *  - "skip": if the name exists, return null (caller records it)
     *  - "overwrite": delete the existing document first
     *  - "rename": append " (2)", " (3)", ... before the suffix chain
     * Returns the final display name used, or null when skipped.
     */
    fun writeOutput(
        context: Context, treeUri: Uri, dirId: String,
        fileName: String, source: File, collision: String
    ): String? {
        val resolver = context.contentResolver
        var finalName = fileName
        val existing = findChild(context, treeUri, dirId, finalName)
        var overwriteId: String? = null
        if (existing != null) {
            when (collision) {
                "skip" -> return null
                // 0331-0001: do NOT delete the original here. The old
                // code deleted first (result ignored), so a disk-full
                // or provider failure lost the old output AND made
                // none. The new bytes land in a temp document below;
                // only a fully written temp earns the swap.
                "overwrite" -> overwriteId = existing
                else -> { // rename
                    var n = 2
                    while (true) {
                        val candidate = insertCounter(fileName, n)
                        if (findChild(context, treeUri, dirId, candidate) == null) {
                            finalName = candidate
                            break
                        }
                        n++
                    }
                }
            }
        }
        val parentUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, dirId)
        val writeName = if (overwriteId != null)
            ".tokencrunch-tmp-${System.nanoTime()}" else finalName
        val docUri = DocumentsContract.createDocument(resolver, parentUri, mimeForName(finalName), writeName)
            ?: throw IllegalStateException("could not create $finalName")
        val copied = resolver.openOutputStream(docUri)?.use { out ->
            source.inputStream().use { it.copyTo(out) }
        } ?: throw IllegalStateException("could not open $finalName for writing")
        if (copied != source.length()) {
            // Short write: the temp is not the verified output; the
            // original (overwrite case) is still untouched.
            try { DocumentsContract.deleteDocument(resolver, docUri) } catch (_: Exception) { }
            throw IllegalStateException("short write for $finalName ($copied of ${source.length()} bytes)")
        }
        if (overwriteId == null) return actualName(context, docUri, finalName)
        val existingUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, overwriteId)
        if (!DocumentsContract.deleteDocument(resolver, existingUri)) {
            throw IllegalStateException(
                "could not replace $finalName; new output kept as ${actualName(context, docUri, writeName)}")
        }
        // SAF has no portable atomic replace (stated, not hidden):
        // between delete and rename the data exists under the temp
        // name, so a failure here names that file instead of losing it.
        val renamed = try {
            DocumentsContract.renameDocument(resolver, docUri, finalName)
        } catch (_: Exception) { null }
        if (renamed == null) {
            throw IllegalStateException(
                "saved as ${actualName(context, docUri, writeName)} but could not rename to $finalName")
        }
        return actualName(context, renamed, finalName)
    }

    /** MIME type for a document about to be created under `fileName`.
     *
     *  Why this mapping exists (Dec 8, 2026): a documents provider keeps
     *  the requested display name only when its extension agrees with
     *  the MIME type passed to createDocument; on a mismatch the stock
     *  ExternalStorageProvider appends the MIME type's own extension.
     *  Every non-.json name used to go out as text/plain, so a CSV
     *  report asked for as "...csv" was really created on disk as
     *  "...csv.txt" (proven on the author's Device A: the Dec 8, 2026 report
     *  landed as compressor-report-20261208-060704.csv.txt while the
     *  app toasted the requested name). The type is therefore derived
     *  from the FINAL name (after any collision rename), so the name
     *  the app reports is the name on disk. Suffix chains count by
     *  their last extension ("name.headroom.json" is JSON). A name
     *  whose extension has no truthful text type (the .toon chains,
     *  extensionless custom names) gets application/octet-stream: it
     *  claims nothing about the content and carries no extension of
     *  its own for a provider to append. */
    fun mimeForName(fileName: String): String =
        when (fileName.substringAfterLast('.', "").lowercase()) {
            "csv" -> "text/csv"
            "json" -> "application/json"
            "txt" -> "text/plain"
            else -> "application/octet-stream"
        }

    /** "name.headroom.json" -> "name (2).headroom.json": the counter goes
     *  before the FIRST dot so the per-mode suffix chain stays intact. */
    private fun insertCounter(fileName: String, n: Int): String {
        val dot = fileName.indexOf('.')
        return if (dot < 0) "$fileName ($n)"
        else fileName.substring(0, dot) + " ($n)" + fileName.substring(dot)
    }

    /** Write a text blob (report / debug log) into the tree root. */
    fun writeTextAtRoot(
        context: Context, treeUri: Uri, fileName: String, text: String, collision: String
    ): String? {
        // 0395-0001: unique temp -- a shared report-tmp let a JSON
        // and CSV save interleave into each other's bytes.
        val tmp = File.createTempFile("report-", ".txt", context.cacheDir)
        tmp.writeText(text)
        val rootId = DocumentsContract.getTreeDocumentId(treeUri)
        return writeOutput(context, treeUri, rootId, fileName, tmp, collision)
    }
}
