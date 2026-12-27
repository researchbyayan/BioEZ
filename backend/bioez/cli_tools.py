"""On-demand Hugging Face asset management and strict CLI execution for primer3."""
from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import threading
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

MAX_PRIMERS = 4
MIN_PRIMER_LEN = 8
MAX_PRIMER_LEN = 60
TOOL_TIMEOUT_S = 5.0
MAX_REDIRECTS = 6
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_DOWNLOAD_HEADERS = {
    'User-Agent': 'BioEZ/0.1 (https://github.com/researchbyayan/BioEZ)',
    'Accept-Encoding': 'identity',
}
_CHUNK_SIZE = 65536

_REPO_RE = re.compile(r'^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$')
_REV_RE = re.compile(r'^[0-9a-f]{40}$')
_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')
_PRIMER_SEQ_RE = re.compile(r'^[ACGTN]{8,60}$')
_CONTENT_RANGE_RE = re.compile(r'^bytes\s+(\d+)-(\d+)/(\d+|\*)$', re.IGNORECASE)
_NTTHAL_DG_RE = re.compile(
    r'Calculated thermodynamical parameters[^\n]*\bdG\s*=\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)'
)

PRIMERS_SOURCE = (
    'Calculated locally with primer3 (SantaLucia nearest-neighbour model, '
    '50 mM Na\u207a, 50 nM primer). \u0394G values in kcal/mol; below about \u22129 is a concern.'
)

_INSTALL_LOCK = threading.Lock()


def current_target(system: str | None = None, machine: str | None = None) -> str | None:
    """Map OS and CPU architecture to a manifest platform target, or None if unsupported."""
    sys_name = (platform.system() if system is None else system).strip().lower()
    arch = (platform.machine() if machine is None else machine).strip().lower()
    if sys_name == 'darwin':
        if arch in ('arm64', 'aarch64'):
            return 'mac-arm64'
        if arch in ('x86_64', 'amd64'):
            return 'mac-x64'
    elif sys_name == 'windows':
        if arch in ('amd64', 'x86_64'):
            return 'windows-x64'
    elif sys_name == 'linux':
        if arch in ('x86_64', 'amd64'):
            return 'linux-x64'
    return None


def _manifest_candidates() -> list[Path]:
    candidates: list[Path] = []
    env_path = os.environ.get('BIOEZ_ASSETS_MANIFEST', '').strip()
    if env_path:
        candidates.append(Path(env_path))
    here = Path(__file__).resolve()
    candidates.append(here.with_name('hf-assets-manifest.json'))
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        candidates.append(Path(meipass) / 'bioez' / 'hf-assets-manifest.json')
    if len(here.parents) > 2:
        candidates.append(here.parents[2] / 'shared' / 'hf-assets-manifest.json')
    return candidates


def load_assets_manifest() -> dict | None:
    """Load the first existing shared HF assets manifest in search order."""
    for path in _manifest_candidates():
        try:
            if path.is_file():
                data = json.loads(path.read_text(encoding='utf-8'))
                return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None
    return None


def is_allowed_hf_url(url: str, *, allow_http_loopback: bool = False) -> bool:
    """Allow only HTTPS Hugging Face URLs without embedded credentials."""
    if not isinstance(url, str) or not url:
        return False
    if any(ch.isspace() or ord(ch) < 32 for ch in url):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.username is not None or parsed.password is not None or '@' in parsed.netloc:
        return False
    host = (parsed.hostname or '').lower()
    if not host or host.startswith('.') or host.endswith('.') or '..' in host:
        return False
    scheme = parsed.scheme.lower()
    if allow_http_loopback and scheme == 'http' and host in ('127.0.0.1', 'localhost'):
        return True
    if scheme != 'https':
        return False
    return (
        host in ('huggingface.co', 'hf.co')
        or host.endswith('.huggingface.co')
        or host.endswith('.hf.co')
    )


def _is_safe_posix_relpath(path: object) -> bool:
    if not isinstance(path, str) or not path:
        return False
    if path.startswith('/') or path.endswith('/') or '\\' in path:
        return False
    if '?' in path or '#' in path or any(ord(ch) < 32 for ch in path):
        return False
    parts = path.split('/')
    return all(part and part not in ('.', '..') for part in parts)


def _is_pos_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def parse_primer3_entry(manifest: dict | None, target: str | None = None) -> dict | None:
    """Validate manifest schema and return the resolved primer3 download entry, or None."""
    data = load_assets_manifest() if manifest is None else manifest
    if not isinstance(data, dict):
        return None
    version = data.get('schemaVersion')
    if version != 1 or isinstance(version, bool):
        return None
    repo = data.get('repo')
    if not isinstance(repo, str) or not _REPO_RE.fullmatch(repo):
        return None
    owner, name = repo.split('/', 1)
    if owner in ('.', '..') or name in ('.', '..'):
        return None
    resolved_target = current_target() if target is None else target
    if not isinstance(resolved_target, str) or not resolved_target:
        return None
    tools = data.get('tools')
    if not isinstance(tools, dict):
        return None
    primer3_map = tools.get('primer3')
    if not isinstance(primer3_map, dict):
        return None
    entry = primer3_map.get(resolved_target)
    if not isinstance(entry, dict):
        return None
    rev = entry.get('revision') or data.get('revision')
    if not isinstance(rev, str) or not _REV_RE.fullmatch(rev):
        return None
    relpath = entry.get('path')
    if not _is_safe_posix_relpath(relpath):
        return None
    size = entry.get('size')
    unpacked = entry.get('unpacked')
    if not (_is_pos_int(size) and _is_pos_int(unpacked)):
        return None
    sha256 = entry.get('sha256')
    if not isinstance(sha256, str) or not _SHA256_RE.fullmatch(sha256):
        return None
    url = f'https://huggingface.co/{repo}/resolve/{rev}/{relpath}'
    if not is_allowed_hf_url(url):
        return None
    return {
        'url': url,
        'size': size,
        'unpacked': unpacked,
        'sha256': sha256,
        'target': resolved_target,
    }


def _binary_names(target: str | None = None) -> tuple[str, str]:
    is_windows = (target == 'windows-x64') if target is not None else (os.name == 'nt')
    suffix = '.exe' if is_windows else ''
    return f'oligotm{suffix}', f'ntthal{suffix}'


def _find_override_binaries() -> tuple[Path, Path] | None:
    override = os.environ.get('BIOEZ_PRIMER3_DIR', '').strip()
    if not override:
        return None
    base = Path(override)
    o_name, n_name = _binary_names(None)
    oligotm = base / o_name
    ntthal = base / n_name
    if oligotm.is_file() and ntthal.is_file():
        return oligotm, ntthal
    return None


def _resolve_data_dir(data_dir: Path | str | None = None) -> Path | None:
    if data_dir is not None:
        return Path(data_dir)
    env_dir = os.environ.get('BIOEZ_DATA_DIR', '').strip()
    return Path(env_dir) if env_dir else None


def _has_valid_marker(asset_dir: Path, expected_sha256: str) -> bool:
    marker_path = asset_dir / '.bioez-asset.json'
    try:
        if marker_path.is_symlink() or not marker_path.is_file():
            return False
        data = json.loads(marker_path.read_text(encoding='utf-8'))
        version = data.get('version') if isinstance(data, dict) else None
        return (
            isinstance(data, dict)
            and version == 1
            and not isinstance(version, bool)
            and data.get('sha256') == expected_sha256
        )
    except (OSError, ValueError):
        return False


def _find_installed_binaries(asset_dir: Path, target: str | None) -> tuple[Path, Path] | None:
    o_name, n_name = _binary_names(target)
    for base in (asset_dir, asset_dir / 'bin'):
        oligotm = base / o_name
        ntthal = base / n_name
        if (
            not oligotm.is_symlink()
            and oligotm.is_file()
            and not ntthal.is_symlink()
            and ntthal.is_file()
        ):
            return oligotm, ntthal
    return None


def primer3_status(
    *,
    data_dir: Path | str | None = None,
    manifest: dict | None = None,
    target: str | None = None,
) -> str:
    """Return 'installed', 'downloadable', or 'unavailable' for primer3 CLI binaries."""
    if _find_override_binaries() is not None:
        return 'installed'
    entry = parse_primer3_entry(manifest, target=target)
    if entry is None:
        return 'unavailable'
    resolved_dir = _resolve_data_dir(data_dir)
    if resolved_dir is not None:
        asset_dir = resolved_dir / 'hf-assets' / 'primer3' / entry['sha256']
        if _has_valid_marker(asset_dir, entry['sha256']) and _find_installed_binaries(asset_dir, entry['target']):
            return 'installed'
    return 'downloadable'


def _verify_file_size_and_sha256(path: Path, expected_size: int, expected_sha256: str) -> bool:
    try:
        if path.stat().st_size != expected_size:
            return False
        digest = hashlib.sha256()
        with path.open('rb') as handle:
            while True:
                chunk = handle.read(_CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest() == expected_sha256
    except OSError:
        return False


def _valid_content_range(header: str, offset: int, expected_size: int) -> bool:
    match = _CONTENT_RANGE_RE.fullmatch((header or '').strip())
    if not match:
        return False
    start = int(match.group(1))
    end = int(match.group(2))
    total_raw = match.group(3)
    if start != offset or end < start or end >= expected_size:
        return False
    if total_raw != '*' and int(total_raw) != expected_size:
        return False
    return True


def _download_attempt(
    client: httpx.Client,
    url: str,
    part_path: Path,
    expected_size: int,
    *,
    offset: int,
    allow_http_loopback: bool,
) -> str:
    """Download into part_path. Returns 'ok', 'restart', or 'mismatch'."""
    current_url = url
    headers = dict(_DOWNLOAD_HEADERS)
    if offset > 0:
        headers['Range'] = f'bytes={offset}-'

    for hop in range(MAX_REDIRECTS + 1):
        if not is_allowed_hf_url(current_url, allow_http_loopback=allow_http_loopback):
            raise ValueError('Blocked download from an untrusted host.')
        with client.stream('GET', current_url, headers=headers) as response:
            status = response.status_code
            if status in _REDIRECT_STATUSES:
                if hop == MAX_REDIRECTS:
                    raise ValueError('Too many redirects while downloading primer3 tools.')
                location = response.headers.get('location')
                if not location:
                    raise ValueError('Could not download the primer3 tools.')
                next_url = urljoin(current_url, location)
                if not is_allowed_hf_url(next_url, allow_http_loopback=allow_http_loopback):
                    raise ValueError('Blocked redirect to an untrusted host while downloading primer3 tools.')
                current_url = next_url
                continue

            if offset > 0 and status == 416:
                return 'restart'

            if offset > 0 and status == 206:
                if not _valid_content_range(response.headers.get('content-range', ''), offset, expected_size):
                    return 'restart'
                mode = 'ab'
                written = offset
            elif status == 200:
                content_length = response.headers.get('content-length')
                if content_length is not None and not response.headers.get('content-encoding'):
                    try:
                        if int(content_length) != expected_size:
                            return 'mismatch'
                    except ValueError:
                        return 'mismatch'
                mode = 'wb'
                written = 0
            else:
                raise ValueError('Could not download the primer3 tools.')

            with part_path.open(mode) as out:
                for chunk in response.iter_bytes(chunk_size=_CHUNK_SIZE):
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > expected_size:
                        return 'mismatch'
                    out.write(chunk)
            return 'ok'

    raise ValueError('Too many redirects while downloading primer3 tools.')


def _download_verified_archive(
    url: str,
    part_path: Path,
    expected_size: int,
    expected_sha256: str,
    *,
    timeout: float,
    allow_http_loopback: bool,
    transport: httpx.BaseTransport | None = None,
) -> None:
    if not is_allowed_hf_url(url, allow_http_loopback=allow_http_loopback):
        raise ValueError('Blocked download from an untrusted host.')

    part_path.parent.mkdir(parents=True, exist_ok=True)
    offset = 0
    if part_path.exists():
        try:
            existing_size = part_path.stat().st_size
        except OSError:
            existing_size = 0
        if existing_size == expected_size:
            if _verify_file_size_and_sha256(part_path, expected_size, expected_sha256):
                return
            part_path.unlink(missing_ok=True)
        elif existing_size > expected_size:
            part_path.unlink(missing_ok=True)
        else:
            offset = existing_size

    resumed_once = False
    try:
        with httpx.Client(
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(timeout),
            transport=transport,
        ) as client:
            for _ in range(2):
                started_from = offset
                outcome = _download_attempt(
                    client,
                    url,
                    part_path,
                    expected_size,
                    offset=offset,
                    allow_http_loopback=allow_http_loopback,
                )
                if outcome == 'restart':
                    part_path.unlink(missing_ok=True)
                    offset = 0
                    resumed_once = True
                    continue
                if outcome == 'mismatch':
                    part_path.unlink(missing_ok=True)
                    if started_from > 0 and not resumed_once:
                        offset = 0
                        resumed_once = True
                        continue
                    raise ValueError('Could not verify the downloaded primer3 tools.')
                if _verify_file_size_and_sha256(part_path, expected_size, expected_sha256):
                    return
                part_path.unlink(missing_ok=True)
                if started_from > 0 and not resumed_once:
                    offset = 0
                    resumed_once = True
                    continue
                raise ValueError('Could not verify the downloaded primer3 tools.')
    except ValueError:
        raise
    except (httpx.HTTPError, OSError) as exc:
        raise ValueError('Could not download the primer3 tools. Check your internet connection and try again.') from exc

    part_path.unlink(missing_ok=True)
    raise ValueError('Could not verify the downloaded primer3 tools.')


def _safe_tar_member_parts(raw_name: str, is_dir: bool) -> list[str] | None:
    if not raw_name or '\x00' in raw_name or '\\' in raw_name or raw_name.startswith('/'):
        raise ValueError('Downloaded primer3 archive contains an unsafe path.')
    parts = [part for part in raw_name.split('/') if part not in ('', '.')]
    if not parts:
        if is_dir:
            return None
        raise ValueError('Downloaded primer3 archive contains an unsafe path.')
    if any(part == '..' or ':' in part for part in parts):
        raise ValueError('Downloaded primer3 archive contains an unsafe path.')
    return parts


def _safe_unpack_tarball(part_path: Path, unpack_dir: Path, max_unpacked: int) -> None:
    unpack_dir.mkdir(parents=True, exist_ok=False)
    unpack_resolved = unpack_dir.resolve()
    total_written = 0
    try:
        with tarfile.open(part_path, mode='r:gz') as archive:
            for member in archive.getmembers():
                if member.issym() or member.islnk() or member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                    raise ValueError('Downloaded primer3 archive contains an unsupported entry type.')
                if not (member.isfile() or member.isdir()):
                    raise ValueError('Downloaded primer3 archive contains an unsupported entry type.')
                if member.size < 0:
                    raise ValueError('Downloaded primer3 archive contains an invalid entry size.')
                parts = _safe_tar_member_parts(member.name, member.isdir())
                if parts is None:
                    continue
                dest = unpack_dir.joinpath(*parts)
                dest_resolved = dest.resolve()
                if dest_resolved != unpack_resolved and unpack_resolved not in dest_resolved.parents:
                    raise ValueError('Downloaded primer3 archive contains a path outside the destination.')
                if member.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise ValueError('Could not unpack the downloaded primer3 tools.')
                with extracted, dest.open('wb') as out:
                    while True:
                        chunk = extracted.read(_CHUNK_SIZE)
                        if not chunk:
                            break
                        total_written += len(chunk)
                        if total_written > max_unpacked:
                            raise ValueError('Downloaded primer3 archive exceeds the expected unpacked size.')
                        out.write(chunk)
    except ValueError:
        raise
    except (tarfile.TarError, OSError) as exc:
        raise ValueError('Could not unpack the downloaded primer3 tools.') from exc


def ensure_primer3_binaries(
    *,
    data_dir: Path | str | None = None,
    manifest: dict | None = None,
    target: str | None = None,
    timeout: float = 60.0,
    allow_http_loopback: bool = False,
    base_url: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> tuple[Path, Path]:
    """Ensure verified primer3 CLI binaries (oligotm, ntthal) exist locally and return their paths."""
    override = _find_override_binaries()
    if override is not None:
        return override

    entry = parse_primer3_entry(manifest, target=target)
    if entry is None:
        raise ValueError('Primer analysis is not available on this platform.')

    resolved_dir = _resolve_data_dir(data_dir)
    if resolved_dir is None:
        raise ValueError('Primer analysis data directory is not configured.')

    primer3_root = resolved_dir / 'hf-assets' / 'primer3'
    target_dir = primer3_root / entry['sha256']
    if _has_valid_marker(target_dir, entry['sha256']):
        existing = _find_installed_binaries(target_dir, entry['target'])
        if existing is not None:
            return existing

    download_url = entry['url']
    if base_url is not None:
        download_url = download_url.replace('https://huggingface.co', base_url.rstrip('/'), 1)

    with _INSTALL_LOCK:
        if _has_valid_marker(target_dir, entry['sha256']):
            existing = _find_installed_binaries(target_dir, entry['target'])
            if existing is not None:
                return existing

        primer3_root.mkdir(parents=True, exist_ok=True)
        part_path = primer3_root / f"{entry['sha256']}.part"
        _download_verified_archive(
            download_url,
            part_path,
            entry['size'],
            entry['sha256'],
            timeout=timeout,
            allow_http_loopback=allow_http_loopback,
            transport=transport,
        )

        unpack_dir = primer3_root / f'.unpack-{secrets.token_hex(8)}'
        try:
            _safe_unpack_tarball(part_path, unpack_dir, entry['unpacked'])
            bins = _find_installed_binaries(unpack_dir, entry['target'])
            if bins is None:
                raise ValueError('Downloaded primer3 archive is missing required tools.')
            if os.name != 'nt':
                bins[0].chmod(0o755)
                bins[1].chmod(0o755)
            marker_payload = json.dumps({'version': 1, 'sha256': entry['sha256']})
            (unpack_dir / '.bioez-asset.json').write_text(marker_payload, encoding='utf-8')
            try:
                unpack_dir.rename(target_dir)
            except OSError:
                if _has_valid_marker(target_dir, entry['sha256']) and _find_installed_binaries(target_dir, entry['target']):
                    shutil.rmtree(unpack_dir, ignore_errors=True)
                else:
                    stale_dir = primer3_root / f'.stale-{secrets.token_hex(6)}'
                    try:
                        if target_dir.exists():
                            target_dir.rename(stale_dir)
                        unpack_dir.rename(target_dir)
                    finally:
                        shutil.rmtree(stale_dir, ignore_errors=True)
        except Exception:
            shutil.rmtree(unpack_dir, ignore_errors=True)
            raise
        finally:
            part_path.unlink(missing_ok=True)

        installed = _find_installed_binaries(target_dir, entry['target'])
        if installed is None:
            raise ValueError('Downloaded primer3 archive is missing required tools.')
        return installed


def _clean_subprocess_env() -> dict[str, str]:
    if os.name == 'nt':
        env: dict[str, str] = {}
        for key in ('SystemRoot', 'WINDIR'):
            val = os.environ.get(key)
            if val:
                env[key] = val
        return env
    return {'LC_ALL': 'C'}


def _validate_primer_seq(sequence: str) -> str:
    if not isinstance(sequence, str) or not _PRIMER_SEQ_RE.fullmatch(sequence):
        raise ValueError(f'Primer sequences must be {MIN_PRIMER_LEN}-{MAX_PRIMER_LEN} DNA nucleotides (A, C, G, T, N).')
    return sequence


def validate_primers_input(primers) -> list[tuple[str, str]]:
    """Validate primer count, DNA alphabet, and length limits before invoking any tool."""
    if not isinstance(primers, (list, tuple)) or not 1 <= len(primers) <= MAX_PRIMERS:
        raise ValueError(f'Primer analysis accepts between 1 and {MAX_PRIMERS} primers.')
    from .bio_tools import clean_sequence
    cleaned: list[tuple[str, str]] = []
    for idx, primer in enumerate(primers):
        if not isinstance(primer, dict) or 'sequence' not in primer:
            raise ValueError(f'Primer {idx + 1} is missing a DNA sequence.')
        sequence = clean_sequence(primer['sequence'], 'dna')
        name = primer.get('name') or f'Primer {idx + 1}'
        if not MIN_PRIMER_LEN <= len(sequence) <= MAX_PRIMER_LEN:
            raise ValueError(f'Primer "{name}" must be {MIN_PRIMER_LEN}-{MAX_PRIMER_LEN} nucleotides long.')
        cleaned.append((name, sequence))
    return cleaned


def run_oligotm(exe: Path | str, sequence: str, *, timeout: float | None = None) -> float:
    """Run primer3 oligotm with strict argument validation and clean environment."""
    seq = _validate_primer_seq(sequence)
    resolved_timeout = TOOL_TIMEOUT_S if timeout is None else timeout
    cmd = [str(exe), '-tp', '1', '-sc', '1', '-mv', '50', '-dv', '1.5', '-n', '0.6', '-d', '50', seq]
    try:
        proc = subprocess.run(
            cmd,
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=resolved_timeout,
            env=_clean_subprocess_env(),
        )
    except subprocess.TimeoutExpired:
        raise ValueError('Primer analysis timed out.') from None
    except OSError:
        raise ValueError('Primer analysis tool failed.') from None
    if proc.returncode != 0:
        raise ValueError('Primer analysis tool failed.')
    try:
        value = float((proc.stdout or '').strip())
    except ValueError as exc:
        raise ValueError('Primer analysis tool returned an unexpected result.') from exc
    if not math.isfinite(value):
        raise ValueError('Primer analysis tool returned an unexpected result.')
    return round(value, 1)


def run_ntthal(
    exe: Path | str,
    mode: str,
    seq1: str,
    seq2: str | None = None,
    *,
    timeout: float | None = None,
) -> float | None:
    """Run primer3 ntthal for hairpin or dimer thermodynamics."""
    if mode not in ('HAIRPIN', 'ANY'):
        raise ValueError('Unsupported primer analysis mode.')
    s1 = _validate_primer_seq(seq1)
    resolved_timeout = TOOL_TIMEOUT_S if timeout is None else timeout
    cmd = [
        str(exe),
        '-a', mode,
        '-mv', '50',
        '-dv', '1.5',
        '-n', '0.6',
        '-d', '50',
        '-t', '37',
        '-maxloop', '30',
        '-s1', s1,
    ]
    if mode == 'ANY':
        if seq2 is None:
            raise ValueError('Second primer sequence is required for dimer analysis.')
        s2 = _validate_primer_seq(seq2)
        cmd.extend(['-s2', s2])
    elif seq2 is not None:
        raise ValueError('Hairpin analysis accepts only one primer sequence.')
    try:
        proc = subprocess.run(
            cmd,
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=resolved_timeout,
            env=_clean_subprocess_env(),
        )
    except subprocess.TimeoutExpired:
        raise ValueError('Primer analysis timed out.') from None
    except OSError:
        raise ValueError('Primer analysis tool failed.') from None
    if proc.returncode != 0:
        raise ValueError('Primer analysis tool failed.')
    match = _NTTHAL_DG_RE.search(proc.stdout or '')
    if not match:
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    return round(value / 1000.0, 2)


def primers_via_cli(
    primers,
    *,
    data_dir: Path | str | None = None,
    manifest: dict | None = None,
    target: str | None = None,
    timeout: float | None = None,
    allow_http_loopback: bool = False,
    base_url: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict:
    """Run primer analysis via local primer3 CLI binaries and return the primers_result schema."""
    cleaned = validate_primers_input(primers)
    oligotm_exe, ntthal_exe = ensure_primer3_binaries(
        data_dir=data_dir,
        manifest=manifest,
        target=target,
        allow_http_loopback=allow_http_loopback,
        base_url=base_url,
        transport=transport,
    )
    from Bio.SeqUtils import gc_fraction

    rows = []
    sequences = []
    for name, sequence in cleaned:
        sequences.append(sequence)
        tm = run_oligotm(oligotm_exe, sequence, timeout=timeout)
        hairpin_dg = run_ntthal(ntthal_exe, 'HAIRPIN', sequence, timeout=timeout)
        self_dimer_dg = run_ntthal(ntthal_exe, 'ANY', sequence, sequence, timeout=timeout)
        rows.append({
            'name': name,
            'sequence': sequence,
            'length': len(sequence),
            'tm': tm,
            'gc': round(gc_fraction(sequence) * 100, 1),
            'hairpin_dg': hairpin_dg,
            'self_dimer_dg': self_dimer_dg,
        })
    pair = None
    if len(sequences) == 2:
        cross_dimer_dg = run_ntthal(ntthal_exe, 'ANY', sequences[0], sequences[1], timeout=timeout)
        pair = {
            'tm_difference': round(abs(rows[0]['tm'] - rows[1]['tm']), 1),
            'cross_dimer_dg': cross_dimer_dg,
        }
    return {'primers': rows, 'pair': pair, 'source': PRIMERS_SOURCE}
