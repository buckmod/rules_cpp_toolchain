load("@buckmod//:defs.bzl", "module")

manifest = module(
    "rules_cpp_toolchain",
    version = "2",
    deps = {"rules_cppm": "0.9.0"},
    platform = ["prelude", "toolchains"],
    toolchain_role = "cxx",
)
