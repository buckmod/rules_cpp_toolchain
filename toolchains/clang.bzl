"""Select one set of driver flags for Prelude, the scanner and libc++."""

load("@prelude//cxx:cxx_toolchain_types.bzl", "LinkerType")
load("@prelude//toolchains:cxx.bzl", "CxxToolsInfo", "cxx_tools_info_toolchain", "system_cxx_toolchain")
load("@prelude//cxx/modules:toolchain.bzl", "toolchain_root")
load(":common.bzl", "compiler_flags", "configured_toolchain")
load(":runtime.bzl", "select_runtime")

def _llvm_tools_impl(ctx):
    root = toolchain_root(None, ctx.attrs.distribution)

    def tool(name):
        return cmd_args(root, format = "{}/bin/" + name)

    return [
        DefaultInfo(),
        CxxToolsInfo(
            compiler = tool("clang"),
            compiler_type = "clang",
            cxx_compiler = tool("clang++"),
            asm_compiler = tool("clang"),
            asm_compiler_type = "clang",
            archiver = tool("llvm-ar"),
            archiver_type = "gnu",
            linker = tool("clang++"),
            linker_type = LinkerType("darwin" if host_info().os.is_macos else "gnu"),
        ),
    ]

# Prelude configures this target and its distribution for the execution platform.
_llvm_tools = rule(impl = _llvm_tools_impl, attrs = {"distribution": attrs.dep()})

def clang_toolchain(
        settings,
        *,
        standard,
        driver_flags = [],
        target_flags = [],
        target_compatible_with = [],
        runtime = None,
        source_runtime = None,
        msan_runtime = None,
        runtime_drop_axes = [],
        runtime_info = {},
        auto_unwindlib = None,
        unwind_dir = "",
        portable_bmi = False,
        allow_cache_upload = None,
        prefix = None,
        compile_flags = [],
        c_flags = [],
        cxx_flags = [],
        link_flags = [],
        link_style = "shared",
        runtime_dependency_handling = None,
        distribution = None,
        post_link_flags = [],
        link_ordering = None,
        supports_content_based_paths = False,
        gc_sections = False):
    """Provide toolchains//:cxx for Clang using the workspace's constraint labels."""
    if settings.compiler != "clang":
        fail("Expected clang settings")
    config = settings.package
    choose = settings.select
    flags = compiler_flags(settings, standard)
    if distribution != None:
        if prefix != None:
            fail("Specify either prefix or distribution, not both")
        _llvm_tools(name = "llvm_tools", distribution = distribution)
        register = cxx_tools_info_toolchain
        tools = {"cxx_tools_info": ":llvm_tools"}
    else:
        if not prefix or not prefix.startswith("/"):
            fail("Expected an absolute LLVM prefix")
        llvm = prefix + "/bin/"
        register = system_cxx_toolchain
        tools = {
            "compiler_type": "clang",
            "compiler": llvm + "clang",
            "cxx_compiler": llvm + "clang++",
            "linker": llvm + "clang++",
            "archiver": llvm + "llvm-ar",
            "ranlib": llvm + "llvm-ranlib",
            "nm": llvm + "llvm-nm",
        }
    selected = select_runtime(settings, runtime, source_runtime, msan_runtime, runtime_drop_axes, runtime_info.get("strategy"))
    stdlib = choose("stdlib", {"libc++": ["-stdlib=libc++"], "libstdc++": ["-stdlib=libstdc++"]})
    common = driver_flags + flags.driver + choose("lto", {
        "thin": ["-flto=thin"],
        "full": ["-flto=full"],
    })
    common = common + choose("coverage", {"on": ["-fprofile-instr-generate=.coverage/%m-%p.profraw"]})
    if "memory" in settings.axes["sanitizer"]:
        compile_flags = choose("sanitizer", {"memory": ["-fsanitize-memory-track-origins=2"]}) + compile_flags
    common = target_flags + common
    compile = common + flags.compile + compile_flags
    if gc_sections:
        compile = compile + ["-ffunction-sections", "-fdata-sections"]
        strip_flag = "-Wl,-dead_strip" if host_info().os.is_macos else "-Wl,--gc-sections"
        link_flags = [strip_flag] + link_flags
    compile = compile + choose("coverage", {"on": ["-fcoverage-mapping"]})
    hardening = choose("hardening", {
        mode: ["-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_" + mode.upper()]
        for mode in ["none", "fast", "extensive", "debug"]
    })
    cxx = compile + flags.cxx + stdlib + choose("stdlib", {"libc++": hardening})
    # A cached PCM can outlive the workspace that supplied its headers.
    if portable_bmi:
        cxx = cxx + ["-Xclang", "-fmodules-embed-all-files"]
    if host_info().os.is_macos:
        tools["target_compatible_with"] = target_compatible_with + [
            config + "linker[system]",
            config + "rtlib[compiler-rt]",
            config + "unwindlib[libunwind]",
        ]
        unwindlib = "libunwind"
        link = common + stdlib + link_flags
    else:
        tools["target_compatible_with"] = target_compatible_with
        if auto_unwindlib not in [None, "libunwind", "libgcc"]:
            fail("Expected libunwind or libgcc for auto_unwindlib")

        def host_unwinder(driver, gcc, llvm):
            auto = {"libunwind": llvm, "libgcc": gcc}.get(auto_unwindlib, choose("rtlib", {"driver": driver}, gcc))
            return choose("unwindlib", {
                "auto": auto,
                "libunwind": llvm,
            }, gcc)

        unwindlib = host_unwinder("driver", "libgcc", "libunwind")
        unwinder = host_unwinder([], ["--unwindlib=libgcc"], ["--unwindlib=libunwind"] + (["-L" + unwind_dir] if unwind_dir else []))
        # Prelude selects LLD for Clang on Linux.
        link = choose("linker", {"system": ["-fuse-ld=ld"]}) + common + stdlib + choose("rtlib", {
            "compiler-rt": ["--rtlib=compiler-rt"],
            "libgcc": ["--rtlib=libgcc"],
        }) + unwinder + link_flags
    register(
        name = "cxx_base",
        c_flags = compile + c_flags,
        cxx_flags = cxx + cxx_flags,
        link_flags = link,
        link_style = link_style,
        link_ordering = link_ordering,
        post_link_flags = post_link_flags,
        supports_content_based_paths = supports_content_based_paths,
        visibility = ["PUBLIC"],
        **tools
    )
    configured_toolchain(
        settings,
        allow_cache_upload = allow_cache_upload,
        prefix = prefix,
        distribution = distribution,
        runtime_dependency_handling = runtime_dependency_handling,
        runtime = selected.dep,
        runtime_info = runtime_info | {
            "strategy": selected.strategy,
            "compiler": "clang",
            "unwindlib": unwindlib,
            "standard": standard,
        },
    )
