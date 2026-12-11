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
CACHE_LAYER_ANNOTATION = "io.github.webkit-wiiu.cache.name"
CACHE_IMAGE_PREFIX = "opt/webkit-wiiu-cache"
CACHE_HISTORY_PREFIX = "Persistent WebKit Wii U cache layer: "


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

    # The job is already running inside the combined image. Its cache layers
    # are mounted at this path by the container runtime, so do not download
    # the same image a second time just to extract its cache directories.
    embedded_root = Path("/") / CACHE_IMAGE_PREFIX
    embedded_cache = embedded_root / "cache"
    embedded_metadata = embedded_root / "metadata"
    restored = 0

    for name in CACHE_NAMES:
        cache_source = embedded_cache / name
        metadata_source = embedded_metadata / f"{name}.json"
        if not cache_source.is_dir() or not metadata_source.is_file():
            continue
        destination = root / "cache" / name
        metadata_destination = root / "metadata" / f"{name}.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        metadata_destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(cache_source, destination, symlinks=True)
        shutil.copy2(metadata_source, metadata_destination)
        restored += 1

    print(f"Copied {restored} cache families from the pulled runnable image into workflow staging.")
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
            add_path_to_tar(archive, path, f"{CACHE_IMAGE_PREFIX}/{relative}")
        metadata_bytes = metadata_path.read_bytes()
        metadata_info = tarfile.TarInfo(f"{CACHE_IMAGE_PREFIX}/metadata/{name}.json")
        metadata_info.size = len(metadata_bytes)
        metadata_info.mode = 0o644
        normalize_tar_info(metadata_info)
        archive.addfile(metadata_info, io.BytesIO(metadata_bytes))
    raw = raw_stream.getvalue()
    compressed = gzip.compress(raw, compresslevel=6, mtime=0)
    return raw, compressed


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
        print("No cache layers changed; the combined GHCR image does not need republishing.")
        return 0

    with tempfile.TemporaryDirectory(prefix="webkit-cache-publish-") as temporary:
        layout = Path(temporary) / "oci"
        credentials = f"{args.username}:{args.password}"
        image = f"docker://{args.image}"
        if not copy_image_to_layout(image, layout, "image", credentials=credentials):
            raise RuntimeError("The combined GHCR toolchain/cache image is missing; refusing to publish cache-only data.")
        # The current workspace snapshot already contains every cache family
        # restored at job start plus updates collected during this run. Preserve
        # the current image's toolchain/config/BuildKit metadata and replace only
        # the cache-annotated OCI layers.
        append_cache_layers(layout, "image", root)
        publish_oci_layout(layout, "image", args.image, credentials)
        print(f"Published updated WebKit caches inside the runnable image {args.image}.")
    return 0


def assemble_image(args: argparse.Namespace) -> int:
    credentials = f"{args.username}:{args.password}"
    with tempfile.TemporaryDirectory(prefix="webkit-image-assemble-") as temporary:
        temporary_root = Path(temporary)
        base_layout = temporary_root / "base-oci"
        if not copy_image_to_layout(args.base_image, base_layout, "base"):
            raise RuntimeError("Could not load the freshly built toolchain image.")

        cache_root = temporary_root / "cache-data"
        cache_root.mkdir(parents=True, exist_ok=True)

        # Migrate the old cache-only snapshot first. Cache families already
        # present in a newer combined image take precedence when both exist.
        sources = []
        if args.legacy_cache_image:
            sources.append(("legacy-snapshot", args.legacy_cache_image))
        if args.previous_image:
            sources.append(("previous-combined-image", args.previous_image))

        for label, image_source in sources:
            source_layout = temporary_root / label
            if not copy_image_to_layout(
                image_source, source_layout, "image",
                credentials=credentials if image_source.startswith("docker://") else None,
                optional=True,
            ):
                continue
            count = extract_cache_layers(source_layout, cache_root)
            print(f"Recovered {count} cache families from {image_source}.")

        append_cache_layers(base_layout, "base", cache_root)
        publish_oci_layout(base_layout, "base", args.image, credentials)
        count = sum(
            1 for name in CACHE_NAMES
            if (cache_root / "cache" / name).is_dir()
            and (cache_root / "metadata" / f"{name}.json").is_file()
        )
        print(f"Published one runnable image with the toolchain and {count} persistent cache families: {args.image}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    pull = subparsers.add_parser("pull", help="pull the consolidated GHCR image into local cache staging")
    pull.add_argument("--root", required=True)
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
    assemble = subparsers.add_parser(
        "assemble",
        help="merge the toolchain image and existing cache layers into one runnable GHCR image",
    )
    assemble.add_argument("--base-image", required=True, help="fresh toolchain image source, such as docker-daemon:...")
    assemble.add_argument("--previous-image", help="previous combined image source, such as docker://...")
    assemble.add_argument("--legacy-cache-image", help="old cache-only image source to migrate once")
    assemble.add_argument("--image", required=True, help="destination GHCR image without docker://")
    assemble.add_argument("--username", required=True)
    assemble.add_argument("--password", required=True)
    assemble.set_defaults(function=assemble_image)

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
