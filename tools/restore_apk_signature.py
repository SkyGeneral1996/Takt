"""Reconstruct a locally signed APK from public patch bytes, never a private key.

Both input and output are pinned by SHA-256. The patch only contains APK bytes
(public signatures, ZIP metadata) and references into the exact CI artifact.
"""
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path


def restore(source: Path, patch_path: Path, output: Path):
    original = source.read_bytes()
    patch = json.loads(gzip.decompress(base64.b64decode(patch_path.read_bytes(), validate=True)))
    if patch.get("format") != 1 or hashlib.sha256(original).hexdigest() != patch["source_sha256"]:
        raise ValueError("Signature patch does not match the CI APK")
    chunks = []
    for operation in patch["operations"]:
        if "copy" in operation:
            offset, length = operation["copy"]
            if not (0 <= offset <= offset + length <= len(original)):
                raise ValueError("Invalid APK copy range")
            chunks.append(original[offset:offset + length])
        else:
            chunks.append(base64.b64decode(operation["data"], validate=True))
    result = b"".join(chunks)
    if len(result) != patch["target_size"] or hashlib.sha256(result).hexdigest() != patch["target_sha256"]:
        raise ValueError("Reconstructed APK hash mismatch")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(result)
    print("Restored APK:", output, patch["target_sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("patch", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    restore(args.source, args.patch, args.output)
