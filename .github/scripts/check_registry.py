"""Confirm npm serves the reviewed CLI under next before testing a clean install."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from verify_release import MAX_SIZE, PACKAGE, VERSION, require, verify_archive

REGISTRY = "https://registry.npmjs.org"
PACKAGE_URL = f"{REGISTRY}/@vertaaux%2fcli"


def download(url):
    with urlopen(url, timeout=20) as response:
        data = response.read(MAX_SIZE + 1)
    require(0 < len(data) <= MAX_SIZE, "Invalid registry response size")
    return data


def fetch_verified(version, checksum):
    require(len(version) <= 128 and re.fullmatch(VERSION, version), "Invalid version")
    require(re.fullmatch(r"[0-9a-f]{64}", checksum), "Invalid digest")
    for attempt in range(12):
        try:
            meta = json.loads(download(f"{PACKAGE_URL}/{version}"))
            tags = json.loads(download(f"{REGISTRY}/-/package/@vertaaux%2fcli/dist-tags"))
            require(tags.get("latest") != version, "Unexpected promotion to latest")
            if tags.get("next") == version:
                break
        except HTTPError as error:
            if error.code != 404:
                raise
        if attempt == 11:
            raise ValueError("Version or next tag not visible yet. Check npm before retrying.")
        time.sleep(5)

    require(meta.get("name") == PACKAGE and meta.get("version") == version,
            "Unexpected registry package")
    tarball = f"{REGISTRY}/@vertaaux/cli/-/cli-{version}.tgz"
    require(meta["dist"]["tarball"] == tarball, "Unexpected registry archive URL")
    data = download(tarball)
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
    require(meta["dist"]["integrity"] == integrity, "Registry integrity mismatch")
    verify_archive(data, version, checksum)
    return data


def check_install(data, version):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "cli.tgz").write_bytes(data)
        subprocess.run(
            ["npm", "install", "--prefix", directory, "--ignore-scripts", "--engine-strict",
             "--no-audit", "--no-fund", "--no-save", "--no-package-lock",
             "--registry=" + REGISTRY, "./cli.tgz"],
            cwd=root, check=True, timeout=150,
        )
        output = subprocess.check_output(
            [root / "node_modules/.bin/vertaa", "--version"], cwd=root, text=True, timeout=30
        )
        require(output.strip() == version, "Installed CLI reported a different version")


if __name__ == "__main__":
    version = os.environ["RELEASE_VERSION"]
    digest = os.environ["REVIEWED_SHA256"]
    check_install(fetch_verified(version, digest), version)
    print(f"Verified and installed {PACKAGE}@{version} from next, SHA-256 {digest}")
