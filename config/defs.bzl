"""Bind compiler settings to the constraint package chosen by the workspace."""

load(":backend.bzl", "constraints")

def cxx_settings(compiler, *, package, application_axes = {}, defaults = {}):
    """Describe the axes shared by the compiler and its configuration targets."""
    if not package.endswith(":") or "//" not in package:
        fail("Expected a fully qualified package prefix ending in ':'")
    axes = constraints(compiler)
    for name, choices in application_axes.items():
        if name in axes or not choices:
            fail("Invalid application axis " + name)

    axes = axes | application_axes
    for name, value in defaults.items():
        if value not in axes.get(name, []):
            fail("Invalid constraint default {}[{}]".format(name, value))

    def choose(axis, values, default = []):
        cases = {package + "{}[{}]".format(axis, key): value for key, value in values.items()}
        cases["DEFAULT"] = default
        return select(cases)

    return struct(
        compiler = compiler,
        package = package,
        axes = axes,
        defaults = {k: defaults.get(k, values[0]) for k, values in axes.items()},
        select = choose,
    )

def project_settings(compiler, *, package, defaults = {}, application_axes = {}):
    """Use a debug build and the native runtime family for the chosen backend."""
    base = {"debug_info": "full"}
    if compiler == "clang":
        base.update({"stdlib": "libc++", "hardening": "debug", "rtlib": "compiler-rt"})
    return cxx_settings(compiler, package = package, defaults = base | defaults, application_axes = application_axes)

def declare_constraints(settings):
    """Declare the constraints in the package chosen by the root."""
    for axis, choices in settings.axes.items():
        native.constraint(name = axis, default = settings.defaults[axis], values = choices, visibility = ["PUBLIC"])
