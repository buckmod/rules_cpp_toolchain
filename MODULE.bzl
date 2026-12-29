load("@buckmod//:defs.bzl", "module")

manifest = module(
    "rules_cpp_toolchain",
    version = "0.1.2",
    deps = {"rules_cppm": "buckmod/rules_cppm@0.9.3"},
    platform = ["prelude", "toolchains"],
    toolchain_role = "cxx",
)
