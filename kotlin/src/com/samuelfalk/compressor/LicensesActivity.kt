// LicensesActivity — shows the bundled components' notices and
// licenses inside the app (plan section 6): Headroom (Apache-2.0),
// Toonify (MIT), tiktoken (MIT), CPython (PSF), glibc (LGPL). The full
// texts ship in assets/NOTICE.txt so they are readable offline.
//
// System-bar spacing (Dec 6, 2026, v1.8, the author's request): this
// screen now pads its ScrollView by the system-bar insets — the same
// fix MainActivity got in v1.3 — so its text can no longer slide
// under the status bar or the navigation bar. See
// applySystemBarInsets below.
//
// App name + version header (Dec 6, 2026, v1.9, the author's request):
// this screen now opens with the app's name and version above the
// notices — the app's current name ("TokenPress", the author's pick for
// v1.9; renamed "TokenCrunch" in v1.11, Dec 7, 2026) and a
// "Version X.Y" line — the natural About-screen placement for his
// "put the TokenPress version somewhere in the app where
// appropriate". The version is read from the installed package at
// runtime (see installedVersionName below), never hardcoded, so the
// line cannot go stale on the next version bump. The notices file's
// own title line was renamed to match; every third-party license
// text below it is untouched.
package com.samuelfalk.compressor

import android.app.Activity
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.WindowInsets
import android.widget.ScrollView
import android.widget.TextView

class LicensesActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val text = try {
            assets.open("NOTICE.txt").bufferedReader().readText()
        } catch (e: Exception) {
            // Degrade to showing the error in place instead of crashing:
            // a packaging slip that drops the asset must not take the
            // app down — the licenses screen is informational only.
            "Notices file missing: ${e.message}"
        }
        // The name + version header that opens this screen (v1.9 —
        // see the note at the top of this file). It is built here,
        // outside the TextView block, so the version lookup reads
        // plainly as an Activity call; and it is prepended to
        // whatever the load above produced — including the
        // "file missing" fallback text, where the header still
        // truthfully names the app and the build.
        val header = "TokenCrunch\nVersion ${installedVersionName()}\n\n"
        val view = TextView(this).apply {
            this.text = header + text
            textSize = 12f
            setPadding(32, 32, 32, 32)
            setTextIsSelectable(true)
        }
        val scroll = ScrollView(this).apply { addView(view) }
        applySystemBarInsets(scroll)
        setContentView(scroll)
    }

    // The version name of the installed build, read from the package
    // manager at runtime (v1.9). The About header at the top of this
    // screen shows "Version X.Y" — the author asked for the app's version
    // to be visible in the app, and reading it from the installed
    // package instead of hardcoding the current versionName means
    // the line stays correct after every future version bump with
    // no code change here. Reading our own package info should never
    // fail; if it somehow does, the header degrades to "unknown"
    // rather than crashing an informational screen.
    @Suppress("DEPRECATION") // getPackageInfo(String, Int): the
    // PackageInfoFlags overload needs API 33, and the app still
    // supports API 29, where this call is the only form available.
    private fun installedVersionName(): String =
        try {
            packageManager.getPackageInfo(packageName, 0).versionName ?: "unknown"
        } catch (e: Exception) {
            "unknown"
        }

    // Applies the system-bar window insets (status bar at the top,
    // navigation bar at the bottom) as padding on this screen's
    // ScrollView, so the license text can never render underneath
    // either bar.
    //
    // Why this exists (fix, Dec 6, 2026, v1.8): at targetSdk 35,
    // Android enforces edge-to-edge layout — the app window extends
    // behind the system bars whether the app asks for that or not.
    // MainActivity got this same fix in v1.3, when the navigation
    // bar drew over its bottom settings row; this screen builds its
    // UI the same way (a bare ScrollView as the content view) but
    // never got the handling, so the first and last lines of the
    // notices could slide under the status bar and the navigation
    // bar. Padding the ScrollView by the system-bar insets shrinks
    // the scrollable area to the space between the bars; the
    // TextView keeps its own 32 px breathing room inside that
    // padded area.
    //
    // This is a deliberate copy of MainActivity's helper of the same
    // name rather than a shared function: the two activities are
    // independent entry points with no shared base class, and the
    // mechanism is small and stable — but the two copies must be
    // kept in step if the approach ever changes. API notes match
    // MainActivity's: WindowInsets.Type.systemBars() needs API 30,
    // and the app still runs on API 29, where the legacy
    // systemWindowInset* values report the same numbers. The
    // listener returns the insets unconsumed — the padding lives on
    // the outermost view only and no child view reads insets, so
    // there is nothing to double-apply.
    @Suppress("DEPRECATION") // for the API 29 systemWindowInset* fallback below
    private fun applySystemBarInsets(view: View) {
        view.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars())
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            } else {
                v.setPadding(
                    insets.systemWindowInsetLeft,
                    insets.systemWindowInsetTop,
                    insets.systemWindowInsetRight,
                    insets.systemWindowInsetBottom
                )
            }
            insets
        }
        // The first inset dispatch normally arrives when the view is
        // attached; request one explicitly as well so the padding is
        // never left at zero if this is ever called on a live view.
        view.requestApplyInsets()
    }
}
