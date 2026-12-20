// EngineExtractTest — FIX-075 content-hash extraction (Dec 18, 2026).
// Compiles the REAL EngineExtract.kt (pure JVM by design). Each case
// is a way the old stamp lied: corruption under a valid stamp, a
// partial tree, a same-version rebuild, a stray stale file, a crash
// between promotion and stamp, and a crafted zip-slip asset.
package com.samuelfalk.compressor

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.system.exitProcess

private var passed = 0
private var failed = 0
private fun check(name: String, cond: Boolean) {
    if (cond) { passed++; println("PASS  $name") }
    else { failed++; println("FAIL  $name") }
}

private fun zipOf(entries: Map<String, String>): ByteArray {
    val bytes = ByteArrayOutputStream()
    ZipOutputStream(bytes).use { zip ->
        for ((name, text) in entries) {
            zip.putNextEntry(ZipEntry(name))
            if (!name.endsWith("/")) zip.write(text.toByteArray())
            zip.closeEntry()
        }
    }
    return bytes.toByteArray()
}

fun main() {
    val root = Files.createTempDirectory("engine-extract-test").toFile()
    val dest = File(root, "code")
    val v1 = zipOf(mapOf("app_engine.py" to "v1", "toon2/encoder.py" to "enc1", "empty/" to ""))
    val v2 = zipOf(mapOf("app_engine.py" to "v2-same-version", "toon2/encoder.py" to "enc1", "empty/" to ""))
    fun ensure(zip: ByteArray) = EngineExtract.ensure(dest, ".code-sha256") { ByteArrayInputStream(zip) }

    val h1 = ensure(v1)
    check("fresh extract + stamp is the proven hash",
        File(dest, "app_engine.py").readText() == "v1" &&
        File(dest, ".code-sha256").readText().trim() == h1)
    check("unchanged bytes are a no-op proof", ensure(v1) == h1)

    File(dest, "toon2/encoder.py").writeText("corrupted")
    check("corruption under a valid stamp repairs",
        ensure(v1) == h1 && File(dest, "toon2/encoder.py").readText() == "enc1")

    File(dest, "app_engine.py").delete()
    check("partial tree (kill mid-extract) repairs",
        ensure(v1) == h1 && File(dest, "app_engine.py").isFile)

    File(dest, "stale.py").writeText("old shadow")
    ensure(v1)
    check("stray stale file is drift, removed", !File(dest, "stale.py").exists())

    val h2 = ensure(v2)
    check("same-version rebuild lands (the versionCode hole)",
        h2 != h1 && File(dest, "app_engine.py").readText() == "v2-same-version")

    File(dest, ".code-sha256").delete() // crash between promotion and stamp
    check("proven tree without stamp is accepted and re-stamped",
        ensure(v2) == h2 && File(dest, ".code-sha256").readText().trim() == h2)

    File(dest, ".code-sha256").writeText("lies\n")
    check("a lying stamp never vouches; bytes decide",
        ensure(v2) == h2 && File(dest, ".code-sha256").readText().trim() == h2)

    val evil = zipOf(mapOf("../escape.py" to "x"))
    val refused = try { ensure(evil); false } catch (_: Exception) { true }
    check("zip-slip refused and old tree intact",
        refused && File(dest, "app_engine.py").readText() == "v2-same-version" &&
        !File(root, "escape.py").exists())
    check("no staging/old litter",
        root.listFiles()!!.none { it.name.contains("staging") || it.name.contains("-old-") })

    println("EngineExtract: $passed PASS / $failed FAIL")
    if (failed > 0) exitProcess(1)
}
