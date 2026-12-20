package com.samuelfalk.compressor

import java.util.concurrent.atomic.AtomicLong

/**
 * Snapshot + generation guard for the token-estimate thread
 * (Dec 19, 2026, issue 0310, the race half; the UTF-16/partial
 * half landed earlier the same night in InputDecode.kt).
 *
 * Why this exists: updateEstimate() used to hand the LIVE mutable
 * selection list to a background Thread and iterate it outside any
 * try. Two distinct failures, both user-visible lies or worse:
 *  1. Removing a file on the UI thread mid-iteration could kill the
 *     thread with ConcurrentModificationException -- no estimate at
 *     all, and no sign why.
 *  2. A slow thread for an OLD selection could finish after a fast
 *     thread for the NEW selection and post its numbers last, so the
 *     line described files no longer selected. It even mixed eras:
 *     the old thread read selection.size again at post time, pairing
 *     a new file count with old token totals.
 * Estimates never gate compression, which is why this was LOW -- but
 * a number for the wrong files is still a wrong number.
 *
 * The contract, in three parts because each closes a different hole:
 *  - [begin] is called on the thread that OWNS the selection (the UI
 *    thread; every selection mutation and renderSelection call in
 *    MainActivity is UI-confined) and copies it there. The copy is
 *    the whole CME fix: after begin(), no background code ever
 *    touches the live list, so UI removals cannot collide with the
 *    iteration. This class deliberately does NOT lock the selection:
 *    a lock would have to be held by every UI mutation site to mean
 *    anything, and one missed site would silently reopen the race.
 *    Thread-confinement plus a copy needs no cooperation.
 *  - [begin] also mints a new generation, and MainActivity calls it
 *    on EVERY updateEstimate(), including the empty-selection and
 *    counter-not-ready early returns. That ordering matters: clearing
 *    the selection must retire the in-flight thread too, or the old
 *    thread would repaint an estimate over the blank line.
 *  - The worker re-checks [isCurrent] between files (stop paying for
 *    counts nobody will see), before posting, and AGAIN inside the
 *    posted UI runnable. The last check is not paranoia: Handler.post
 *    only queues, so a newer selection can be rendered between the
 *    post and the runnable actually running. The in-runnable check,
 *    on the same UI thread that mints generations, is the one that
 *    makes "only the newest selection paints" airtight.
 *
 * AtomicLong rather than a plain var: generations are minted on the UI
 * thread and read on worker threads, so the value needs cross-thread
 * visibility (@Volatile would do) and an increment that cannot tear
 * or lose an update if a future caller ever begins off the UI thread.
 * Overflow is not a real bound: 2^63 selection changes.
 *
 * Pure JVM on purpose, like InputDecode and EngineWait, so the race
 * semantics are unit-tested with real threads and latches instead of
 * being claimed from a code read.
 */
class EstimateGuard {
    private val generation = AtomicLong(0)

    /** One estimate run: the generation it was minted under and the
     *  selection exactly as it stood then. [snapshot] is a copy; the
     *  live list may change freely without this run seeing it. */
    class Run<T>(val generation: Long, val snapshot: List<T>)

    /**
     * Retire every earlier run and snapshot [selection] for a new one.
     * Call only from the thread that owns [selection] (see class doc):
     * the copy is safe precisely because that thread cannot be
     * mutating the list while it is copying it.
     *
     * The generation is bumped BEFORE the copy so that even if copying
     * somehow threw, earlier runs would already be retired rather
     * than left able to paint over whatever the UI does next.
     */
    fun <T> begin(selection: List<T>): Run<T> {
        val gen = generation.incrementAndGet()
        return Run(gen, selection.toList())
    }

    /** True only while no newer [begin] has happened. A run that is
     *  no longer current must neither keep counting nor paint. */
    fun isCurrent(run: Run<*>): Boolean = generation.get() == run.generation
}
