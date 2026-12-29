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
        "compilation_mode": ["debug", "opt", "fastbuild"],
        "sanitizer": ["none", "address", "thread", "undefined", "leak"] + (["memory"] if "runtime" in backend else []),
        "exceptions": ["on", "off"],
        "rtti": ["on", "off"],
        "coverage": ["off", "on"],
    }
