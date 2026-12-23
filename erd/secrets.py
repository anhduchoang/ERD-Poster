"""Secrets (optional API keys) live in the macOS Keychain, never in the data files.
An environment variable with the same name wins, for testing."""
from __future__ import annotations

import os
import shutil
import subprocess

SERVICE_PREFIX = "educational-research-digest:"
NAMES = ["OPENALEX_API_KEY", "GEMINI_API_KEY"]


def get(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    if not shutil.which("security"):
        return None
    r = subprocess.run(["security", "find-generic-password", "-a", os.environ.get("USER", "erd"),
                        "-s", SERVICE_PREFIX + name, "-w"], capture_output=True, text=True)
    return r.stdout.strip() or None if r.returncode == 0 else None


def put(name: str, value: str) -> None:
    subprocess.run(["security", "add-generic-password", "-U", "-a", os.environ.get("USER", "erd"),
                    "-s", SERVICE_PREFIX + name, "-w", value], check=True, capture_output=True)


def delete(name: str) -> None:
    subprocess.run(["security", "delete-generic-password", "-a", os.environ.get("USER", "erd"),
                    "-s", SERVICE_PREFIX + name], capture_output=True)
