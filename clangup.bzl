"""Select a host Clang and Linux target SDKs from pinned release records."""

load("@buckmod//:defs.bzl", "toolchain")

def sdk(triple, sysroot, *, linkage = "static", cpu = "", source = False):
    """Select one target ABI. The first profile is the workspace default."""
    return struct(triple = triple, sysroot = sysroot, linkage = linkage, cpu = cpu, source = source)

def clangup(*, rules, compiler, host, module_name = "rules_cpp_toolchain", runtime = None, targets = {}, releases = None):
    """Pin the C++ rule module independently of the LLVM release."""
    return toolchain(
        module_name,
        rules,
        implementation = _select,
        releases = releases,
        inputs = struct(compiler = compiler, host = host, runtime = runtime, targets = targets),
    )

def _contract(release, package, target):
    record = release(package).get(target)
    if type(record) != "dict" or type(record.get("sdk")) != "dict":
        return {}
    return record["sdk"]

def _version(package):
    version, _, revision = package.partition("@")[2].rpartition("-")
    if not revision or revision.startswith("0") or not all([c in "0123456789" for c in revision.elems()]):
        return ""
    return version

def _compatible(runtime, profile, abi):
    component = profile.sysroot.partition("@")[0]
    if component == runtime.get("sysroot"):
        required = {"version": runtime.get("sysroot_version"), "abi": runtime.get("abi")}
    else:
        required = runtime.get("compatible_sysroots", {}).get(component, {})
    return (
        profile.linkage in runtime.get("linkages", []) and
        required.get("version") == _version(profile.sysroot) and
        required.get("abi") == abi
    )

def _select(ctx):
    if ctx.role != "cxx":
        return "Expected the cxx toolchain role"
    args = ctx.inputs
    release = ctx.release
    compiler = _contract(release, args.compiler, args.host)
    if compiler.get("role") != "compiler" or compiler.get("driver") != "clang" or not args.host.endswith("-linux-gnu"):
        return "Expected a Linux Clang compiler for {}#{}".format(args.compiler, args.host)
    version = _version(args.compiler)
    if not version:
        return "Expected a versioned Clang release"
    if args.runtime == None:
        if args.targets != {}:
            return "SDK profiles require a runtime release"
        return struct(
            artifacts = {"compiler": (args.compiler, args.host)},
            profiles = {},
            options = {"distribution": ":cxx_compiler"},
        )
    source = _contract(release, args.runtime, "source")
    if (
        _version(args.runtime) != version or
        source.get("role") != "runtime_source" or
        source.get("compiler") != "clang" or
        source.get("compiler_version") != version
    ):
        return "Expected matching runtime sources for " + args.compiler
    if type(args.targets) != "dict" or not args.targets:
        return "Expected at least one target SDK"
    artifacts = {"compiler": (args.compiler, args.host), "source": (args.runtime, "source")}
    profiles = {}
    for name, spec in args.targets.items():
        triple = spec.triple
        if spec.linkage not in ["static", "shared"] or not (triple.endswith("-linux-gnu") or triple.endswith("-linux-musl")):
            return "Unsupported target or linkage for " + name
        if not _version(spec.sysroot) or type(spec.source) != "bool" or type(spec.cpu) != "string":
            return "Expected a versioned sysroot, a boolean source flag and a CPU string for " + name
        root = _contract(release, spec.sysroot, triple)
        abi = root.get("abi", {})
        libc = "musl" if triple.endswith("-musl") else "glibc"
        if root.get("role") != "sysroot" or type(abi) != "dict" or abi.get("libc") != libc or not abi.get("libc_version"):
            return "Expected a matching sysroot for {}#{}".format(spec.sysroot, triple)
        sysroot = _input(artifacts, "sysroot", spec.sysroot, triple)
        runtime = _contract(release, args.runtime, triple)
        binary = None
        if not spec.source and runtime:
            if runtime.get("role") != "runtime" or runtime.get("compiler") != "clang" or runtime.get("compiler_version") != version:
                return "Incompatible runtime metadata for " + triple
            if _compatible(runtime, spec, abi):
                binary = _input(artifacts, "runtime", args.runtime, triple)
        profiles[name] = dict(triple = triple, sysroot = sysroot, runtime = binary, linkage = spec.linkage, cpu = spec.cpu)
    return struct(
        artifacts = artifacts,
        profiles = profiles,
        options = {"distribution": ":cxx_compiler", "runtime_sources": ":cxx_source"},
    )

def _input(artifacts, kind, package, triple):
    # Two SDKs with different sysroots can use the same verified binary.
    ref = (package, triple)
    for name, candidate in artifacts.items():
        if candidate == ref:
            return ":cxx_" + name
    name = kind + "_" + sha256(package + "#" + triple)[:16]
    artifacts[name] = ref
    return ":cxx_" + name
