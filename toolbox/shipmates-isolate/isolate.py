#!/usr/bin/env python3
"""Provision and tear down isolated SUT runtimes per worktree/chunk.

Prevents parallel agents from colliding on shared iOS Simulators, Android
emulators, TCP ports, or mutable app data directories.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

CHUNK_RE = re.compile(r"^[A-Za-z0-9._-]+$")
DRIVERS = ("ios-sim", "android", "web", "cli-http")


def validate_chunk_id(chunk: str) -> str:
    if not chunk or not CHUNK_RE.match(chunk) or ".." in chunk:
        raise ValueError(f"Invalid chunk id {chunk!r}; must match ^[A-Za-z0-9._-]+$ without '..'")
    return chunk


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def _select_ios_base_udid(base_device: str | None) -> tuple[str, str]:
    proc = _run(["xcrun", "simctl", "list", "devices", "available", "-j"])
    data = json.loads(proc.stdout)
    devices_by_runtime: dict[str, list[dict[str, Any]]] = data.get("devices", {})

    candidates: list[tuple[str, str, str]] = []
    for runtime, devs in devices_by_runtime.items():
        if "iOS" not in runtime:
            continue
        for dev in devs:
            if not dev.get("isAvailable", False):
                continue
            name = dev.get("name", "")
            udid = dev.get("udid", "")
            if base_device:
                if name.lower() == base_device.lower() or udid.lower() == base_device.lower():
                    return udid, name
            elif "iPhone" in name:
                candidates.append((runtime, name, udid))

    if base_device:
        raise RuntimeError(f"No available iOS Simulator matching {base_device!r}")
    if not candidates:
        raise RuntimeError("No available iPhone iOS Simulator found")
    # Prefer newest runtime (lexicographically highest runtime identifier)
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, name, udid = candidates[0]
    return udid, name


def provision_ios_sim(chunk: str, base_device: str | None, data_dir: Path, evidence_dir: Path) -> dict[str, Any]:
    base_udid, base_name = _select_ios_base_udid(base_device)
    sim_name = f"shipmates-{chunk}"
    clone_proc = _run(["xcrun", "simctl", "clone", base_udid, sim_name])
    sim_udid = clone_proc.stdout.strip()
    if not sim_udid:
        raise RuntimeError(f"simctl clone returned empty UDID for {base_udid}")
    try:
        _run(["xcrun", "simctl", "boot", sim_udid], check=False)
        _run(["xcrun", "simctl", "bootstatus", sim_udid, "-b"])
    except Exception:
        _run(["xcrun", "simctl", "shutdown", sim_udid], check=False)
        _run(["xcrun", "simctl", "delete", sim_udid], check=False)
        raise

    return {
        "chunk": chunk,
        "driver": "ios-sim",
        "base_udid": base_udid,
        "base_name": base_name,
        "sim_udid": sim_udid,
        "sim_name": sim_name,
        "env": {
            "SHIPMATES_SIM_UDID": sim_udid,
            "SHIPMATES_SIM_NAME": sim_name,
            "SHIPMATES_DATA_DIR": str(data_dir),
            "SHIPMATES_EVIDENCE_DIR": str(evidence_dir),
        },
    }


def provision_android(chunk: str, data_dir: Path, evidence_dir: Path) -> dict[str, Any]:
    port = find_free_port()
    return {
        "chunk": chunk,
        "driver": "android",
        "port": port,
        "env": {
            "SHIPMATES_ANDROID_PORT": str(port),
            "SHIPMATES_ANDROID_SERIAL": f"emulator-{port}",
            "SHIPMATES_DATA_DIR": str(data_dir),
            "SHIPMATES_EVIDENCE_DIR": str(evidence_dir),
        },
    }


def provision_port_runtime(chunk: str, driver: str, data_dir: Path, evidence_dir: Path) -> dict[str, Any]:
    port = find_free_port()
    return {
        "chunk": chunk,
        "driver": driver,
        "port": port,
        "env": {
            "SHIPMATES_PORT": str(port),
            "SHIPMATES_DATA_DIR": str(data_dir),
            "SHIPMATES_EVIDENCE_DIR": str(evidence_dir),
        },
    }


def provision(chunk: str, driver: str, state_dir: Path, base_device: str | None) -> dict[str, Any]:
    validate_chunk_id(chunk)
    if driver not in DRIVERS:
        raise ValueError(f"Unsupported driver {driver!r}; choose from {DRIVERS}")

    manifest_path = state_dir / f"{chunk}.json"
    if manifest_path.exists():
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    chunk_root = state_dir / chunk
    data_dir = chunk_root / "data"
    evidence_dir = chunk_root / "evidence"
    data_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    if driver == "ios-sim":
        manifest = provision_ios_sim(chunk, base_device, data_dir, evidence_dir)
    elif driver == "android":
        manifest = provision_android(chunk, data_dir, evidence_dir)
    else:
        manifest = provision_port_runtime(chunk, driver, data_dir, evidence_dir)

    state_dir.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def teardown(chunk: str, state_dir: Path, keep_evidence: bool = False) -> dict[str, Any]:
    validate_chunk_id(chunk)
    manifest_path = state_dir / f"{chunk}.json"
    if not manifest_path.exists():
        return {"chunk": chunk, "status": "already_clean"}

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    driver = manifest.get("driver")
    if driver == "ios-sim" and manifest.get("sim_udid"):
        sim_udid = manifest["sim_udid"]
        _run(["xcrun", "simctl", "shutdown", sim_udid], check=False)
        _run(["xcrun", "simctl", "delete", sim_udid], check=False)

    chunk_root = state_dir / chunk
    if keep_evidence:
        data_dir = chunk_root / "data"
        if data_dir.exists():
            shutil.rmtree(data_dir, ignore_errors=True)
    elif chunk_root.exists():
        shutil.rmtree(chunk_root, ignore_errors=True)

    manifest_path.unlink(missing_ok=True)
    return {"chunk": chunk, "driver": driver, "status": "torn_down"}


def list_manifests(state_dir: Path) -> list[dict[str, Any]]:
    if not state_dir.exists():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(state_dir.glob("*.json")):
        items.append(json.loads(path.read_text(encoding="utf-8")))
    return items


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage isolated SUT runtimes per Shipmates chunk.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prov = sub.add_parser("provision", help="Provision an isolated runtime for a chunk")
    p_prov.add_argument("--chunk", required=True, help="Chunk/worktree identifier")
    p_prov.add_argument("--driver", required=True, choices=DRIVERS, help="SUT driver type")
    p_prov.add_argument("--base-device", default=None, help="iOS Simulator device name or UDID to clone")
    p_prov.add_argument("--state-dir", default=".shipmates/isolate", help="Manifest/state directory")

    p_td = sub.add_parser("teardown", help="Tear down an isolated runtime for a chunk")
    p_td.add_argument("--chunk", required=True, help="Chunk/worktree identifier")
    p_td.add_argument("--state-dir", default=".shipmates/isolate", help="Manifest/state directory")
    p_td.add_argument("--keep-evidence", action="store_true", help="Retain evidence directory after cleanup")

    p_ls = sub.add_parser("list", help="List active isolated runtimes")
    p_ls.add_argument("--state-dir", default=".shipmates/isolate", help="Manifest/state directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    state_dir = Path(args.state_dir)

    try:
        if args.cmd == "provision":
            result: Any = provision(args.chunk, args.driver, state_dir, args.base_device)
        elif args.cmd == "teardown":
            result = teardown(args.chunk, state_dir, keep_evidence=args.keep_evidence)
        else:
            result = list_manifests(state_dir)
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 3

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
