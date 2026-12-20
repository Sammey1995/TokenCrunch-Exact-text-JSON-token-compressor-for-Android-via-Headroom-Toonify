// EngineExtract — FIX-075 content-hash extraction (panel, Dec 18, 2026).
//
// Why this replaces the versionCode stamp: FIX-075's own history is
// devices secretly running an old engine because a stamp said "done".
// A versionCode stamp still cannot see a same-version rebuild, a
// partial extraction interrupted by a kill, a corrupted or edited
// file, or an extra stale file shadowing the new tree. So trust is
// earned from BYTES, every process start:
//
//   1. Hash the bundled zip's actual entries (names, sizes, per-file
//      SHA-256, directory shape) — not the archive file, whose
//      container bytes can change without the engine changing, and
//      not a manifest someone must remember to refresh.
//   2. Hash the extracted tree the same way. Equal means the tree IS
//      the bundled engine, whatever any stamp claims; the stamp is
//      then just a record of the proven hash.
//   3. Otherwise extract into a staging sibling (same filesystem),
//      verify the staging hash, promote by rename, and write the
//      stamp LAST. A kill anywhere leaves either the old complete
//      tree or the new complete tree — never a half tree with a stamp
//      vouching for it. The old tree is deleted only after promotion.
//
// Pure JVM on purpose (no Android types): the zip arrives as a
// supplier, so EngineExtractTest proves corruption, partial trees,
// same-version rebuilds and zip-slip on the desktop, and Engine.kt
// only wires assets to it.
package com.samuelfalk.compressor

import java.io.File
import java.io.InputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipInputStream

object EngineExtract {

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes)
            .joinToString("") { "%02x".format(it) }

    private fun sha256(input: InputStream): Pair<String, Long> {
        val digest = MessageDigest.getInstance("SHA-256")
        var size = 0L
        val buf = ByteArray(64 * 1024)
        while (true) {
            val n = input.read(buf)
            if (n < 0) break
            digest.update(buf, 0, n); size += n
        }
        return digest.digest().joinToString("") { "%02x".format(it) } to size
    }

    /** One aggregate over sorted "kind path size hash" lines. Sorting
     *  is what makes zip order and filesystem walk order irrelevant;
     *  including directories (explicit plus every parent) means a
     *  missing empty directory is drift too, not a shrug. */
    private fun aggregate(files: Map<String, Pair<String, Long>>, dirs: Set<String>): String {
        val lines = ArrayList<String>()
        for (d in dirs) if (d.isNotEmpty()) lines.add("d $d")
        for ((path, hs) in files) lines.add("f $path ${hs.second} ${hs.first}")
        lines.sort()
        return sha256(lines.joinToString("\n").toByteArray(Charsets.UTF_8))
    }

    private fun parentsOf(path: String): List<String> {
        val out = ArrayList<String>()
        var p = path.substringBeforeLast('/', "")
        while (p.isNotEmpty()) { out.add(p); p = p.substringBeforeLast('/', "") }
        return out
    }

    /** Hash of a zip's entries. Entry names are validated here too,
     *  so a crafted asset is refused before anything is written. */
    fun zipHash(openZip: () -> InputStream): String {
        val files = HashMap<String, Pair<String, Long>>()
        val dirs = HashSet<String>()
        ZipInputStream(openZip()).use { zip ->
            var entry = zip.nextEntry
            while (entry != null) {
                val name = entry.name.trimEnd('/')
                require(name.isNotEmpty() && !name.startsWith("/") &&
                    name.split('/').none { it == ".." || it == "." || it.isEmpty() }) {
                    "unsafe zip entry name: ${entry.name}"
                }
                dirs.addAll(parentsOf(name))
                if (entry.isDirectory) dirs.add(name)
                else {
                    require(files.put(name, sha256(zip)) == null) {
                        "duplicate zip entry: $name" // two truths for one path
                    }
                }
                entry = zip.nextEntry
            }
        }
        return aggregate(files, dirs)
    }

    /** Hash of an extracted tree, or null when it does not exist.
     *  Only the stamp itself is excluded — legacy stamps and stray
     *  files are drift and force a clean re-extraction, which is the
     *  point: the tree must be exactly the bundled engine. */
    fun treeHash(dir: File, stampName: String): String? {
        if (!dir.isDirectory) return null
        val files = HashMap<String, Pair<String, Long>>()
        val dirs = HashSet<String>()
        dir.walkTopDown().forEach { f ->
            if (f == dir) return@forEach
            val rel = f.relativeTo(dir).path.replace(File.separatorChar, '/')
            if (f.isDirectory) dirs.add(rel)
            else if (rel != stampName) files[rel] = f.inputStream().use { sha256(it) }
        }
        return aggregate(files, dirs)
    }

    private fun extract(openZip: () -> InputStream, dest: File) {
        // Zip-slip guard, kept from the original Engine.kt: entry
        // names come from the zip, not from us, so each is resolved
        // against the canonical destination and any escape refuses.
        val destCanon = dest.canonicalFile
        ZipInputStream(openZip()).use { zip ->
            var entry = zip.nextEntry
            while (entry != null) {
                val out = File(dest, entry.name).canonicalFile
                require(out.path == destCanon.path ||
                    out.path.startsWith(destCanon.path + File.separator)) {
                    "zip entry ${entry.name} escapes its target directory"
                }
                if (entry.isDirectory) out.mkdirs()
                else {
                    out.parentFile?.mkdirs()
                    out.outputStream().use { zip.copyTo(it) }
                }
                entry = zip.nextEntry
            }
        }
    }

    private fun move(from: File, to: File) {
        try {
            Files.move(from.toPath(), to.toPath(), StandardCopyOption.ATOMIC_MOVE)
        } catch (_: Exception) {
            // Same-filesystem rename is atomic on Android/Linux even
            // without the flag; the flag only fails on filesystems
            // that cannot promise it, where a plain move still beats
            // copying a tree into place file by file.
            Files.move(from.toPath(), to.toPath())
        }
    }

    /** Make [dest] exactly the bundled zip; return the proven hash.
     *  Throws rather than ever running an unverified tree. */
    fun ensure(dest: File, stampName: String, openZip: () -> InputStream): String {
        val expected = zipHash(openZip)
        if (treeHash(dest, stampName) == expected) {
            // Bytes already prove it (including a crash between
            // promotion and stamp last time); record the hash.
            val stamp = File(dest, stampName)
            if (!stamp.isFile || stamp.readText().trim() != expected) {
                stamp.writeText(expected + "\n")
            }
            return expected
        }
        val parent = dest.absoluteFile.parentFile
        parent.mkdirs()
        val id = UUID.randomUUID().toString()
        val staging = File(parent, ".${dest.name}-staging-$id")
        val old = File(parent, ".${dest.name}-old-$id")
        try {
            staging.mkdirs()
            extract(openZip, staging)
            check(treeHash(staging, stampName) == expected) {
                "extracted staging tree does not hash to the bundled engine"
            }
            val hadOld = dest.exists()
            if (hadOld) move(dest, old)
            try {
                move(staging, dest)
            } catch (e: Exception) {
                if (hadOld && !dest.exists()) move(old, dest) // never leave nothing
                throw e
            }
            // Stamp LAST: it records a promotion that already happened
            // and a hash that was already verified, so it can never
            // vouch for a tree that is not there.
            File(dest, stampName).writeText(expected + "\n")
            if (hadOld) old.deleteRecursively()
            return expected
        } finally {
            if (staging.exists()) staging.deleteRecursively()
        }
    }
}
