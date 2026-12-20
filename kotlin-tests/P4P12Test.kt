// P4-P12 pure-JVM regressions (0289/0290/0311/0362/0396/0399).
package com.samuelfalk.compressor
fun main() {
    var f = 0
    fun check(n: String, ok: Boolean) { println((if (ok) "PASS " else "FAIL ") + n); if (!ok) f++ }
    check("0362 false BOM", !InputDecode.hadBom("！x".toByteArray(Charsets.UTF_8)))
    check("0362 true BOM", InputDecode.hadBom(byteArrayOf(0xEF.toByte(),0xBB.toByte(),0xBF.toByte(),0x61)))
    val cjk = OutputNaming.sanitizeCustomName("漢".repeat(100))!!
    check("0289 CJK bytes", cjk.toByteArray(Charsets.UTF_8).size <= 180)
    val emoji = OutputNaming.sanitizeCustomName("a".repeat(178) + "😀")!!
    check("0289 no split surrogate", emoji.none { Character.isSurrogate(it) } || emoji.contains("😀"))
    check("0289 hidden", OutputNaming.automaticBase(".json") == "file")
    check("0289 long auto", OutputNaming.automaticBase("x".repeat(250)+".json").toByteArray().size <= 180)
    check("0396 staging", !FileGuards.stagingName(1, "a/b".repeat(80)).contains("/"))
    val r = FileResult("a\rb", "OK", inputEncoding="utf-16le-bom", inputFormat="json",
        outputForm="toon", stages=listOf("s1"))
    val csv = ReportBuilder.toCsv(listOf(r))
    check("0399 CR quoted", csv.contains("\"a\rb\""))
    check("0311 cols", csv.contains("input_encoding") && csv.contains("utf-16le-bom") && csv.contains("stages"))
    val log = DebugLog.render(listOf(FileResult("x","ERROR",reason="漢".repeat(300_000))), "e")
    check("0290 byte cap", log.toByteArray(Charsets.UTF_8).size <= 512*1024)
    println("TOTAL FAIL=$f"); if (f > 0) kotlin.system.exitProcess(1)
}
