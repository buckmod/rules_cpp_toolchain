"""Exercise the C++ toolchain in an independent Linux workspace."""

import json
import os
import shlex
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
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
toolchains = prelude,root,cxx_rules=rules_cpp_toolchain
rules_cpp_toolchain = prelude,toolchains
prelude = toolchains,config=prelude,ovr_config=prelude,fbcode=none,fbcode_macros=none,fbsource=none,buck=none

[build]
execution_platforms = prelude//platforms:default

[parser]
target_platform_detector_spec = target://...->prelude//platforms:default

[bxl_aliases]
explain = cxx_rules//explain.bxl:explain
"""


class Toolchains(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name) / "consumer"
        shutil.copytree(
            REPO,
            self.work / "local/rules_cpp_toolchain",
            ignore=shutil.ignore_patterns(
                ".git", "tests", "buck-out", ".buckconfig.local", ".ruff_cache"
            ),
        )
        self.write(".buckconfig", CELLS)
        self.write("buck/toolchains/.buckconfig", "[buildfile]\nname = TOOLCHAINS")
        self.buck = Path(os.environ.get("BUCK2", REPO / "tests/buck2"))
        self.addCleanup(
            subprocess.run, [self.buck, "kill"], cwd=self.work, capture_output=True
        )
        self.write(
            "buck/config.bzl",
            """
            load("@cxx_rules//config:defs.bzl", "cxx_settings", "declare_constraints")
            load("@cxx_rules//toolchains:clang.bzl", "clang_toolchain")
            load("@cxx_rules//toolchains:gcc.bzl", "gcc_toolchain")

            compiler = read_root_config("cxx", "compiler", "clang")
            settings = cxx_settings(compiler, package="toolchains//options:")

            def options():
                declare_constraints(settings)

            def register(**kwargs):
                backend = clang_toolchain if compiler == "clang" else gcc_toolchain
                backend(settings, prefix="/usr", standard="20", compile_flags=["-DPROJECT_FLAG=42"], **kwargs)
        """,
        )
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
            load("@cxx_rules//toolchains:runtime.bzl", "cxx_runtime")
            load("@prelude//toolchains:python.bzl", "system_python_bootstrap_toolchain")
            system_python_bootstrap_toolchain(name="python_bootstrap", visibility=["PUBLIC"])
            register()
        """,
        )
        self.write("probe/BUCK", 'cxx_binary(name="app", srcs=["main.cc"])')
        self.write("probe/main.cc", "static_assert(PROJECT_FLAG == 42); int main() {}")

    def write(self, path, content):
        dest = self.work / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(textwrap.dedent(content).strip() + "\n")

    def buck2(self, *args, error=None):
        run = subprocess.run(
            [self.buck, *args],
            check=False,
            cwd=self.work,
            text=True,
            capture_output=True,
        )
        log = run.stdout + run.stderr
        if error is None:
            self.assertEqual(run.returncode, 0, log)
        else:
            self.assertNotEqual(run.returncode, 0, log)
            self.assertIn(error, log)
        return run.stdout

    def replace(self, path, old, new):
        file = self.work / path
        text = file.read_text()
        self.assertIn(old, text)
        file.write_text(text.replace(old, new))

    def test_compiler_only(self):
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

    def test_cxx_genrule(self):
        file = "buck/toolchains/TOOLCHAINS"
        self.replace(
            file,
            "register()",
            'load("@prelude//toolchains:genrule.bzl", "system_genrule_toolchain")\n'
            'system_genrule_toolchain(name="genrule", visibility=["PUBLIC"])\n'
            "register()",
        )
        self.write(
            "probe/BUCK",
            r'''
            cxx_genrule(
                name = "build",
                srcs = ["lib.c", "main.cc"],
                out = "app",
                cmd = """
                    set -e
                    tmp="$BUCK_SCRATCH_PATH"
                    $(cc) $(cppflags) $(cflags) -c "$SRCDIR/lib.c" -o "$tmp/lib.o"
                    $(ar) rcs "$tmp/libprobe.a" "$tmp/lib.o"
                    $(cxx) $(cxxppflags) $(cxxflags) -c "$SRCDIR/main.cc" -o "$tmp/main.o"
                    $(ld) $(ldflags-static) "$tmp/main.o" "$tmp/libprobe.a" -o "$OUT"
                """,
            )
            cxx_genrule(
                name = "flags",
                out = "flags",
                cmd = r"""
                    printf '%s\n' $(cflags) $(cxxflags) \
                        $(ldflags-static) $(ldflags-static-pic) $(ldflags-shared) > "$OUT"
                """,
            )
            ''',
        )
        self.write("probe/lib.c", "int value(void) { return PROJECT_FLAG; }")
        self.write(
            "probe/main.cc",
            """
            static_assert(__cplusplus >= 202002L);
            extern "C" int value();
            int main() { return value() - PROJECT_FLAG; }
            """,
        )
        for compiler in ("clang", "gcc"):
            with self.subTest(compiler=compiler):
                self.assert_program(
                    "//probe:build", 0, "-c", "cxx.compiler=" + compiler
                )

        self.replace(
            file,
            "register()",
            'cxx_runtime(name="sdk", compile_flags=["-DSDK"], cxx_flags=["-DSDK_CXX"], '
            'link_flags=["-Lsdk libs"])\nregister(runtime=":sdk")',
        )
        flags = self.output("//probe:flags").read_text().splitlines()
        self.assertEqual(flags.count("-DSDK"), 2)
        self.assertEqual(flags.count("-DSDK_CXX"), 1)
        self.assertEqual(flags.count("-Lsdk libs"), 3)

    def test_runtime_contract(self):
        self.write(
            "PACKAGE",
            """
            load("@prelude//cfg/modifier:cfg_constructor.bzl", "cfg_constructor_pre_constraint_analysis", "cfg_constructor_post_constraint_analysis")
            load("@prelude//cfg/modifier:common.bzl", "MODIFIER_METADATA_KEY")

            set_cfg_constructor(
                stage0 = cfg_constructor_pre_constraint_analysis,
                stage1 = cfg_constructor_post_constraint_analysis,
                key = MODIFIER_METADATA_KEY,
                aliases = struct(),
                extra_data = struct(),
            )
        """,
        )
        msan = "toolchains//options:sanitizer[memory]"
        target = "//probe:app[compilation-database]"
        self.buck2("build", target, "-m", msan, error="MSan requires an instrumented")
        self.buck2(
            "build",
            target,
            "-m",
            "toolchains//options:runtime[source]",
            error="requires a source_runtime",
        )
        file = "buck/toolchains/TOOLCHAINS"
        self.replace(
            file,
            "register()",
            """
cxx_runtime(name="ordinary", cxx_flags=["-DORDINARY"])
cxx_runtime(name="memory", cxx_flags=["-DINSTRUMENTED"], instrumentation="memory")
register(runtime=":ordinary", msan_runtime=":memory", runtime_drop_axes=["optimization"])
        """,
        )
        flags = self.arguments(self.read(target)[0])
        self.assertIn("-DORDINARY", flags)
        self.assertNotIn("-DINSTRUMENTED", flags)
        flags = self.arguments(self.read(target, "-m", msan)[0])
        self.assertIn("-DINSTRUMENTED", flags)
        self.assertNotIn("-DORDINARY", flags)
        for mode, strategy in [
            ("toolchains//options:sanitizer[none]", "provided"),
            (msan, "msan"),
        ]:
            report = json.loads(
                self.buck2(
                    "bxl",
                    "explain",
                    "-m",
                    mode,
                    "-m",
                    "toolchains//options:optimization[speed]",
                    "-m",
                    "toolchains//options:debug_info[full]",
                    "--",
                    "--target",
                    "root//probe:app",
                )
            )
            self.assertEqual(report["runtime"]["strategy"], strategy)
            self.assertIn("toolchains//options:optimization", report["removed"])
            self.assertIn("toolchains//options:debug_info", report["projected"])
        self.replace(file, 'msan_runtime=":memory"', 'msan_runtime=":ordinary"')
        self.buck2("build", target, "-m", msan, error="MSan requires an instrumented")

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
