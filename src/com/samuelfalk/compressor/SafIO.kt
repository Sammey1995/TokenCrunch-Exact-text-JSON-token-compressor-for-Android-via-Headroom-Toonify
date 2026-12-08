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
        fun walk(dirId: String, prefix: String) {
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
                        walk(id, if (prefix.isEmpty()) name else "$prefix/$name")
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

    /** Find-or-create a subdirectory chain under the tree root; returns
     *  the final directory's document ID. Used by preserve-structure. */
    fun ensureDir(context: Context, treeUri: Uri, relativeDir: String): String {
        var currentId = DocumentsContract.getTreeDocumentId(treeUri)
        if (relativeDir.isEmpty()) return currentId
        for (segment in relativeDir.split("/")) {
            if (segment.isEmpty()) continue
            val existing = findChild(context, treeUri, currentId, segment)
            if (existing != null) {
                currentId = existing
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
        if (existing != null) {
            when (collision) {
                "skip" -> return null
                "overwrite" -> {
                    val existingUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, existing)
                    DocumentsContract.deleteDocument(resolver, existingUri)
                }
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
        val mime = if (finalName.endsWith(".json")) "application/json" else "text/plain"
        val docUri = DocumentsContract.createDocument(resolver, parentUri, mime, finalName)
            ?: throw IllegalStateException("could not create $finalName")
        resolver.openOutputStream(docUri)?.use { out ->
            source.inputStream().use { it.copyTo(out) }
        } ?: throw IllegalStateException("could not open $finalName for writing")
        return finalName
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
        val tmp = File(context.cacheDir, "report-tmp.txt")
        tmp.writeText(text)
        val rootId = DocumentsContract.getTreeDocumentId(treeUri)
        return writeOutput(context, treeUri, rootId, fileName, tmp, collision)
    }
}
