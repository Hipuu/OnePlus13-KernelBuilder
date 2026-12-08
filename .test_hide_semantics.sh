#!/bin/bash
# Test the real Kconfig semantics of the SUSFS symbol-hiding option using the
# kernel's own kconfig parser, with a minimal reproduction of the entry that
# 10_enable_susfs_for_ksu.patch adds.
#
# Question: does omitting the line leave hiding ON (default y)? If so, the
# explicit `=n` in the action is load-bearing, and a careless removal would
# silently re-break YukiZygisk instead of failing loudly.
set -uo pipefail
W=/work/kctest
rm -rf "$W"; mkdir -p "$W/src"
cd "$W/src" || exit 1

# Minimal Kconfig mirroring the patched entry (depends on KSU_SUSFS, default y).
cat > Kconfig <<'EOF'
config KSU_SUSFS
	bool "susfs"
	default y

config KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS
	bool "Enable to automatically hide ksu and susfs symbols from /proc/kallsyms"
	depends on KSU_SUSFS
	default y
	help
	  Simulated copy of the option added by 10_enable_susfs_for_ksu.patch.
EOF

# Use the real conf binary from the 6.6 tree.
CONF=/work/tree/scripts/kconfig/conf
if [ ! -x "$CONF" ]; then
  echo "conf not built; building it"
  make -C /work/tree -s O=/work/tree/out ARCH=arm64 LLVM=1 alldefconfig >/dev/null 2>&1 || true
fi
if [ ! -x "$CONF" ]; then
  echo "SKIP: kernel kconfig conf binary unavailable"; exit 2
fi

run_case() {
  local label="$1" seed="$2"
  : > .config
  [ -n "$seed" ] && printf '%s\n' "$seed" >> .config
  "$CONF" --olddefconfig Kconfig >/dev/null 2>&1 || { echo "  $label: conf failed"; return; }
  local out
  out=$(grep -E 'KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS' .config || echo '(absent)')
  printf '  %-42s -> %s\n' "$label" "$out"
}

echo "=== real kconfig resolution ==="
run_case "no line written (Kconfig default)" ""
run_case "explicit =n (what the action does)" "CONFIG_KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS=n"
run_case "explicit =y" "CONFIG_KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS=y"
