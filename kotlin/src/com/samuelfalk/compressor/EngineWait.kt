// EngineWait — the death-aware wait, recovery and reporting rules for
// the engine worker (FIX-076, Dec 17, 2026; unshipped next-build
// source, NOT part of v1.21).
//
// Why this is its own file with no Android and no org.json in it:
// the rules that were wrong are pure timing/race rules — "a worker
// that died at second 3 is not a 120-second timeout", "a result the
// reader had already queued still counts", "restart once, never
// loop" — and timing rules that can only be tested on a phone tend
// not to be tested at all. Keeping them generic over the result
// type lets the JVM test harness compile and run THIS code (not a
// simulation of it) against fake queues and fake processes, while
// Engine.kt keeps everything that really needs Android: spawning
// the CPython payload, the pipes, the JSON protocol.
//
// The failure this fixes (API34 diagnostic, Dec 17, 2026): runJob
// checked isAlive before writing, then blocked in one
// queue.poll(120 s). A worker that died seconds in (proven absent
// from ps at +34/+71/+120 s, app at 0 CPU) was therefore reported,
// two minutes later, as "timed out and was restarted" — wrong
// cause, wrong timing, and no restart had happened either. The
// timeout itself was never the problem (a healthy selftest runs
// ~10x under it) and is NOT raised here; the wait just has to look
// at the worker while it waits.
package com.samuelfalk.compressor

import java.util.concurrent.BlockingQueue
import java.util.concurrent.TimeUnit

/** How a worker was found dead. The two are kept apart because they
 *  mean different things in a bug report: PROCESS_EXITED is the
 *  operating system saying the interpreter is gone (an exit code
 *  usually exists), while OUTPUT_ENDED is the result pipe closing
 *  or becoming unparseable — which also covers a process that is
 *  technically still alive but can never answer another job. */
enum class EngineDeathCause { PROCESS_EXITED, OUTPUT_ENDED }

/** The three honest endings of a wait. A sealed type, rather than a
 *  nullable result, is the point: the old code's whole bug was that
 *  "no result" had only one name (timeout), so death wore it too. */
sealed class EngineWaitOutcome<T> {
    data class Result<T>(val value: T) : EngineWaitOutcome<T>()
    data class Died<T>(val cause: EngineDeathCause) : EngineWaitOutcome<T>()
    class TimedOut<T> : EngineWaitOutcome<T>()
}

object EngineWait {

    // 250 ms between looks at the worker. queue.poll(slice) BLOCKS
    // for the slice (it wakes the instant a result lands), so this
    // is four cheap isAlive/flag reads a second, not a busy loop —
    // invisible next to the CPython work being waited on, and it
    // bounds death detection to a quarter second instead of the
    // full timeout. A 1 s slice would also fix the bug; 250 ms
    // simply makes "died" feel immediate in the UI for no real cost.
    const val POLL_MS = 250L

    // How long a DEAD process gets for its reader thread to finish
    // draining the pipe before death is declared. This grace exists
    // for one specific race: the worker writes its result line,
    // flushes, and dies; isAlive goes false while those bytes are
    // still in the pipe or still being parsed. Declaring death on
    // the first isAlive=false would throw away a finished, verified
    // result. One second is far more than draining one small JSON
    // line needs, and still nothing next to a 120 s/1800 s timeout.
    // (EOF needs no grace — see awaitResult.)
    const val DEATH_GRACE_MS = 1000L

    /**
     * Wait up to [timeoutMs] for this job's result, watching the
     * worker the whole time.
     *
     * [queue] must be the ONE job's queue (Engine routes result
     * lines by job_id before queueing), so anything in it is by
     * construction the matching result — that is what makes
     * "drain the queue before declaring death" safe: a stale result
     * for some other job can never be sitting in here to be mistaken
     * for success. A partial or garbled line never reaches the queue
     * at all (the reader's JSON parse fails first and the reader
     * ends), so it surfaces as OUTPUT_ENDED, never as a result.
     *
     * [outputEnded] is the reader thread's "I am finished" flag:
     * clean EOF, a closed stream, or an unparseable line. Because
     * the reader queues every line it parsed BEFORE setting it (same
     * thread, in order), outputEnded=true plus an empty queue is
     * proof no result is coming — death can be declared at once,
     * with no grace, even if the process object still looks alive
     * (a worker that closed its stdout can never answer again).
     *
     * The timeout is the caller's, unchanged: a slow but alive
     * worker gets every millisecond of it. The deadline runs on
     * nanoTime so a wall-clock jump (NTP, user changing the clock)
     * can neither stretch nor cut the wait.
     */
    fun <T> awaitResult(
        queue: BlockingQueue<T>,
        timeoutMs: Long,
        isAlive: () -> Boolean,
        outputEnded: () -> Boolean,
        pollMs: Long = POLL_MS,
        deathGraceMs: Long = DEATH_GRACE_MS
    ): EngineWaitOutcome<T> {
        require(timeoutMs > 0) { "timeoutMs must be positive" }
        require(pollMs > 0) { "pollMs must be positive" }
        val deadlineNanos = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(timeoutMs)
        // When the process was FIRST seen dead; null while it lives.
        // The grace clock runs from first sighting, so a process
        // that stays dead cannot keep resetting its own reprieve.
        var deadSinceNanos: Long? = null

        while (true) {
            val remainingMs =
                TimeUnit.NANOSECONDS.toMillis(deadlineNanos - System.nanoTime())
            if (remainingMs <= 0) {
                // Deadline. One last non-blocking drain first: a
                // result that landed in the final instant was still
                // produced inside the caller's timeout in every way
                // that matters, and discarding finished work on a
                // photo-finish helps nobody. After that, a worker
                // known dead is reported dead rather than timed out
                // — the deadline expiring does not make the timeout
                // story true.
                queue.poll()?.let { return EngineWaitOutcome.Result(it) }
                if (outputEnded()) return EngineWaitOutcome.Died(EngineDeathCause.OUTPUT_ENDED)
                if (!isAlive()) return EngineWaitOutcome.Died(EngineDeathCause.PROCESS_EXITED)
                return EngineWaitOutcome.TimedOut()
            }

            // Block for at most one slice (and never past the
            // deadline). A result wakes this immediately, so the
            // slicing costs a healthy job nothing at all.
            val sliceMs = minOf(pollMs, remainingMs)
            queue.poll(sliceMs, TimeUnit.MILLISECONDS)
                ?.let { return EngineWaitOutcome.Result(it) }

            if (outputEnded()) {
                // The reader is finished, so the queue now holds
                // everything that will ever arrive for this job:
                // drain it once (the result-then-death race, where
                // the line was queued just before EOF), and only an
                // empty queue is death.
                queue.poll()?.let { return EngineWaitOutcome.Result(it) }
                return EngineWaitOutcome.Died(EngineDeathCause.OUTPUT_ENDED)
            }

            if (!isAlive()) {
                val now = System.nanoTime()
                val since = deadSinceNanos
                if (since == null) {
                    // First sighting: start the drain grace and keep
                    // waiting — the reader may still be parsing the
                    // result line out of the pipe (see DEATH_GRACE_MS).
                    // Normally EOF arrives within milliseconds and
                    // the branch above settles it long before the
                    // grace runs out; the grace is the backstop for a
                    // pipe/reader that never quite closes.
                    deadSinceNanos = now
                } else if (TimeUnit.NANOSECONDS.toMillis(now - since) >= deathGraceMs) {
                    queue.poll()?.let { return EngineWaitOutcome.Result(it) }
                    return EngineWaitOutcome.Died(EngineDeathCause.PROCESS_EXITED)
                }
            } else {
                // Alive (again is impossible for a real process, but
                // clearing keeps the state machine honest if a probe
                // ever flickers): no death clock running.
                deadSinceNanos = null
            }
        }
    }

    /**
     * May this job be sent again after the worker died?
     *
     * The line is drawn at side effects, from the app_engine.py
     * protocol as shipped:
     *
     * - A job that was never SENT (the worker was already dead, or
     *   absent, before the write) has done nothing anywhere, so any
     *   job may be sent to the fresh worker. Without this, the first
     *   file after a death would fail for a death that predated it.
     * - selftest / gate_toon / count_path are read-only: versions
     *   and gate IDs, encoding a JSON text handed over in the job
     *   itself, counting tokens in a file it only reads. Re-running
     *   one cannot observe or disturb anything the dead attempt did.
     * - A file job (input_path/output_path) that WAS sent is never
     *   re-run here. The engine writes output_path with a plain
     *   truncating open() — not a temp-file-plus-rename — so a death
     *   mid-job can leave a partial file, and this layer cannot know
     *   how far the dead worker got. Just as important, a worker
     *   that died ON a file may have died BECAUSE of that file
     *   (memory, a native crash in a codec); silently feeding the
     *   same file to the fresh worker risks killing it too and
     *   turns one file's honest error into a batch of them. The
     *   app's long-standing contract stands: that file gets the
     *   engine-died error, the worker is restarted, the batch goes
     *   on with the NEXT file. the author re-running the file himself is
     *   a decision with a human in it; this code does not make it.
     * - An unknown job shape fails closed (not resent): a future
     *   protocol addition must opt in here deliberately, with its
     *   side effects thought through, rather than inheriting retry.
     */
    fun jobMayBeResentAfterDeath(jobKeys: Set<String>, jobSent: Boolean): Boolean {
        if (!jobSent) return true
        if ("output_path" in jobKeys || "input_path" in jobKeys) return false
        return "selftest" in jobKeys || "gate_toon" in jobKeys || "count_path" in jobKeys
    }

    /** What one recovery pass did, so the caller can say it plainly
     *  in the result instead of the UI having to guess whether a
     *  restart happened (the old timeout message claimed one that
     *  never did). */
    data class RecoveryOutcome<T>(
        val result: T,
        val restartAttempted: Boolean,
        val restartSucceeded: Boolean,
        val jobResent: Boolean
    )

    /**
     * Run [attempt]; on death, restart the worker ONCE and, only if
     * [mayResend] allows it, send the job ONCE more.
     *
     * There is deliberately no loop in here. A worker that dies,
     * is restarted, and dies again on the same work is telling us
     * something (the file, the device, the payload) that a third
     * spawn would only repeat more slowly — the second death is
     * reported as-is. The restart still happens for a job that may
     * not be resent (a sent file job): recovery is for the APP and
     * the next file, not only for this job.
     *
     * [restart] receives the death result so Engine can tell WHICH
     * worker generation died: with concurrent callers (the port
     * gates beside a batch), another caller may already have
     * replaced that generation, and restarting again would kill a
     * healthy fresh worker. "Already replaced" counts as success.
     */
    fun <T> runWithSingleRecovery(
        attempt: () -> T,
        isDeath: (T) -> Boolean,
        mayResend: (T) -> Boolean,
        restart: (T) -> Boolean
    ): RecoveryOutcome<T> {
        val first = attempt()
        if (!isDeath(first)) {
            return RecoveryOutcome(first, restartAttempted = false,
                restartSucceeded = false, jobResent = false)
        }
        val restarted = restart(first)
        if (!restarted || !mayResend(first)) {
            return RecoveryOutcome(first, restartAttempted = true,
                restartSucceeded = restarted, jobResent = false)
        }
        // The one resend. Whatever it returns — success, a real
        // timeout, or a second death — is the answer; nothing here
        // spawns a third worker for this job.
        val second = attempt()
        return RecoveryOutcome(second, restartAttempted = true,
            restartSucceeded = true, jobResent = true)
    }

    // Bounds for the stderr tail that rides in a death report. The
    // tail is evidence for the author (a traceback's last lines, a
    // loader complaint), and it lands in UI text and batch results,
    // so it must stay a tail: a worker that spewed megabytes before
    // dying must not dump them into a result line or a report file.
    const val STDERR_TAIL_MAX_CHARS = 500
    const val STDERR_TAIL_MAX_LINES = 6

    /**
     * The last useful lines of [bytes] (Engine reads only the end of
     * engine-stderr.txt, so this never sees an unbounded file
     * either), made safe to show.
     *
     * Sanitizing matters because stderr is not trusted text: a
     * native crash can leave NULs and escape sequences in it, and
     * control characters in a UI string or a JSON report help no
     * one. Printable text and line breaks survive; everything else
     * becomes a space. Invalid UTF-8 decodes to the replacement
     * character rather than throwing — evidence with a scar beats
     * no evidence. Blank lines are dropped so the six lines kept
     * are six lines that say something, and the character cap is
     * applied LAST, from the end, so the newest words (usually the
     * actual error) are the ones that survive truncation.
     */
    fun boundedStderrTail(bytes: ByteArray): String {
        if (bytes.isEmpty()) return ""
        val text = String(bytes, Charsets.UTF_8)
        val cleaned = buildString(text.length) {
            for (c in text) {
                when {
                    c == '\n' -> append('\n')
                    c == '\t' || c == '\r' -> append(' ')
                    c.isISOControl() -> append(' ')
                    else -> append(c)
                }
            }
        }
        val lines = cleaned.lines().map { it.trim() }.filter { it.isNotEmpty() }
        if (lines.isEmpty()) return ""
        val tail = lines.takeLast(STDERR_TAIL_MAX_LINES).joinToString("\n")
        return if (tail.length <= STDERR_TAIL_MAX_CHARS) tail
        else "…" + tail.takeLast(STDERR_TAIL_MAX_CHARS - 1)
    }
}
