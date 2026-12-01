"""Defense demo helper: corrupt one artifact of the latest backup, then undo it.

    docker compose run --rm --entrypoint python restore -m security.tamper          # flip one byte of dw.dump
    docker compose run --rm restore                                                 # refuses: CHECKSUM MISMATCH, exit 2
    docker compose run --rm --entrypoint python restore -m security.tamper --undo   # put the original back

The original bytes are kept next to the object as `<name>.orig` so the backup is never lost.
"""
from __future__ import annotations

import argparse
import sys

from . import restore, storage

ORIGINAL_SUFFIX = ".orig"


def _key(s3, name: str) -> str:
    manifest_key = restore.find_manifest_key(s3)
    return manifest_key.removesuffix("manifest.json") + name


def _read(s3, key: str) -> bytes:
    return s3.get_object(Bucket=storage.BUCKET, Key=key)["Body"].read()


def tamper(s3, name: str = "dw.dump") -> str:
    key = _key(s3, name)
    if key + ORIGINAL_SUFFIX in storage.list_keys(s3, key):  # already tampered: damage the saved original again
        body = _read(s3, key + ORIGINAL_SUFFIX)
    else:
        body = _read(s3, key)
        s3.put_object(Bucket=storage.BUCKET, Key=key + ORIGINAL_SUFFIX, Body=body)
    damaged = bytearray(body)
    damaged[len(damaged) // 2] ^= 0xFF
    s3.put_object(Bucket=storage.BUCKET, Key=key, Body=bytes(damaged))
    return key


def undo(s3, name: str = "dw.dump") -> str:
    key = _key(s3, name)
    if key + ORIGINAL_SUFFIX not in storage.list_keys(s3, key):
        raise FileNotFoundError(f"nothing to undo: {key + ORIGINAL_SUFFIX} does not exist")
    s3.put_object(Bucket=storage.BUCKET, Key=key, Body=_read(s3, key + ORIGINAL_SUFFIX))
    s3.delete_objects(Bucket=storage.BUCKET, Delete={"Objects": [{"Key": key + ORIGINAL_SUFFIX}]})
    return key


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Corrupt (or repair) one artifact of the latest backup, for the demo")
    parser.add_argument("--undo", action="store_true", help="put the original bytes back")
    parser.add_argument("--artifact", default="dw.dump", help="artifact name (default: dw.dump)")
    args = parser.parse_args(argv)
    s3 = storage.make_client()
    if args.undo:
        print(f"restored the original {undo(s3, args.artifact)}")
    else:
        print(f"flipped one byte of {tamper(s3, args.artifact)} (original kept as {ORIGINAL_SUFFIX}); now run: docker compose run --rm restore")
    return 0


if __name__ == "__main__":
    sys.exit(main())
