"""Declare the constraint settings used by the C++ toolchains."""

load(":backend.bzl", "constraints")
load(":sdk.bzl", "platform_constraints")

def cpp_constraints(*, compiler, targets = {}):
    """Declare shared configuration axes in the toolchains//config package."""
    if get_cell_name() != "toolchains" or get_base_path() != "config":
        fail("Declare C++ settings at toolchains//config:")
    if targets:
        native.constraint(name = "sdk", default = "_exec", values = ["_exec"] + list(targets), visibility = ["PUBLIC"])
        for name in targets:
            native.platform(name = "sdk-" + name, constraint_values = [":sdk[" + name + "]"] + platform_constraints(targets[name].triple), visibility = ["PUBLIC"])
    native.configuration_alias(
        name = "default",
        actual = ":sdk-" + list(targets)[0] if targets else "prelude//platforms:default",
        visibility = ["PUBLIC"],
    )
    for axis, choices in constraints(compiler).items():
        native.constraint(name = axis, default = choices[0], values = choices, visibility = ["PUBLIC"])
