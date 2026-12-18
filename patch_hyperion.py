#!/usr/bin/env python3
"""
Apply BakaSU + JackA1ltman 4.9 SUSFS helpers (reject recovery, unstatic exports)
and DroidSpaces (non-GKI 4.9) fixes across onclite 4.9 trees (LOS 20 / 23.2 / 24.0).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

DECL_RE = re.compile(r"^\s*(#|extern\b|/\*|\*|//|$)")
CODE_TRIES = [(3, 3), (3, 2), (3, 1), (3, 0), (2, 2), (2, 1), (1, 2)]
DECL_TRIES = CODE_TRIES + [(2, 0), (1, 1), (1, 0), (0, 3), (0, 2), (0, 1)]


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


def _parse_hunks(rej_text: str) -> list[list[tuple[str, str]]]:
    hunks: list[list[tuple[str, str]]] = []
    cur = None
    for ln in rej_text.split("\n"):
        if ln.startswith("@@"):
            cur = []
            hunks.append(cur)
        elif cur is not None and ln[:1] in (" ", "+", "-"):
            cur.append((ln[0], ln[1:]))
    return hunks


def _runs_of(hunk: list[tuple[str, str]]) -> list[tuple[list[str], list[str], list[str]]]:
    out, ctx, i = [], [], 0
    while i < len(hunk):
        t, s = hunk[i]
        if t == " ":
            ctx.append(s)
            i += 1
            continue
        add = []
        while i < len(hunk) and hunk[i][0] == "+":
            add.append(hunk[i][1])
            i += 1
        after, j = [], i
        while j < len(hunk) and hunk[j][0] == " " and len(after) < 3:
            after.append(hunk[j][1])
            j += 1
        out.append((ctx, add, after))
        ctx = []
    return out


def _find_seq(lines: list[str], seq: list[str]) -> list[int]:
    n = len(seq)
    return [k for k in range(len(lines) - n + 1) if lines[k : k + n] == seq]


def _place_seq(lines: list[str], before: list[str], add: list[str], after: list[str]) -> bool:
    tries = DECL_TRIES if all(DECL_RE.match(a) for a in add) else CODE_TRIES
    for nb, na in tries:
        if len(before) < nb or len(after) < na:
            continue
        seq = (before[-nb:] if nb else []) + after[:na]
        if not any(s.strip() for s in seq):
            continue
        hits = _find_seq(lines, seq)
        if len(hits) == 1:
            pos = hits[0] + nb
            lines[pos:pos] = add
            return True
    return False


def recover_addition_only_reject(rej_path: Path) -> bool:
    target = Path(str(rej_path)[:-4])
    hunks = _parse_hunks(rej_path.read_text(encoding="utf-8", errors="surrogateescape"))
    if not hunks:
        return False
    for h in hunks:
        if any(t == "-" for t, _ in h):
            return False
    lines = target.read_text(encoding="utf-8", errors="surrogateescape").split("\n")
    for h in hunks:
        carry: list[str] = []
        for ctx, add, after in _runs_of(h):
            carry = (carry + ctx)[-3:] if ctx else carry
            if _find_seq(lines, add):
                carry = (carry + add)[-3:]
                continue
            if not _place_seq(lines, carry, add, after):
                return False
            carry = (carry + add)[-3:]
    target.write_text("\n".join(lines), encoding="utf-8", errors="surrogateescape")
    rej_path.unlink()
    return True


def fix_legacy_cmdline(root: Path) -> None:
    """Fix misplaced fuzz=3 patch in short LOS 20 fs/proc/cmdline.c."""
    p = root / "fs/proc/cmdline.c"
    text = p.read_text(encoding="utf-8")
    if "CONFIG_INITRAMFS_IGNORE_SKIP_FLAG" in text:
        return
    p.write_text(
        "#include <linux/fs.h>\n"
        "#include <linux/init.h>\n"
        "#include <linux/proc_fs.h>\n"
        "#include <linux/seq_file.h>\n"
        "\n"
        "#ifdef CONFIG_KSU_SUSFS_SPOOF_CMDLINE_OR_BOOTCONFIG\n"
        "extern struct static_key_false susfs_is_fake_cmdline_or_bootconfig_buffer_set;\n"
        "extern void susfs_spoof_cmdline_or_bootconfig(struct seq_file *m);\n"
        "#endif\n"
        "\n"
        "static int cmdline_proc_show(struct seq_file *m, void *v)\n"
        "{\n"
        "#ifdef CONFIG_KSU_SUSFS_SPOOF_CMDLINE_OR_BOOTCONFIG\n"
        "\tif (static_branch_likely(&susfs_is_fake_cmdline_or_bootconfig_buffer_set)) {\n"
        "\t\tsusfs_spoof_cmdline_or_bootconfig(m);\n"
        "\t\tseq_putc(m, '\\n');\n"
        "\t\treturn 0;\n"
        "\t}\n"
        "#endif\n"
        "\tseq_printf(m, \"%s\\n\", saved_command_line);\n"
        "\treturn 0;\n"
        "}\n"
        "\n"
        "static int cmdline_proc_open(struct inode *inode, struct file *file)\n"
        "{\n"
        "\treturn single_open(file, cmdline_proc_show, NULL);\n"
        "}\n"
        "\n"
        "static const struct file_operations cmdline_proc_fops = {\n"
        "\t.open\t\t= cmdline_proc_open,\n"
        "\t.read\t\t= seq_read,\n"
        "\t.llseek\t\t= seq_lseek,\n"
        "\t.release\t= single_release,\n"
        "};\n"
        "\n"
        "static int __init proc_cmdline_init(void)\n"
        "{\n"
        "\tproc_create(\"cmdline\", 0, NULL, &cmdline_proc_fops);\n"
        "\treturn 0;\n"
        "}\n"
        "fs_initcall(proc_cmdline_init);\n",
        encoding="utf-8",
    )
    print("[ok] fixed fs/proc/cmdline.c for LOS 20")


def patch_legacy_stat_kstat(root: Path) -> bool:
    """Adapt SUSFS kstat hook to non-statx 2-arg vfs_getattr_nosec (LOS 20)."""
    stat_c = root / "fs/stat.c"
    text = stat_c.read_text(encoding="utf-8")
    old = (
        "int vfs_getattr_nosec(struct path *path, struct kstat *stat)\n"
        "{\n"
        "\tstruct inode *inode = d_backing_inode(path->dentry);\n"
        "\n"
        "\tif (inode->i_op->getattr)\n"
        "\t\treturn inode->i_op->getattr(path->mnt, path->dentry, stat);\n"
        "\n"
        "\tgeneric_fillattr(inode, stat);\n"
        "\treturn 0;\n"
        "}"
    )
    new = (
        "int vfs_getattr_nosec(struct path *path, struct kstat *stat)\n"
        "{\n"
        "\tstruct inode *inode = d_backing_inode(path->dentry);\n"
        "#ifdef CONFIG_KSU_SUSFS_SUS_KSTAT\n"
        "\tu32 susfs_mask = 0;\n"
        "\n"
        "\tif (susfs_is_current_app_uid()) {\n"
        "\t\tbool is_fuse = false;\n"
        "\t\tif (susfs_is_inode_sus_kstat(d_backing_inode(path->dentry), &is_fuse)) {\n"
        "\t\t\tsusfs_mask = is_fuse ? STATX_SUS_KSTAT_FUSE : STATX_SUS_KSTAT;\n"
        "\t\t}\n"
        "\t}\n"
        "#endif\n"
        "\n"
        "\tif (inode->i_op->getattr) {\n"
        "#ifdef CONFIG_KSU_SUSFS_SUS_KSTAT\n"
        "\t\tint err = inode->i_op->getattr(path->mnt, path->dentry, stat);\n"
        "\t\tif (!err && susfs_mask)\n"
        "\t\t\tsusfs_sus_kstat_spoof_generic_fillattr(inode, stat, susfs_mask);\n"
        "\t\treturn err;\n"
        "#else\n"
        "\t\treturn inode->i_op->getattr(path->mnt, path->dentry, stat);\n"
        "#endif\n"
        "\t}\n"
        "\n"
        "\tgeneric_fillattr(inode, stat);\n"
        "#ifdef CONFIG_KSU_SUSFS_SUS_KSTAT\n"
        "\tif (susfs_mask)\n"
        "\t\tsusfs_sus_kstat_spoof_generic_fillattr(inode, stat, susfs_mask);\n"
        "#endif\n"
        "\treturn 0;\n"
        "}"
    )
    if old not in text:
        return False
    stat_c.write_text(text.replace(old, new, 1), encoding="utf-8")
    return True


def cleanup_rejects(root: Path) -> None:
    rejs = sorted(
        p for p in root.rglob("*.rej")
        if ".git" not in p.parts and "KernelSU" not in p.parts
    )
    real = []
    for r in rejs:
        text = r.read_text(encoding="utf-8", errors="ignore")
        if ws_only_reject(text):
            print(f"[ok] removed whitespace-only reject: {r.relative_to(root)}")
            r.unlink()
        elif recover_addition_only_reject(r):
            print(f"[ok] recovered addition-only reject: {r.relative_to(root)}")
        elif str(r.relative_to(root)) == "fs/stat.c.rej" and patch_legacy_stat_kstat(root):
            print("[ok] adapted fs/stat.c kstat hook for 2-arg vfs_getattr_nosec")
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
        ("security/selinux/hooks.c", r"struct security_hook_list selinux_hooks\[\]"),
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
        new_text, n = re.subn(rf"\bstatic\s+({pattern})", r"\1", text)
        if n:
            p.write_text(new_text, encoding="utf-8")
            print(f"[ok] unstatic {pattern} ({n}x) in {rel}")
        else:
            print(f"[skip] not static in {rel}: {pattern}")


def export_clang_flags(root: Path) -> None:
    """Export CLANG_FLAGS in top-level Makefile so KSU preinit_runner compiles for arm64."""
    mk = root / "Makefile"
    text = mk.read_text(encoding="utf-8")
    if "export CLANG_FLAGS" in text:
        return
    anchor = "KBUILD_AFLAGS\t+= $(CLANG_FLAGS)\n"
    if anchor in text:
        mk.write_text(text.replace(anchor, anchor + "export CLANG_FLAGS\n", 1), encoding="utf-8")
        print("[ok] exported CLANG_FLAGS in Makefile")


def apply_droidspaces_fixes(root: Path) -> None:
    # 1. netprio_cgroup css->cgroup->id -> css->id
    for rel in ("include/net/netprio_cgroup.h", "net/core/netprio_cgroup.c"):
        p = root / rel
        if p.is_file():
            text = p.read_text(encoding="utf-8")
            if "css->cgroup->id" in text:
                p.write_text(text.replace("css->cgroup->id", "css->id"), encoding="utf-8")
                print(f"[ok] replaced css->cgroup->id with css->id in {rel}")

    # 2. CGRP_ROOT_NOPREFIX symlink compatibility (LOS 23.2/24 vs LOS 20 path)
    cg = root / "kernel/cgroup/cgroup.c"
    if not cg.is_file():
        cg = root / "kernel/cgroup.c"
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
            raise RuntimeError(f"cgroup_add_file anchor not found in {cg.relative_to(root)}")
        cg.write_text(text.replace(anchor, repl, 1), encoding="utf-8")
        print(f"[ok] applied CGRP_ROOT_NOPREFIX patch in {cg.relative_to(root)}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("kernel_dir")
    args = parser.parse_args()
    root = Path(args.kernel_dir).resolve()
    cleanup_rejects(root)
    fix_legacy_cmdline(root)
    unstatic_selinux(root)
    export_clang_flags(root)
    apply_droidspaces_fixes(root)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
