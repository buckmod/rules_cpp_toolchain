"""Read the workspace registration before declaring configured C++ targets."""

_SECTION = "buckmod_toolchain_cxx"

def _read(key):
    value = read_root_config(_SECTION, key)
    if value == None:
        fail("Incomplete C++ registration. Regenerate the workspace lock.")
    return json.decode(value)

def registered_targets(local):
    if not read_root_config(_SECTION, "module"):
        return local
    profiles = _read("profiles")
    if local and profiles:
        fail("Choose either registered SDK profiles or a local target table")
    return {k: struct(**v) for k, v in profiles} if profiles else local

def register_inputs(options, driver, host):
    """Expose pinned SDK inputs as lazy execution dependencies in toolchains//:."""
    if not read_root_config(_SECTION, "module"):
        return options
    pins = _read("artifacts")
    if not pins:
        return options
    if driver != "clang" or not host_info().os.is_linux or pins["compiler"]["target"] != host:
        fail("The registered SDK requires a matching Linux Clang host")
    defaults = _read("options")
    for key in options:
        if key in defaults or key == "prefix":
            fail("The workspace already registered a compiler and runtime. Remove " + key)
    for name, pin in pins.items():
        native.http_archive(
            name = "cxx_" + name,
            urls = [pin["url"]],
            sha256 = pin["sha256"],
            **({"strip_prefix": pin["strip_prefix"]} if "strip_prefix" in pin else {})
        )
    return defaults | options
