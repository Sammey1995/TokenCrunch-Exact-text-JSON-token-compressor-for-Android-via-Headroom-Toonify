package com.samuelfalk.compressor
// Twin of python/test_utf16_paths.py: estimate admission must match the
// engine, or the UI promises counts compression will refuse.
import java.nio.charset.Charset
var fails = 0
fun check(n: String, ok: Boolean, d: String = "") {
    println((if (ok) "PASS " else "FAIL ") + n + if (d.isEmpty()) "" else " -- $d")
    if (!ok) fails++
}
fun refused(n: String, raw: ByteArray, code: String) {
    try { InputDecode.decode(raw); check("$n refused", false, "accepted!") }
    catch (e: InputDecode.Refused) { check("$n refused loud", e.code == code, e.code) }
}
fun main() {
    val t = "{\"a\": \"café 😀\", \"n\": 1}\r\n"
    val le = Charset.forName("UTF-16LE"); val be = Charset.forName("UTF-16BE")
    check("LE parity", InputDecode.decode(byteArrayOf(0xFF.toByte(), 0xFE.toByte()) + t.toByteArray(le)) == t)
    check("BE parity", InputDecode.decode(byteArrayOf(0xFE.toByte(), 0xFF.toByte()) + t.toByteArray(be)) == t)
    check("UTF8 parity", InputDecode.decode(t.toByteArray(Charsets.UTF_8)) == t)
    check("UTF8 BOM", InputDecode.decode(byteArrayOf(0xEF.toByte(), 0xBB.toByte(), 0xBF.toByte()) + t.toByteArray(Charsets.UTF_8)) == t)
    refused("BOM-less UTF-16LE", t.toByteArray(le), "binary-content")
    refused("BOM-less UTF-16BE", t.toByteArray(be), "binary-content")
    refused("binary garbage", ByteArray(1024) { (it % 256).toByte() }, "binary-content")
    refused("invalid UTF-8", "hello ".toByteArray() + byteArrayOf(0xFF.toByte()) + " world".toByteArray(), "invalid-utf-8")
    refused("UTF-32LE", byteArrayOf(0xFF.toByte(), 0xFE.toByte(), 0, 0) + t.toByteArray(Charset.forName("UTF-32LE")), "unsupported-encoding")
    refused("lone surrogate", byteArrayOf(0xFF.toByte(), 0xFE.toByte(), 0, 0xD8.toByte()), "invalid-utf-16le")
    refused("odd bytes", byteArrayOf(0xFF.toByte(), 0xFE.toByte(), 65), "invalid-utf-16le")
    println("FAILURES: $fails"); if (fails > 0) kotlin.system.exitProcess(1)
}
