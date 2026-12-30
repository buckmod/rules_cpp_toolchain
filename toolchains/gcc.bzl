"""Linux GCC toolchain for Prelude and C++ named modules."""

load("@prelude//toolchains:cxx.bzl", "system_cxx_toolchain")
load(":common.bzl", "compiler_flags", "configured_toolchain")

def gcc_toolchain(
        settings,
        *,
        standard,
        prefix,
        driver_flags = [],
        allow_cache_upload = None,
        compile_flags = [],
        cxx_flags = [],
        link_flags = [],
        c_flags = [],
        post_link_flags = [],
        link_style = "shared",
        runtime_dependency_handling = None,
        # BFD needs consumers before their archives, including diamonds.
        link_ordering = "topological",
        supports_content_based_paths = False):
    """Provide toolchains//:cxx for GCC using the workspace's constraint labels."""
    if settings.compiler != "gcc":
        fail("Expected gcc settings")
    if not prefix or not prefix.startswith("/"):
        fail("Expected an absolute GCC prefix")
    config = settings.package
    choose = settings.select
    flags = compiler_flags(settings, standard)
    tools = prefix + "/bin/"
    common = driver_flags + flags.driver + choose("lto", {"full": ["-flto"]}) + choose("coverage", {"on": ["--coverage"]})
    compile = common + flags.compile + compile_flags
    system_cxx_toolchain(
        name = "cxx_base",
        target_compatible_with = [
            config + "stdlib[libstdc++]",
            config + "linker[system]",
            config + "rtlib[libgcc]",
            config + "unwindlib[libgcc]",
        ],
        link_style = link_style,
        link_ordering = link_ordering,
        post_link_flags = post_link_flags,
        supports_content_based_paths = supports_content_based_paths,
        compiler_type = "gcc",
        compiler = tools + "gcc",
        cxx_compiler = tools + "g++",
        linker = tools + "g++",
        archiver = tools + "gcc-ar",
        ranlib = tools + "gcc-ranlib",
        nm = tools + "gcc-nm",
        c_flags = compile + c_flags,
        cxx_flags = compile + flags.cxx + cxx_flags,
        # Override Prelude's Linux LLD default for GCC's LTO plugin.
        link_flags = ["-fuse-ld=bfd"] + common + link_flags,
        visibility = ["PUBLIC"],
    )
    configured_toolchain(
        settings,
        prefix = prefix,
        allow_cache_upload = allow_cache_upload,
        runtime_dependency_handling = runtime_dependency_handling,
        runtime_info = {"compiler": "gcc", "standard": standard, "strategy": "system", "unwindlib": "libgcc"},
    )
