# rules_cpp_toolchain

Register a Clang or GCC compiler for Prelude C++ targets. The root project
chooses the language standard, build presets, SDKs and supporting tools.
Libraries use the compiler registered by their consumer.

## Register a compiler

The [C++ starter](https://github.com/buckmod/buck2-cpp-starter) pins this
package as `cxx_rules` in its root `dev_deps`. The root cell loads the package
and exposes its own bindings to the `toolchains` cell. This keeps the
dependency local to the workspace even when another project imports a library.

For a small C++20 workspace, define two functions in `buck/rules.bzl`.
Share one [settings value](config/defs.bzl) so compiler selects use the
labels declared by the configuration package.

```python
load("@cxx_rules//config:defs.bzl", "cxx_settings", "declare_constraints")
load("@cxx_rules//toolchains:clang.bzl", "clang_toolchain")

_settings = cxx_settings("clang", package = "toolchains//options:")

def options():
    declare_constraints(_settings)

def register():
    clang_toolchain(_settings, prefix = "/usr", standard = "20")
```

Call `options()` from `toolchains//options:` and `register()` from
`toolchains//:`. Both build files load their functions from
`@root//buck:rules.bzl`. Register the support tools used by your targets
in the same cell. For example, a `cxx_binary` can use the system Python
bootstrap toolchain.

```python
load("@prelude//toolchains:python.bzl", "system_python_bootstrap_toolchain")
load("@root//buck:rules.bzl", "register")

system_python_bootstrap_toolchain(name = "python_bootstrap", visibility = ["PUBLIC"])
register()
```

For Linux GCC, use `cxx_settings("gcc", ...)` and
[`gcc_toolchain`](toolchains/gcc.bzl). Both backends provide
`toolchains//:cxx`. For named modules, register Prelude's `module_toolchain`
as `toolchains//:modules` with the same `prefix` or Clang `distribution`.
The root also registers any test, remote test or genrule tools it uses.

For `cxx_genrule`, register Prelude's `system_genrule_toolchain` as
`toolchains//:genrule`. The starter already does this. Both compiler backends
expose Prelude's `TemplatePlaceholderInfo` on `toolchains//:cxx`. Use
`$(cc) $(cppflags) $(cflags)` for C, `$(cxx) $(cxxppflags) $(cxxflags)`
for C++, `$(ar)` for archiving and `$(ld)` with `$(ldflags-static)`,
`$(ldflags-static-pic)` or `$(ldflags-shared)` for linking. The flags
include the selected runtime. Expand flag lists directly in the shell
command so Prelude's quoting preserves individual arguments.

## Configuration model

An optimized application may need debug symbols for a crash report. In the
starter, use `-m release -m symbols` to keep the release optimization and
enable debug information. The project defines the preset. Buck2 applies
its [modifiers](https://buck2.build/docs/users/how_tos/modifiers_setup/) and
the toolchain translates the resulting settings into compiler and linker flags.

| Term | Meaning | Starter example |
| --- | --- | --- |
| Preset | A project-defined alias for a group of modifiers | `release` selects optimization, debug info, assertions, LTO and, for Clang, libc++ hardening |
| Constraint setting | One independent choice, also called an axis | `optimization` can take `none`, `speed` or `size` |
| Constraint value | One specific choice for a setting | `toolchains//config:optimization[speed]` |
| Modifier | An instruction to change a configuration | `-m symbols` sets `debug_info[full]` |
| Configuration | The effective constraints and configuration values Buck2 uses for a configured target | After `-m release -m symbols`, the target has both `optimization[speed]` and `debug_info[full]` |
| Target platform | The starting configuration for the target being built | A Linux ARM64 platform with a selected SDK |
| Execution platform | The environment and executor Buck2 selects to run build actions | A local x86-64 Linux host running a code generator for the ARM64 build |
| Toolchain | Tools and build instructions a project registers for a configuration | `toolchains//:cxx` supplies the compiler, runtime inputs and flags |

The starter defines `debug`, `fastbuild` and `release` in the root project.
For a given setting, the last command-line modifier wins. A preset and its
explicit expansion select the same configured target. Inspect the effective
settings by passing the build's modifiers to `bxl explain` in the same order.

```sh
./buck2 build //app:app -m release -m symbols -m no_lto
./buck2 bxl explain -m release -m symbols -m no_lto -- --target root//app:app
./buck2 test //app:smoke -m debug -m asan -m ubsan
```

### Choose a policy

`cxx_settings` uses the first choice on each axis as its default.
Pass `defaults` to change individual values. Use `application_axes`
to add an independent setting such as a test switch. Read each setting
where its value matters, for example
`settings.select("assertions", {"off": ["-DNDEBUG"]})`.

The starter opts into two helpers. [`project_settings`](config/defs.bzl)
selects full debug information by default. For Clang it also selects
libc++, debug hardening and compiler-rt. [`project_options`](toolchains/common.bzl)
returns a dictionary with the requested language standard, `-pthread`,
sanitizer diagnostics, static library linkage and link-time section
collection for Clang. Override any entry before registering the toolchain.
`link_style` controls linking of project libraries. The runtime supplier
chooses how to link the C++ runtime.

The workspace chooses one compiler family and language standard per
registration. The starter reads `[cxx] compiler` at loading time.
`driver_flags` apply to compilation and linking, `compile_flags` to C and
C++ compilation, and `c_flags`, `cxx_flags` or `link_flags` to individual
steps. Standard module BMIs use the configured C++ compiler and its flags.

### Supply a runtime

For Linux Clang, pass targets providing [`CxxRuntimeInfo`](toolchains/runtime.bzl).
`cxx_runtime` wraps arguments for C and C++ compilation, additional C++ flags
and link flags. Reference artifacts with `$(location ...)` in those arguments.
The optional `files` target exposes its outputs for inspection.

```python
load("@cxx_rules//toolchains:runtime.bzl", "cxx_runtime")

def instrumented_runtime():
    cxx_runtime(
        name = "checked",
        files = ":msan_sdk",
        instrumentation = "memory",
        cxx_flags = ["-nostdinc++", "-isystem$(location :msan_sdk)/include/c++/v1"],
        link_flags = ["-L$(location :msan_sdk)/lib"],
    )
```

This example assumes a matching instrumented libc++ under `:msan_sdk`.
Supply any additional target-specific headers, compiler resources and
module search paths required by the SDK. Pass `msan_runtime = ":checked"`
to `clang_toolchain`. The provider declares instrumentation. Verify the
actual binaries with a diagnostic test.

| Selection | Input |
| --- | --- |
| Default | `runtime`, or the installed compiler's runtime |
| `runtime[source]` | `source_runtime` |
| `sanitizer[memory]` | `msan_runtime`, including when source mode is enabled |

The toolchain rejects missing or mismatched instrumentation. It selects
the variant first and then optionally removes the axes listed in
`runtime_drop_axes` on the dependency edge to that variant. Keep every
setting that affects its build. For example, an SDK that builds libc++
with fixed optimization can drop application optimization and debug info
while retaining target CPU, OS and SDK. Standard modules stay in the
application configuration.

The [optional clangup adapter](https://github.com/buckmod/buck2-cpp-starter/tree/main/examples/clangup)
shows a complete supplier, including prebuilt runtimes, target sysroots,
source builds, MSan and cross-compilation. Projects can supply their own
targets through the same interface.

## Verify the toolchain

On x86-64 Linux, install DotSlash and the packages in the
[consumer workflow](.github/workflows/consumer.yml). Run
`python3 -m unittest discover -s tests -v` from this repository. The
tests use the pinned `tests/buck2` launcher and a temporary workspace. They exercise both
compilers and check the resulting flags and runtime dependencies.

## Cache and portable modules

Execution platforms select where actions run. To share Clang BMIs across
checkout paths with the same toolchain and system environment, configure
`.buckconfig.local`.

```ini
[cxx]
portable_bmi = true
allow_cache_upload = true
```

`portable_bmi` embeds referenced files in Clang modules. It defaults to
false. GCC uses its own CMI format. An unset upload preference inherits
Prelude policy. Pass `allow_cache_upload` or `portable_bmi` directly to
the starter's `cpp_toolchains()` to override the workspace settings.
Individual targets can override uploads.
The execution platform must permit cache uploads.
