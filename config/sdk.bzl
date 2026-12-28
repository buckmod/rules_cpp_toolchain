"""Bind each SDK selection to the CPU and OS seen by Prelude and third-party cells."""

load("@toolchains//:targets.bzl", _targets = "TARGETS")
load(":registration.bzl", "registered_targets")

TARGETS = registered_targets(_targets)
DEFAULT = list(TARGETS)[0] if TARGETS else None
AXIS = get_root_cell_name() + "//buck/config:sdk"

def platform_constraints(triple):
    arch = triple.split("-")[0]
    cpu = "arm64" if arch == "aarch64" else arch
    return ["prelude//cpu/constraints:cpu[" + cpu + "]", "prelude//os/constraints:os[linux]"]

def sdk_modifiers(name):
    return [AXIS + "[" + name + "]"] + platform_constraints(TARGETS[name].triple)

def native_triple():
    return ("aarch64" if host_info().arch.is_aarch64 else "x86_64") + "-unknown-linux-gnu"

def _execution_profile():
    # Execution dependencies have no target SDK constraint.
    native = sorted([k for k, t in TARGETS.items() if t.triple == native_triple()])
    profile = read_root_config("rules_cppm", "host_sdk")
    if profile != None:
        return profile if profile in native else None
    return native[0] if len(native) == 1 else None

_HOST = _execution_profile()

def sdk_select(values):
    fallback = values[_HOST] if _HOST else select_fail(
        "C++ execution requires one host SDK for " + native_triple() +
        ". Add a native profile and set [rules_cppm] host_sdk to its name if multiple profiles match.",
    )
    return select({AXIS + "[" + k + "]": v for k, v in values.items()} | {"DEFAULT": fallback})
