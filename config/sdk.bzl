"""Bind each SDK selection to the CPU and OS seen by Prelude and third-party cells."""

AXIS = "toolchains//config:sdk"

def platform_constraints(triple):
    arch = triple.split("-")[0]
    cpu = "arm64" if arch == "aarch64" else arch
    return ["prelude//cpu/constraints:cpu[" + cpu + "]", "prelude//os/constraints:os[linux]"]

def native_triple():
    return ("aarch64" if host_info().arch.is_aarch64 else "x86_64") + "-unknown-linux-gnu"

def sdk_selector(targets, host_sdk):
    """Map a configured target to an SDK and unconfigured execution tools to the host."""
    if not targets:
        return None
    candidates = [k for k, t in targets.items() if t.triple == native_triple()]
    if host_sdk != None and host_sdk not in candidates:
        fail("Expected a host SDK matching " + native_triple() + ", got " + host_sdk)
    host = host_sdk or (candidates[0] if len(candidates) == 1 else None)

    def choose(values):
        fallback = values[host] if host else select_fail(
            "C++ execution requires one host SDK for " + native_triple() +
            ". Pass host_sdk to cpp_toolchains() if multiple profiles match.",
        )
        return select({AXIS + "[" + k + "]": v for k, v in values.items()} | {"DEFAULT": fallback})

    return choose
