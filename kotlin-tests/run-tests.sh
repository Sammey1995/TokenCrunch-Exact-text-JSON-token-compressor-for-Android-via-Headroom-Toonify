#!/bin/bash
# FIX-076 JVM tests: compile the REAL app EngineWait.kt + the test
# harness with the Kotlin compiler, then run them. Toolchain paths
# are this machine's (Temurin 17 + the Kotlin 1.9.22 compiler jar
# that ships inside the local Gradle 8.7); override JAVA/KOTLIN_LIB
# elsewhere. No Android device, emulator or SDK is involved.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# Separation Dec 19 2026: toolchain default is tree-local
# (../toolchain/, OWED Mint/PC leg -- not copied in the cloud leg,
# see separation notes.md). Why not $HOME/android-build: a shared
# machine toolchain is the coupling being removed; env override
# JAVA/KOTLIN_LIB/ANDROID_JAR remains for a deliberate local run.
JAVA="${JAVA:-$HERE/../toolchain/jdk/bin/java}"
KOTLIN_LIB="${KOTLIN_LIB:-$HERE/../toolchain/gradle-8.7/lib}"
OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT
"$JAVA" -cp "$KOTLIN_LIB/kotlin-compiler-embeddable-1.9.22.jar:$KOTLIN_LIB/kotlin-stdlib-1.9.22.jar:$KOTLIN_LIB/*" \
  org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-reflect \
  -cp "$KOTLIN_LIB/kotlin-stdlib-1.9.22.jar" -jvm-target 1.8 -d "$OUT" \
  "$HERE/../kotlin/src/com/samuelfalk/compressor/EngineWait.kt" \
  "$HERE/EngineWaitTest.kt"
"$JAVA" -cp "$OUT:$KOTLIN_LIB/kotlin-stdlib-1.9.22.jar" \
  com.samuelfalk.compressor.EngineWaitTestKt
