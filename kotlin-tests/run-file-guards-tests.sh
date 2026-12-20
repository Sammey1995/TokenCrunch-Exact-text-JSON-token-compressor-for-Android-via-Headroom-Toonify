#!/bin/bash
# 0308/0287 JVM tests + full-tree Android compile (why: SAF/UI wiring
# cannot run here, so it must at least type-check against android-34;
# device proof remains owed and is never claimed from this).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; SRC="$HERE/../kotlin/src/com/samuelfalk/compressor"
# Separation Dec 19 2026: toolchain default is tree-local
# (../toolchain/, OWED Mint/PC leg -- not copied in the cloud leg,
# see separation notes.md). Why not $HOME/android-build: a shared
# machine toolchain is the coupling being removed; env override
# JAVA/KOTLIN_LIB/ANDROID_JAR remains for a deliberate local run.
JAVA="${JAVA:-$HERE/../toolchain/jdk/bin/java}"
KOTLIN_LIB="${KOTLIN_LIB:-$HERE/../toolchain/gradle-8.7/lib}"
ANDROID_JAR="${ANDROID_JAR:-$HERE/../toolchain/sdk/platforms/android-34/android.jar}"
OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT
KC=("$JAVA" -cp "$KOTLIN_LIB/kotlin-compiler-embeddable-1.9.22.jar:$KOTLIN_LIB/kotlin-stdlib-1.9.22.jar:$KOTLIN_LIB/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-reflect -jvm-target 1.8)
"${KC[@]}" -cp "$KOTLIN_LIB/kotlin-stdlib-1.9.22.jar:$ANDROID_JAR" -d "$OUT/t" "$SRC/FileGuards.kt" "$SRC/Shared.kt" "$HERE/FileGuardsTest.kt"
"$JAVA" -cp "$OUT/t:$KOTLIN_LIB/kotlin-stdlib-1.9.22.jar:$ANDROID_JAR" com.samuelfalk.compressor.FileGuardsTestKt
"${KC[@]}" -cp "$KOTLIN_LIB/kotlin-stdlib-1.9.22.jar:$ANDROID_JAR" -d "$OUT/full" "$SRC"/*.kt
echo "FULL-TREE COMPILE OK"
