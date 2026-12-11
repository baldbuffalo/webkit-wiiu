#!/usr/bin/env python3
"""Store the workflow's reusable build caches in one OCI image on GHCR.

The image has one independently content-addressed layer per cache family. This
keeps a cache update from re-uploading unrelated caches. Cache directories are
restored into the workspace only at their individual workflow restore points.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

CACHE_NAMES = (
    "ccache",
    "generated-webcore",
    "generated-jsc",
    "cmake-build",
    "cafeglsl",
    "libwebrtc",
)
OCI_LAYOUT_VERSION = {"imageLayoutVersion": "1.0.0"}
OCI_CONFIG_MEDIA_TYPE = "application/vnd.oci.image.config.v1+json"
OCI_MANIFEST_MEDIA_TYPE = "application/vnd.oci.image.manifest.v1+json"
OCI_LAYER_MEDIA_TYPE = "application/vnd.oci.image.layer.v1.tar+gzip"
OCI_CREATED = "1970-01-01T00:00:00Z"


def run(command: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if check and result.returncode:
        safe_command = command.copy()
        for flag in ("--creds", "--src-creds", "--dest-creds"):
            if flag in safe_command:
                index = safe_command.index(flag)
                if index + 1 < len(safe_command):
                    safe_command[index + 1] = "<redacted>"
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(safe_command)}")
    return result


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, value: dict) -> bytes:
    payload = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return payload


def output_values(path: str | None, values: dict[str, str]) -> None:
    if not path:
        return
    with Path(path).open("a", encoding="utf-8") as output:
        for key, value in values.items():
            output.write(f"{key}={value}\n")


def safe_extract(layer: tarfile.TarFile, destination: Path) -> None:
    root = destination.resolve()
    members = layer.getmembers()
    for member in members:
        name = PurePosixPath(member.name)
        if name.is_absolute() or ".." in name.parts:
            raise ValueError(f"Unsafe path in cache image layer: {member.name}")
        target = (root / Path(*name.parts)).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"Cache image path escapes extraction root: {member.name}")
        if member.isdev() or member.isfifo():
            raise ValueError(f"Unsupported special file in cache image: {member.name}")
        if member.issym() or member.islnk():
            link = PurePosixPath(member.linkname)
            if link.is_absolute():
                raise ValueError(f"Absolute link in cache image: {member.name}")
            link_base = target.parent if member.issym() else root
            linked = (link_base / Path(*link.parts)).resolve()
            if linked != root and root not in linked.parents:
                raise ValueError(f"Cache image link escapes extraction root: {member.name}")
    layer.extractall(destination, members=members)


def pull_cache(args: argparse.Namespace) -> int:
    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError(f"Cache staging directory is not empty: {root}")

    source = f"docker://{args.image}"
    credentials = f"{args.username}:{args.password}"
    with tempfile.TemporaryDirectory(prefix="webkit-cache-pull-") as temporary:
        layout = Path(temporary) / "oci"
        inspect = run(
            ["skopeo", "inspect", "--creds", credentials, "--format", "{{.Digest}}", source],
            check=False,
        )
        if inspect.returncode:
            detail = inspect.stdout.lower()
            if any(token in detail for token in ("manifest unknown", "name unknown", "404", "not found")):
                print(f"No consolidated GHCR cache exists yet at {args.image}; starting with empty cache storage.")
                return 0
            raise RuntimeError("Could not inspect the consolidated GHCR cache image; refusing to treat an access error as a cache miss.")
        run([
            "skopeo", "copy", "--src-creds", credentials,
            source, f"oci:{layout}:snapshot",
        ])

        index_path = layout / "index.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        descriptors = index.get("manifests", [])
        if not descriptors:
            raise ValueError("The GHCR cache image has no OCI manifest.")
        descriptor = next(
            (item for item in descriptors
             if item.get("annotations", {}).get("org.opencontainers.image.ref.name") == "snapshot"),
            descriptors[0],
        )
        manifest_digest = descriptor["digest"].split(":", 1)[1]
        manifest_path = layout / "blobs" / "sha256" / manifest_digest
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        layer_count = 0
        for layer_descriptor in manifest.get("layers", []):
            layer_digest = layer_descriptor["digest"].split(":", 1)[1]
            layer_path = layout / "blobs" / "sha256" / layer_digest
            if not layer_path.is_file():
                raise ValueError(f"OCI cache layer is missing: {layer_digest}")
            with layer_path.open("rb") as stream:
                with tarfile.open(fileobj=stream, mode="r:*") as layer:
                    safe_extract(layer, root)
            layer_count += 1
        print(f"Restored consolidated GHCR cache image: {layer_count} independent cache layers available for staged restore.")
    return 0


def restore_cache(args: argparse.Namespace) -> int:
    root = Path(args.root)
    source = root / "cache" / args.name
    metadata_path = root / "metadata" / f"{args.name}.json"
    destination = Path(args.destination)
    metadata = {}
    if metadata_path.is_file():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    stored_key = metadata.get("key")
    found = source.is_dir()
    exact = found and (args.key is None or stored_key == args.key)
    allowed_fallback = found and args.allow_key_mismatch
    restored = exact or allowed_fallback

    if restored:
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"Refusing to overwrite an existing restore destination: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, destination, symlinks=True)
        print(f"Restored {args.name} cache to {destination} (stored key: {stored_key or 'unkeyed'}).")
    elif found:
        print(f"Skipped {args.name} cache because its key does not match (stored: {stored_key!r}, requested: {args.key!r}).")
    else:
        print(f"No {args.name} cache is present in the consolidated GHCR image.")

    output_values(args.github_output, {
        "cache-hit": "true" if exact else "false",
        "cache-restored": "true" if restored else "false",
    })
    return 0


def normalize_tar_info(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mtime = 0
    info.pax_headers = {}
    return info


def add_path_to_tar(archive: tarfile.TarFile, path: Path, archive_name: str) -> None:
    info = normalize_tar_info(archive.gettarinfo(str(path), arcname=archive_name))
    if info.isdir() or info.issym():
        archive.addfile(info)
    elif info.isreg():
        with path.open("rb") as stream:
            archive.addfile(info, stream)
    else:
        raise ValueError(f"Unsupported file type in cache directory: {path}")


def make_layer(root: Path, name: str) -> tuple[bytes, bytes]:
    raw_stream = io.BytesIO()
    cache_dir = root / "cache" / name
    metadata_path = root / "metadata" / f"{name}.json"
    with tarfile.open(fileobj=raw_stream, mode="w", format=tarfile.PAX_FORMAT) as archive:
        paths = [cache_dir, *sorted(cache_dir.rglob("*"))]
        for path in paths:
            relative = path.relative_to(root).as_posix()
            add_path_to_tar(archive, path, relative)
        metadata_bytes = metadata_path.read_bytes()
        metadata_info = tarfile.TarInfo(f"metadata/{name}.json")
        metadata_info.size = len(metadata_bytes)
        metadata_info.mode = 0o644
        normalize_tar_info(metadata_info)
        archive.addfile(metadata_info, io.BytesIO(metadata_bytes))
    raw = raw_stream.getvalue()
    compressed = gzip.compress(raw, compresslevel=6, mtime=0)
    return raw, compressed


def write_blob(layout: Path, data: bytes) -> dict:
    checksum = digest(data)
    blob = layout / "blobs" / "sha256" / checksum
    blob.parent.mkdir(parents=True, exist_ok=True)
    blob.write_bytes(data)
    return {"digest": f"sha256:{checksum}", "size": len(data)}


def update_cache(args: argparse.Namespace) -> int:
    root = Path(args.root)
    source = Path(args.source)
    if not source.is_dir() or source.is_symlink():
        if args.optional:
            print(f"Optional cache source is absent; keeping previous {args.name} snapshot.")
            return 0
        raise ValueError(f"Cache source directory is missing or invalid: {source}")

    destination = root / "cache" / args.name
    metadata_path = root / "metadata" / f"{args.name}.json"
    metadata = {"key": args.key}
    new_temp = destination.with_name(destination.name + ".new")
    if new_temp.exists():
        shutil.rmtree(new_temp)
    shutil.copytree(source, new_temp, symlinks=True)

    old_digest = None
    if destination.is_dir() and metadata_path.is_file():
        old_digest = make_layer(root, args.name)[1]
    old_metadata = (
        json.loads(metadata_path.read_text(encoding="utf-8"))
        if metadata_path.is_file() else None
    )

    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        shutil.rmtree(destination)
    new_temp.rename(destination)
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(metadata_path, metadata)
    new_digest = make_layer(root, args.name)[1]
    if old_digest != new_digest or old_metadata != metadata:
        (root / ".changed").write_text("updated\n", encoding="utf-8")
        print(f"Updated {args.name} cache snapshot.")
    else:
        print(f"{args.name} cache is unchanged; retaining its existing layer.")
    return 0


def publish_cache(args: argparse.Namespace) -> int:
    root = Path(args.root)
    if not (root / ".changed").is_file():
        print("No cache layers changed; GHCR publication is unnecessary.")
        return 0

    with tempfile.TemporaryDirectory(prefix="webkit-cache-publish-") as temporary:
        layout = Path(temporary) / "oci"
        (layout / "blobs" / "sha256").mkdir(parents=True)
        (layout / "oci-layout").write_text(
            json.dumps(OCI_LAYOUT_VERSION, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        layer_descriptors = []
        diff_ids = []
        history = []
        for name in CACHE_NAMES:
            cache_dir = root / "cache" / name
            metadata_path = root / "metadata" / f"{name}.json"
            if not cache_dir.is_dir() or not metadata_path.is_file():
                continue
            raw, compressed = make_layer(root, name)
            layer_descriptor = write_blob(layout, compressed)
            layer_descriptor["mediaType"] = OCI_LAYER_MEDIA_TYPE
            layer_descriptor["annotations"] = {
                "io.github.webkit-wiiu.cache.name": name,
            }
            layer_descriptors.append(layer_descriptor)
            diff_ids.append(f"sha256:{digest(raw)}")
            history.append({
                "created": OCI_CREATED,
                "created_by": f"Persistent WebKit Wii U cache layer: {name}",
            })

        config = {
            "architecture": "amd64",
            "created": OCI_CREATED,
            "history": history,
            "os": "linux",
            "rootfs": {"type": "layers", "diff_ids": diff_ids},
            "config": {
                "Labels": {
                    "org.opencontainers.image.title": "WebKit Wii U consolidated build cache",
                },
            },
        }
        config_descriptor = write_blob(
            layout, (json.dumps(config, sort_keys=True, separators=(",", ":")) + "\n").encode()
        )
        config_descriptor["mediaType"] = OCI_CONFIG_MEDIA_TYPE
        manifest = {
            "schemaVersion": 2,
            "mediaType": OCI_MANIFEST_MEDIA_TYPE,
            "config": config_descriptor,
            "layers": layer_descriptors,
        }
        manifest_descriptor = write_blob(
            layout, (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode()
        )
        manifest_descriptor["mediaType"] = OCI_MANIFEST_MEDIA_TYPE
        manifest_descriptor["annotations"] = {
            "org.opencontainers.image.ref.name": "snapshot",
        }
        (layout / "index.json").write_text(
            json.dumps({"schemaVersion": 2, "manifests": [manifest_descriptor]}, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        credentials = f"{args.username}:{args.password}"
        destination = f"docker://{args.image}"
        run([
            "skopeo", "copy", "--dest-creds", credentials,
            f"oci:{layout}:snapshot", destination,
        ])
        print(f"Published consolidated cache image {args.image} with {len(layer_descriptors)} cache layers.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    pull = subparsers.add_parser("pull", help="pull the consolidated GHCR image into local cache staging")
    pull.add_argument("--image", required=True)
    pull.add_argument("--root", required=True)
    pull.add_argument("--username", required=True)
    pull.add_argument("--password", required=True)
    pull.set_defaults(function=pull_cache)

    restore = subparsers.add_parser("restore", help="restore one cache at its workflow restore point")
    restore.add_argument("--root", required=True)
    restore.add_argument("--name", choices=CACHE_NAMES, required=True)
    restore.add_argument("--destination", required=True)
    restore.add_argument("--key")
    restore.add_argument("--allow-key-mismatch", action="store_true")
    restore.add_argument("--github-output")
    restore.set_defaults(function=restore_cache)

    update = subparsers.add_parser("update", help="merge a new cache directory into the local image snapshot")
    update.add_argument("--root", required=True)
    update.add_argument("--name", choices=CACHE_NAMES, required=True)
    update.add_argument("--source", required=True)
    update.add_argument("--key")
    update.add_argument("--optional", action="store_true")
    update.set_defaults(function=update_cache)

    publish = subparsers.add_parser("publish", help="publish the changed consolidated cache image to GHCR")
    publish.add_argument("--root", required=True)
    publish.add_argument("--image", required=True)
    publish.add_argument("--username", required=True)
    publish.add_argument("--password", required=True)
    publish.set_defaults(function=publish_cache)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        return args.function(args)
    except (OSError, ValueError, RuntimeError, KeyError, json.JSONDecodeError, tarfile.TarError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
