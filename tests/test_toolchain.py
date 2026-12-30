"""Exercise the C++ toolchain in an independent Linux workspace."""

import json
import os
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


class Toolchains(unittest.TestCase):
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
                "examples",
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

    def test_compiler_only(self):
        # A parent workspace owns its support tools and chooses the settings package.
        self.write(
            "buck/config.bzl",
            """
            load("@cxx_rules//config:defs.bzl", "cxx_settings", "declare_constraints")
            load("@cxx_rules//toolchains:clang.bzl", "clang_toolchain")
            load("@cxx_rules//toolchains:gcc.bzl", "gcc_toolchain")

            compiler = read_root_config("cxx", "compiler")
            settings = cxx_settings(compiler, package="toolchains//options:")

            def options():
                declare_constraints(settings)

            def register():
                backend = clang_toolchain if compiler == "clang" else gcc_toolchain
                backend(settings, prefix="/usr", standard="20", compile_flags=["-DPROJECT_FLAG=42"])
        """,
        )
        (self.work / "PACKAGE").unlink()
        self.write(
            "buck/toolchains/options/TOOLCHAINS",
            """
            load("@root//buck:config.bzl", "options")
            options()
        """,
        )
        self.write(
            "buck/toolchains/TOOLCHAINS",
            """
            load("@root//buck:config.bzl", "register")
            load("@prelude//toolchains:python.bzl", "system_python_bootstrap_toolchain")
            system_python_bootstrap_toolchain(name="python_bootstrap", visibility=["PUBLIC"])
            register()
        """,
        )
        self.replace(
            ".buckconfig", "toolchains//config:default", "prelude//platforms:default"
        )
        self.write("probe/BUCK", 'cxx_binary(name="app", srcs=["main.cc"])')
        self.write("probe/main.cc", "static_assert(PROJECT_FLAG == 42); int main() {}")
        for compiler in ("clang", "gcc"):
            args = ("-c", "cxx.compiler=" + compiler)
            labels = self.buck2("targets", "toolchains//:", *args).splitlines()
            self.assertIn("toolchains//:cxx", labels)
            for unrelated in ["modules", "genrule", "test", "remote_test_execution"]:
                self.assertNotIn("toolchains//:" + unrelated, labels)
            self.assert_program("//probe:app", 0, *args)
            entry = self.read("//probe:app[compilation-database]", *args)[0]
            flags = self.arguments(entry)
            self.assertIn("-std=c++20", flags)
            self.assertIn("-DPROJECT_FLAG=42", flags)
            for flag in ["-pthread", "-g", "-O2", "-DNDEBUG", "-ffunction-sections"]:
                self.assertNotIn(flag, flags)
            self.assertFalse(
                any(
                    f.startswith(("-stdlib=", "-D_LIBCPP_HARDENING_MODE="))
                    for f in flags
                )
            )

    def test_project_presets(self):
        for compiler in ("clang", "gcc"):
            for mode in ("debug", "release"):
                args = ("-c", "cxx.compiler=" + compiler, "-m", mode)
                entry = self.read("//app:app[compilation-database]", *args)[0]
                flags = self.arguments(entry)
                self.assertIn("-std=c++23", flags)
                self.assertEqual(flags.count("-pthread"), 1)
                self.assertIn("-g" if mode == "debug" else "-O2", flags)
                self.assertEqual("-DNDEBUG" in flags, mode == "release")
                self.assertEqual("-ffunction-sections" in flags, compiler == "clang")
                if compiler == "clang":
                    self.assertIn("-stdlib=libc++", flags)
                    hardening = "DEBUG" if mode == "debug" else "FAST"
                    self.assertIn(
                        "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_" + hardening,
                        flags,
                    )

    def test_preset_expansion(self):
        self.write("probe/BUCK", 'cxx_binary(name="app", srcs=["main.cc"])')
        self.write("probe/main.cc", "int main() {}")

        for compiler in ("clang", "gcc"):

            def args(*modes, compiler=compiler):
                return [
                    "-c",
                    "cxx.compiler=" + compiler,
                    *[x for m in modes for x in ("-m", m)],
                ]

            def flags(*modes):
                return self.arguments(
                    self.read("//probe:app[compilation-database]", *args(*modes))[0]
                )

            with self.subTest(compiler=compiler):
                # Equal sets of constraints configure the same target.
                release = ["opt", "no_symbols", "no_assertions"]
                release.extend(
                    ["hardening_fast", "thin_lto"]
                    if compiler == "clang"
                    else ["full_lto"]
                )
                self.assertEqual(
                    self.output("//probe:app", *args("release")),
                    self.output("//probe:app", *args(*release)),
                )
                selected = flags("release", "symbols", "assertions", "no_lto")
                self.assertIn("-O2", selected)
                self.assertIn("-g", selected)
                self.assertNotIn("-g0", selected)
                self.assertNotIn("-DNDEBUG", selected)
                self.assertFalse(any(x.startswith("-flto") for x in selected))
                self.assertIn("-Os", flags("release", "size"))
                self.assertIn("-O2", flags("size", "release"))
                fast = flags("fastbuild")
                self.assertIn("-g0", fast)
                self.assertNotIn("-DNDEBUG", fast)
                self.assertNotIn("-O2", fast)
                combined = flags("asan", "ubsan")
                for flag in [
                    "-fsanitize=address",
                    "-fsanitize=undefined",
                    "-fno-omit-frame-pointer",
                ]:
                    self.assertEqual(combined.count(flag), 1)
                self.assert_program("//probe:app", 0, *args("asan", "ubsan"))
                self.assertEqual(
                    flags("asan", "ubsan", "no_sanitize"), flags("no_sanitize")
                )
        self.assertIn(
            "-gsplit-dwarf=single",
            self.arguments(
                self.read(
                    "//probe:app[compilation-database]",
                    "-m",
                    "release",
                    "-m",
                    "no_lto",
                    "-m",
                    "split_dwarf",
                )[0]
            ),
        )
        self.assertNotIn(
            "-gsplit-dwarf=single",
            self.arguments(
                self.read(
                    "//probe:app[compilation-database]",
                    "-m",
                    "split_dwarf",
                    "-m",
                    "no_symbols",
                )[0]
            ),
        )

    def test_runtime_contract(self):
        target = "//app:app[compilation-database]"
        self.buck2("build", target, "-m", "msan", error="MSan requires an instrumented")
        self.buck2(
            "build", target, "-m", "build_runtime", error="requires a source_runtime"
        )
        self.write(
            "buck/custom.bzl",
            """
            load("@cxx_rules//toolchains:runtime.bzl", "cxx_runtime")

            def variants():
                cxx_runtime(name="ordinary", cxx_flags=["-DORDINARY"])
                cxx_runtime(name="memory", cxx_flags=["-DINSTRUMENTED"], instrumentation="memory")
        """,
        )
        file = "buck/toolchains/TOOLCHAINS"
        self.replace(
            file,
            'load("@root//buck:rules.bzl"',
            'load("@root//buck:custom.bzl", "variants")\nload("@root//buck:rules.bzl"',
        )
        self.replace(
            file,
            "cpp_toolchains()",
            """
variants()
cpp_toolchains(runtime=":ordinary", msan_runtime=":memory", runtime_drop_axes=["optimization"])
        """,
        )
        flags = self.arguments(self.read(target)[0])
        self.assertIn("-DORDINARY", flags)
        self.assertNotIn("-DINSTRUMENTED", flags)
        flags = self.arguments(self.read(target, "-m", "msan")[0])
        self.assertIn("-DINSTRUMENTED", flags)
        self.assertNotIn("-DORDINARY", flags)
        for mode, strategy in [("debug", "provided"), ("msan", "msan")]:
            report = json.loads(
                self.buck2(
                    "bxl", "explain", "-m", mode, "--", "--target", "root//app:app"
                )
            )
            self.assertEqual(report["runtime"]["strategy"], strategy)
            self.assertIn("toolchains//config:optimization", report["removed"])
            self.assertIn("toolchains//config:debug_info", report["projected"])
        self.replace(file, 'msan_runtime=":memory"', 'msan_runtime=":ordinary"')
        self.buck2("build", target, "-m", "msan", error="MSan requires an instrumented")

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
