"""Clang runtime and optimization choices. The first value is the default."""

CONSTRAINTS = {
    "hardening": ["debug", "none", "fast", "extensive"],
    "stdlib": ["libc++", "driver", "libstdc++"],
    "linker": ["system", "lld"] if host_info().os.is_macos else ["lld", "system"],
    "rtlib": ["compiler-rt", "libgcc"],
    "unwindlib": ["libunwind", "libgcc"] if host_info().os.is_macos else ["auto", "libgcc", "libunwind"],
    "lto": ["none", "thin", "full"],
    "split_dwarf": ["off", "on"],
    "non_cascading": ["off", "on"],
}

if not host_info().os.is_macos:
    CONSTRAINTS["runtime"] = ["default", "source"]
