#!/usr/bin/env python3
"""
Apply KernelSU (v0.9.5 manual hooks), SUSFS non-kprobe setup, DroidSpaces
(non-GKI 4.9) patches/defconfig, and custom localversion to waffle_kernel.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path


def patch_once(path: Path, marker: str, target: str, replacement: str) -> None:
    text = path.read_text(encoding="utf-8")
    if marker in text:
        print(f"[skip] {path.name}: already contains {marker}")
        return
    if target not in text:
        raise RuntimeError(f"anchor not found in {path}: {target!r}")
    path.write_text(text.replace(target, replacement, 1), encoding="utf-8")
    print(f"[ok] patched {path}")


def apply_susfs_reject_fixes(root: Path) -> None:
    """Verify only expected .rej files from 50_add_susfs exist, fix them, and clean up."""
    rejs = sorted(str(p.relative_to(root)) for p in root.rglob("*.rej"))
    unexpected = [r for r in rejs if r not in ("fs/notify/fdinfo.c.rej", "fs/stat.c.rej")]
    if unexpected:
        raise RuntimeError(f"unexpected patch rejects: {unexpected}")

    # Fix fs/notify/fdinfo.c Hunk #4
    patch_once(
        root / "fs/notify/fdinfo.c",
        "INODE_STATE_SUS_KSTAT",
        (
            "\tinode_mark = container_of(mark, struct inotify_inode_mark, fsn_mark);\n"
            "\tinode = igrab(mark->inode);\n"
            "\tif (inode) {\n"
            "\t\tseq_printf(m, \"inotify wd:%x ino:%lx sdev:%x mask:%x ignored_mask:0 \",\n"
            "\t\t\t   inode_mark->wd, inode->i_ino, inode->i_sb->s_dev,\n"
            "\t\t\t   inotify_mark_user_mask(mark));"
        ),
        (
            "\tinode_mark = container_of(mark, struct inotify_inode_mark, fsn_mark);\n"
            "\tinode = igrab(mark->inode);\n"
            "\tif (inode) {\n"
            "#ifdef CONFIG_KSU_SUSFS_SUS_MOUNT\n"
            "\t\tu32 mask = inotify_mark_user_mask(mark);\n"
            "\t\tif (likely(current->susfs_task_state & TASK_STRUCT_NON_ROOT_USER_APP_PROC) &&\n"
            "\t\t\t\tunlikely(inode->i_state & INODE_STATE_SUS_KSTAT)) {\n"
            "\t\t\tstruct path path;\n"
            "\t\t\tchar *pathname = kmalloc(PAGE_SIZE, GFP_KERNEL);\n"
            "\t\t\tchar *dpath;\n"
            "\t\t\tif (!pathname) {\n"
            "\t\t\t\tgoto out_seq_printf;\n"
            "\t\t\t}\n"
            "\t\t\tdpath = d_path(&file->f_path, pathname, PAGE_SIZE);\n"
            "\t\t\tif (!dpath) {\n"
            "\t\t\t\tgoto out_free_pathname;\n"
            "\t\t\t}\n"
            "\t\t\tif (kern_path(dpath, 0, &path)) {\n"
            "\t\t\t\tgoto out_free_pathname;\n"
            "\t\t\t}\n"
            "\t\t\tseq_printf(m, \"inotify wd:%x ino:%lx sdev:%x mask:%x ignored_mask:0 \",\n"
            "\t\t\t   inode_mark->wd, path.dentry->d_inode->i_ino, path.dentry->d_inode->i_sb->s_dev,\n"
            "\t\t\t   mask);\n"
            "\t\t\tshow_mark_fhandle(m, path.dentry->d_inode);\n"
            "\t\t\tseq_putc(m, '\\n');\n"
            "\t\t\tiput(inode);\n"
            "\t\t\tpath_put(&path);\n"
            "\t\t\tkfree(pathname);\n"
            "\t\t\treturn;\n"
            "out_free_pathname:\n"
            "\t\t\tkfree(pathname);\n"
            "\t\t}\n"
            "out_seq_printf:\n"
            "#endif\n"
            "\t\tseq_printf(m, \"inotify wd:%x ino:%lx sdev:%x mask:%x ignored_mask:0 \",\n"
            "\t\t\t   inode_mark->wd, inode->i_ino, inode->i_sb->s_dev,\n"
            "\t\t\t   inotify_mark_user_mask(mark));"
        ),
    )

    # Fix fs/stat.c Hunk #1
    patch_once(
        root / "fs/stat.c",
        "susfs_sus_ino_for_generic_fillattr",
        (
            "#include <linux/pagemap.h>\n"
            "\n"
            "#include <asm/uaccess.h>\n"
            "#include <asm/unistd.h>"
        ),
        (
            "#include <linux/pagemap.h>\n"
            "#if defined(CONFIG_KSU_SUSFS_SUS_KSTAT) || defined(CONFIG_KSU_SUSFS_SUS_MOUNT)\n"
            "#include <linux/susfs_def.h>\n"
            "#endif\n"
            "\n"
            "#include <asm/uaccess.h>\n"
            "#include <asm/unistd.h>\n"
            "\n"
            "#ifdef CONFIG_KSU_SUSFS_SUS_KSTAT\n"
            "extern void susfs_sus_ino_for_generic_fillattr(unsigned long ino, struct kstat *stat);\n"
            "#endif"
        ),
    )
    patch_once(
        root / "fs/stat.c",
        "INODE_STATE_SUS_KSTAT",
        (
            "void generic_fillattr(struct inode *inode, struct kstat *stat)\n"
            "{\n"
            "\tstat->dev = inode->i_sb->s_dev;"
        ),
        (
            "void generic_fillattr(struct inode *inode, struct kstat *stat)\n"
            "{\n"
            "#ifdef CONFIG_KSU_SUSFS_SUS_KSTAT\n"
            "\tif (likely(current->susfs_task_state & TASK_STRUCT_NON_ROOT_USER_APP_PROC) &&\n"
            "\t\t\tunlikely(inode->i_state & INODE_STATE_SUS_KSTAT)) {\n"
            "\t\tsusfs_sus_ino_for_generic_fillattr(inode->i_ino, stat);\n"
            "\t\tstat->mode = inode->i_mode;\n"
            "\t\tstat->rdev = inode->i_rdev;\n"
            "\t\tstat->uid = inode->i_uid;\n"
            "\t\tstat->gid = inode->i_gid;\n"
            "\t\treturn;\n"
            "\t}\n"
            "#endif\n"
            "\tstat->dev = inode->i_sb->s_dev;"
        ),
    )

    for r in rejs:
        (root / r).unlink(missing_ok=True)


def disable_ksu_kprobes(ksu_dir: Path) -> None:
    """Follow susfs4ksu README: disable CONFIG_KPROBES hooks inside KernelSU."""
    pattern = re.compile(r"^(\s*)#ifdef\s+CONFIG_KPROBES\b", re.M)
    count = 0
    for p in ksu_dir.rglob("*"):
        if p.suffix not in (".c", ".h"):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        new_text, n = pattern.subn(r"\1#if defined(CONFIG_KPROBES) && 0", text)
        if n:
            p.write_text(new_text, encoding="utf-8")
            count += n
    print(f"[ok] disabled CONFIG_KPROBES in KernelSU ({count} occurrences)")


def apply_ksu_manual_hooks(root: Path) -> None:
    # Fix 3-arg security_add_hooks backport in waffle_kernel
    core_hook = root / "drivers/kernelsu/core_hook.c"
    ch_text = core_hook.read_text(encoding="utf-8")
    old_sec = "security_add_hooks(ksu_hooks, ARRAY_SIZE(ksu_hooks));"
    new_sec = 'security_add_hooks(ksu_hooks, ARRAY_SIZE(ksu_hooks), "ksu");'
    if old_sec in ch_text:
        core_hook.write_text(ch_text.replace(old_sec, new_sec), encoding="utf-8")
        print("[ok] patched 3-arg security_add_hooks in drivers/kernelsu/core_hook.c")

    # 1. fs/exec.c
    patch_once(
        root / "fs/exec.c",
        "ksu_handle_execveat_ksud",
        (
            "static int do_execveat_common(int fd, struct filename *filename,\n"
            "\t\t\t      struct user_arg_ptr argv,\n"
            "\t\t\t      struct user_arg_ptr envp,\n"
            "\t\t\t      int flags)\n"
            "{\n"
            "\treturn __do_execve_file(fd, filename, argv, envp, flags, NULL);\n"
            "}"
        ),
        (
            "#ifdef CONFIG_KSU\n"
            "extern bool ksu_execveat_hook __read_mostly;\n"
            "extern int ksu_handle_execveat_ksud(int *fd, struct filename **filename_ptr,\n"
            "\t\t\t\t    void *argv, void *envp, int *flags);\n"
            "extern int ksu_handle_execveat_sucompat(int *fd, struct filename **filename_ptr,\n"
            "\t\t\t\t\tvoid *argv, void *envp, int *flags);\n"
            "#endif\n"
            "static int do_execveat_common(int fd, struct filename *filename,\n"
            "\t\t\t      struct user_arg_ptr argv,\n"
            "\t\t\t      struct user_arg_ptr envp,\n"
            "\t\t\t      int flags)\n"
            "{\n"
            "#ifdef CONFIG_KSU\n"
            "\tif (unlikely(ksu_execveat_hook))\n"
            "\t\tksu_handle_execveat_ksud(&fd, &filename, &argv, &envp, &flags);\n"
            "\telse\n"
            "\t\tksu_handle_execveat_sucompat(&fd, &filename, &argv, &envp, &flags);\n"
            "#endif\n"
            "\treturn __do_execve_file(fd, filename, argv, envp, flags, NULL);\n"
            "}"
        ),
    )

    # 2. fs/open.c
    patch_once(
        root / "fs/open.c",
        "ksu_handle_faccessat",
        (
            "SYSCALL_DEFINE3(faccessat, int, dfd, const char __user *, filename, int, mode)\n"
            "{\n"
            "\tconst struct cred *old_cred;\n"
            "\tstruct cred *override_cred;\n"
            "\tstruct path path;\n"
            "\tstruct inode *inode;\n"
            "\tstruct vfsmount *mnt;\n"
            "\tint res;\n"
            "\tunsigned int lookup_flags = LOOKUP_FOLLOW;"
        ),
        (
            "#ifdef CONFIG_KSU\n"
            "extern int ksu_handle_faccessat(int *dfd, const char __user **filename_user,\n"
            "\t\t\t\tint *mode, int *flags);\n"
            "#endif\n"
            "SYSCALL_DEFINE3(faccessat, int, dfd, const char __user *, filename, int, mode)\n"
            "{\n"
            "\tconst struct cred *old_cred;\n"
            "\tstruct cred *override_cred;\n"
            "\tstruct path path;\n"
            "\tstruct inode *inode;\n"
            "\tstruct vfsmount *mnt;\n"
            "\tint res;\n"
            "\tunsigned int lookup_flags = LOOKUP_FOLLOW;\n"
            "#ifdef CONFIG_KSU\n"
            "\tksu_handle_faccessat(&dfd, &filename, &mode, NULL);\n"
            "#endif"
        ),
    )

    # 3. fs/read_write.c
    patch_once(
        root / "fs/read_write.c",
        "ksu_handle_vfs_read",
        (
            "ssize_t vfs_read(struct file *file, char __user *buf, size_t count, loff_t *pos)\n"
            "{\n"
            "\tssize_t ret;"
        ),
        (
            "#ifdef CONFIG_KSU\n"
            "extern bool ksu_vfs_read_hook __read_mostly;\n"
            "extern int ksu_handle_vfs_read(struct file **file_ptr, char __user **buf_ptr,\n"
            "\t\t\t       size_t *count_ptr, loff_t **pos);\n"
            "#endif\n"
            "ssize_t vfs_read(struct file *file, char __user *buf, size_t count, loff_t *pos)\n"
            "{\n"
            "\tssize_t ret;\n"
            "#ifdef CONFIG_KSU\n"
            "\tif (unlikely(ksu_vfs_read_hook))\n"
            "\t\tksu_handle_vfs_read(&file, &buf, &count, &pos);\n"
            "#endif"
        ),
    )

    # 4. fs/stat.c (64-bit newfstatat and 32-bit compat fstatat64)
    patch_once(
        root / "fs/stat.c",
        "ksu_handle_stat",
        (
            "SYSCALL_DEFINE4(newfstatat, int, dfd, const char __user *, filename,\n"
            "\t\tstruct stat __user *, statbuf, int, flag)\n"
            "{\n"
            "\tstruct kstat stat;\n"
            "\tint error;\n"
            "\n"
            "\terror = vfs_fstatat(dfd, filename, &stat, flag);"
        ),
        (
            "#ifdef CONFIG_KSU\n"
            "extern int ksu_handle_stat(int *dfd, const char __user **filename_user, int *flags);\n"
            "#endif\n"
            "SYSCALL_DEFINE4(newfstatat, int, dfd, const char __user *, filename,\n"
            "\t\tstruct stat __user *, statbuf, int, flag)\n"
            "{\n"
            "\tstruct kstat stat;\n"
            "\tint error;\n"
            "\n"
            "#ifdef CONFIG_KSU\n"
            "\tksu_handle_stat(&dfd, &filename, &flag);\n"
            "#endif\n"
            "\terror = vfs_fstatat(dfd, filename, &stat, flag);"
        ),
    )
    patch_once(
        root / "fs/stat.c",
        "/* ksu_fstatat64_hook */",
        (
            "SYSCALL_DEFINE4(fstatat64, int, dfd, const char __user *, filename,\n"
            "\t\tstruct stat64 __user *, statbuf, int, flag)\n"
            "{\n"
            "\tstruct kstat stat;\n"
            "\tint error;\n"
            "\n"
            "\terror = vfs_fstatat(dfd, filename, &stat, flag);"
        ),
        (
            "SYSCALL_DEFINE4(fstatat64, int, dfd, const char __user *, filename,\n"
            "\t\tstruct stat64 __user *, statbuf, int, flag)\n"
            "{\n"
            "\tstruct kstat stat;\n"
            "\tint error;\n"
            "\n"
            "#ifdef CONFIG_KSU /* ksu_fstatat64_hook */\n"
            "\tksu_handle_stat(&dfd, &filename, &flag);\n"
            "#endif\n"
            "\terror = vfs_fstatat(dfd, filename, &stat, flag);"
        ),
    )

    # 5. drivers/input/input.c (Safe Mode volume-down hook)
    patch_once(
        root / "drivers/input/input.c",
        "ksu_handle_input_handle_event",
        (
            "static void input_handle_event(struct input_dev *dev,\n"
            "\t\t\t       unsigned int type, unsigned int code, int value)\n"
            "{\n"
            "\tint disposition = input_get_disposition(dev, type, code, &value);"
        ),
        (
            "#ifdef CONFIG_KSU\n"
            "extern bool ksu_input_hook __read_mostly;\n"
            "extern int ksu_handle_input_handle_event(unsigned int *type, unsigned int *code,\n"
            "\t\t\t\t\t int *value);\n"
            "#endif\n"
            "static void input_handle_event(struct input_dev *dev,\n"
            "\t\t\t       unsigned int type, unsigned int code, int value)\n"
            "{\n"
            "\tint disposition = input_get_disposition(dev, type, code, &value);\n"
            "#ifdef CONFIG_KSU\n"
            "\tif (unlikely(ksu_input_hook))\n"
            "\t\tksu_handle_input_handle_event(&type, &code, &value);\n"
            "#endif"
        ),
    )

    # 6. fs/devpts/inode.c
    patch_once(
        root / "fs/devpts/inode.c",
        "ksu_handle_devpts",
        (
            "void *devpts_get_priv(struct dentry *dentry)\n"
            "{\n"
            "\tif (dentry->d_sb->s_magic != DEVPTS_SUPER_MAGIC)\n"
            "\t\treturn NULL;\n"
            "\treturn dentry->d_fsdata;\n"
            "}"
        ),
        (
            "#ifdef CONFIG_KSU\n"
            "extern int ksu_handle_devpts(struct inode *inode);\n"
            "#endif\n"
            "void *devpts_get_priv(struct dentry *dentry)\n"
            "{\n"
            "\tif (dentry->d_sb->s_magic != DEVPTS_SUPER_MAGIC)\n"
            "\t\treturn NULL;\n"
            "#ifdef CONFIG_KSU\n"
            "\tksu_handle_devpts(dentry->d_inode);\n"
            "#endif\n"
            "\treturn dentry->d_fsdata;\n"
            "}"
        ),
    )


def fix_netprio_cgroup(root: Path) -> None:
    """Fix incomplete cgroup->id removal in netprio_cgroup when CGROUP_NET_PRIO=y."""
    for rel in ("include/net/netprio_cgroup.h", "net/core/netprio_cgroup.c"):
        p = root / rel
        text = p.read_text(encoding="utf-8")
        if "css->cgroup->id" in text:
            p.write_text(text.replace("css->cgroup->id", "css->id"), encoding="utf-8")
            print(f"[ok] replaced css->cgroup->id with css->id in {rel}")


def backport_path_umount(root: Path) -> None:
    """Backport can_umount + path_umount to fs/namespace.c and fs/internal.h."""
    patch_once(
        root / "fs/namespace.c",
        "int path_umount(",
        "SYSCALL_DEFINE2(umount, char __user *, name, int, flags)",
        (
            "static int can_umount(const struct path *path, int flags)\n"
            "{\n"
            "\tstruct mount *mnt = real_mount(path->mnt);\n"
            "\n"
            "\tif (flags & ~(MNT_FORCE | MNT_DETACH | MNT_EXPIRE | UMOUNT_NOFOLLOW))\n"
            "\t\treturn -EINVAL;\n"
            "\tif (!may_mount())\n"
            "\t\treturn -EPERM;\n"
            "\tif (path->dentry != path->mnt->mnt_root)\n"
            "\t\treturn -EINVAL;\n"
            "\tif (!check_mnt(mnt))\n"
            "\t\treturn -EINVAL;\n"
            "\tif (mnt->mnt.mnt_flags & MNT_LOCKED)\n"
            "\t\treturn -EINVAL;\n"
            "\tif (flags & MNT_FORCE && !capable(CAP_SYS_ADMIN))\n"
            "\t\treturn -EPERM;\n"
            "\treturn 0;\n"
            "}\n"
            "\n"
            "int path_umount(struct path *path, int flags)\n"
            "{\n"
            "\tstruct mount *mnt = real_mount(path->mnt);\n"
            "\tint ret;\n"
            "\n"
            "\tret = can_umount(path, flags);\n"
            "\tif (!ret)\n"
            "\t\tret = do_umount(mnt, flags);\n"
            "\n"
            "\tdput(path->dentry);\n"
            "\tmntput_no_expire(mnt);\n"
            "\treturn ret;\n"
            "}\n"
            "\n"
            "SYSCALL_DEFINE2(umount, char __user *, name, int, flags)"
        ),
    )
    patch_once(
        root / "fs/internal.h",
        "path_umount(",
        "extern void __init mnt_init(void);",
        "extern void __init mnt_init(void);\nint path_umount(struct path *path, int flags);",
    )


def fix_overlayfs_and_irq_work(root: Path) -> None:
    """Fix 4-arg vfs_getattr in overlayfs/inode.c and missing irq_work.h in cpufreq_interactive.c."""
    ovl = root / "fs/overlayfs/inode.c"
    ovl_text = ovl.read_text(encoding="utf-8")
    old_call = "\t\terr = vfs_getattr(&realpath, stat);\n"
    new_call = "\t\terr = vfs_getattr(&realpath, stat, request_mask, flags);\n"
    if old_call in ovl_text:
        ovl.write_text(ovl_text.replace(old_call, new_call, 1), encoding="utf-8")
        print("[ok] fixed 4-arg vfs_getattr in fs/overlayfs/inode.c")

    patch_once(
        root / "drivers/cpufreq/cpufreq_interactive.c",
        "<linux/irq_work.h>",
        "#include <linux/hrtimer.h>\n",
        "#include <linux/hrtimer.h>\n#include <linux/irq_work.h>\n",
    )


def apply_droidspaces_cgroup_patch(root: Path) -> None:
    patch_once(
        root / "kernel/cgroup/cgroup.c",
        "CGRP_ROOT_NOPREFIX",
        (
            "\t\tspin_lock_irq(&cgroup_file_kn_lock);\n"
            "\t\tcfile->kn = kn;\n"
            "\t\tspin_unlock_irq(&cgroup_file_kn_lock);\n"
            "\t}\n"
            "\n"
            "\treturn 0;"
        ),
        (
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
        ),
    )


def update_defconfig(root: Path, localversion: str) -> None:
    cfg_path = root / "arch/arm64/configs/onc-perf_defconfig"
    lines = cfg_path.read_text(encoding="utf-8").splitlines()

    updates: dict[str, str | None] = {
        # Custom kernel name
        "CONFIG_LOCALVERSION": f'"{localversion}"',
        # Disable kprobes for manual KSU + SafeMode accuracy
        "CONFIG_KPROBES": None,
        "CONFIG_KPROBE_EVENT": None,
        # KernelSU + SUSFS v1.5.5
        "CONFIG_KSU": "y",
        "CONFIG_KSU_DEBUG": None,
        "CONFIG_KSU_SUSFS": "y",
        "CONFIG_KSU_SUSFS_HAS_MAGIC_MOUNT": "y",
        "CONFIG_KSU_SUSFS_SUS_PATH": "y",
        "CONFIG_KSU_SUSFS_SUS_MOUNT": "y",
        "CONFIG_KSU_SUSFS_AUTO_ADD_SUS_KSU_DEFAULT_MOUNT": "y",
        "CONFIG_KSU_SUSFS_AUTO_ADD_SUS_BIND_MOUNT": "y",
        "CONFIG_KSU_SUSFS_SUS_KSTAT": "y",
        "CONFIG_KSU_SUSFS_SUS_OVERLAYFS": "y",
        "CONFIG_KSU_SUSFS_TRY_UMOUNT": "y",
        "CONFIG_KSU_SUSFS_AUTO_ADD_TRY_UMOUNT_FOR_BIND_MOUNT": "y",
        "CONFIG_KSU_SUSFS_SPOOF_UNAME": "y",
        "CONFIG_KSU_SUSFS_ENABLE_LOG": "y",
        "CONFIG_KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS": "y",
        "CONFIG_KSU_SUSFS_SPOOF_CMDLINE_OR_BOOTCONFIG": "y",
        "CONFIG_KSU_SUSFS_OPEN_REDIRECT": "y",
        # DroidSpaces (non-GKI 4.9)
        "CONFIG_ANDROID_PARANOID_NETWORK": None,
        "CONFIG_SYSCTL": "y",
        "CONFIG_SYSVIPC": "y",
        "CONFIG_POSIX_MQUEUE": "y",
        "CONFIG_NAMESPACES": "y",
        "CONFIG_PID_NS": "y",
        "CONFIG_UTS_NS": "y",
        "CONFIG_IPC_NS": "y",
        "CONFIG_USER_NS": "y",
        "CONFIG_NET_NS": "y",
        "CONFIG_SECCOMP": "y",
        "CONFIG_SECCOMP_FILTER": "y",
        "CONFIG_CGROUPS": "y",
        "CONFIG_CGROUP_DEVICE": "y",
        "CONFIG_CGROUP_SCHED": "y",
        "CONFIG_FAIR_GROUP_SCHED": "y",
        "CONFIG_CGROUP_FREEZER": "y",
        "CONFIG_CGROUP_NET_PRIO": "y",
        "CONFIG_MEMCG": "y",
        "CONFIG_MEMCG_SWAP": "y",
        "CONFIG_CFS_BANDWIDTH": "y",
        "CONFIG_CGROUP_PIDS": "y",
        "CONFIG_CPUSETS": "y",
        "CONFIG_CGROUP_CPUACCT": "y",
        "CONFIG_DEVTMPFS": "y",
        "CONFIG_OVERLAY_FS": "y",
        "CONFIG_TMPFS_POSIX_ACL": "y",
        "CONFIG_TMPFS_XATTR": "y",
        "CONFIG_FW_LOADER": "y",
        "CONFIG_FW_LOADER_USER_HELPER": "y",
        "CONFIG_FW_LOADER_COMPRESS": "y",
        "CONFIG_VETH": "y",
        "CONFIG_BRIDGE": "y",
        "CONFIG_NETFILTER": "y",
        "CONFIG_BRIDGE_NETFILTER": "y",
        "CONFIG_NETFILTER_ADVANCED": "y",
        "CONFIG_NF_CONNTRACK": "y",
        "CONFIG_IP_NF_IPTABLES": "y",
        "CONFIG_IP_NF_FILTER": "y",
        "CONFIG_NF_NAT": "y",
        "CONFIG_NF_TABLES": "y",
        "CONFIG_IP_NF_TARGET_MASQUERADE": "y",
        "CONFIG_NETFILTER_XT_TARGET_MASQUERADE": "y",
        "CONFIG_NETFILTER_XT_TARGET_TCPMSS": "y",
        "CONFIG_NETFILTER_XT_MATCH_ADDRTYPE": "y",
        "CONFIG_NF_CONNTRACK_NETLINK": "y",
        "CONFIG_NF_NAT_REDIRECT": "y",
        "CONFIG_IP_ADVANCED_ROUTER": "y",
        "CONFIG_IP_MULTIPLE_TABLES": "y",
        "CONFIG_NF_CONNTRACK_IPV4": "y",
        "CONFIG_NF_NAT_IPV4": "y",
        "CONFIG_IP_NF_NAT": "y",
        "CONFIG_IPV6": "y",
        "CONFIG_IPV6_MULTIPLE_TABLES": "y",
        "CONFIG_IP6_NF_IPTABLES": "y",
        "CONFIG_IP6_NF_FILTER": "y",
        "CONFIG_IP6_NF_MANGLE": "y",
        "CONFIG_IP6_NF_NAT": "y",
        "CONFIG_IP6_NF_TARGET_MASQUERADE": "y",
        "CONFIG_NF_CONNTRACK_IPV6": "y",
        "CONFIG_NF_NAT_IPV6": "y",
        "CONFIG_MACVLAN": "y",
        # UFW / Fail2Ban extras
        "CONFIG_IP_NF_TARGET_REJECT": "y",
        "CONFIG_IP6_NF_TARGET_REJECT": "y",
        "CONFIG_NETFILTER_XT_MATCH_RECENT": "y",
        "CONFIG_IP_SET": "y",
        "CONFIG_IP_SET_HASH_IP": "y",
        "CONFIG_IP_SET_HASH_NET": "y",
        "CONFIG_NETFILTER_XT_SET": "y",
    }

    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        m_set = re.match(r"^(CONFIG_[A-Za-z0-9_]+)=", line)
        m_unset = re.match(r"^# (CONFIG_[A-Za-z0-9_]+) is not set$", line)
        key = m_set.group(1) if m_set else (m_unset.group(1) if m_unset else None)
        if key and key in updates:
            seen.add(key)
            val = updates[key]
            new_lines.append(f"{key}={val}" if val is not None else f"# {key} is not set")
        else:
            new_lines.append(line)

    missing = [k for k in updates if k not in seen]
    if missing:
        new_lines.append("")
        new_lines.append("# Custom KSU + SUSFS + DroidSpaces options")
        for k in missing:
            val = updates[k]
            new_lines.append(f"{k}={val}" if val is not None else f"# {k} is not set")

    cfg_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    print(f"[ok] updated {cfg_path} ({len(updates)} options configured)")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("kernel_dir")
    parser.add_argument("--localversion", default="-Waffle-OC")
    args = parser.parse_args()

    root = Path(args.kernel_dir).resolve()
    apply_susfs_reject_fixes(root)
    disable_ksu_kprobes(root / "KernelSU" / "kernel")
    apply_ksu_manual_hooks(root)
    fix_netprio_cgroup(root)
    backport_path_umount(root)
    fix_overlayfs_and_irq_work(root)
    apply_droidspaces_cgroup_patch(root)
    update_defconfig(root, args.localversion)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
