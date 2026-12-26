# rules_cpp_toolchain

The [rules cell](rules/) registers C++ toolchains for the Buck2 Prelude
and `rules_cppm`. The workspace chooses the compiler, SDK and defaults
once. Libraries use the workspace's `toolchains` cell when built as
dependencies.

## Register the toolchain

In a Buckmod workspace, register the C++ role in the root `MODULE.bzl`.
Declare `rules_cppm` directly if your build files load it.

```python
load("@buckmod//:defs.bzl", "module", "toolchain")

manifest = module(
    "app",
    deps = {"rules_cppm": "0.8.0"},
    toolchains = [toolchain("rules_cpp_toolchain", "1")],
)
```

Start with `examples/cpp` in the `buckmod-registry` checkout. Its root
owns the following entry points.

| Workspace file | Responsibility |
| --- | --- |
| `PACKAGE` | Choose default modifiers with `cpp_config`. |
| `buck/config/BUCK` | Declare the shared configuration constraints. |
| `buck/toolchains/BUCK` | Call `cpp_toolchains()` at `toolchains//:`. |
| `buck/toolchains/config.bzl` and `workspace.bzl` | Expose the workspace configuration to dependencies and guard root registrations. |
| `buck/toolchains/targets.bzl` | Define local Linux SDK profiles or leave `TARGETS = {}` for the registered profiles. |

The [compiler selector](rules/config/backend.bzl) reads
`[rules_cppm] compiler` from the root configuration. It defaults to
`clang`. Set it to `gcc` in `.buckconfig.local` for an installed GCC.
The [SDK registration](rules/config/registration.bzl) can also select
a pinned Linux Clang archive through the Buckmod clangup extension.
Choose one source for the SDK profiles. The first profile is the default.

When building a runtime from source, the build action runs locally by
default. To share it across workers, supply the compiler distribution,
sysroot, runtime sources and any prebuilt runtime as Buck2 artifacts.
Set `runtime_environment` on `cpp_toolchains()` to identify the worker
image and build tools. Change this value when those inputs change so
Buck2 uses a new action key.

## Verify a change

Use the project launcher from the consumer workspace.

```sh
./buck2 run //app:app
./buck2 run //app:app -m release
./buck2 bxl cpp_devtools//explain.bxl:explain -m release -- --target root//app:app
```

The last command requires `cpp_devtools` as a development dependency.
To test changes before publication, copy the [rules directory](rules/)
into a consumer workspace at `local/compiler`, set
`local_paths = {"rules_cpp_toolchain": "local/compiler"}` in `module()`
and regenerate the lock. Publish the contents of `rules/` as the cell root.
