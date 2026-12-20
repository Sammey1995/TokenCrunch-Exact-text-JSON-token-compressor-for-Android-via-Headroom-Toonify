// 0308/0287 JVM tests: capped copy + unique save names (why: data-loss
// rules must be proven, not eyeballed; SAF wiring is compile+device).
package com.samuelfalk.compressor
import java.io.*
fun main() {
    var p = 0; var f = 0
    fun check(n: String, ok: Boolean, d: String = "") {
        if (ok) { p++; println("PASS $n") } else { f++; println("FAIL $n $d") } }
    val dir = createTempDir("guards")
    // Lying provider: 1 MB stream, cap 1001
    val t = File(dir, "a")
    val n = FileGuards.copyCapped(ByteArrayInputStream(ByteArray(1_000_000) { 7 }), t, 1001)
    check("0308 cap", n == 1001L && t.length() == 1001L, "$n")
    val t2 = File(dir, "b")
    check("0308 small exact", FileGuards.copyCapped(ByteArrayInputStream("hi".toByteArray()), t2, 1001) == 2L && t2.readText() == "hi")
    check("0308 empty", FileGuards.copyCapped(ByteArrayInputStream(ByteArray(0)), File(dir,"c"), 10) == 0L)
    val outs = listOf(Triple("logs","logs.toon",""), Triple("rows","rows.toon",""), Triple("logs","logs.toon",""))
    val names = FileGuards.uniqueSaveNames("mine", "txt", outs)
    check("0287 custom multi unique", names.toSet().size == 3 && names[0] == "mine-logs.txt" && names[1] == "mine-rows.txt", "$names")
    check("0287 custom format", FileGuards.uniqueSaveNames("mine","custom",outs).toSet().size == 3)
    check("0287 single unchanged", FileGuards.uniqueSaveNames("mine","txt",outs.take(1)) == listOf("mine.txt"))
    check("0287 auto dup", FileGuards.uniqueSaveNames(null,"txt",outs).toSet().size == 3)
    check("0287 diff dirs keep name",
        FileGuards.uniqueSaveNames(null,"txt",listOf(Triple("a","a.toon","x"),Triple("a","a.toon","y"))) == listOf("a.txt","a.txt"))
    check("0287 hostile base", !FileGuards.uniqueSaveNames("m","txt",
        listOf(Triple("../evil","e",""),Triple("b","b",""))).any { it.contains('/') })
    println("TOTAL PASS=$p FAIL=$f"); if (f > 0) kotlin.system.exitProcess(1)
}
