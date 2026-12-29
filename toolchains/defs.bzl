"""Register the workspace C++ compiler and the tools used by Prelude C++ modules."""

load("//config:sdk.bzl", "native_triple", "sdk_selector")
load(":clang.bzl", "clang_toolchains")
load(":common.bzl", "common_toolchains")
load(":gcc.bzl", "gcc_toolchains")

def cpp_toolchains(*, compiler, targets = {}, host_sdk = None, register_python = True, **kwargs):
    """Register the workspace toolchains once in toolchains//:."""
    if get_cell_name() != "toolchains" or get_base_path():
        fail("Register C++ toolchains only at toolchains//:")
    if compiler not in ["clang", "gcc"]:
        fail("Expected clang or gcc, got " + compiler)
    common_toolchains(register_python)
    register = {"clang": clang_toolchains, "gcc": gcc_toolchains}[compiler]
    inputs = {"runtime_sources": "sdk_sources"}
    choose = sdk_selector(targets, host_sdk)
    if targets:
        if compiler != "clang" or host_info().os.is_macos:
            fail("SDK profiles require Clang on Linux")
        for key, sdk in targets.items():
            if getattr(sdk, "linkage", "static") not in ["static", "shared"]:
                fail(key + ": linkage must be static or shared")
            if not sdk.runtime and (not sdk.sysroot or not kwargs.get("runtime_sources")):
                fail(key + ": a source runtime requires a sysroot and runtime_sources")
            if not sdk.sysroot and sdk.triple != native_triple():
                fail(key + ": cross-compilation requires a sysroot")
        for key in ("target_triple", "sysroot", "runtime_prefix", "runtime_linkage"):
            if key in kwargs:
                fail("SDK profiles already configure " + key)
        _input(name = "sdk_runtime", archive = choose({k: t.runtime for k, t in targets.items()}))
        _input(name = "sdk_sysroot", archive = choose({k: t.sysroot for k, t in targets.items()}))
        kwargs["runtime_prefix"] = ":sdk_runtime"
    else:
        inputs.update({"runtime_prefix": "sdk_runtime", "sysroot": "sdk_sysroot"})
    for key, name in inputs.items():
        value = kwargs.get(key)
        if type(value) == "string" and (value.startswith(":") or "//" in value):
            _input(name = name, archive = value)
            kwargs[key] = ":" + name
    if compiler == "clang":
        kwargs["targets"] = targets
        kwargs["select_sdk"] = choose
    register(**kwargs)

def _input_impl(ctx):
    if not ctx.attrs.archive:
        fail("The selected SDK has no archive for " + ctx.label.name)
    return [ctx.attrs.archive[DefaultInfo]]

# Select the artifact in the target configuration, then unpack the immutable
# archive once on the execution platform, independent of application flags.
_input = rule(impl = _input_impl, attrs = {"archive": attrs.option(attrs.exec_dep(), default = None)})
