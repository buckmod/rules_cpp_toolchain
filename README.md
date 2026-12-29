# rules_cpp_toolchain

The root workspace selects compiler flags, SDKs and execution policy for
Prelude C++ targets, including named modules. The rules in this repository
construct the toolchains. The project creates them in `toolchains//:`.

## Configure a workspace

The [C++ starter](https://github.com/buckmod/buck2-cpp-starter) pins this
package as `cxx_rules` in the root manifest's `dev_deps`. Buckmod chooses
the revision. The root project registers one set of C++ toolchains for all
its dependencies. A library can use a different setup for its own development.

| Starter file | Responsibility |
| --- | --- |
| `PACKAGE` and `buck/config.bzl` | Register the root's modifier aliases and defaults using Prelude. |
| `buck/sdk.bzl` | Describe the compiler and profiles as plain data. |
| `buck/rules.bzl` | Read project options, bind SDK inputs and call the registration macros. |
| `buck/toolchains/config/TOOLCHAINS` | Declare settings and platforms under `toolchains//config:`. |
| `buck/toolchains/TOOLCHAINS` | Register the compiler, module tools and support targets. |

For a custom setup, call `cpp_constraints(compiler = "clang")` in
`toolchains//config:` and `cpp_toolchains(compiler = "clang", prefix = "/usr")`
in `toolchains//:`. The entry points live in [config/defs.bzl](config/defs.bzl)
and [toolchains/defs.bzl](toolchains/defs.bzl). Use the same compiler and target
profiles for both calls. For a pinned SDK, pass the project profiles to
`cpp_constraints`, then pass the resolved `selection.targets` and the options
returned by `declare_sdk(selection)` to `cpp_toolchains`. The toolchain
constructors take their inputs as arguments. The starter maps `[cxx] compiler`
to `clang` or `gcc` and supplies the matching prefix and cache policy.

A consumer can also register its own Prelude toolchains. The consumer needs
`toolchains//:cxx` and `toolchains//:modules` from the same compiler installation
and the support tools used by Prelude. Library build files should reference
only the platform interfaces they actually use.

## Pin a Linux SDK

Generate `buck/pins.json` from exact revisions with the
[pin generator](tools/clangup_index.py). It checks the manifest digests
and artifact metadata against the selected releases.

```sh
python3 ../rules_cpp_toolchain/tools/clangup_index.py \
  clang@23.1.8-1 libcxx@23.1.8-1 el7@2026.12.1-1 el8@2026.12.1-1 > buck/pins.json
```

Set `buck/sdk.bzl` to select a host compiler and target profiles.

```python
SDK = dict(
    compiler = "clang@23.1.8-1",
    runtime = "libcxx@23.1.8-1",
    host = "x86_64-unknown-linux-gnu",
    targets = {
        "host": struct(triple = "x86_64-unknown-linux-gnu", sysroot = "el7@2026.12.1-1"),
        "arm": struct(triple = "aarch64-unknown-linux-gnu", sysroot = "el8@2026.12.1-1"),
    },
)
```

Commit both files. The first profile supplies the default target.
`./buck2 build -m arm //app:app` selects the ARM64 profile.
The adapter checks compatibility while loading the profile table.
Prelude downloads selected archives by their pinned SHA-256 on demand.
Use `linkage = "shared"` for a shared runtime and `source = True` to
build the runtime from source. An unavailable compatible binary also
selects the source build. MSan builds an instrumented runtime using the
matching seed. Keep `SDK = {}` for a system toolchain.

Use `./buck2 mod explain cxx_rules` for the rules revision and
`./buck2 bxl explain -- --target root//app:app --audit true` for
the configured runtime and target ABI. SDK edits take effect on the
next Buck2 invocation and leave the module lock unchanged.

## Host tools in cross builds

A target SDK controls compilation for the requested platform. An executable
used by a `genrule` through `$(exe :codegen)`, such as a FlatBuffers
generator, runs with a GNU SDK matching the Linux host CPU. Register a
native profile alongside the cross profile. A single native match is
selected regardless of declaration order. If several profiles match,
select one by name in the root configuration.

```ini
[cxx]
host_sdk = host
```

A workspace with only cross profiles can build targets that need no C++
execution dependencies. Inspect the generator and target profiles together
with `./buck2 cquery 'filter("toolchains//:cxx$",deps(//gen:target))' -m arm --json --output-attribute runtime_info`.
The first profile remains the default for target code.

## SDK tests

On x86-64 Linux, check out `buck2-cpp-starter` alongside this repository. The tests use the starter's
launcher and application with the local toolchain and bundled Prelude.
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
