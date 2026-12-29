"""Check the SDK pin generator against a staged clangup release."""

import functools
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools/clangup_index.py"


class Publisher(unittest.TestCase):
    def test_record(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "releases/libcxx/23.1.8-2"
        release = {"component": "libcxx", "version": "23.1.8", "release": 2}
        prefix = "releases/libcxx/23.1.8-2/targets/source/"
        archive = {"sha256": "b" * 64, "size": 88}
        contract = {
            "role": "runtime_source",
            "compiler": "clang",
            "compiler_version": "23.1.8",
        }
        raw = json.dumps(
            {
                "schema": "clangup.artifact/v2",
                "release": release,
                "sdk": contract,
                "runtime_requirements": {"triple": "source"},
                "artifact": dict(
                    archive, name="component.tar.zst", compression="tar.zst"
                ),
            }
        ).encode()
        path = root / "targets/source/manifest.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        entry = {
            "target": "source",
            "manifest": {
                "key": prefix + "manifest.json",
                "size": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            },
            "artifact": dict(archive, key=prefix + "component.tar.zst"),
        }
        index = root / "release.json"
        index.write_text(
            json.dumps(
                {
                    "schema": "clangup.release/v2",
                    "release": release,
                    "artifacts": [entry],
                }
            )
        )
        cmd = [sys.executable, TOOL, index]
        out = json.loads(subprocess.check_output(cmd))
        pin = out["libcxx@23.1.8-2"]["artifacts"]["source"]
        self.assertEqual(pin["sdk"], contract)
        self.assertEqual(
            pin["url"], "https://dl.clangup.dev/" + prefix + "component.tar.zst"
        )
        self.assertEqual(pin["sha256"], archive["sha256"])
        self.assertIn(
            "duplicate release",
            subprocess.run(
                cmd + [index], check=False, capture_output=True, text=True
            ).stderr,
        )
        handler = functools.partial(SimpleHTTPRequestHandler, directory=temp.name)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        mirror = [sys.executable, TOOL, "--origin", origin]
        local = json.loads(subprocess.check_output([*mirror, index]))
        published = json.loads(subprocess.check_output([*mirror, "libcxx@23.1.8-2"]))
        self.assertEqual(local, published)
        path.write_bytes(raw + b" ")
        self.assertIn(
            "digest or size mismatch",
            subprocess.run(cmd, check=False, capture_output=True, text=True).stderr,
        )


if __name__ == "__main__":
    unittest.main()
