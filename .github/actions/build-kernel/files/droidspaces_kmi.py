#!/usr/bin/env python3
# Make CONFIG_CFS_BANDWIDTH and CONFIG_CGROUP_PIDS KMI-neutral.
#
# Android GKI kernels ship CONFIG_MODVERSIONS=y and stock OnePlus vendor
# modules (sched-walt.ko, oplus_chg_v2.ko, ...) must keep loading against
# this Image. Enabling these two controllers normally changes genksyms CRCs
# and/or kernel-internal struct layouts, which breaks vendor modules. Keep
# the module-visible ABI identical to the stock config while enabling the
# controllers for Droidspaces:
#
#   * CGROUP_PIDS normally adds an eighth cgroup subsystem, growing
#     CGROUP_SUBSYS_COUNT and the public css_set/cgroup arrays. Let pids take
#     net_prio's cgroup_subsys slot in include/linux/cgroup_subsys.h instead:
#     CGROUP_SUBSYS_COUNT stays 7 and all public cgroup struct layouts stay
#     stock. Keep CONFIG_CGROUP_NET_PRIO=y as well, because its config guards
#     define fields in struct net_device and struct sock_cgroup_data; disabling
#     it would shift network-module genksyms CRCs. net_prio simply is not
#     registered; its header inline resolves net_prio_cgrp_id to the shared
#     slot.
#   * CFS_BANDWIDTH grows struct cfs_rq (embedded in struct rq), struct
#     cfs_bandwidth (embedded in task_group) and struct rq. Keep every old
#     offset by moving the per-cfs_rq fields into an out-of-line
#     struct cfs_bw_state stored in the unused 8-byte bool decayed + padding
#     slot, moving task_group's cfs_bandwidth to the end of the struct, and
#     appending struct rq's cfsb_csd fields after the KABI reserves. Hide
#     all of these additions from genksyms so CRCs stay identical to stock.

from pathlib import Path
import re
import sys

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()


def fail(msg):
    raise SystemExit(f"droidspaces_kmi: {msg}")


def read(path):
    p = root / path
    if not p.is_file():
        fail(f"missing {path}")
    return p.read_text(encoding="utf-8")


def write(path, text):
    (root / path).write_text(text, encoding="utf-8")


def replace_once(text, old, new, label):
    n = text.count(old)
    if n != 1:
        fail(f"{label}: expected exactly 1 match, found {n}")
    return text.replace(old, new)


# ---------------------------------------------------------------------------
# 1. include/linux/cgroup_subsys.h: pids occupies net_prio's slot so
#    CGROUP_SUBSYS_COUNT stays 7 and all public cgroup struct offsets stay
#    identical to stock. Also patch netprio_cgroup.h so the net_prio inline
#    helper compiles against the shared slot (net_prio is not registered).
# ---------------------------------------------------------------------------
cgroup_path = "include/linux/cgroup_subsys.h"
cgroup = read(cgroup_path)
slot_marker = "KMI-neutral cgroup controller slot"
old_netprio = """#if IS_ENABLED(CONFIG_CGROUP_NET_PRIO)
SUBSYS(net_prio)
#endif"""
new_netprio = """/*
 * KMI-neutral cgroup controller slot: pids takes net_prio's 7th-subsystem
 * slot so CGROUP_SUBSYS_COUNT stays 7 and all public cgroup struct layouts
 * (css_set, cgroup, cgroup_root) remain ABI-identical to stock. pids is the
 * controller Droidspaces --pids-limit needs; CONFIG_CGROUP_NET_PRIO stays
 * enabled so net_device/sock_cgroup_data layouts remain stock too.
 */
#if IS_ENABLED(CONFIG_CGROUP_PIDS)
SUBSYS(pids)
#elif IS_ENABLED(CONFIG_CGROUP_NET_PRIO)
SUBSYS(net_prio)
#endif"""
old_pids = """#if IS_ENABLED(CONFIG_CGROUP_PIDS)
SUBSYS(pids)
#endif"""
if slot_marker not in cgroup:
    # Remove the original pids entry first so the net_prio replacement is the
    # only SUBSYS(pids) occurrence left.
    cgroup = replace_once(cgroup, old_pids + "\n", "", "cgroup_subsys.h original pids entry")
    cgroup = replace_once(cgroup, old_netprio, new_netprio, "cgroup_subsys.h net_prio slot")

netprio_path = "include/net/netprio_cgroup.h"
netprio_h = read(netprio_path)
netprio_anchor = "#if IS_ENABLED(CONFIG_CGROUP_NET_PRIO)\nstruct netprio_map {"
if "#define net_prio_cgrp_id pids_cgrp_id" not in netprio_h:
    netprio_h = replace_once(
        netprio_h,
        netprio_anchor,
        "#if IS_ENABLED(CONFIG_CGROUP_NET_PRIO)\n"
        "#if defined(CONFIG_CGROUP_PIDS)\n"
        "/* pids shares net_prio's cgroup_subsys slot (KMI-neutral). */\n"
        "#define net_prio_cgrp_id pids_cgrp_id\n"
        "#endif\n"
        "struct netprio_map {",
        "netprio_cgroup.h id alias",
    )

# ---------------------------------------------------------------------------
# 2. kernel/sched/sched.h and scheduler sources: out-of-line CFS bandwidth.
# ---------------------------------------------------------------------------
sched_path = "kernel/sched/sched.h"
sched = read(sched_path)

if "struct cfs_bw_state" not in sched:
    sched = replace_once(
        sched,
        "struct cfs_bandwidth {\n#ifdef CONFIG_CFS_BANDWIDTH\n",
        "struct cfs_bandwidth {\n#if defined(CONFIG_CFS_BANDWIDTH) && !defined(__GENKSYMS__)\n",
        "sched.h cfs_bandwidth guard",
    )
    sched = replace_once(
        sched,
        "\tstruct cfs_bandwidth\tcfs_bandwidth;\n",
        "#if !defined(CONFIG_CFS_BANDWIDTH) || defined(__GENKSYMS__)\n"
        "\tstruct cfs_bandwidth\tcfs_bandwidth;\n"
        "#endif\n",
        "sched.h task_group cfs_bandwidth old slot",
    )
    sched = replace_once(
        sched,
        "\tANDROID_KABI_RESERVE(4);\n};\n\n#ifdef CONFIG_FAIR_GROUP_SCHED\n#define ROOT_TASK_GROUP_LOAD",
        "\tANDROID_KABI_RESERVE(4);\n"
        "#if defined(CONFIG_CFS_BANDWIDTH) && !defined(__GENKSYMS__)\n"
        "\t/* Keep the pre-CFS_BANDWIDTH member offsets stable for vendor modules. */\n"
        "\tstruct cfs_bandwidth\tcfs_bandwidth;\n"
        "#endif\n"
        "};\n\n#ifdef CONFIG_FAIR_GROUP_SCHED\n#define ROOT_TASK_GROUP_LOAD",
        "sched.h task_group cfs_bandwidth new slot",
    )
    sched = replace_once(
        sched,
        "struct cfs_rq {\n",
        """#if defined(CONFIG_CFS_BANDWIDTH) && !defined(__GENKSYMS__)
/*
 * CONFIG_CFS_BANDWIDTH normally grows struct cfs_rq (and therefore struct rq,
 * which embeds it) and changes the GKI/vendor module ABI. Keep the bandwidth
 * bookkeeping out of line via the 8-byte slot that used to be the unused
 * bool decayed + padding, so struct rq/cfs_rq offsets stay KMI-compatible.
 */
struct cfs_bw_state {
\tstruct cfs_rq\t\t*cfs_rq;
\tint\t\t\truntime_enabled;
\ts64\t\t\truntime_remaining;

\tu64\t\t\tthrottled_pelt_idle;
#ifndef CONFIG_64BIT
\tu64\t\t\tthrottled_pelt_idle_copy;
#endif
\tu64\t\t\tthrottled_clock;
\tu64\t\t\tthrottled_clock_pelt;
\tu64\t\t\tthrottled_clock_pelt_time;
\tu64\t\t\tthrottled_clock_self;
\tu64\t\t\tthrottled_clock_self_time;
\tint\t\t\tthrottled;
\tint\t\t\tthrottle_count;
\tstruct list_head\tthrottled_list;
#ifdef CONFIG_SMP
\tstruct list_head\tthrottled_csd_list;
#endif
};
#endif

struct cfs_rq {
""",
        "sched.h cfs_bw_state insert",
    )
    sched = replace_once(
        sched,
        "\t /* Unused, only kept here to preserve the KMI after revert. */\n"
        "\tbool\t\t\tdecayed;\n",
        """\t/*
\t * KMI-preserving out-of-line CFS bandwidth state. This uses the exact
\t * 8-byte slot previously occupied by the unused bool decayed + padding.
\t */
#if defined(CONFIG_CFS_BANDWIDTH) && !defined(__GENKSYMS__)
\tstruct cfs_bw_state\t*bw_state;
#else
\tbool\t\t\tdecayed;
#endif
""",
        "sched.h cfs_rq decayed slot",
    )
    sched = replace_once(
        sched,
        """#ifdef CONFIG_CFS_BANDWIDTH
\tint\t\t\truntime_enabled;
\ts64\t\t\truntime_remaining;

\tu64\t\t\tthrottled_pelt_idle;
#ifndef CONFIG_64BIT
\tu64                     throttled_pelt_idle_copy;
#endif
\tu64\t\t\tthrottled_clock;
\tu64\t\t\tthrottled_clock_pelt;
\tu64\t\t\tthrottled_clock_pelt_time;
\tu64\t\t\tthrottled_clock_self;
\tu64\t\t\tthrottled_clock_self_time;
\tint\t\t\tthrottled;
\tint\t\t\tthrottle_count;
\tstruct list_head\tthrottled_list;
#ifdef CONFIG_SMP
\tstruct list_head\tthrottled_csd_list;
#endif
#endif /* CONFIG_CFS_BANDWIDTH */
""",
        "",
        "sched.h cfs_rq bandwidth block",
    )
    sched = replace_once(
        sched,
        "#endif /* CONFIG_FAIR_GROUP_SCHED */\n};\n\n#ifdef CONFIG_SCHED_CLASS_EXT\n",
        """#endif /* CONFIG_FAIR_GROUP_SCHED */
};

#if defined(CONFIG_CFS_BANDWIDTH) && !defined(__GENKSYMS__)
static inline struct cfs_bw_state *cfs_rq_bw(struct cfs_rq *cfs_rq)
{
\treturn cfs_rq->bw_state;
}
#endif

#ifdef CONFIG_SCHED_CLASS_EXT
""",
        "sched.h cfs_rq helper",
    )
    sched = replace_once(
        sched,
        """#if defined(CONFIG_CFS_BANDWIDTH) && defined(CONFIG_SMP)
\tcall_single_data_t\tcfsb_csd;
\tstruct list_head\tcfsb_csd_list;
#endif
""",
        "",
        "sched.h rq cfsb block",
    )
    sched = replace_once(
        sched,
        "\tANDROID_KABI_RESERVE(4);\n};\n\n#ifdef CONFIG_FAIR_GROUP_SCHED\n\n/* CPU runqueue to which this cfs_rq is attached */\nstatic inline struct rq *rq_of(struct cfs_rq *cfs_rq)",
        """\tANDROID_KABI_RESERVE(4);
#if defined(CONFIG_CFS_BANDWIDTH) && defined(CONFIG_SMP) && !defined(__GENKSYMS__)
\t/* Appended after the KMI reserves so existing struct rq offsets stay put. */
\tcall_single_data_t\tcfsb_csd;
\tstruct list_head\tcfsb_csd_list;
#endif
};

#ifdef CONFIG_FAIR_GROUP_SCHED

/* CPU runqueue to which this cfs_rq is attached */
static inline struct rq *rq_of(struct cfs_rq *cfs_rq)""",
        "sched.h rq cfsb append",
    )

fields = [
    "runtime_enabled", "runtime_remaining", "throttled_pelt_idle",
    "throttled_pelt_idle_copy", "throttled_clock", "throttled_clock_pelt",
    "throttled_clock_pelt_time", "throttled_clock_self",
    "throttled_clock_self_time", "throttled", "throttle_count",
    "throttled_list", "throttled_csd_list",
]
field_re = "(?:" + "|".join(fields) + ")"

patched_c = {}
for path in ["kernel/sched/fair.c", "kernel/sched/core.c", "kernel/sched/debug.c", "kernel/sched/pelt.h"]:
    text = read(path)
    if "cfs_rq_bw(" in text:
        patched_c[path] = text
        continue
    text = re.sub(r"\b(cfs_rq|pcfs_rq)->(" + field_re + r")\b",
                  lambda m: f"cfs_rq_bw({m.group(1)})->{m.group(2)}", text)
    text = re.sub(r"\b(tg->cfs_rq\[i\])->(" + field_re + r")\b",
                  lambda m: f"cfs_rq_bw({m.group(1)})->{m.group(2)}", text)
    if path == "kernel/sched/fair.c":
        text = replace_once(
            text,
            "\tstruct cfs_rq *cursor, *tmp;\n\tstruct rq *rq = arg;\n\tstruct rq_flags rf;\n\n\trq_lock(rq, &rf);\n",
            "\tstruct cfs_bw_state *cursor, *tmp;\n\tstruct rq *rq = arg;\n\tstruct rq_flags rf;\n\n\trq_lock(rq, &rf);\n",
            "fair.c cursor declaration",
        )
        text = replace_once(
            text,
            "\tlist_for_each_entry_safe(cursor, tmp, &rq->cfsb_csd_list,\n\t\t\t\t throttled_csd_list) {\n\t\tlist_del_init(&cursor->throttled_csd_list);\n\n\t\tif (cfs_rq_throttled(cursor))\n\t\t\tunthrottle_cfs_rq(cursor);\n\t}\n",
            """\tlist_for_each_entry_safe(cursor, tmp, &rq->cfsb_csd_list,
\t\t\t\t throttled_csd_list) {
\t\tstruct cfs_rq *cfs_rq = cursor->cfs_rq;

\t\tlist_del_init(&cursor->throttled_csd_list);

\t\tif (cfs_rq_throttled(cfs_rq))
\t\t\tunthrottle_cfs_rq(cfs_rq);
\t}
""",
            "fair.c cursor loop",
        )
        text = replace_once(
            text,
            "\tstruct cfs_rq *cfs_rq;\n\tstruct rq_flags rf;\n\tstruct rq *rq;\n\n\trcu_read_lock();\n\tlist_for_each_entry_rcu(cfs_rq, &cfs_b->throttled_cfs_rq,\n\t\t\t\tthrottled_list) {\n\t\trq = rq_of(cfs_rq);\n",
            """\tstruct cfs_rq *cfs_rq;
\tstruct cfs_bw_state *bw;
\tstruct rq_flags rf;
\tstruct rq *rq;

\trcu_read_lock();
\tlist_for_each_entry_rcu(bw, &cfs_b->throttled_cfs_rq,
\t\t\t\tthrottled_list) {
\t\tcfs_rq = bw->cfs_rq;
\t\trq = rq_of(cfs_rq);
""",
            "fair.c distribute loop",
        )
        text = replace_once(
            text,
            "void init_cfs_rq(struct cfs_rq *cfs_rq)\n{\n\tcfs_rq->tasks_timeline = RB_ROOT_CACHED;\n",
            """void init_cfs_rq(struct cfs_rq *cfs_rq)
{
#if defined(CONFIG_CFS_BANDWIDTH) && !defined(__GENKSYMS__)
\tcfs_rq->bw_state = kzalloc(sizeof(*cfs_rq->bw_state), GFP_KERNEL);
\tBUG_ON(!cfs_rq->bw_state);
\tcfs_rq->bw_state->cfs_rq = cfs_rq;
#endif
\tcfs_rq->tasks_timeline = RB_ROOT_CACHED;
""",
            "fair.c init_cfs_rq",
        )
        text = replace_once(
            text,
            "\tfor_each_possible_cpu(i) {\n\t\tif (tg->cfs_rq)\n\t\t\tkfree(tg->cfs_rq[i]);\n\t\tif (tg->se)\n\t\t\tkfree(tg->se[i]);\n\t}\n",
            """\tfor_each_possible_cpu(i) {
\t\tif (tg->cfs_rq) {
#if defined(CONFIG_CFS_BANDWIDTH) && !defined(__GENKSYMS__)
\t\t\tif (tg->cfs_rq[i])
\t\t\t\tkfree(tg->cfs_rq[i]->bw_state);
#endif
\t\t\tkfree(tg->cfs_rq[i]);
\t\t}
\t\tif (tg->se)
\t\t\tkfree(tg->se[i]);
\t}
""",
            "fair.c free_fair_sched_group",
        )
    if re.search(r"\b(?:cfs_rq|pcfs_rq)->" + field_re + r"\b", text):
        fail(f"{path}: residual CFS bandwidth field access")
    patched_c[path] = text

write(cgroup_path, cgroup)
write(netprio_path, netprio_h)
write(sched_path, sched)
for path, text in patched_c.items():
    write(path, text)
print("droidspaces_kmi: applied KMI-neutral cgroup pids + CFS bandwidth support")
