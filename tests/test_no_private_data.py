"""Guard: this is a public repository, so nothing personal may be committed.

The forbidden patterns are assembled from pieces so this file does not match
itself.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN = {
    "email address": re.compile(
        r"[\w.+-]+@(?!users\.noreply\.github\.com)[\w-]+\.(com|net|org|io|ie|co\.uk|uk|de|fr|me|dev|app|info)\b",
        re.I,
    ),
    "private LAN address": re.compile(
        r"\b(192" + r"\.168|10\.\d+\.\d+|172\.(1[6-9]|2\d|3[01]))\.\d+\.\d+\b"
    ),
    "access token": re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{20,}\.)"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "owner details": re.compile(
        "|".join(
            [
                "cia" + "ran",
                "sla" + "ve_i",
                "tem" + "pest",
                "minas" + "_tirith",
                "Moore" + " Avenue",
                "mich" + "elle",
                "kiki" + "joli",
                "bource" + "corp",
                r"\bci" + r"an\b",
            ]
        ),
        re.I,
    ),
    "home assistant url with token": re.compile(r"/private_[A-Za-z0-9_-]{8,}"),
}

TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".txt",
    ".svg",
    ".js",
    ".html",
    ".sh",
    "",
}


def _tracked_files() -> list[Path]:
    """Return git-tracked and untracked-but-not-ignored text files."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return [
        ROOT / name
        for name in out
        if (ROOT / name).is_file() and (ROOT / name).suffix in TEXT_SUFFIXES
    ]


def test_there_are_files_to_scan() -> None:
    assert len(_tracked_files()) > 10


def test_no_private_data_in_the_repository() -> None:
    problems = []
    for path in _tracked_files():
        text = path.read_text(errors="ignore")
        for label, pattern in FORBIDDEN.items():
            if match := pattern.search(text):
                problems.append(f"{path.relative_to(ROOT)}: {label}: {match.group(0)!r}")
    assert not problems, "\n".join(problems)


def test_the_guard_actually_catches_things() -> None:
    """If the patterns stop matching, the guard above would pass vacuously."""
    samples = {
        "email address": "someone" + "@example.com",
        "private LAN address": "192" + ".168.0.10",
        "access token": "ghp" + "_" + "a" * 30,
        "private key": "-----BEGIN " + "RSA PRIVATE KEY-----",
        "owner details": "Cia" + "ran",
        "home assistant url with token": "/private" + "_abcdefgh12345",
    }
    assert set(samples) == set(FORBIDDEN)
    for label, text in samples.items():
        assert FORBIDDEN[label].search(text), label
    assert not FORBIDDEN["email address"].search("icon@2x.png")
    assert not FORBIDDEN["email address"].search("1234+user@users.noreply.github.com")
