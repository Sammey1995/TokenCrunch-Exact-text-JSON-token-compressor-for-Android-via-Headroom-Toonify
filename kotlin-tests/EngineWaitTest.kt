// EngineWaitTest — JVM tests for FIX-076's death-aware wait.
//
// These compile and run the REAL EngineWait.kt from the app source
// (no Android, no org.json in it, by design), against fake queues
// and fake process probes. What they cannot prove is named in
// NOTES.md: real pipes, a real CPython death and the UI text wait
// for the next build's Android 10-17 sweep and Device A first.
//
// Timing assertions use wide bounds on purpose: the claim under
// test is "death in about a second, not at the 120 s timeout", and
// a test that fails because a loaded build machine took 400 ms
// instead of 250 ms would teach people to ignore it.
package com.samuelfalk.compressor

import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread
import kotlin.system.exitProcess

private var passed = 0
private var failed = 0

private fun check(name: String, cond: Boolean, detail: String = "") {
    if (cond) { passed++; println("PASS  $name  $detail") }
    else { failed++; println("FAIL  $name  $detail") }
}

private fun <T> timed(block: () -> T): Pair<T, Long> {
    val t0 = System.nanoTime()
    val r = block()
    return r to (System.nanoTime() - t0) / 1_000_000
}

fun main() {
    // 1. The API34 shape: worker dies early, output ends, no result.
    //    v1.21 reported this at 120,000 ms as a timeout.
    run {
        val q = LinkedBlockingQueue<String>()
        val alive = AtomicBoolean(true); val ended = AtomicBoolean(false)
        thread { Thread.sleep(300); alive.set(false); ended.set(true) }
        val (r, ms) = timed {
            EngineWait.awaitResult(q, 120_000, { alive.get() }, { ended.get() })
        }
        check("early death is fast, honest death (not timeout)",
            r is EngineWaitOutcome.Died && r.cause == EngineDeathCause.OUTPUT_ENDED && ms < 5_000,
            "elapsed=${ms}ms of 120000ms timeout, outcome=$r")
    }

    // 2. Process exited but the pipe never quite closes: the drain
    //    grace expires and death is still declared, ~1 s, not 120 s.
    run {
        val q = LinkedBlockingQueue<String>()
        val alive = AtomicBoolean(true)
        thread { Thread.sleep(200); alive.set(false) }
        val (r, ms) = timed {
            EngineWait.awaitResult(q, 120_000, { alive.get() }, { false })
        }
        check("exited process, no EOF: death after bounded grace",
            r is EngineWaitOutcome.Died && r.cause == EngineDeathCause.PROCESS_EXITED &&
                ms in 900..6_000,
            "elapsed=${ms}ms outcome=$r")
    }

    // 3. EOF with the process still looking alive (closed stdout, or
    //    a garbled/partial line ended the reader): death at once —
    //    a worker that can never answer is not waited on.
    run {
        val q = LinkedBlockingQueue<String>()
        val ended = AtomicBoolean(false)
        thread { Thread.sleep(200); ended.set(true) }
        val (r, ms) = timed {
            EngineWait.awaitResult(q, 120_000, { true }, { ended.get() })
        }
        check("EOF without result, process alive: death",
            r is EngineWaitOutcome.Died && r.cause == EngineDeathCause.OUTPUT_ENDED && ms < 5_000,
            "elapsed=${ms}ms outcome=$r")
    }

    // 4. Result-then-death: the line was queued, then EOF. The
    //    finished, verified result must win.
    run {
        val q = LinkedBlockingQueue<String>()
        q.offer("OK")
        val r = EngineWait.awaitResult(q, 120_000, { false }, { true })
        check("result queued before EOF: success",
            r is EngineWaitOutcome.Result && r.value == "OK", "outcome=$r")
    }

    // 5. The harder race: process dead, reader still draining the
    //    pipe, result lands inside the grace. Success, not death.
    run {
        val q = LinkedBlockingQueue<String>()
        thread { Thread.sleep(400); q.offer("OK-late") }
        val (r, ms) = timed {
            EngineWait.awaitResult(q, 120_000, { false }, { false })
        }
        check("result drained during death grace: success",
            r is EngineWaitOutcome.Result && r.value == "OK-late",
            "elapsed=${ms}ms outcome=$r")
    }

    // 6. Slow but alive: gets its full timeout and completes. This
    //    is the "never raise / never shorten" guard in miniature —
    //    a healthy long file must notice nothing.
    run {
        val q = LinkedBlockingQueue<String>()
        thread { Thread.sleep(1_500); q.offer("slow-OK") }
        val (r, ms) = timed {
            EngineWait.awaitResult(q, 10_000, { true }, { false })
        }
        check("slow alive job completes",
            r is EngineWaitOutcome.Result && r.value == "slow-OK" && ms >= 1_400,
            "elapsed=${ms}ms outcome=$r")
    }

    // 7. A real timeout still reports timeout, at the timeout.
    run {
        val q = LinkedBlockingQueue<String>()
        val (r, ms) = timed {
            EngineWait.awaitResult(q, 1_200, { true }, { false })
        }
        check("alive and silent: timeout, at the deadline",
            r is EngineWaitOutcome.TimedOut && ms in 1_150..4_000,
            "elapsed=${ms}ms outcome=${r.javaClass.simpleName}")
    }

    // 8. Resend rule: sent file jobs never, read-only yes, unsent
    //    always, unknown shapes fail closed.
    check("sent file job not resent",
        !EngineWait.jobMayBeResentAfterDeath(setOf("input_path", "output_path", "mode"), true))
    check("unsent file job may be sent to fresh worker",
        EngineWait.jobMayBeResentAfterDeath(setOf("input_path", "output_path", "mode"), false))
    check("selftest/gate/count resent",
        EngineWait.jobMayBeResentAfterDeath(setOf("selftest"), true) &&
            EngineWait.jobMayBeResentAfterDeath(setOf("gate_toon", "json"), true) &&
            EngineWait.jobMayBeResentAfterDeath(setOf("count_path"), true))
    check("unknown job shape fails closed",
        !EngineWait.jobMayBeResentAfterDeath(setOf("future_thing"), true))
    check("read-only name cannot smuggle an output_path",
        !EngineWait.jobMayBeResentAfterDeath(setOf("count_path", "output_path"), true))

    // 9. Recovery: second death, no loop — exactly two attempts and
    //    one restart, and the second death is the answer.
    run {
        var attempts = 0; var restarts = 0
        val out = EngineWait.runWithSingleRecovery(
            attempt = { attempts++; "died-$attempts" },
            isDeath = { it.startsWith("died") },
            mayResend = { true },
            restart = { restarts++; true }
        )
        check("second death: one restart, one resend, no loop",
            attempts == 2 && restarts == 1 && out.result == "died-2" && out.jobResent,
            "attempts=$attempts restarts=$restarts result=${out.result}")
    }

    // 10. Sent file job: worker still restarted for the app, job not
    //     re-run, original death reported.
    run {
        var attempts = 0; var restarts = 0
        val out = EngineWait.runWithSingleRecovery(
            attempt = { attempts++; "died" },
            isDeath = { it == "died" },
            mayResend = { false },
            restart = { restarts++; true }
        )
        check("file death: restarted, not resent",
            attempts == 1 && restarts == 1 && out.restartSucceeded && !out.jobResent)
    }

    // 11. Restart fails: no resend into nothing. Healthy job: no
    //     restart machinery touched at all.
    run {
        var attempts = 0
        val out = EngineWait.runWithSingleRecovery(
            attempt = { attempts++; "died" }, isDeath = { true },
            mayResend = { true }, restart = { false }
        )
        check("failed restart: no resend",
            attempts == 1 && out.restartAttempted && !out.restartSucceeded && !out.jobResent)
        var restarts = 0
        val ok = EngineWait.runWithSingleRecovery(
            attempt = { "OK" }, isDeath = { false },
            mayResend = { true }, restart = { restarts++; true }
        )
        check("healthy job: recovery untouched",
            ok.result == "OK" && restarts == 0 && !ok.restartAttempted)
    }

    // 12. Stderr tail: bounded lines/chars, newest words survive,
    //     control bytes sanitized, empty stays empty.
    run {
        val spew = (1..500).joinToString("\n") { "line $it " + "x".repeat(80) } +
            "\n\u0000\u001B[31mFINAL ERROR: MemoryError\u0007\n\n"
        val tail = EngineWait.boundedStderrTail(spew.toByteArray(Charsets.UTF_8))
        check("stderr tail bounded",
            tail.length <= EngineWait.STDERR_TAIL_MAX_CHARS &&
                tail.lines().size <= EngineWait.STDERR_TAIL_MAX_LINES,
            "chars=${tail.length} lines=${tail.lines().size}")
        check("stderr tail keeps the actual error, sanitized",
            tail.contains("FINAL ERROR: MemoryError") &&
                tail.none { it.isISOControl() && it != '\n' })
        check("empty stderr stays empty",
            EngineWait.boundedStderrTail(ByteArray(0)).isEmpty() &&
                EngineWait.boundedStderrTail("\n\n  \n".toByteArray()).isEmpty())
        val bad = EngineWait.boundedStderrTail(
            byteArrayOf(0xFF.toByte(), 0xFE.toByte()) + " boom".toByteArray())
        check("invalid UTF-8 does not throw", bad.contains("boom"), "tail=$bad")
    }

    // 13. A REAL subprocess that dies: real Process.isAlive, real
    //     pipe EOF (the reader here is three lines standing in for
    //     Engine's, which needs Android JSON; the wait under test is
    //     the app's own). Exit code obtainable afterwards, as
    //     Engine.deathResult relies on.
    run {
        val proc = ProcessBuilder("sh", "-c", "sleep 0.3; exit 42").start()
        val ended = AtomicBoolean(false)
        thread {
            try { proc.inputStream.bufferedReader().forEachLine { } }
            catch (_: Exception) { } finally { ended.set(true) }
        }
        val q = LinkedBlockingQueue<String>()
        val (r, ms) = timed {
            EngineWait.awaitResult(q, 120_000, { proc.isAlive }, { ended.get() })
        }
        val code = if (proc.isAlive) null else proc.exitValue()
        check("real subprocess death: fast, exit code 42",
            r is EngineWaitOutcome.Died && ms < 5_000 && code == 42,
            "elapsed=${ms}ms of 120000ms, outcome=$r, exit=$code")
    }

    println("\n$passed passed, $failed failed")
    if (failed > 0) exitProcess(1)
}
