"""Exercise the C++ toolchain in an independent Linux workspace."""

import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCES = REPO.parent
CELLS = """[cells]
root = .
prelude = prelude
toolchains = buck/toolchains
none = none
rules_cpp_toolchain = local/rules_cpp_toolchain

[external_cells]
prelude = bundled

[buck2]
strict_cell_mappings = true

[cell_mappings]
root = prelude,cxx_rules=rules_cpp_toolchain,toolchains
toolchains = prelude,root
rules_cpp_toolchain = prelude,toolchains
prelude = toolchains,config=prelude,ovr_config=prelude,fbcode=none,fbcode_macros=none,fbsource=none,buck=none
"""


class Runtime(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name) / "consumer"
        shutil.copytree(
            SOURCES / "buck2-cpp-starter",
            self.work,
            ignore=shutil.ignore_patterns(
                ".git",
                ".github",
                ".buckconfig.local",
                ".buckconfig.d",
                ".buckmod",
                "buck-out",
                "compile_commands.json",
                "copier.yml",
                "*.jinja",
            ),
        )
        for name in ("rules_cpp_toolchain",):
            shutil.copytree(
                SOURCES / name,
                self.work / "local" / name,
                ignore=shutil.ignore_patterns(
                    ".git",
                    "buck-out",
                    "__pycache__",
                    ".buckconfig.local",
                    ".ruff_cache",
                ),
            )
        config = self.work / ".buckconfig"
        config.write_text(
            CELLS + "\n[build]" + config.read_text().split("[build]", 1)[1]
        )
        self.buck = Path(os.environ.get("BUCK2", self.work / "buck2"))
        self.prefix = os.environ.get("LLVM_PREFIX", "/usr")
        self.write(
            ".buckconfig.local",
            f"""[cxx]
llvm_prefix = {self.prefix}""",
        )
        self.addCleanup(
            subprocess.run, [self.buck, "kill"], cwd=self.work, capture_output=True
        )

    def write(self, path, content):
        dest = self.work / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(textwrap.dedent(content).strip() + "\n")

    def replace(self, path, old, new):
        file = self.work / path
        text = file.read_text()
        self.assertIn(old, text)
        file.write_text(text.replace(old, new))

    def buck2(self, *args, error=None):
        if args == ("log", "what-ran") and getattr(self, "trace_id", None):
            args = (*args, "--trace-id", self.trace_id)
        run = subprocess.run(
            [self.buck, *args],
            check=False,
            cwd=self.work,
            text=True,
            capture_output=True,
        )
        log = run.stdout + run.stderr
        if args[0] in ("build", "run", "test", "bxl"):
            trace = re.search(r"Build ID: ([\da-f-]+)", run.stderr)
            self.trace_id = trace[1] if trace else None
        if error is None:
            self.assertEqual(run.returncode, 0, log)
            if args[0] == "test":
                self.assertRegex(log, r"Tests finished: Pass [1-9]\d*\.", log)
        else:
            self.assertNotEqual(run.returncode, 0, log)
            self.assertIn(error, log)
        return run.stdout

    def test_cache_policy(self):
        self.write(
            "buck/platforms/BUCK",
            """
            load("//buck:rules.bzl", "remote_platform")
            remote_platform(name="cache", properties={}, execute_remotely=False)
            remote_platform(name="worker", properties={})
        """,
        )

        def policy(platform, *options):
            flags = ("-c", "build.execution_platforms=" + platform, *options)
            info = self.buck2("audit", "providers", "toolchains//:cxx", *flags)
            actions = self.buck2(
                "aquery",
                "deps(//app:app)",
                "--json",
                "--output-attribute",
                ".*",
                *flags,
            )
            return "-fmodules-embed-all-files" in actions, info.count(
                "allow_cache_upload=True"
            )

        for label in (
            "//buck/platforms:cache",
            "root//buck/platforms:cache",
            "//buck/platforms:worker",
            "prelude//platforms:default",
        ):
            self.assertEqual(policy(label), (False, 0))
            self.assertEqual(
                policy(
                    label,
                    "-c",
                    "cxx.portable_bmi=true",
                    "-c",
                    "cxx.allow_cache_upload=true",
                ),
                (True, 2),
            )
        self.assertEqual(
            policy("//buck/platforms:cache", "-c", "cxx.portable_bmi=true"), (True, 0)
        )

    def output(self, target, *flags):
        line = self.buck2("build", target, "--show-output", *flags)
        return self.work / line.split()[1]

    def read(self, target, *flags):
        return json.loads(self.output(target, *flags).read_text())

    def assert_program(self, target, expected, *flags):
        exe = self.output(target, *flags)
        self.assertEqual(subprocess.run([exe], check=False).returncode, expected)

    def arguments(self, entry):
        def expand(args):
            for arg in args:
                if arg.startswith("@"):
                    path = self.work / entry["directory"] / arg[1:]
                    yield from expand(shlex.split(path.read_text()))
                else:
                    yield arg

        return list(expand(entry["arguments"]))

    def profiles(self, declarations):
        self.write(
            "buck/sdk.bzl",
            textwrap.dedent(declarations) + "\nSDK = dict(targets=TARGETS)\n",
        )
        self.write(
            "buck/rules.bzl",
            """
            load("@cxx_rules//config:defs.bzl", _constraints = "cpp_constraints")
            load("@cxx_rules//toolchains:defs.bzl", _toolchains = "cpp_toolchains")
            load(":sdk.bzl", "TARGETS")

            def cpp_constraints():
                _constraints(compiler = "clang", targets = TARGETS)

            def cpp_toolchains(**kwargs):
                _toolchains(
                    compiler = "clang",
                    targets = TARGETS,
                    host_sdk = read_root_config("cxx", "host_sdk"),
                    **kwargs
                )
            """,
        )

    def test_sdk_projection(self):
        self.profiles(
            """
            TARGETS = {
                "arm": struct(triple="aarch64-unknown-linux-gnu", sysroot=":el8", runtime=":arm_runtime", cpu="armv8-a"),
                "host": struct(triple="x86_64-unknown-linux-gnu", sysroot=":el7", runtime=":host_runtime", linkage="shared"),
                "source_only": struct(triple="x86_64-unknown-linux-gnu", sysroot=":el7", runtime=None),
                "native": struct(triple="x86_64-unknown-linux-gnu", sysroot=None, runtime=":host_runtime"),
            }
            """,
        )
        archives = ("clang", "source", "arm_runtime", "el8", "host_runtime", "el7")
        self.write(
            "buck/toolchains/TOOLCHAINS",
            "\n".join(
                [
                    'load("@root//buck:rules.bzl", "cpp_toolchains")',
                    *(
                        f'http_archive(name="{name}", urls=["https://invalid.example/{name}.tar.zst"], sha256="{i}" * 64)'
                        for i, name in enumerate(archives, 1)
                    ),
                    'cpp_toolchains(distribution=":clang", runtime_sources=":source")',
                ]
            ),
        )
        self.replace(".buckconfig", "[cells]", "[cells]\nvendor_lib = vendor/lib")
        self.replace(
            ".buckconfig",
            "[cell_mappings]",
            "[cell_mappings]\nvendor_lib = prelude,toolchains",
        )
        self.replace(".buckconfig", "root = prelude,", "root = vendor_lib,prelude,")
        self.replace(
            ".buckconfig",
            "target_platform_detector_spec = ",
            "target_platform_detector_spec = target:vendor_lib//...->toolchains//config:default ",
        )
        self.write(
            "platform/BUCK",
            """
            genrule(name="cpu", out="cpu", cmd=select({
                "prelude//cpu:arm64": "echo arm > $OUT",
                "prelude//cpu:x86_64": "echo x86 > $OUT",
            }))
        """,
        )
        self.write("vendor/lib/BUCK", (self.work / "platform/BUCK").read_text())
        for flags, cpu in (
            ((), "arm"),
            (("-m", "host"), "x86"),
            (("-m", "arm"), "arm"),
            (("--target-platforms", "toolchains//config:sdk-native"), "x86"),
        ):
            for label in ("//platform:cpu", "vendor_lib//:cpu"):
                self.assertEqual(self.output(label, *flags).read_text().strip(), cpu)

        def graph(*modifiers):
            outputs = json.loads(
                self.buck2(
                    "aquery",
                    'deps("toolchains//:runtime")',
                    "--json",
                    "--output-attribute",
                    "category",
                    *(flag for m in modifiers for flag in ("-m", m)),
                )
            )
            builds = [
                k for k, v in outputs.items() if v.get("category") == "llvm_runtime"
            ]
            self.assertEqual(len(builds), 1, outputs)
            downloads = sorted(
                k for k, v in outputs.items() if v.get("category") == "download_file"
            )
            return builds[0], downloads

        # A new workspace axis must be classified as application or SDK policy.
        constraints = json.loads(
            self.buck2(
                "targets",
                "toolchains//config:",
                "--json",
                "--output-attribute",
                "buck.type|name|default",
            )
        )
        defaults = [
            "toolchains//config:{}[{}]".format(x["name"], x["default"])
            for x in constraints
            if x["buck.type"].endswith(":constraint")
            and x["name"] not in ("sdk", "runtime", "sanitizer")
        ]
        self.assertIn("toolchains//config:stdlib[libc++]", defaults)
        for mode, count in (("msan", 4), ("build_runtime", 3)):
            base = graph(mode)
            self.assertEqual(len(base[1]), count)
            self.assertEqual(graph(mode, *defaults), base)
            for variant in (
                "debug",
                "release",
                "no_rtti",
                "no_exceptions",
                "thin_lto",
                "full_lto",
                "llvm_runtime",
                "libunwind",
                "coverage",
                "split_dwarf",
                "experimental_non_cascading",
            ):
                with self.subTest(mode=mode, variant=variant):
                    self.assertEqual(graph(mode, variant), base)
            self.assertNotEqual(graph(mode, "host"), base)
        self.write("probe/BUCK", 'cxx_library(name="lib",srcs=["probe.cc"])')
        self.write("probe/probe.cc", "int probe;")

        def categories(*modes):
            output = json.loads(
                self.buck2(
                    "aquery",
                    'deps("//probe:lib")',
                    "--json",
                    "--output-attribute",
                    "category",
                    *(flag for mode in modes for flag in ("-m", mode)),
                )
            )
            return [v.get("category") for v in output.values()]

        self.assertEqual(categories("host").count("llvm_runtime"), 0)
        self.assertEqual(categories("source_only").count("llvm_runtime"), 1)
        self.assertEqual(categories("source_only", "msan").count("llvm_runtime"), 2)
        self.buck2(
            "build",
            "//app:app",
            "-m",
            "native",
            "-m",
            "msan",
            error="requires runtime_sources",
        )
        self.buck2(
            "build",
            "//app:app",
            "-m",
            "arm",
            "-m",
            "prelude//cpu/constraints:cpu[x86_64]",
            error="incompatible",
        )

    @unittest.skipUnless(platform.system() == "Linux", "Linux SDK profiles")
    def test_pinned_sdk(self):
        triple = platform.machine() + "-unknown-linux-gnu"
        abi = {"libc": "glibc", "libc_version": "2.17"}
        llvm = {"compiler": "clang", "compiler_version": "23.1.8"}

        def pin(kind, **meta):
            return dict(
                url=f"https://invalid.example/{kind}.tar.zst",
                sha256="1" * 64,
                sdk=dict(role=kind, **meta),
            )

        pins = {
            "clang@23.1.8-1": {triple: pin("compiler", driver="clang")},
            "libcxx@23.1.8-1": {
                "source": pin("runtime_source", **llvm),
                triple: pin(
                    "runtime",
                    sysroot="el7",
                    sysroot_version="1.0.0",
                    linkages=["static"],
                    abi=abi,
                    **llvm,
                ),
            },
            "el7@1.0.0-1": {triple: pin("sysroot", abi=abi)},
        }
        self.write(
            "buck/pins.json", json.dumps({k: {"artifacts": v} for k, v in pins.items()})
        )
        self.write(
            "buck/sdk.bzl",
            f"""
            SDK = dict(
                host = "{triple}",
                compiler = "clang@23.1.8-1",
                runtime = "libcxx@23.1.8-1",
                targets = {{
                    "native": struct(triple="{triple}", sysroot="el7@1.0.0-1"),
                    "custom": struct(triple="{triple}", sysroot="el7@1.0.0-1", source=True),
                }},
            )
            """,
        )
        self.write("probe/BUCK", 'cxx_library(name="lib",srcs=["probe.cc"])')
        self.write("probe/probe.cc", "int probe;")

        def categories(*modes):
            output = json.loads(
                self.buck2(
                    "aquery",
                    'deps("//probe:lib")',
                    "--json",
                    "--output-attribute",
                    "category",
                    *(flag for mode in modes for flag in ("-m", mode)),
                )
            )
            return [v.get("category") for v in output.values()]

        self.assertEqual(categories("host").count("llvm_runtime"), 0)
        self.assertEqual(categories("source_only").count("llvm_runtime"), 1)
        self.assertEqual(categories("source_only", "msan").count("llvm_runtime"), 2)
        self.buck2(
            "build",
            "//app:app",
            "-m",
            "native",
            "-m",
            "msan",
            error="requires runtime_sources",
        )
        self.buck2(
            "build",
            "//app:app",
            "-m",
            "arm",
            "-m",
            "prelude//cpu/constraints:cpu[x86_64]",
            error="incompatible",
        )

    @unittest.skipUnless(platform.system() == "Linux", "Linux SDK profiles")
    def test_pinned_sdk(self):
        triple = platform.machine() + "-unknown-linux-gnu"
        sdk = {"triple": triple, "sysroot": ":cxx_root", "linkage": "static", "cpu": ""}
        profiles = [
            ["native", dict(sdk, runtime=":cxx_binary")],
            ["custom", dict(sdk, runtime=None)],
        ]
        options = {"distribution": ":cxx_compiler", "runtime_sources": ":cxx_source"}
        pins = {
            key: {
                "url": f"https://invalid.example/{key}.tar.zst",
                "sha256": str(i) * 64,
                "target": triple if key != "source" else key,
            }
            for i, key in enumerate(["compiler", "binary", "source", "root"], 1)
        }
        self.write(
            "buck/sdk.bzl",
            f"""
            SDK = dict(
                host = "{triple}",
                archives = {pins!r},
                options = {options!r},
                targets = {{k: struct(**v) for k, v in {profiles!r}}},
            )
            """,
        )
        self.replace("buck/rules.bzl", "clangup(pins = pins, **SDK)", "struct(**SDK)")
        self.write("probe/BUCK", 'cxx_library(name="lib", srcs=["probe.cc"])')
        self.write("probe/probe.cc", "int probe;")
        for modes, count in [
            ((), 0),
            (("build_runtime",), 1),
            (("msan",), 1),
            (("custom",), 1),
            (("custom", "msan"), 2),
        ]:
            actions = json.loads(
                self.buck2(
                    "aquery",
                    'deps("//probe:lib")',
                    "--json",
                    "--output-attribute",
                    "category",
                    *(flag for mode in modes for flag in ("-m", mode)),
                )
            )
            self.assertEqual(
                sum(v.get("category") == "llvm_runtime" for v in actions.values()),
                count,
                modes,
            )
        self.replace(
            "buck/toolchains/TOOLCHAINS",
            "cpp_toolchains()",
            'cpp_toolchains(prefix="/usr")',
        )
        self.buck2("targets", "toolchains//:", error="Choose the SDK")

    @unittest.skipUnless(platform.system() == "Linux", "Linux runtime builds")
    def test_runtime_requires_inputs(self):
        for modifier in ("msan", "build_runtime"):
            self.buck2(
                "build",
                "//app:app",
                "-m",
                modifier,
                error="requires runtime_sources, target_triple and sysroot",
            )

        self.replace(
            "buck/toolchains/TOOLCHAINS",
            "cpp_toolchains()",
            'cpp_toolchains(runtime_environment="ci-image")',
        )
        self.buck2("build", "//app:app", error="requires artifact inputs")

    @unittest.skipUnless(
        os.getenv("SDK_RUNTIME_SOURCES"), "needs the clangup Linux SDK"
    )
    def test_source_runtime(self):
        triple = platform.machine() + "-unknown-linux-gnu"
        seed = Path(os.environ["SDK_RUNTIME_PREFIX"])
        src = Path(os.environ["SDK_RUNTIME_SOURCES"])
        if src.is_file():
            shutil.copyfile(src, self.work / "buck/toolchains/source.tar.zst")
            src = "source.tar.zst"
        with (self.work / ".buckconfig.local").open("a") as settings:
            settings.write(f"\n[sdk]\nsources = {src}\n")
        self.replace(
            "buck/toolchains/TOOLCHAINS",
            "cpp_toolchains()",
            f'''cpp_toolchains(
                target_triple = "{triple}",
                sysroot = "{os.environ["SDK_SYSROOT"]}",
                runtime_prefix = "{seed}",
                runtime_sources = read_root_config("sdk", "sources"),
                runtime_jobs = {int(os.environ.get("SDK_RUNTIME_JOBS", "4"))},
                cxx_flags = ["-B{seed}/lib/{triple}"],
            )''',
        )
        for option in ("system_runtime", "unwind_libgcc"):
            self.buck2(
                "build", "//app:app", "-m", "msan", "-m", option, error="incompatible"
            )
        self.write(
            "probe/BUCK",
            """
            load("@prelude//cxx/modules:defs.bzl", "cxx_module_binary")
            cxx_module_binary(name="app", srcs=["main.cc"])
            cxx_binary(name="shadow", srcs=["shadow.cc"])
            """,
        )
        self.write(
            "probe/main.cc",
            """
            import std;
            import std.compat;
            int main(int argc, char**) {
                auto n = std::make_unique_for_overwrite<int>();
                if (argc == 1) *n = -42;
                return std::format("{}", ::abs(*n)) != "42";
            }
            """,
        )
        self.write(
            "probe/shadow.cc",
            """
            #include <charconv>
            #include <sanitizer/msan_interface.h>
            int main(int argc, char**) {
                char buf[128];
                __msan_poison(buf, sizeof(buf));
                auto r = std::to_chars(buf, buf + sizeof(buf), 123.45 * argc,
                                       std::chars_format::fixed, 5);
                return r.ec != std::errc() || __msan_test_shadow(buf, r.ptr - buf) != -1;
            }
            """,
        )
        msan = ("-m", "msan")
        paths = set()
        for flags in ((), msan, ("-m", "build_runtime")):
            exe = self.output("//probe:app", *flags)
            log = self.buck2("log", "what-ran")
            self.assertEqual(log.count("(llvm_runtime)"), int(bool(flags)), log[-1000:])
            subprocess.run([exe], check=True)
            if flags == msan:
                result = subprocess.run(
                    [exe, "uninitialized"],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=dict(os.environ, MSAN_OPTIONS="exitcode=86"),
                )
                self.assertEqual(result.returncode, 86, result.stderr)
                self.assertIn("use-of-uninitialized-value", result.stderr)
            root = self.output("toolchains//:runtime", *flags) if flags else seed
            self.check_std_inputs(root, triple, flags, paths)
        self.assertEqual(len(paths), 6)
        self.assert_program("//probe:shadow", 0, *msan)
        self.assert_program("//probe:app", 0, *msan, "-m", "release")
        self.assertNotIn("(llvm_runtime)", self.buck2("log", "what-ran"))

        entries = self.read("//probe:app[compilation-database]", *msan)
        args = self.arguments(entries[0])
        self.assertIn("-g", args)
        self.assertNotIn("-gline-tables-only", args)
        self.assertNotIn("-fPIE", args)
        self.write(
            "buck/toolchains/TOOLCHAINS",
            f'''load("@root//buck:rules.bzl", "cpp_toolchains")
cpp_toolchains(runtime_prefix="{seed}", runtime_linkage="shared")
''',
        )
        exe = self.output("//probe:app")
        needed = subprocess.check_output(["readelf", "-d", exe], text=True)
        self.assertIn("libc++.so.1", needed)
        subprocess.run(
            [exe],
            check=True,
            env=dict(os.environ, LD_LIBRARY_PATH=str(seed / "lib" / triple)),
        )

    def check_std_inputs(self, root, triple, flags, paths):
        clang = Path(self.prefix) / "bin/clang"
        base = []
        for name in ("std", "std.compat"):
            pcm = self.output("prelude//cxx/modules:" + name, *flags)
            paths.add(pcm)
            info = subprocess.check_output(
                [clang, "-module-file-info", *base, pcm], cwd=self.work, text=True
            )
            files = {
                Path(line.split("Input file: ", 1)[1].split(" [")[0]).resolve()
                for line in info.splitlines()
                if "Input file: " in line
            }
            self.assertIn(root.resolve() / f"share/libc++/v1/{name}.cppm", files)
            if name == "std":
                self.assertIn(
                    root.resolve() / f"include/{triple}/c++/v1/__config_site", files
                )
                base = [f"-fmodule-file=std={pcm}"]

    def test_execution(self):
        self.write(
            "buck/toolchains/TOOLCHAINS",
            """
            load("@root//buck:rules.bzl", "cpp_toolchains")
            http_archive(name="el", urls=["https://invalid.example/el.tar.zst"], sha256="a"*64)
            http_archive(name="lib", urls=["https://invalid.example/lib.tar.zst"], sha256="b"*64)
            cpp_toolchains()
        """,
        )
        self.write(
            "gen/BUCK",
            """
            cxx_binary(name="codegen", srcs=["main.cc"])
            genrule(name="header", cmd="$(exe :codegen) > $OUT", out="gen.h")
            cxx_library(name="target", srcs=["lib.cc"], headers={"gen.h":":header"})
            cxx_library(name="pure", srcs=["pure.cc"])
        """,
        )
        self.write(
            "gen/main.cc", '#include <cstdio>\nint main(){ puts("#define N 7"); }'
        )
        self.write("gen/lib.cc", '#include "gen.h"\nint x = N;')
        self.write("gen/pure.cc", "int x;")

        def profiles(*names):
            entries = {
                name: ("aarch64" if name == "arm" else "x86_64") for name in names
            }
            self.profiles(
                "TARGETS = {"
                + ",".join(
                    f'"{name}":struct(triple="{arch}-unknown-linux-gnu", sysroot=":el", runtime=":lib")'
                    for name, arch in entries.items()
                )
                + "}",
            )

        def graph(label, *flags, **kw):
            return self.buck2(
                "cquery",
                f'filter("toolchains//:cxx$",deps(//gen:{label}))',
                "-m",
                "arm",
                "--json",
                "--output-attribute",
                "runtime_info",
                *flags,
                **kw,
            )

        for names in [("arm",), ("arm", "one", "two")]:
            profiles(*names)
            self.assertIn("aarch64", graph("pure"))
            graph("target", error="requires one host SDK")
        for names, flags in [
            (("arm", "one"), ()),
            (("one", "arm"), ()),
            (("arm", "one", "two"), ("-c", "cxx.host_sdk=one")),
        ]:
            profiles(*names)
            profiles_used = [
                x["runtime_info"]["profile"]
                for x in json.loads(graph("target", *flags)).values()
            ]
            self.assertCountEqual(profiles_used, ["arm", "one"])

    @unittest.skipUnless(
        os.getenv("SDK_ARM_SYSROOT"), "needs paired x86-64 and ARM64 SDK archives"
    )
    def test_cross_generator(self):
        self.profiles(
            """
        TARGETS = {
            "cross": struct(triple="aarch64-unknown-linux-gnu",sysroot=":arm_root",runtime=":arm_lib"),
            "native": struct(triple="x86_64-unknown-linux-gnu",sysroot=":host_root",runtime=":host_lib"),
        }
        """,
        )
        tools = self.work / "buck/toolchains"
        for name, var in [
            ("host_root", "SDK_HOST_SYSROOT"),
            ("host_lib", "SDK_HOST_RUNTIME"),
            ("arm_root", "SDK_ARM_SYSROOT"),
            ("arm_lib", "SDK_ARM_RUNTIME"),
        ]:
            shutil.copyfile(os.environ[var], tools / (name + ".tar.zst"))
        self.write(
            "buck/toolchains/TOOLCHAINS",
            """
        load("@root//buck:rules.bzl", "cpp_toolchains")
        [genrule(name=n,srcs=[n+".tar.zst"],out=n,
                 cmd='mkdir -p "$OUT" && tar -xf "$SRCS" -C "$OUT"')
         for n in ["host_root","host_lib","arm_root","arm_lib"]]
        cpp_toolchains()
        """,
        )
        self.write(
            "gen/BUCK",
            """
        cxx_binary(name="codegen",srcs=["main.cc"])
        genrule(name="header",cmd="$(exe :codegen) > $OUT",out="generated.h")
        cxx_binary(name="app",srcs=["app.cc"],headers={"generated.h":":header"},header_namespace="")
        """,
        )
        self.write(
            "gen/main.cc",
            """
        #include <cstdio>
        #ifndef __x86_64__
        #error expected host generator
        #endif
        int main(){ std::puts("#define RESULT 42"); }
        """,
        )
        self.write(
            "gen/app.cc",
            """
        #include "generated.h"
        #ifndef __aarch64__
        #error expected ARM64 consumer
        #endif
        static_assert(RESULT == 42);
        int main() {}
        """,
        )
        elf = self.output("//gen:app", "-m", "cross")
        self.assertEqual(elf.read_bytes()[18:20], (183).to_bytes(2, "little"))
