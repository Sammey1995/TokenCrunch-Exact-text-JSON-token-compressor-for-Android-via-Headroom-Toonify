#!/bin/bash
# FIX-075 JVM tests: compile the REAL EngineExtract.kt + harness.
# Same toolchain contract as run-tests.sh (EngineWait).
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
  "$HERE/../kotlin/src/com/samuelfalk/compressor/EngineExtract.kt" \
  "$HERE/EngineExtractTest.kt"
"$JAVA" -cp "$OUT:$KOTLIN_LIB/kotlin-stdlib-1.9.22.jar" \
  com.samuelfalk.compressor.EngineExtractTestKt
