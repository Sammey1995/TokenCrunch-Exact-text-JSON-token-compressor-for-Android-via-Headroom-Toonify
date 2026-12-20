package com.samuelfalk.compressor

// 0310-0001 race tests for EstimateGuard, with real threads and latches.
//
// Why latches instead of sleeps: the bug is an ORDERING bug (slow old
// thread finishes after a newer selection). Sleeps would only make the
// bad ordering likely, so a green run could mean "the race did not
// happen this time". Latches force the exact ordering every run: the
// old worker is provably parked mid-count while the selection changes,
// then released -- if it can still paint, the test fails, always.
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

private var fails = 0
private fun check(n: String, ok: Boolean, d: String = "") {
    println((if (ok) "PASS " else "FAIL ") + n + if (d.isEmpty()) "" else " -- $d")
    if (!ok) fails++
}

fun main() {
    // 1. Snapshot isolation: the copy is the CME fix, so later UI
    //    removals/additions must be invisible to the run, size included
    //    (the old code re-read selection.size at post time and paired a
    //    new count with old totals).
    run {
        val guard = EstimateGuard()
        val live = mutableListOf("a", "b", "c")
        val run = guard.begin(live)
        live.remove("b"); live.add("d"); live.clear()
        check("snapshot survives remove/add/clear", run.snapshot == listOf("a", "b", "c"), "${run.snapshot}")
    }

    // 2. Every begin retires earlier runs -- including an EMPTY one.
    //    Clearing the selection is the case that matters: if the empty
    //    early return did not mint a generation, the in-flight thread
    //    would repaint an estimate over the blank line.
    run {
        val guard = EstimateGuard()
        val old = guard.begin(listOf("a"))
        val cleared = guard.begin(emptyList<String>())
        check("empty begin retires in-flight run", !guard.isCurrent(old) && guard.isCurrent(cleared))
        val newer = guard.begin(listOf("x", "y"))
        check("only newest current", !guard.isCurrent(old) && !guard.isCurrent(cleared) && guard.isCurrent(newer))
        check("generations strictly increase",
            old.generation < cleared.generation && cleared.generation < newer.generation)
    }

    // 3. The filed race, forced: old worker parked mid-count, selection
    //    changes, worker released. It must stop between files and never
    //    publish. The worker body mirrors MainActivity's checks
    //    (between items, then before post) so this tests the contract
    //    the app actually relies on, not just the counter arithmetic.
    run {
        val guard = EstimateGuard()
        val live = mutableListOf("slow1", "slow2", "slow3")
        val run = guard.begin(live)
        val painted = AtomicReference<String?>(null)
        val parked = CountDownLatch(1)
        val release = CountDownLatch(1)
        var countedAfterRelease = 0
        val worker = Thread {
            var first = true
            for (item in run.snapshot) {
                if (!guard.isCurrent(run)) return@Thread
                if (first) {
                    first = false
                    parked.countDown()
                    // Parked INSIDE the first file, like a big decode.
                    release.await(10, TimeUnit.SECONDS)
                } else countedAfterRelease++
            }
            if (!guard.isCurrent(run)) return@Thread
            painted.set("old estimate")
        }
        worker.start()
        check("worker parked mid-count", parked.await(10, TimeUnit.SECONDS))
        live.clear(); live.add("new")
        val fresh = guard.begin(live) // UI rendered the new selection
        release.countDown()
        worker.join(10_000)
        check("slow old thread never paints", painted.get() == null, "${painted.get()}")
        check("retired thread stops between files", countedAfterRelease == 0, "$countedAfterRelease")
        check("fresh run still current", guard.isCurrent(fresh))
    }

    // 4. The Handler queue hole: post() only queues. An old runnable
    //    already queued when a newer selection renders must not paint
    //    when the queue drains -- this is why MainActivity re-checks
    //    isCurrent INSIDE the runnable, and this test would fail if
    //    that check were only before the post.
    run {
        val guard = EstimateGuard()
        val queue = ConcurrentLinkedQueue<() -> Unit>()
        var line = ""
        val old = guard.begin(listOf("a", "b"))
        queue.add { if (guard.isCurrent(old)) line = "2 file(s) old" }
        // New selection renders and paints synchronously (e.g. the
        // counter-not-ready or empty path) BEFORE the queue drains.
        // Ordering chosen so a broken guard visibly overwrites: if the
        // fresh paint were queued last, it would mask the stale one
        // and the test would pass on broken code (caught by the
        // Dec 19 negative control, isCurrent == true).
        guard.begin(listOf("c"))
        line = "1 file(s) new"
        while (true) (queue.poll() ?: break)()
        check("queued stale runnable does not paint", line == "1 file(s) new", line)
    }

    // 5. No ConcurrentModificationException while the live list is
    //    hammered during snapshot iteration. The old code iterated the
    //    live list outside any try, so a Remove tap could kill the
    //    thread outright; the snapshot must be indifferent to it.
    run {
        val guard = EstimateGuard()
        val live = (1..200).map { "f$it" }.toMutableList()
        val run = guard.begin(live)
        val error = AtomicReference<Throwable?>(null)
        val reader = Thread {
            try {
                repeat(300) {
                    var n = 0
                    for (item in run.snapshot) n += item.length
                    if (run.snapshot.size != 200) error.set(IllegalStateException("size ${run.snapshot.size}"))
                }
            } catch (t: Throwable) { error.set(t) }
        }
        reader.start()
        // Mutate the LIVE list only, from this thread, the whole time.
        repeat(300) { live.clear(); live.addAll((1..50).map { "g$it" }); live.removeAt(0) }
        reader.join(10_000)
        check("snapshot iteration immune to live mutation", error.get() == null, "${error.get()}")
    }

    // 6. A current run is not retired by mere reads or by another
    //    guard: generations are per-Activity state, and isCurrent must
    //    be a pure check or the between-files poll would self-retire.
    run {
        val a = EstimateGuard(); val b = EstimateGuard()
        val run = a.begin(listOf("a"))
        repeat(100) { a.isCurrent(run) }
        b.begin(listOf("z"))
        check("reads and other guards do not retire", a.isCurrent(run))
    }

    println("FAILURES: $fails")
    if (fails > 0) kotlin.system.exitProcess(1)
}
