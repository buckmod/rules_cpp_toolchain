load("@buckmod//:defs.bzl", "module")

manifest = module(
    "rules_cpp_toolchain",
    version = "0.1.1",
    deps = {"rules_cppm": "0.9.2"},
    platform = ["prelude", "toolchains"],
    toolchain_role = "cxx",
)
