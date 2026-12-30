"""Clang runtime and optimization choices. The first value is the backend default."""

CONSTRAINTS = {
    "hardening": ["driver", "none", "fast", "extensive", "debug"],
    "stdlib": ["driver", "libc++", "libstdc++"],
    "linker": ["system", "lld"] if host_info().os.is_macos else ["lld", "system"],
    "rtlib": ["compiler-rt", "libgcc"] if host_info().os.is_macos else ["driver", "compiler-rt", "libgcc"],
    "unwindlib": ["libunwind", "libgcc"] if host_info().os.is_macos else ["auto", "libgcc", "libunwind"],
    "lto": ["none", "thin", "full"],
}

if host_info().os.is_linux:
    CONSTRAINTS["runtime"] = ["default", "source"]
