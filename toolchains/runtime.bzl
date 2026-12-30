"""Select an instrumented runtime before projecting away application constraints."""

CxxRuntimeInfo = provider(fields = {
    "compile_flags": provider_field(list[typing.Any]),
    "cxx_flags": provider_field(list[typing.Any]),
    "link_flags": provider_field(list[typing.Any]),
    "instrumentation": provider_field(str),
})

def _runtime_impl(ctx):
    a = ctx.attrs
    outputs = a.files[DefaultInfo].default_outputs if a.files else []
    return [
        DefaultInfo(default_outputs = outputs),
        CxxRuntimeInfo(
            compile_flags = a.compile_flags,
            cxx_flags = a.cxx_flags,
            link_flags = a.link_flags,
            instrumentation = a.instrumentation,
        ),
    ]

cxx_runtime = rule(
    impl = _runtime_impl,
    attrs = {
        "files": attrs.option(attrs.dep(), default = None),
        "compile_flags": attrs.list(attrs.arg(), default = []),
        "cxx_flags": attrs.list(attrs.arg(), default = []),
        "link_flags": attrs.list(attrs.arg(), default = []),
        "instrumentation": attrs.enum(["none", "memory"], default = "none"),
    },
)

def _runtime_cfg_impl(ctx):
    ignored = [dep[ConstraintSettingInfo].label for dep in ctx.attrs.ignore]

    def project(platform):
        cfg = platform.configuration
        return PlatformInfo(label = platform.label, configuration = ConfigurationInfo(
            constraints = {k: v for k, v in cfg.constraints.items() if k not in ignored},
            values = cfg.values,
        ))

    return [DefaultInfo(), TransitionInfo(impl = project)]

_runtime_cfg = rule(
    impl = _runtime_cfg_impl,
    attrs = {"ignore": attrs.list(attrs.dep())},
    is_configuration_rule = True,
)

def _selected_impl(ctx):
    dep = ctx.attrs.runtime
    return [dep[DefaultInfo], dep[CxxRuntimeInfo]]

_selected = rule(
    impl = _selected_impl,
    attrs = {
        "runtime": attrs.transition_dep(cfg = "toolchains//:runtime_cfg", providers = [CxxRuntimeInfo]),
    },
)

def select_runtime(settings, runtime, source_runtime, msan_runtime, drop_axes, strategy):
    """Resolve the variant first. Only discard axes the supplier declares irrelevant."""
    if strategy == None:
        strategy = "provided" if runtime != None else "system"
    if "runtime" not in settings.axes:
        if msan_runtime != None or source_runtime != None:
            fail("This toolchain does not support source or MSan variants")
        return struct(dep = runtime, strategy = strategy)
    if drop_axes and runtime == None:
        # A transition dependency must be a target, including for the host default.
        cxx_runtime(name = "system_runtime")
        runtime = ":system_runtime"

    def choose(default, source, memory):
        normal = settings.select("runtime", {"source": source}, default)
        return settings.select("sanitizer", {"memory": memory}, normal)

    selected = choose(
        runtime,
        source_runtime if source_runtime != None else select_fail("build_runtime requires a source_runtime target"),
        msan_runtime if msan_runtime != None else select_fail("MSan requires an instrumented C++ runtime. Set msan_runtime."),
    )
    strategy = choose(strategy, "source", "msan")
    if not drop_axes:
        return struct(dep = selected, strategy = strategy)
    for axis in drop_axes:
        if axis not in settings.axes:
            fail("Unknown application axis " + axis)
    _runtime_cfg(name = "runtime_cfg", ignore = [settings.package + axis for axis in drop_axes])
    _selected(name = "runtime", runtime = selected)
    return struct(dep = ":runtime", strategy = strategy)
