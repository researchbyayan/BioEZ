"""Build, verify, upload, and manifest BioEZ's public Hugging Face assets.

Subcommands:
  dictation <target> [--upload] [--repo OWNER/NAME] [--meta-out PATH]
  primer3   <target> [--upload] [--repo OWNER/NAME] [--meta-out PATH]
  models    [--upload] [--repo OWNER/NAME]
  manifest  [--input-dir DIR] [--repo OWNER/NAME] [--revision SHA] [--from-hf] [--out PATH]

Reads HF_ASSETS_REPO (or --repo) and HF_TOKEN (when uploading or querying private auth) from
the environment. The token is never printed.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "build" / "hf-assets-work"
META_DIR = ROOT / "build" / "hf-assets"
MODELS_DIR = ROOT / "frontend" / "src" / "diagrams" / "models"
DEFAULT_MANIFEST = ROOT / "shared" / "hf-assets-manifest.json"

TARGETS = {
    "mac-arm64": "darwin",
    "mac-x64": "darwin",
    "windows-x64": "win32",
    "linux-x64": "linux",
}
TARGET_ORDER = ("mac-arm64", "mac-x64", "windows-x64", "linux-x64")

WHISPER_REPO = "https://github.com/ggml-org/whisper.cpp"
WHISPER_TAG = "v1.9.6"
WHISPER_COMMIT = "96ec4d9823e9d0211944172da35f9f29134af990"
WHISPER_MODEL = "ggml-tiny.en-q5_1.bin"
WHISPER_MODEL_URL = (
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/"
    f"5359861c739e955e79d9a303bcbc70fb988958b1/{WHISPER_MODEL}"
)
WHISPER_MODEL_SHA256 = "c77c5766f1cef09b6b7d47f21b546cbddd4157886b3b5d6d4f709e91e66c7c2b"

PRIMER3_REPO = "https://github.com/primer3-org/primer3"
PRIMER3_TAG = "v2.6.1"
PRIMER3_SOURCE_REMOTE = f"sources/primer3-{PRIMER3_TAG}.tar.gz"

LICENSE_UPLOADS = (
    "licenses/3d-slicer-license.txt",
    "licenses/whisper.cpp-LICENSE.txt",
    "licenses/openai-whisper-LICENSE.txt",
    "licenses/primer3-LICENSE.txt",
)

REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
REV_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

ATTEMPTS = 8
# 409/412: another build job committed to the repo first. The rest are temporary server trouble.
RETRY_STATUS = {408, 409, 412, 429, 500, 502, 503, 504}


class UploadError(Exception):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(*command, **options):
    return subprocess.run([str(part) for part in command], check=True, **options)


def validate_repo(repo: str) -> str:
    value = (repo or "").strip()
    if not REPO_RE.fullmatch(value):
        raise SystemExit(
            "HF_ASSETS_REPO must be a Hugging Face model repo written as owner/name."
        )
    owner, name = value.split("/", 1)
    if owner in (".", "..") or name in (".", ".."):
        raise SystemExit(
            "HF_ASSETS_REPO must be a Hugging Face model repo written as owner/name."
        )
    return value


def resolve_repo(cli_repo: str | None, *, required: bool) -> str:
    raw = (cli_repo if cli_repo is not None else os.environ.get("HF_ASSETS_REPO", "")).strip()
    if not raw:
        if required:
            raise SystemExit(
                "HF_ASSETS_REPO is not set (pass --repo or set HF_ASSETS_REPO=owner/name)."
            )
        return ""
    return validate_repo(raw)


def hf_api(require_token: bool = True):
    token = os.environ.get("HF_TOKEN", "").strip()
    if require_token and not token:
        raise UploadError("HF_TOKEN is not set. It needs write access to the model repo.")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    try:
        from huggingface_hub import HfApi
    except ImportError:
        raise UploadError("Install huggingface_hub==0.36.0 first.") from None
    return HfApi(token=token or None)


def status_of(error: Exception):
    return getattr(getattr(error, "response", None), "status_code", None)


def is_retryable_error(error: Exception) -> tuple[bool, int | None, str]:
    status = status_of(error)
    network = status is None and (
        isinstance(error, (OSError, RuntimeError))
        or type(error).__module__.split(".")[0] in {"httpx", "httpcore", "requests", "urllib3"}
    )
    reason = f"{type(error).__name__}, status {status}"
    return (network or status in RETRY_STATUS), status, reason


def ensure_public_repo(api, repo: str):
    from huggingface_hub.errors import RepositoryNotFoundError

    try:
        info = api.repo_info(repo, repo_type="model")
    except RepositoryNotFoundError:
        raise UploadError(
            f"The Hugging Face model repo {repo} was not found, or HF_TOKEN cannot see it. "
            "Create it as a public model repo and give the token write access to it."
        ) from None
    if info.private or getattr(info, "gated", False):
        raise UploadError(
            f"The model repo {repo} must be public and not gated: BioEZ downloads without a token."
        )
    return info


def remote_matches(api, repo: str, remote: str, local_size: int, local_sha256: str, *, strict_conflict: bool) -> bool:
    found = api.get_paths_info(repo, [remote], repo_type="model")
    if not found:
        return False
    entry = found[0]
    stored_lfs = getattr(entry, "lfs", None)
    if entry.size == local_size and (not stored_lfs or stored_lfs.sha256 == local_sha256):
        return True
    if strict_conflict:
        raise UploadError(f"{remote} already exists in {repo} with different contents.")
    return False


def upload_file_with_retry(
    api,
    repo: str,
    local_path: Path,
    remote: str,
    commit_message: str,
    *,
    strict_conflict: bool = True,
) -> None:
    size = local_path.stat().st_size
    digest = sha256_file(local_path)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            ensure_public_repo(api, repo)
            if remote_matches(api, repo, remote, size, digest, strict_conflict=strict_conflict):
                print(f"{remote} is already up to date in {repo}.")
                return
            api.upload_file(
                path_or_fileobj=str(local_path),
                path_in_repo=remote,
                repo_id=repo,
                repo_type="model",
                commit_message=commit_message,
            )
            print(f"Uploaded {remote} to {repo} ({size} bytes).")
            return
        except UploadError:
            raise
        except Exception as error:
            retryable, status, reason = is_retryable_error(error)
            if status in {401, 403}:
                raise UploadError(
                    f"Hugging Face refused HF_TOKEN ({status}). It needs write access to {repo}."
                ) from None
            if not retryable or attempt == ATTEMPTS:
                raise UploadError(f"Upload of {remote} failed after {attempt} attempt(s): {reason}.") from None
            delay = min(60, 2**attempt) + random.uniform(0, 5)
            print(f"Attempt {attempt} for {remote} failed ({reason}); retrying in {delay:.0f} s.")
            time.sleep(delay)


def commit_files_with_retry(
    api,
    repo: str,
    file_pairs: list[tuple[Path, str]],
    commit_message: str,
) -> None:
    from huggingface_hub import CommitOperationAdd

    prepared = [(local, remote, local.stat().st_size, sha256_file(local)) for local, remote in file_pairs]
    for attempt in range(1, ATTEMPTS + 1):
        try:
            ensure_public_repo(api, repo)
            remote_paths = [remote for _, remote, _, _ in prepared]
            existing = {
                item.path: item
                for item in api.get_paths_info(repo, remote_paths, repo_type="model")
            }
            operations = []
            for local, remote, size, digest in prepared:
                entry = existing.get(remote)
                if entry is not None:
                    stored_lfs = getattr(entry, "lfs", None)
                    if entry.size == size and (not stored_lfs or stored_lfs.sha256 == digest):
                        continue
                operations.append(CommitOperationAdd(path_in_repo=remote, path_or_fileobj=str(local)))
            if not operations:
                print(f"All {len(prepared)} files are already up to date in {repo}.")
                return
            api.create_commit(
                repo_id=repo,
                repo_type="model",
                operations=operations,
                commit_message=commit_message,
            )
            print(f"Committed {len(operations)} file(s) to {repo}.")
            return
        except UploadError:
            raise
        except Exception as error:
            retryable, status, reason = is_retryable_error(error)
            if status in {401, 403}:
                raise UploadError(
                    f"Hugging Face refused HF_TOKEN ({status}). It needs write access to {repo}."
                ) from None
            if not retryable or attempt == ATTEMPTS:
                raise UploadError(f"Commit failed after {attempt} attempt(s): {reason}.") from None
            delay = min(60, 2**attempt) + random.uniform(0, 5)
            print(f"Attempt {attempt} failed ({reason}); retrying in {delay:.0f} s.")
            time.sleep(delay)


def public_size(url: str) -> int | None:
    """Verify public unauthenticated reachability and byte size with a single-byte range GET."""
    request = urllib.request.Request(
        url,
        headers={"Range": "bytes=0-0", "User-Agent": "bioez-hf-asset-check"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        if response.status == 206:
            total = response.headers.get("Content-Range", "").rpartition("/")[2]
        else:
            total = response.headers.get("Content-Length", "")
        return int(total) if total.isdigit() else None


def check_public(repo: str, remote: str, expected_size: int) -> None:
    url = f"https://huggingface.co/{repo}/resolve/main/{remote}"
    problem = ""
    for attempt in range(1, 7):
        try:
            size = public_size(url)
            if size == expected_size:
                print(f"Public download verified without a token: {url} ({size} bytes).")
                return
            problem = f"reported {size} bytes, expected {expected_size}"
        except urllib.error.HTTPError as error:
            problem = f"status {error.code}"
        except OSError as error:
            problem = type(error).__name__
        if attempt < 6:
            time.sleep(5 * attempt)
    raise UploadError(f"Public download check failed for {url}: {problem}.")


def pack_tar_gz(folder: Path, out_path: Path) -> tuple[str, int, int]:
    """Create a deterministic tar.gz from files in folder and return (sha256, size, unpacked)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in folder.iterdir() if path.is_file())
    unpacked = sum(path.stat().st_size for path in files)
    with out_path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w") as tar:
                for file_path in files:
                    info = tar.gettarinfo(str(file_path), arcname=file_path.name)
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    info.mtime = 0
                    with file_path.open("rb") as handle:
                        tar.addfile(info, handle)
    return sha256_file(out_path), out_path.stat().st_size, unpacked


def inspect_macos_binary(binary: Path, target: str) -> None:
    wanted = "arm64" if target == "mac-arm64" else "x86_64"
    archs = run("lipo", "-archs", binary, capture_output=True, text=True).stdout.split()
    if archs != [wanted]:
        raise SystemExit(f"{binary.name} is built for {archs}, expected {wanted}.")
    if target == "mac-arm64":
        run("codesign", "--verify", binary)
    libraries = run("otool", "-L", binary, capture_output=True, text=True).stdout.splitlines()[1:]
    foreign = [
        line.strip()
        for line in libraries
        if line.strip() and not line.strip().startswith(("/usr/lib/", "/System/"))
    ]
    if foreign:
        raise SystemExit(f"{binary.name} links non-system libraries: {foreign}")


def can_execute_target(target: str) -> bool:
    if target == "mac-arm64" and platform.machine() != "arm64":
        return False
    return True


def write_meta(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote metadata: {path}")


# ---------------------------------------------------------------------------
# Subcommand: dictation
# ---------------------------------------------------------------------------


def whisper_cmake_flags(target: str) -> list[str]:
    """Portable static whisper-cli build flags matching BioEZ supported platforms."""
    # macOS 14 requires a 2017 Mac or newer (all have AVX2). Windows and Linux machines may not.
    avx2 = "ON" if target == "mac-x64" else "OFF"
    result = [
        "-DCMAKE_BUILD_TYPE=Release",
        "-DBUILD_SHARED_LIBS=OFF",
        "-DWHISPER_BUILD_TESTS=OFF",
        "-DGGML_NATIVE=OFF",
        "-DGGML_OPENMP=OFF",
        "-DGGML_METAL=OFF",
        "-DGGML_BLAS=OFF",
    ]
    if target != "mac-arm64":
        result += [
            "-DGGML_SSE42=ON",
            *(f"-DGGML_{name}={avx2}" for name in ("AVX", "AVX2", "FMA", "F16C", "BMI2")),
        ]
    if target.startswith("mac"):
        arch = "arm64" if target == "mac-arm64" else "x86_64"
        result += [f"-DCMAKE_OSX_ARCHITECTURES={arch}", "-DCMAKE_OSX_DEPLOYMENT_TARGET=14.0"]
    elif target == "windows-x64":
        result += [
            "-DCMAKE_POLICY_DEFAULT_CMP0091=NEW",
            "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded",
        ]
    else:
        result += ["-DCMAKE_EXE_LINKER_FLAGS=-static-libstdc++ -static-libgcc"]
    return result


def fetch_whisper_source() -> Path:
    source = WORK / "whisper.cpp"
    if not source.exists():
        run("git", "clone", "--quiet", "--depth", "1", "--branch", WHISPER_TAG, WHISPER_REPO, source)
    commit = run("git", "-C", source, "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()
    if commit != WHISPER_COMMIT:
        raise SystemExit(f"whisper.cpp {WHISPER_TAG} is {commit}, expected {WHISPER_COMMIT}.")
    return source


def fetch_whisper_model() -> Path:
    model = WORK / WHISPER_MODEL
    if not model.exists():
        with urllib.request.urlopen(WHISPER_MODEL_URL, timeout=180) as response, model.open("wb") as handle:
            shutil.copyfileobj(response, handle)
    if sha256_file(model) != WHISPER_MODEL_SHA256:
        model.unlink(missing_ok=True)
        raise SystemExit("The whisper speech model does not match the pinned SHA-256.")
    return model


def build_whisper_cli(source: Path, target: str) -> Path:
    folder = WORK / f"whisper-cmake-{target}"
    run("cmake", "-S", source, "-B", folder, *whisper_cmake_flags(target))
    run(
        "cmake",
        "--build",
        folder,
        "--config",
        "Release",
        "--target",
        "whisper-cli",
        "--parallel",
        os.cpu_count() or 2,
    )
    name = "whisper-cli.exe" if target == "windows-x64" else "whisper-cli"
    found = [path for path in (folder / "bin").rglob(name) if path.is_file()]
    if len(found) != 1:
        raise SystemExit(f"Expected one {name}, found {len(found)}.")
    return found[0]


def test_whisper_cli(folder: Path, binary_name: str, sample: Path, target: str) -> None:
    if target.startswith("mac"):
        inspect_macos_binary(folder / binary_name, target)
    if not can_execute_target(target):
        print(
            "::warning::Built and inspected mac-arm64 whisper-cli, "
            "but this host cannot execute arm64 binaries."
        )
        return
    started = time.time()
    result = subprocess.run(
        [str(folder / binary_name), "-m", WHISPER_MODEL, "-f", "-", "-of", "text", "-nt", "-np", "-l", "en"],
        cwd=folder,
        input=sample.read_bytes(),
        capture_output=True,
        timeout=120,
    )
    text = " ".join(result.stdout.decode("utf-8", errors="replace").split())
    if result.returncode or "what you can do for your country" not in text.lower():
        stderr_tail = result.stderr.decode("utf-8", errors="replace")[-800:]
        raise SystemExit(f"Dictation self-test failed (exit {result.returncode}): {text!r}\n{stderr_tail}")
    print(f"Dictation self-test passed in {time.time() - started:.1f} s: {text}")


def cmd_dictation(args: argparse.Namespace) -> None:
    target = args.target
    if TARGETS.get(target) != sys.platform:
        raise SystemExit(f"Target {target} requires platform {TARGETS.get(target)}, current is {sys.platform}.")
    repo = resolve_repo(args.repo, required=args.upload)
    WORK.mkdir(parents=True, exist_ok=True)
    source = fetch_whisper_source()
    model = fetch_whisper_model()
    binary = build_whisper_cli(source, target)

    stage = WORK / f"dictation-files-{target}"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    shutil.copy2(binary, stage / binary.name)
    if target != "windows-x64":
        (stage / binary.name).chmod(0o755)
    shutil.copy2(model, stage / WHISPER_MODEL)
    for license_name in ("whisper.cpp-LICENSE.txt", "openai-whisper-LICENSE.txt"):
        shutil.copy2(ROOT / "licenses" / license_name, stage / license_name)

    test_whisper_cli(stage, binary.name, source / "samples" / "jfk.wav", target)

    archive_path = WORK / f"dictation-{target}.tar.gz"
    digest, size, unpacked = pack_tar_gz(stage, archive_path)
    remote = f"dictation/{target}/{digest}.tar.gz"
    entry = {
        "path": remote,
        "size": size,
        "unpacked": unpacked,
        "sha256": digest,
    }

    if args.upload:
        try:
            api = hf_api(require_token=True)
            upload_file_with_retry(
                api,
                repo,
                archive_path,
                remote,
                f"Add BioEZ dictation {target} {digest[:12]}",
                strict_conflict=True,
            )
            check_public(repo, remote, size)
        except UploadError as error:
            raise SystemExit(f"Dictation upload error: {error}") from None

    meta_out = Path(args.meta_out) if args.meta_out else META_DIR / f"dictation-{target}.json"
    write_meta(meta_out, {"kind": "dictation", "target": target, "entry": entry})


# ---------------------------------------------------------------------------
# Subcommand: primer3
# ---------------------------------------------------------------------------


def fetch_primer3_source() -> tuple[Path, Path]:
    """Clone primer3 tag v2.6.1, verify tag, and build deterministic source tarball."""
    source = WORK / "primer3"
    if not source.exists():
        run("git", "clone", "--quiet", "--depth", "1", "--branch", PRIMER3_TAG, PRIMER3_REPO, source)
    described = run(
        "git", "-C", source, "describe", "--tags", "--exact-match", capture_output=True, text=True
    ).stdout.strip()
    if described != PRIMER3_TAG:
        raise SystemExit(f"primer3 checkout tag is {described!r}, expected {PRIMER3_TAG!r}.")
    commit = run("git", "-C", source, "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()
    expected_commit = os.environ.get("PRIMER3_EXPECTED_COMMIT", "").strip()
    if expected_commit and commit != expected_commit:
        raise SystemExit(f"primer3 {PRIMER3_TAG} commit is {commit}, expected {expected_commit}.")
    print(f"Verified primer3 {PRIMER3_TAG} at commit {commit}.")

    tar_bytes = run(
        "git",
        "-C",
        source,
        "archive",
        "--format=tar",
        f"--prefix=primer3-{PRIMER3_TAG.lstrip('v')}/",
        "HEAD",
        capture_output=True,
    ).stdout
    source_tarball = WORK / f"primer3-{PRIMER3_TAG}.tar.gz"
    with source_tarball.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            gz.write(tar_bytes)
    return source, source_tarball


def primer3_src_dir(repo_dir: Path) -> Path:
    for candidate in (repo_dir / "src", repo_dir / "src" / "libprimer3"):
        if (candidate / "oligotm_main.c").is_file() and (candidate / "thal_main.c").is_file():
            return candidate
    raise SystemExit(f"Could not locate primer3 C sources inside {repo_dir}.")


def build_primer3_binaries(source: Path, target: str) -> tuple[Path, Path]:
    src = primer3_src_dir(source)
    out_dir = WORK / f"primer3-bin-{target}"
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True)

    suffix = ".exe" if target == "windows-x64" else ""
    oligotm_out = out_dir / f"oligotm{suffix}"
    ntthal_out = out_dir / f"ntthal{suffix}"

    includes = [f"-I{src}"]
    if (src / "klib").is_dir():
        includes.append(f"-I{src / 'klib'}")

    if target.startswith("mac"):
        arch = "arm64" if target == "mac-arm64" else "x86_64"
        base_cmd = ["clang", "-O2", "-arch", arch, "-mmacosx-version-min=14.0", *includes]
    elif target == "linux-x64":
        base_cmd = ["gcc", "-O2", "-ffloat-store", *includes]
    elif target == "windows-x64":
        base_cmd = ["gcc", "-O2", "-static", "-ffloat-store", *includes]
    else:
        raise SystemExit(f"Unsupported primer3 target: {target}")

    run(*base_cmd, src / "oligotm_main.c", src / "oligotm.c", "-o", oligotm_out, "-lm")
    run(
        *base_cmd,
        src / "thal_main.c",
        src / "thal.c",
        src / "thal_parameters.c",
        "-o",
        ntthal_out,
        "-lm",
    )
    return oligotm_out, ntthal_out


def test_primer3_binaries(oligotm: Path, ntthal: Path, target: str) -> None:
    if target.startswith("mac"):
        inspect_macos_binary(oligotm, target)
        inspect_macos_binary(ntthal, target)
    if not can_execute_target(target):
        print(
            "::warning::Built and inspected mac-arm64 primer3 binaries, "
            "but this host cannot execute arm64 binaries."
        )
        return

    checks = [
        ("ATGGTGCATCTGACTCCTGA", 58.4),
        ("TTAGTGATACTTGTGGGCCA", 56.1),
    ]
    for sequence, expected_tm in checks:
        proc = run(
            oligotm,
            "-tp", "1",
            "-sc", "1",
            "-mv", "50",
            "-dv", "1.5",
            "-n", "0.6",
            "-d", "50",
            sequence,
            capture_output=True,
            text=True,
            timeout=30,
        )
        tm = round(float(proc.stdout.strip()), 1)
        if tm != expected_tm:
            raise SystemExit(f"oligotm({sequence}) returned {tm}, expected {expected_tm}.")
        print(f"oligotm check passed: {sequence} -> {tm} C")

    hp = run(
        ntthal,
        "-a", "HAIRPIN",
        "-mv", "50",
        "-dv", "1.5",
        "-n", "0.6",
        "-d", "50",
        "-t", "37",
        "-maxloop", "30",
        "-s1", "ATGGTGCATCTGACTCCTGA",
        capture_output=True,
        text=True,
        timeout=30,
    )
    dimer = run(
        ntthal,
        "-a", "ANY",
        "-mv", "50",
        "-dv", "1.5",
        "-n", "0.6",
        "-d", "50",
        "-t", "37",
        "-maxloop", "30",
        "-s1", "ATGGTGCATCTGACTCCTGA",
        "-s2", "TTAGTGATACTTGTGGGCCA",
        capture_output=True,
        text=True,
        timeout=30,
    )
    strong_dimer = run(
        ntthal,
        "-a", "ANY",
        "-mv", "50",
        "-dv", "1.5",
        "-n", "0.6",
        "-d", "50",
        "-t", "37",
        "-maxloop", "30",
        "-s1", "GCGCGCGCGCGC",
        "-s2", "GCGCGCGCGCGC",
        capture_output=True,
        text=True,
        timeout=30,
    )
    if not re.search(
        r"Calculated thermodynamical parameters[^\n]*\bdG\s*=\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
        strong_dimer.stdout or "",
    ):
        raise SystemExit(f"ntthal did not emit expected dG line: {strong_dimer.stdout!r}")
    print(f"ntthal checks passed (hairpin {len(hp.stdout)} B, dimer {len(dimer.stdout)} B).")


def cmd_primer3(args: argparse.Namespace) -> None:
    target = args.target
    if TARGETS.get(target) != sys.platform:
        raise SystemExit(f"Target {target} requires platform {TARGETS.get(target)}, current is {sys.platform}.")
    repo = resolve_repo(args.repo, required=args.upload)
    WORK.mkdir(parents=True, exist_ok=True)
    source, source_tarball = fetch_primer3_source()
    oligotm, ntthal = build_primer3_binaries(source, target)

    stage = WORK / f"primer3-files-{target}"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    for binary in (oligotm, ntthal):
        dest = stage / binary.name
        shutil.copy2(binary, dest)
        if target != "windows-x64":
            dest.chmod(0o755)
    shutil.copy2(ROOT / "licenses" / "primer3-LICENSE.txt", stage / "primer3-LICENSE.txt")

    test_primer3_binaries(stage / oligotm.name, stage / ntthal.name, target)

    archive_path = WORK / f"primer3-{target}.tar.gz"
    digest, size, unpacked = pack_tar_gz(stage, archive_path)
    remote = f"tools/primer3/{target}/{digest}.tar.gz"
    entry = {
        "path": remote,
        "size": size,
        "unpacked": unpacked,
        "sha256": digest,
    }

    if args.upload:
        try:
            api = hf_api(require_token=True)
            # Upload binary archive, matching GPLv2 source tarball, and license text to the same repo.
            upload_file_with_retry(
                api,
                repo,
                archive_path,
                remote,
                f"Add BioEZ primer3 {target} {digest[:12]}",
                strict_conflict=True,
            )
            upload_file_with_retry(
                api,
                repo,
                source_tarball,
                PRIMER3_SOURCE_REMOTE,
                f"Add primer3 {PRIMER3_TAG} corresponding source tarball",
                strict_conflict=False,
            )
            upload_file_with_retry(
                api,
                repo,
                ROOT / "licenses" / "primer3-LICENSE.txt",
                "licenses/primer3-LICENSE.txt",
                "Add primer3 GPL-2.0 license text",
                strict_conflict=False,
            )
            check_public(repo, remote, size)
            check_public(repo, PRIMER3_SOURCE_REMOTE, source_tarball.stat().st_size)
        except UploadError as error:
            raise SystemExit(f"primer3 upload error: {error}") from None

    meta_out = Path(args.meta_out) if args.meta_out else META_DIR / f"primer3-{target}.json"
    write_meta(meta_out, {"kind": "primer3", "target": target, "entry": entry})


# ---------------------------------------------------------------------------
# Subcommand: models
# ---------------------------------------------------------------------------


def collect_local_models() -> tuple[dict[str, dict], list[tuple[Path, str]]]:
    glb_files = sorted(MODELS_DIR.glob("*.glb"), key=lambda p: p.stem)
    if not glb_files:
        raise SystemExit(f"No .glb models found in {MODELS_DIR}.")
    models: dict[str, dict] = {}
    pairs: list[tuple[Path, str]] = []
    for glb in glb_files:
        remote = f"models/{glb.name}"
        models[glb.stem] = {
            "path": remote,
            "size": glb.stat().st_size,
            "sha256": sha256_file(glb),
        }
        pairs.append((glb, remote))
    return models, pairs


def cmd_models(args: argparse.Namespace) -> None:
    repo = resolve_repo(args.repo, required=args.upload)
    models, model_pairs = collect_local_models()
    total_bytes = sum(item["size"] for item in models.values())
    print(f"Found {len(models)} 3D .glb models ({total_bytes} bytes total).")

    if not args.upload:
        return

    file_pairs = list(model_pairs)
    for rel in LICENSE_UPLOADS:
        local = ROOT / rel
        if not local.is_file():
            raise SystemExit(f"Missing required license file: {local}")
        file_pairs.append((local, rel))
    repo_card = ROOT / "scripts" / "hf-repo-card.md"
    if not repo_card.is_file():
        raise SystemExit(f"Missing repo card template: {repo_card}")
    file_pairs.append((repo_card, "README.md"))

    try:
        api = hf_api(require_token=True)
        commit_files_with_retry(
            api,
            repo,
            file_pairs,
            f"Sync BioEZ 3D models ({len(models)}), licenses, and repo card",
        )
        for local, remote in model_pairs:
            check_public(repo, remote, local.stat().st_size)
        check_public(repo, "README.md", repo_card.stat().st_size)
    except UploadError as error:
        raise SystemExit(f"Models upload error: {error}") from None


# ---------------------------------------------------------------------------
# Subcommand: manifest
# ---------------------------------------------------------------------------


def validate_archive_entry(entry: object, label: str) -> dict:
    if not isinstance(entry, dict):
        raise SystemExit(f"Invalid metadata entry for {label}.")
    relpath = entry.get("path")
    size = entry.get("size")
    unpacked = entry.get("unpacked")
    digest = entry.get("sha256")
    if (
        not isinstance(relpath, str)
        or not relpath
        or not isinstance(size, int)
        or isinstance(size, bool)
        or size <= 0
        or not isinstance(unpacked, int)
        or isinstance(unpacked, bool)
        or unpacked <= 0
        or not isinstance(digest, str)
        or not SHA256_RE.fullmatch(digest)
    ):
        raise SystemExit(f"Malformed metadata entry for {label}: {entry!r}")
    return {
        "path": relpath,
        "size": size,
        "unpacked": unpacked,
        "sha256": digest,
    }


def cmd_manifest(args: argparse.Namespace) -> None:
    out_path = Path(args.out) if args.out else DEFAULT_MANIFEST
    existing = {}
    if out_path.is_file():
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = {}

    repo = resolve_repo(args.repo, required=args.from_hf)
    if not repo and isinstance(existing.get("repo"), str):
        repo = existing["repo"]

    revision = (args.revision or "").strip()
    if args.from_hf:
        try:
            api = hf_api(require_token=False)
            info = ensure_public_repo(api, repo)
        except UploadError as error:
            raise SystemExit(f"Manifest revision lookup failed: {error}") from None
        revision = str(getattr(info, "sha", "") or "").strip()
    elif not revision and isinstance(existing.get("revision"), str):
        revision = existing["revision"]

    if revision and not REV_RE.fullmatch(revision):
        raise SystemExit(f"Invalid Hugging Face revision SHA: {revision!r} (expected 40 lowercase hex chars).")

    models, _ = collect_local_models()

    prev_dictation = existing.get("dictation") if isinstance(existing.get("dictation"), dict) else {}
    dictation = {target: prev_dictation.get(target) for target in TARGET_ORDER}

    prev_tools = existing.get("tools") if isinstance(existing.get("tools"), dict) else {}
    prev_primer3 = prev_tools.get("primer3") if isinstance(prev_tools.get("primer3"), dict) else {}
    primer3 = {target: prev_primer3.get(target) for target in TARGET_ORDER}

    input_dir = Path(args.input_dir) if args.input_dir else META_DIR
    merged_count = 0
    if input_dir.is_dir():
        for meta_file in sorted(input_dir.rglob("*.json")):
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            kind = data.get("kind")
            target = data.get("target")
            if target not in TARGETS:
                continue
            if kind == "dictation":
                dictation[target] = validate_archive_entry(data.get("entry"), f"dictation:{target}")
                merged_count += 1
            elif kind == "primer3":
                primer3[target] = validate_archive_entry(data.get("entry"), f"primer3:{target}")
                merged_count += 1

    manifest = {
        "schemaVersion": 1,
        "repo": repo,
        "revision": revision,
        "models": models,
        "dictation": dictation,
        "tools": {
            "primer3": primer3,
        },
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(
        f"Wrote {out_path} (repo={repo or '<unset>'}, revision={revision or '<unset>'}, "
        f"models={len(models)}, merged={merged_count})."
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build and upload BioEZ Hugging Face assets.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_dict = sub.add_parser("dictation", help="Build, test, and optionally upload whisper.cpp dictation archive.")
    p_dict.add_argument("target", choices=TARGET_ORDER)
    p_dict.add_argument("--upload", action="store_true")
    p_dict.add_argument("--repo", default=None)
    p_dict.add_argument("--meta-out", default=None)
    p_dict.set_defaults(func=cmd_dictation)

    p_p3 = sub.add_parser("primer3", help="Build, test, and optionally upload primer3 CLI archive and source.")
    p_p3.add_argument("target", choices=TARGET_ORDER)
    p_p3.add_argument("--upload", action="store_true")
    p_p3.add_argument("--repo", default=None)
    p_p3.add_argument("--meta-out", default=None)
    p_p3.set_defaults(func=cmd_primer3)

    p_mod = sub.add_parser("models", help="Hash and optionally upload 3D .glb models, licenses, and repo card.")
    p_mod.add_argument("--upload", action="store_true")
    p_mod.add_argument("--repo", default=None)
    p_mod.set_defaults(func=cmd_models)

    p_man = sub.add_parser("manifest", help="Merge local .glb hashes and metadata JSONs into hf-assets-manifest.json.")
    p_man.add_argument("--input-dir", default=None)
    p_man.add_argument("--repo", default=None)
    p_man.add_argument("--revision", default=None)
    p_man.add_argument("--from-hf", action="store_true")
    p_man.add_argument("--out", default=None)
    p_man.set_defaults(func=cmd_manifest)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
