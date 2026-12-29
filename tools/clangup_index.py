"""Convert published or staged clangup release metadata into workspace SDK pins."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def token(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._+-]*", value
    ):
        raise ValueError(f"invalid release identifier {value!r}")
    return value


def metadata(source, origin):
    """Read a local release tree or an exact component revision from the mirror."""
    if "/" in source or "@" not in source:
        path = Path(source)
        return None, path.read_bytes(), lambda key: (path.parent / key).read_bytes()
    component, _, version = source.partition("@")
    if not re.fullmatch(r"[0-9]+(?:[.][0-9]+)*-[1-9][0-9]*", version):
        raise ValueError("expected component@version-release")
    base = f"{origin.rstrip('/')}/releases/{token(component)}/{version}/"

    def fetch(key):
        request = Request(
            base + key,
            headers={
                "User-Agent": "Buckmod-SDK/1.0",
                "Accept": "application/json",
            },
        )
        with urlopen(request, timeout=60) as response:
            return response.read()

    return source, fetch("release.json"), fetch


def record(source, origin):
    expected, data, read = metadata(source, origin)
    release = json.loads(data)
    if release["schema"] != "clangup.release/v2" or not release["artifacts"]:
        raise ValueError(
            f"{source} must contain a clangup.release/v2 release with targets"
        )
    info = release["release"]
    component = token(info["component"])
    revision = info["release"]
    if type(revision) is not int or revision < 1:
        raise ValueError("expected a positive release number")
    version = f"{token(info['version'])}-{revision}"
    if expected and expected != f"{component}@{version}":
        raise ValueError(f"release identity mismatch for {expected}")
    pins = {}
    for entry in release["artifacts"]:
        target = token(entry["target"])
        if target in pins:
            raise ValueError(f"duplicate target {target}")
        prefix = f"releases/{component}/{version}/targets/{target}/"
        reference = entry["manifest"]
        archive = entry["artifact"]
        if (
            reference["key"] != prefix + "manifest.json"
            or archive["key"] != prefix + "component.tar.zst"
        ):
            raise ValueError(f"inconsistent release paths for {target}")
        raw = read(f"targets/{target}/manifest.json")
        if (
            len(raw) != reference["size"]
            or hashlib.sha256(raw).hexdigest() != reference["sha256"]
        ):
            raise ValueError(f"manifest digest or size mismatch for {target}")
        manifest = json.loads(raw)
        artifact = manifest["artifact"]
        if (
            manifest["schema"] != "clangup.artifact/v2"
            or manifest["release"] != info
            or manifest["runtime_requirements"]["triple"] != target
            or artifact["name"] != "component.tar.zst"
            or artifact["compression"] != "tar.zst"
            or artifact["size"] != archive["size"]
            or artifact["sha256"] != archive["sha256"]
            or not re.fullmatch("[0-9a-f]{64}", archive["sha256"])
            or not manifest.get("sdk", {}).get("role")
        ):
            raise ValueError(
                f"inconsistent artifact or missing SDK contract for {target}"
            )
        pins[target] = {
            "url": origin.rstrip("/") + "/" + archive["key"],
            "sha256": archive["sha256"],
            "sdk": manifest["sdk"],
        }
    return f"{component}@{version}", {"artifacts": pins}


def build_index(paths, origin):
    url = urlsplit(origin)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.query
        or url.fragment
        or url.username
    ):
        raise ValueError("expected an HTTP(S) artifact origin")
    records = {}
    for path in paths:
        key, release = record(path, origin)
        if key in records:
            raise ValueError(f"duplicate release {key}")
        records[key] = release
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "releases", nargs="+", metavar="component@version-release|release.json"
    )
    parser.add_argument("--origin", default="https://dl.clangup.dev")
    args = parser.parse_args()
    try:
        records = build_index(args.releases, args.origin)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(str(error))
    json.dump(records, sys.stdout, sort_keys=True, indent=2)
    print()


if __name__ == "__main__":
    main()
