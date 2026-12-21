"""Supply the pinned sandboxed V8 pair to the upstream native package builder."""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from urllib.request import urlopen


def main(target: str, *args: str) -> int:
    root = Path(os.environ["CODEX_REPO_ROOT"])
    lock = tomllib.loads((root / "codex-rs/Cargo.lock").read_text())
    (version,) = (p["version"] for p in lock["package"] if p["name"] == "v8")
    manifest = root / "third_party/v8" / f"rusty_v8_{version.replace('.', '_')}.sha256"
    checksums = {name: digest for digest, name in (line.split() for line in manifest.read_text().splitlines())}
    release = f"https://github.com/openai/codex/releases/download/rusty-v8-v{version}"
    profile = f"ptrcomp_sandbox_release_{target}"
    archive = f"librusty_v8_{profile}.a.gz"
    binding = f"src_binding_{profile}.rs"

    with tempfile.TemporaryDirectory(prefix="codex-v8-") as tmp:
        directory = Path(tmp)
        for name in (archive, binding):
            expected = checksums[name]
            path = directory / name
            # Avoid cached GitHub redirects with expired signatures.
            url = f"{release}/{name}?cache_bust={time.time_ns()}"
            with urlopen(url, timeout=120) as response, path.open("wb") as out:
                shutil.copyfileobj(response, out)
            with path.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                    raise SystemExit(f"V8 checksum mismatch for {name}")

        return subprocess.call(
            [sys.executable, root / "scripts/build_codex_package.py", "--target", target, *args],
            env={
                **os.environ,
                "RUSTY_V8_ARCHIVE": str(directory / archive),
                "RUSTY_V8_ARCHIVE_SHA256": checksums[archive],
                "RUSTY_V8_SRC_BINDING_PATH": str(directory / binding),
            },
        )


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
