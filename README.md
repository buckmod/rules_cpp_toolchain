# rules_cpp_toolchain

The [rules cell](.) registers C++ toolchains for the Buck2 Prelude
and `rules_cppm`. The workspace chooses the compiler, SDK and defaults
once. Libraries use the workspace's `toolchains` cell when built as
dependencies.

## Register the toolchain

The [C++ starter](https://github.com/buckmod/buck2-cpp-starter/tree/main)
registers this package once in the root `MODULE.bzl`. Its `toolchains`
list contains `toolchain("buckmod/rules_cpp_toolchain", git(...))`. Buckmod
binds the selected implementation to `@cxx_rules` for the root and the
`toolchains` cell. For a published version, [import its exact records](https://github.com/buckmod/buckmod/blob/main/docs/workspaces.md#select-a-registry)
and commit the resulting lock. See [workspace toolchains](https://github.com/buckmod/buckmod/blob/main/docs/toolchains.md)
for both dependency sources and SDK inputs. When a project supplies a
custom toolchain callback, run `./buck2 mod check` after editing it. Buckmod
recomputes the selected artifacts, options and profiles from the callback.

Libraries declare `rules_cppm` in `deps` and request
`platform = ["prelude", "toolchains"]`. Their own toolchain registrations
apply only during standalone development. For example, the starter exposes
`toolchains//:asan` so a library can select its sanitizer backend while
the root owns the constraint.

| Workspace file | Responsibility |
| --- | --- |
| `PACKAGE` | Choose default modifiers with `cpp_config`. |
| `buck/config/BUCK` | Declare the shared configuration constraints. |
| `buck/toolchains/BUCK` | Call `cpp_toolchains()` at `toolchains//:`. |
| `buck/toolchains/config.bzl` and `workspace.bzl` | Expose the workspace configuration to dependencies and guard root registrations. |
| `buck/toolchains/targets.bzl` | Define local Linux SDK profiles or leave `TARGETS = {}` for the registered profiles. |

The [compiler selector](config/backend.bzl) reads
`[rules_cppm] compiler` from the root configuration. It defaults to
`clang`. Set it to `gcc` in `.buckconfig.local` for an installed GCC.
The [SDK registration](config/registration.bzl) can also select
a pinned Linux Clang archive. The root manifest loads the
[SDK adapter](clangup.bzl) from `//buck:clangup.bzl` before the toolchain
cell exists. Keep that file in sync with this package when updating it.
Choose one source for the SDK profiles. The first profile is the default.

For Git pins, supply [explicit release records](https://github.com/buckmod/buckmod/blob/main/docs/toolchains.md#use-direct-sources)
and run `./buck2 mod resolve`. A registry can supply the same records
through `buckmod sync` if its operator has imported the requested SDKs.
Commit the lock with the manifest and any local release records.

When building a runtime from source, the build action runs locally by
default. To share it across workers, supply the compiler distribution,
sysroot, runtime sources and any prebuilt runtime as Buck2 artifacts.
Set `runtime_environment` on `cpp_toolchains()` to identify the worker
image and build tools. Change this value when those inputs change so
Buck2 uses a new action key.

## Verify a change

Use the project launcher from the consumer workspace.

```sh
./buck2 mod check
./buck2 mod explain cxx_rules
./buck2 run //app:app
./buck2 run //app:app -m release
./buck2 bxl explain -m release -- --target root//app:app
```

`mod explain cxx_rules` identifies the selected rule package. The starter's
`bxl explain` alias queries the configured target through that package.
It remains available when the root omits `cpp_devtools`.
To test changes before publication, copy the [rules directory](.)
into a consumer workspace at `local/compiler`, set
`overrides = {"buckmod/rules_cpp_toolchain": local("local/compiler")}` in
the root `module()` and load `local` from `@buckmod//:defs.bzl`.
Run `./buck2 mod resolve` and `./buck2 mod check`. This reads the
public dependency record from the checkout's lock. For a published version,
use `checkout("local/compiler")` in the same override to retain the
registry's dependency edges. Import `checkout` from `@buckmod//:defs.bzl`.

## Host tools in cross builds

A target SDK controls compilation for the requested platform. An executable
used by a `genrule` through `$(exe :codegen)`, such as a FlatBuffers
generator, runs with a GNU SDK matching the Linux host CPU. Register a
native profile alongside the cross profile. A single native match is
selected regardless of declaration order. If several profiles match,
select one by name in the root configuration.

```ini
[rules_cppm]
host_sdk = native
```

A workspace with only cross profiles can build targets that need no C++
execution dependencies. Inspect the generator and target profiles together
with `./buck2 cquery 'filter("toolchains//:cxx$",deps(//gen:target))' -m arm --json --output-attribute runtime_info`.
The first profile remains the default for target code.

## SDK tests

On x86-64 Linux, check out `buck2-cpp-starter` and
`rules_cppm` alongside this repository. The tests use the starter's
launcher and application with the local toolchain and module rules.
The [consumer workflow](.github/workflows/consumer.yml) uses the starter
from `STARTER_TEST_REF` (default `main`) and lists the system packages. Install DotSlash and
run `python3 -m unittest discover -s tests -v`. Graph tests inspect
configured actions and projected runtime keys using inert archive URLs.

To also compile runtimes, set `LLVM_PREFIX`, `SDK_SYSROOT`,
`SDK_RUNTIME_PREFIX` and `SDK_RUNTIME_SOURCES` to absolute paths to a
matching clangup Linux Clang installation, GNU sysroot, extracted
libc++ runtime and runtime sources. The source can be a directory or
tar archive. Set `SDK_RUNTIME_JOBS` to control parallelism. The same test
command checks static and shared linking, inspects the standard module
inputs and runs both initialized and deliberately uninitialized MSan probes.

To run the cross-generator probe on x86-64 Linux, use the same
`LLVM_PREFIX`. Set `SDK_HOST_SYSROOT` and `SDK_HOST_RUNTIME` to the
x86-64 EL7 and libc++ archives, and `SDK_ARM_SYSROOT` and
`SDK_ARM_RUNTIME` to the AArch64 EL8 and libc++ archives. Use the
published `.tar.zst` files for these four variables.

```sh
python3 -m unittest discover -s tests -v -k test_cross_generator
```

The first profile targets ARM64. The generator requires x86-64 at
compile time and runs on the host. The application includes the generated
header and requires AArch64. The test checks its ELF machine field.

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
Prelude policy. Explicit arguments to `cpp_toolchains()` take precedence
over these settings. Individual targets can override uploads.
The execution platform must permit cache uploads.

## Declare a pinned SDK

The C++ starter includes [clangup.bzl](clangup.bzl) as `buck/clangup.bzl`.
For a custom workspace copy the file from the pinned toolchain revision.
Load `clangup` and `sdk` from `//buck:clangup.bzl` in `MODULE.bzl`.
The adapter translates release records into ordinary toolchain arguments
before the toolchain cell exists. Commit it with the manifest and update it
when the SDK declaration changes. Installed host compilers only require
the generic `toolchain` declaration.

See [SDK examples](https://github.com/buckmod/buckmod/blob/main/docs/toolchains.md).
