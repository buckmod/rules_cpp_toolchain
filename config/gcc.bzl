"""GCC uses the system linker, libstdc++ and libgcc even in release builds."""

CONSTRAINTS = {
    "stdlib": ["libstdc++", "libc++", "driver"],
    "linker": ["system", "lld"],
    "rtlib": ["libgcc", "compiler-rt"],
    "unwindlib": ["libgcc", "libunwind"],
    "lto": ["none", "full"],
}
