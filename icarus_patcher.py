#!/usr/bin/env python3
"""Safely apply or restore the Icarus NGX startup workaround."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime


PATCHER_DIR = Path(__file__).resolve().parent
BACKUP_DIR = PATCHER_DIR / "backups"

# Match the surrounding instructions as well as the branch, so a changed build
# fails closed instead of patching an unrelated occurrence at a stale offset.
PREFIX = bytes.fromhex("27 02 48 8B C8 E8 54 D2 FF FF 48 8B D8 48 85 C0")
ORIGINAL = bytes.fromhex("75 07")
PATCHED = bytes.fromhex("EB 00")
SUFFIX = bytes.fromhex("B8 12 00 D0 BA EB 29 48 89 1D 0E 25 27 02 EB 0C")
KNOWN_OFFSET = 0x42C6B82
GAME_EXE_RELATIVE_PATH = Path(
    "Icarus", "Binaries", "Win64", "Icarus-Win64-Shipping.exe"
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def locate(data: bytes, branch: bytes) -> list[int]:
    signature = PREFIX + branch + SUFFIX
    offsets: list[int] = []
    start = 0
    while True:
        found = data.find(signature, start)
        if found < 0:
            return offsets
        offsets.append(found + len(PREFIX))
        start = found + 1


def load_target(path: Path) -> bytes:
    if not path.is_file():
        raise RuntimeError(f"Game executable not found: {path}")
    return path.read_bytes()


def ensure_game_stopped(exe: Path) -> None:
    if os.name != "nt":
        return
    result = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {exe.name}", "/NH"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Could not check whether the game is running: {result.stderr.strip()}")
    if any(line.strip().casefold().startswith(exe.name.casefold()) for line in result.stdout.splitlines()):
        raise RuntimeError("Close Icarus before applying or restoring the executable patch.")


def atomic_replace(path: Path, data: bytes) -> None:
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False
        ) as temp:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
            temp_path = Path(temp.name)
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def status(exe: Path) -> None:
    data = load_target(exe)
    original_offsets = locate(data, ORIGINAL)
    patched_offsets = locate(data, PATCHED)
    if len(original_offsets) == 1 and not patched_offsets:
        print(f"Unpatched; verified target at 0x{original_offsets[0]:X}.")
    elif len(patched_offsets) == 1 and not original_offsets:
        print(f"Patched; verified target at 0x{patched_offsets[0]:X}.")
    else:
        raise RuntimeError(
            "Executable does not match the known original or patched signature "
            f"(original matches: {len(original_offsets)}, patched matches: {len(patched_offsets)})."
        )
    print(f"SHA-256: {sha256(data)}")


def apply(exe: Path) -> None:
    ensure_game_stopped(exe)
    data = load_target(exe)
    original_offsets = locate(data, ORIGINAL)
    if len(original_offsets) != 1 or locate(data, PATCHED):
        raise RuntimeError(
            "Expected exactly one unpatched signature and no patched signature; "
            "the executable may have changed. No files were modified."
        )

    offset = original_offsets[0]
    if offset != KNOWN_OFFSET:
        raise RuntimeError(
            f"Signature moved to 0x{offset:X} (known build offset: 0x{KNOWN_OFFSET:X}); "
            "refusing to patch without reviewing the new build."
        )

    digest = sha256(data)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = BACKUP_DIR / f"{exe.name}.original-{timestamp}-{digest[:12]}.exe"
    shutil.copy2(exe, backup)
    if backup.stat().st_size != len(data) or sha256(backup.read_bytes()) != digest:
        backup.unlink(missing_ok=True)
        raise RuntimeError("Backup verification failed; the game executable was not changed.")

    patched_data = data[:offset] + PATCHED + data[offset + len(ORIGINAL) :]
    atomic_replace(exe, patched_data)
    verified = load_target(exe)
    if (
        len(locate(verified, PATCHED)) != 1
        or locate(verified, ORIGINAL)
        or sha256(verified) != sha256(patched_data)
    ):
        raise RuntimeError(
            "Post-write verification failed. The verified original is preserved at "
            f"{backup}; restore it before launching."
        )

    print(f"Patch applied at 0x{offset:X}: {ORIGINAL.hex(' ')} -> {PATCHED.hex(' ')}")
    print(f"Verified backup: {backup}")
    print(f"Patched SHA-256: {sha256(verified)}")


def restore(exe: Path, backup: Path | None) -> None:
    ensure_game_stopped(exe)
    data = load_target(exe)
    if len(locate(data, PATCHED)) != 1 or locate(data, ORIGINAL):
        raise RuntimeError("The executable is not in the expected patched state; no files were modified.")

    if backup is None:
        if not BACKUP_DIR.is_dir():
            raise RuntimeError(f"No backup directory found: {BACKUP_DIR}")
        candidates = sorted(
            BACKUP_DIR.glob(f"{exe.name}.original-*.exe"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        if not candidates:
            raise RuntimeError(f"No patcher backup found in {BACKUP_DIR}")
        backup = candidates[0]

    original = backup.read_bytes()
    if len(locate(original, ORIGINAL)) != 1 or locate(original, PATCHED):
        raise RuntimeError(f"Backup does not match the expected original signature: {backup}")
    current_offset = locate(data, PATCHED)[0]
    expected_original = data[:current_offset] + ORIGINAL + data[current_offset + len(PATCHED) :]
    if sha256(expected_original) != sha256(original):
        raise RuntimeError(
            "Backup is not the exact original for this patched executable; no files were modified."
        )
    atomic_replace(exe, original)
    restored = load_target(exe)
    if sha256(restored) != sha256(original):
        raise RuntimeError(f"Restore verification failed; source backup remains at {backup}")
    print(f"Restored from: {backup}")
    print(f"Restored SHA-256: {sha256(restored)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("status", "apply", "restore"), help="inspect, apply, or restore the patch"
    )
    parser.add_argument(
        "--game-dir",
        type=Path,
        required=True,
        help="main Icarus installation folder opened from Steam's Installed Files page",
    )
    parser.add_argument("--backup", type=Path, help="specific original backup to use with restore")
    args = parser.parse_args()
    exe = args.game_dir / GAME_EXE_RELATIVE_PATH

    try:
        if args.action == "status":
            status(exe)
        elif args.action == "apply":
            apply(exe)
        else:
            restore(exe, args.backup)
    except (OSError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
