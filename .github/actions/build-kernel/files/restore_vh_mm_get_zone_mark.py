#!/usr/bin/env python3
"""Restore stock android_vh_mm_get_zone_mark vendor hook for android15-6.6.118.

The OnePlus 13 6.6.118 source drop lacks the hook that Google's Android 15
6.6.118 ACK and ColorOS 17 post-OTA modules (e.g. oplus_bsp_zram_opt) expect.
Loading such a module fails with Unknown symbol
__tracepoint_android_vh_mm_get_zone_mark, and recovery first-stage init treats
a failed module as fatal and hangs at the logo.  Ported from the upstream
apply_kernel_compat.py rule a15-66-118-restore-vh-mm-get-zone-mark.
"""
import os
import re
import sys


def fail(msg):
    print(f"restore_vh_mm_get_zone_mark: {msg}", file=sys.stderr)
    sys.exit(1)


def main():
    if len(sys.argv) != 2:
        fail("usage: restore_vh_mm_get_zone_mark.py <kernel-root>")
    root = sys.argv[1]

    def read(rel):
        path = os.path.join(root, rel)
        try:
            with open(path, encoding="utf-8") as fh:
                return fh.read()
        except OSError as exc:
            fail(f"cannot read {path}: {exc}")

    def write(rel, text):
        with open(os.path.join(root, rel), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    # 1. Declaration in include/trace/hooks/vmscan.h
    rel = "include/trace/hooks/vmscan.h"
    src = read(rel)
    if "DECLARE_HOOK(android_vh_mm_get_zone_mark," not in src:
        anchor = "#endif /* _TRACE_HOOK_VMSCAN_H */"
        if src.count(anchor) != 1:
            fail(f"vmscan.h anchor not found exactly once: {anchor!r}")
        block = (
            "DECLARE_HOOK(android_vh_mm_get_zone_mark,\n"
            "\tTP_PROTO(struct zone *zone, unsigned long *mark),\n"
            "\tTP_ARGS(zone, mark));\n"
        )
        write(rel, src.replace(anchor, block + anchor, 1))
        print(f"restore_vh_mm_get_zone_mark: added declaration to {rel}")

    # 2. Call in pgdat_balanced() in mm/vmscan.c
    rel = "mm/vmscan.c"
    src = read(rel)
    if not re.search(r"\btrace_android_vh_mm_get_zone_mark\s*\(", src):
        pattern = (
            r"([ \t]*else\n"
            r"[ \t]*mark = high_wmark_pages\(zone\);\n)"
            r"(?:[ \t]*\n)*"
            r"(?:[ \t]*trace_android_vh_mm_get_zone_mark\(zone, &mark\);\n(?:[ \t]*\n)*)?"
            r"([ \t]*)if \(zone_watermark_ok_safe\(zone, order, mark, highest_zoneidx\)\)"
        )
        replacement = (
            r"\1"
            "\n"
            r"\2trace_android_vh_mm_get_zone_mark(zone, &mark);\n"
            "\n"
            r"\2if (zone_watermark_ok_safe(zone, order, mark, highest_zoneidx))"
        )
        src, count = re.subn(pattern, replacement, src, count=1)
        if count != 1:
            fail("pgdat_balanced() high_wmark_pages anchor not found in mm/vmscan.c")
        write(rel, src)
        print(f"restore_vh_mm_get_zone_mark: added hook call to {rel}")

    # 3. GPL export in drivers/android/vendor_hooks.c
    rel = "drivers/android/vendor_hooks.c"
    src = read(rel)
    if "EXPORT_TRACEPOINT_SYMBOL_GPL(android_vh_mm_get_zone_mark);" not in src:
        anchor = "EXPORT_TRACEPOINT_SYMBOL_GPL(android_vh_mm_customize_file_is_tiny);"
        if src.count(anchor) != 1:
            fail(f"vendor_hooks.c anchor not found exactly once: {anchor}")
        write(
            rel,
            src.replace(
                anchor,
                anchor + "\nEXPORT_TRACEPOINT_SYMBOL_GPL(android_vh_mm_get_zone_mark);",
                1,
            ),
        )
        print(f"restore_vh_mm_get_zone_mark: added export to {rel}")

    # Verify all three landed.
    if "DECLARE_HOOK(android_vh_mm_get_zone_mark," not in read("include/trace/hooks/vmscan.h"):
        fail("declaration missing after edit")
    if not re.search(
        r"\btrace_android_vh_mm_get_zone_mark\s*\(", read("mm/vmscan.c")
    ):
        fail("call missing after edit")
    if "EXPORT_TRACEPOINT_SYMBOL_GPL(android_vh_mm_get_zone_mark);" not in read(
        "drivers/android/vendor_hooks.c"
    ):
        fail("export missing after edit")
    print("restore_vh_mm_get_zone_mark: restored android_vh_mm_get_zone_mark")


if __name__ == "__main__":
    main()
