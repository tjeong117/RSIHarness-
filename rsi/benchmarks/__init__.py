"""Fetch only pinned files. Use upstream verifiers without importing their CLI stacks."""

import ast
import hashlib
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "runs" / "datasets"


def asset(path, url, digest):
    path.parent.mkdir(parents=True, exist_ok=True)
    src = path if path.exists() else path.with_suffix(".download")
    if not path.exists():
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "2",
                "--max-time",
                "1800",
                "-H",
                "Accept: application/vnd.github.raw+json",
                url,
                "-o",
                src,
            ],
            check=True,
        )
    with src.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"Unexpected content in {src}")
    if src != path:
        src.replace(path)
    return path


def functions(path, *names, **env):
    body = [
        n
        for n in ast.parse(path.read_bytes()).body
        if isinstance(n, ast.FunctionDef) and n.name in names
    ]
    if len(body) != len(names):
        raise ValueError(f"Missing verifier in {path}")
    exec(compile(ast.Module(body, []), str(path), "exec"), env)
    return env
