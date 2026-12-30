"""One compiler family for the workspace constraints and toolchains."""

load(":clang.bzl", clang_constraints = "CONSTRAINTS")
load(":gcc.bzl", gcc_constraints = "CONSTRAINTS")

def constraints(compiler):
    if compiler == "clang":
        backend = clang_constraints
    elif compiler == "gcc":
        backend = gcc_constraints
    else:
        fail("Expected clang or gcc, got " + compiler)

    return backend | {
        "optimization": ["none", "speed", "size"],
        "debug_info": ["driver", "full", "none"] + (["split"] if compiler == "clang" and host_info().os.is_linux else []),
        "assertions": ["on", "off"],
        "sanitizer": ["none", "address", "thread", "leak"] + (["memory"] if compiler == "clang" and host_info().os.is_linux else []),
        "ubsan": ["off", "on"],
        "exceptions": ["on", "off"],
        "rtti": ["on", "off"],
        "coverage": ["off", "on"],
    }
