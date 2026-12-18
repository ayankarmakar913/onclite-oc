#!/usr/bin/env python3
"""
Apply BakaSU + JackA1ltman 4.9 SUSFS helpers (unstatic exports & reject cleanup)
and DroidSpaces (non-GKI 4.9) fixes to waffle_kernel.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


def ws_only_reject(rej_text: str) -> bool:
    minus, plus = [], []
    for ln in rej_text.splitlines():
        if ln.startswith("--- ") or ln.startswith("+++ ") or ln.startswith("@@"):
            continue
        if ln.startswith("-"):
            minus.append(re.sub(r"\s+", "", ln[1:]))
        elif ln.startswith("+"):
            plus.append(re.sub(r"\s+", "", ln[1:]))
    return bool(minus) and minus == plus


def cleanup_rejects(root: Path) -> None:
    rejs = sorted(
        p for p in root.rglob("*.rej")
        if ".git" not in p.parts and "KernelSU" not in p.parts
    )
    real = []
    for r in rejs:
        if ws_only_reject(r.read_text(encoding="utf-8", errors="ignore")):
            print(f"[ok] removed whitespace-only reject: {r.relative_to(root)}")
            r.unlink()
        else:
            real.append(str(r.relative_to(root)))
    if real:
        raise RuntimeError(f"real SUSFS patch rejects found: {real}")


def unstatic_selinux(root: Path) -> None:
    targets = [
        ("security/selinux/selinuxfs.c", r"ssize_t \(\*write_op\[\]\)"),
        ("security/selinux/selinuxfs.c", r"const struct file_operations sel_handle_status_ops"),
        ("security/selinux/selinuxfs.c", r"DEFINE_MUTEX\(sel_mutex\);"),
        ("security/selinux/ss/services.c", r"struct page \*selinux_status_page;"),
        ("security/selinux/ss/services.c", r"DEFINE_MUTEX\(selinux_status_lock\);"),
        ("security/selinux/ss/services.c", r"DEFINE_RWLOCK\(policy_rwlock\);"),
        ("security/selinux/hooks.c", r"struct security_operations selinux_ops"),
        ("security/selinux/ss/services.c", r"void security_dump_masked_av\("),
        ("security/selinux/ss/services.c", r"void context_struct_compute_av\("),
        ("security/selinux/hooks.c", r"int inode_doinit_with_dentry"),
    ]
    for rel, pattern in targets:
        p = root / rel
        if not p.is_file():
            print(f"[warn] missing {rel}")
            continue
        text = p.read_text(encoding="utf-8")
        new_text, n = re.subn(rf"\bstatic\s+({pattern})", r"\1", text, count=1)
        if n:
            p.write_text(new_text, encoding="utf-8")
            print(f"[ok] unstatic {pattern} in {rel}")
        else:
            print(f"[skip] not static in {rel}: {pattern}")


def apply_droidspaces_fixes(root: Path) -> None:
    # 1. netprio_cgroup css->cgroup->id -> css->id
    for rel in ("include/net/netprio_cgroup.h", "net/core/netprio_cgroup.c"):
        p = root / rel
        text = p.read_text(encoding="utf-8")
        if "css->cgroup->id" in text:
            p.write_text(text.replace("css->cgroup->id", "css->id"), encoding="utf-8")
            print(f"[ok] replaced css->cgroup->id with css->id in {rel}")

    # 2. CGRP_ROOT_NOPREFIX symlink compatibility
    cg = root / "kernel/cgroup/cgroup.c"
    text = cg.read_text(encoding="utf-8")
    if "CGRP_ROOT_NOPREFIX" not in text:
        anchor = (
            "\t\tspin_lock_irq(&cgroup_file_kn_lock);\n"
            "\t\tcfile->kn = kn;\n"
            "\t\tspin_unlock_irq(&cgroup_file_kn_lock);\n"
            "\t}\n"
            "\n"
            "\treturn 0;"
        )
        repl = (
            "\t\tspin_lock_irq(&cgroup_file_kn_lock);\n"
            "\t\tcfile->kn = kn;\n"
            "\t\tspin_unlock_irq(&cgroup_file_kn_lock);\n"
            "\t}\n"
            "\n"
            "\tif (cft->ss && (cgrp->root->flags & CGRP_ROOT_NOPREFIX) && !(cft->flags & CFTYPE_NO_PREFIX)) {\n"
            "\t\tsnprintf(name, CGROUP_FILE_NAME_MAX, \"%s.%s\", cft->ss->name, cft->name);\n"
            "\t\tkernfs_create_link(cgrp->kn, name, kn);\n"
            "\t}\n"
            "\n"
            "\treturn 0;"
        )
        if anchor not in text:
            raise RuntimeError("cgroup_add_file anchor not found in kernel/cgroup/cgroup.c")
        cg.write_text(text.replace(anchor, repl, 1), encoding="utf-8")
        print("[ok] applied CGRP_ROOT_NOPREFIX patch in kernel/cgroup/cgroup.c")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("kernel_dir")
    args = parser.parse_args()
    root = Path(args.kernel_dir).resolve()
    cleanup_rejects(root)
    unstatic_selinux(root)
    apply_droidspaces_fixes(root)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
