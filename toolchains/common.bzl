"""Adapt Prelude compiler providers to the configured Clang or GCC backend."""

load("@prelude//cxx:cxx_toolchain_types.bzl", "BinaryUtilitiesInfo", "CCompilerInfo", "CxxCompilerInfo", "CxxObjectFormat", "CxxPlatformInfo", "CxxToolchainInfo", "LinkerInfo", "RuntimeDependencyHandling", "cxx_toolchain_infos")
load("@prelude//cxx:debug.bzl", "SplitDebugMode")
load("@prelude//cxx/modules:toolchain.bzl", "toolchain_root")
load(":runtime.bzl", "CxxRuntimeInfo")

def compiler_flags(settings, standard):
    """Translate language and instrumentation constraints into compiler options."""
    if standard not in ["20", "23", "26"]:
        fail("Expected C++ standard 20, 23 or 26")
    choose = settings.select
    debug = {"full": ["-g"], "none": ["-g0"]}
    if "split" in settings.axes["debug_info"]:
        debug["split"] = ["-g", "-gsplit-dwarf=single"]
    return struct(
        driver = choose("sanitizer", {
            name: ["-fsanitize=" + name] for name in settings.axes["sanitizer"] if name != "none"
        }) + choose("ubsan", {"on": ["-fsanitize=undefined"]}),
        compile = choose("optimization", {"speed": ["-O2"], "size": ["-Os"]}) + choose("debug_info", debug) + choose("assertions", {"off": ["-DNDEBUG"]}),
        cxx = ["-std=c++" + standard] + choose("exceptions", {"off": ["-fno-exceptions"]}) + choose("rtti", {"off": ["-fno-rtti"]}),
    )

def project_options(settings, *, standard):
    """Provide overridable defaults for projects using the standard C++ presets."""
    choose = settings.select
    instrumentation = ["-fno-omit-frame-pointer", "-fno-sanitize-recover=all"]
    options = dict(
        standard = standard,
        driver_flags = ["-pthread"],
        compile_flags = choose("sanitizer", {
            "none": choose("ubsan", {"on": instrumentation}),
        }, instrumentation),
        link_style = "static",
        runtime_dependency_handling = "symlink",
    )
    if settings.compiler == "clang":
        options["gc_sections"] = True
    return options

def _fields(info, **overrides):
    # Preserve all fields supplied by Prelude's system and archive toolchains.
    return {k: getattr(info, k) for k in dir(info)} | overrides

def _configured_cxx(ctx):
    base = ctx.attrs.base[CxxToolchainInfo]
    platform = ctx.attrs.base[CxxPlatformInfo]
    runtime = ctx.attrs.runtime[CxxRuntimeInfo] if ctx.attrs.runtime else None
    memory = ctx.attrs.settings["sanitizer"] == "memory"
    if memory and (not runtime or runtime.instrumentation != "memory"):
        fail("MSan requires an instrumented C++ runtime. Set msan_runtime to a CxxRuntimeInfo target with instrumentation = 'memory'.")
    if runtime and not memory and runtime.instrumentation != "none":
        fail("The selected runtime needs " + runtime.instrumentation + " instrumentation")
    if runtime:
        # Clang uses the first matching -B path when looking up the std manifest.
        cc = base.c_compiler_info
        cxx = base.cxx_compiler_info
        linker = base.linker_info
        base = CxxToolchainInfo(**_fields(
            base,
            c_compiler_info = CCompilerInfo(**_fields(cc, compiler_flags = runtime.compile_flags + cc.compiler_flags)),
            cxx_compiler_info = CxxCompilerInfo(**_fields(cxx, compiler_flags = runtime.compile_flags + runtime.cxx_flags + cxx.compiler_flags)),
            linker_info = LinkerInfo(**_fields(linker, linker_flags = runtime.link_flags + linker.linker_flags)),
        ))
    if ctx.attrs.upload != None:
        base = CxxToolchainInfo(**_fields(
            base,
            c_compiler_info = CCompilerInfo(**_fields(base.c_compiler_info, allow_cache_upload = ctx.attrs.upload)),
            cxx_compiler_info = CxxCompilerInfo(**_fields(base.cxx_compiler_info, allow_cache_upload = ctx.attrs.upload)),
        ))
    if ctx.attrs.runtime_dependency_handling:
        base = CxxToolchainInfo(**_fields(
            base,
            runtime_dependency_handling = RuntimeDependencyHandling(ctx.attrs.runtime_dependency_handling),
        ))
    if ctx.attrs.lto and base.cxx_compiler_info.compiler_type == "clang":
        base = CxxToolchainInfo(**_fields(base, object_format = CxxObjectFormat("bitcode")))
    if ctx.attrs.split:
        if ctx.attrs.lto or base.cxx_compiler_info.supports_content_based_paths:
            fail("split_dwarf requires no_lto and fixed object paths")
        root = toolchain_root(ctx.attrs.prefix, ctx.attrs.distribution)
        dwp = RunInfo(args = cmd_args(root, format = "{}/bin/llvm-dwp"))
        # Prelude tracks original native objects as debug inputs for thin archives.
        base = CxxToolchainInfo(**_fields(
            base,
            split_debug_mode = SplitDebugMode("single"),
            binary_utilities_info = BinaryUtilitiesInfo(**_fields(base.binary_utilities_info, dwp = dwp)),
            linker_info = LinkerInfo(**_fields(base.linker_info, archive_contents = "thin")),
        ))
    if ctx.attrs.gcno:
        base = CxxToolchainInfo(**_fields(base, gcno_files = True))
    # Generate cxx_genrule placeholders from the final compiler and runtime flags.
    return [DefaultInfo()] + cxx_toolchain_infos(
        platform_name = platform.name,
        platform_deps_aliases = platform.deps_aliases,
        **_fields(base)
    )

_configured_toolchain = rule(
    impl = _configured_cxx,
    is_toolchain_rule = True,
    attrs = {
        "upload": attrs.option(attrs.bool(), default = None),
        "settings": attrs.dict(attrs.string(), attrs.string()),
        "runtime": attrs.option(attrs.dep(providers = [CxxRuntimeInfo]), default = None),
        "runtime_info": attrs.dict(attrs.string(), attrs.string()),
        "base": attrs.toolchain_dep(providers = [CxxToolchainInfo, CxxPlatformInfo]),
        "prefix": attrs.option(attrs.string(), default = None),
        "distribution": attrs.option(attrs.exec_dep(), default = None),
        "runtime_dependency_handling": attrs.option(attrs.enum(RuntimeDependencyHandling.values()), default = None),
        "split": attrs.bool(),
        "lto": attrs.bool(),
        "gcno": attrs.bool(),
    },
)

def configured_toolchain(settings, *, allow_cache_upload, prefix, runtime_dependency_handling, runtime_info, distribution = None, runtime = None):
    gcc = settings.compiler == "gcc"
    _configured_toolchain(
        name = "cxx",
        base = ":cxx_base",
        upload = allow_cache_upload,
        # Buck2 omits implicit constraint defaults from configuration_info().
        settings = {
            axis: settings.select(axis, {value: value for value in values}, settings.defaults[axis])
            for axis, values in settings.axes.items()
        },
        runtime_info = runtime_info,
        runtime = runtime,
        runtime_dependency_handling = runtime_dependency_handling,
        prefix = prefix,
        distribution = distribution,
        split = settings.select("debug_info", {"split": True}, False) if "split" in settings.axes["debug_info"] else False,
        lto = settings.select("lto", {"none": False}, True),
        gcno = settings.select("coverage", {"on": gcc}, False),
        visibility = ["PUBLIC"],
    )
