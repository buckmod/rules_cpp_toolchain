"""Select a host Clang and Linux target SDKs from pinned release records."""

def clangup(*, pins, compiler, host, runtime = None, targets = {}):
    """Bind project pins to target profiles before Buck2 configures the graph."""
    def release(package):
        if package not in pins:
            fail("Missing SDK pin " + package)
        return pins[package]["artifacts"]

    selected = _select(release, compiler, host, runtime, targets)
    if type(selected) == "string":
        fail(selected)
    archives = {k: release(package)[triple] for k, (package, triple) in selected.artifacts.items()}
    return struct(host = host, targets = selected.profiles, archives = archives, options = selected.options)

def declare_sdk(selection):
    """Declare downloads in toolchains// so execution dependencies share archives."""
    if not selection:
        return {}
    host = ("aarch64" if host_info().arch.is_aarch64 else "x86_64") + "-unknown-linux-gnu"
    if not host_info().os.is_linux or selection.host != host:
        fail("The pinned compiler requires a matching Linux host")
    for name, pin in selection.archives.items():
        native.http_archive(name = "cxx_" + name, urls = [pin["url"]], sha256 = pin["sha256"])
    return selection.options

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

def _select(release, driver, host, runtime_id, targets):
    compiler = _contract(release, driver, host)
    if compiler.get("role") != "compiler" or compiler.get("driver") != "clang" or not host.endswith("-linux-gnu"):
        return "Expected a Linux Clang compiler for {}#{}".format(driver, host)
    version = _version(driver)
    if not version:
        return "Expected a versioned Clang release"
    if runtime_id == None:
        if targets != {}:
            return "SDK profiles require a runtime release"
        return struct(
            artifacts = {"compiler": (driver, host)},
            profiles = {},
            options = {"distribution": ":cxx_compiler"},
        )
    source = _contract(release, runtime_id, "source")
    if (
        _version(runtime_id) != version or
        source.get("role") != "runtime_source" or
        source.get("compiler") != "clang" or
        source.get("compiler_version") != version
    ):
        return "Expected matching runtime sources for " + driver
    if type(targets) != "dict" or not targets:
        return "Expected at least one target SDK"
    artifacts = {"compiler": (driver, host), "source": (runtime_id, "source")}
    profiles = {}
    for name, spec in targets.items():
        spec = struct(
            triple = spec.triple,
            sysroot = spec.sysroot,
            linkage = getattr(spec, "linkage", "static"),
            source = getattr(spec, "source", False),
            cpu = getattr(spec, "cpu", ""),
        )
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
        runtime = _contract(release, runtime_id, triple)
        binary = None
        if not spec.source and runtime:
            if runtime.get("role") != "runtime" or runtime.get("compiler") != "clang" or runtime.get("compiler_version") != version:
                return "Incompatible runtime metadata for " + triple
            if _compatible(runtime, spec, abi):
                binary = _input(artifacts, "runtime", runtime_id, triple)
        profiles[name] = struct(abi = abi, triple = triple, sysroot = sysroot, runtime = binary, linkage = spec.linkage, cpu = spec.cpu)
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
