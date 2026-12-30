"""Verify the reviewed release archive without extracting or running its contents."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile


REPOSITORY = "VertaaUX/cli"
ENVIRONMENT = "npm-publish"
PACKAGE = "@vertaaux/cli"
NUMBER = r"(?:0|[1-9][0-9]*)"
IDENTIFIER = rf"(?:{NUMBER}|[0-9]*[A-Za-z-][A-Za-z0-9-]*)"
VERSION = rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:-{IDENTIFIER}(?:\.{IDENTIFIER})*)?"
MAX_SIZE = 16 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def api(path, *, binary=False):
    media = "application/octet-stream" if binary else "application/vnd.github+json"
    data = subprocess.check_output(
        ["gh", "api", f"repos/{REPOSITORY}/{path}", "-H", f"Accept: {media}"],
        timeout=60,
    )
    return data if binary else json.loads(data)


def verify_environment():
    path = f"environments/{ENVIRONMENT}"
    policy = api(path).get("deployment_branch_policy") or {}
    require(
        policy.get("custom_branch_policies") is True
        and policy.get("protected_branches") is False,
        "Expected a custom deployment branch policy",
    )
    rules = api(f"{path}/deployment-branch-policies")
    entries = rules["branch_policies"]
    require(
        rules["total_count"] == len(entries) == 1
        and entries[0]["type"] == "branch"
        and entries[0]["name"] == "main",
        "Only the main branch may deploy to npm-publish",
    )


def verify_archive(data, version, checksum):
    require(hashlib.sha256(data).hexdigest() == checksum, "Archive checksum mismatch")
    manifest = None
    seen = set()
    total = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r|gz") as archive:
        for member in archive:
            path = PurePosixPath(member.name)
            require(
                member.isfile() and path.parts[:1] == ("package",)
                and ".." not in path.parts and member.name == str(path)
                and path not in seen,
                "Invalid or duplicate archive entry",
            )
            seen.add(path)
            total += member.size
            require(total <= 4 * MAX_SIZE, "Package contents exceed the size limit")
            if member.name == "package/package.json":
                require(member.size <= 1024 * 1024, "Oversized manifest")
                manifest = json.load(archive.extractfile(member))

    require(isinstance(manifest, dict), "Missing package manifest")
    require(manifest.get("name") == PACKAGE, "Unexpected package name")
    require(manifest.get("version") == version, "Unexpected package version")
    require(
        manifest.get("repository", {}).get("url") == f"git+https://github.com/{REPOSITORY}.git",
        "Package repository does not match the publisher",
    )
    require(
        manifest.get("publishConfig") == {"access": "public", "tag": "next"},
        "Expected a public CLI release under next",
    )
    for required in (
        "package/dist/templates/install.cjs",
        "package/node_modules/@vertaaux/tui/package.json",
        "package/node_modules/@vertaaux/tui/dist/index.js",
        "package/node_modules/@vertaaux/tui/dist/terminal-text.js",
        "package/schemas/vertaaux.config.schema.json",
        "package/fixtures/demo/audit-result.json",
    ):
        require(PurePosixPath(required) in seen, "Missing CLI runtime file")
    require(
        manifest.get("bin") == {"vertaa": "dist/index.js"}
        and PurePosixPath("package/dist/index.js") in seen,
        "Missing or unexpected CLI executable",
    )


def verify_release(release_id, version, checksum):
    require(re.fullmatch(r"[1-9][0-9]{0,18}", release_id), "Invalid release ID")
    require(len(version) <= 128 and re.fullmatch(VERSION, version), "Invalid version")
    require(re.fullmatch(r"[0-9a-f]{64}", checksum), "Expected a lowercase SHA-256")
    verify_environment()
    release = api(f"releases/{release_id}")
    require(release["id"] == int(release_id), "Release ID does not match")
    # Keep verification read-only. The reviewed archive must already be public.
    require(
        release.get("draft") is False
        and release.get("prerelease") is True
        and release.get("published_at"),
        "Expected a published GitHub prerelease",
    )
    require(release["tag_name"] == f"v{version}", "Prerelease tag does not match version")
    name = f"vertaaux-cli-{version}.tgz"
    matches = [a for a in release["assets"] if a["name"] == name]
    require(len(matches) == 1, "Expected exactly one matching asset")
    asset = matches[0]
    require(asset["state"] == "uploaded" and 0 < asset["size"] <= MAX_SIZE, "Invalid asset")
    require(asset["digest"] == f"sha256:{checksum}", "Asset digest differs from review")
    asset_id = int(asset["id"])
    data = api(f"releases/assets/{asset_id}", binary=True)
    require(len(data) == asset["size"], "Incomplete download")
    verify_archive(data, version, checksum)
    print(f"Verified {PACKAGE}@{version} SHA-256 {checksum}")
    return data


def prepare(release_id, version, checksum, destination=None):
    data = verify_release(release_id, version, checksum)
    if destination is not None:
        with destination.open("xb") as output:
            output.write(data)
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    digest = prepare(
        os.environ["RELEASE_ID"], os.environ["RELEASE_VERSION"], os.environ["REVIEWED_SHA256"],
        Path(os.environ["RUNNER_TEMP"]) / "cli.tgz" if args.save else None,
    )
    if not args.save and "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"digest={digest}", file=output)
