#!/usr/bin/env python3
"""
Standalone Memory / VM defaults patch for Hyperion lineage-20 (Linux 4.9):
  - vm_swappiness = 100 (mm/vmscan.c)
  - sysctl_vfs_cache_pressure = 80 (fs/dcache.c)
  - RAM-based extra_free_kbytes: 4 / 8 / 12 MB (mm/page_alloc.c)
"""

from __future__ import annotations

import argparse
from pathlib import Path


def patch_vm_defaults(root: Path) -> list[str]:
    msgs: list[str] = []

    vm = root / "mm/vmscan.c"
    vs = vm.read_text(encoding="utf-8")
    if "int vm_swappiness = 60;" in vs:
        vs = vs.replace("int vm_swappiness = 60;", "int vm_swappiness = 100;", 1)
        vm.write_text(vs, encoding="utf-8")
        msgs.append("[vm] mm/vmscan.c: vm_swappiness 60 -> 100")
    elif "int vm_swappiness = 100;" in vs:
        msgs.append("[vm] mm/vmscan.c: vm_swappiness already 100")
    else:
        raise RuntimeError("vm_swappiness anchor not found in mm/vmscan.c")

    dc = root / "fs/dcache.c"
    ds = dc.read_text(encoding="utf-8")
    old_dc = "int sysctl_vfs_cache_pressure __read_mostly = 100;"
    new_dc = "int sysctl_vfs_cache_pressure __read_mostly = 80;"
    if old_dc in ds:
        ds = ds.replace(old_dc, new_dc, 1)
        dc.write_text(ds, encoding="utf-8")
        msgs.append("[vm] fs/dcache.c: vfs_cache_pressure 100 -> 80")
    elif new_dc in ds:
        msgs.append("[vm] fs/dcache.c: vfs_cache_pressure already 80")
    else:
        raise RuntimeError("sysctl_vfs_cache_pressure anchor not found in fs/dcache.c")

    pa = root / "mm/page_alloc.c"
    ps = pa.read_text(encoding="utf-8")
    if "ram_mb >= 3500 ? 12288" not in ps:
        old_pa = (
            "int __meminit init_per_zone_wmark_min(void)\n"
            "{\n"
            "\tunsigned long lowmem_kbytes;\n"
            "\tint new_min_free_kbytes;\n"
            "\n"
            "\tlowmem_kbytes = nr_free_buffer_pages() * (PAGE_SIZE >> 10);"
        )
        new_pa = (
            "int __meminit init_per_zone_wmark_min(void)\n"
            "{\n"
            "\tunsigned long lowmem_kbytes;\n"
            "\tunsigned long ram_mb;\n"
            "\tint new_min_free_kbytes;\n"
            "\n"
            "\tram_mb = totalram_pages >> (20 - PAGE_SHIFT);\n"
            "\tif (!extra_free_kbytes)\n"
            "\t\textra_free_kbytes = ram_mb >= 3500 ? 12288 :\n"
            "\t\t\t\t    ram_mb >= 2500 ? 8192 : 4096;\n"
            "\n"
            "\tlowmem_kbytes = nr_free_buffer_pages() * (PAGE_SIZE >> 10);"
        )
        if old_pa not in ps:
            raise RuntimeError("init_per_zone_wmark_min anchor not found in mm/page_alloc.c")
        ps = ps.replace(old_pa, new_pa, 1)
        pa.write_text(ps, encoding="utf-8")
        msgs.append("[vm] mm/page_alloc.c: added RAM-based extra_free_kbytes (4/8/12 MB)")
    else:
        msgs.append("[vm] mm/page_alloc.c: extra_free_kbytes already tuned")

    return msgs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kernel", type=Path)
    args = ap.parse_args()
    for m in patch_vm_defaults(args.kernel):
        print(m)


if __name__ == "__main__":
    main()
