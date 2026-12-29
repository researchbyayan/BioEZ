import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import httpx
import pytest

from bioez import bio_tools, cli_tools

VALID_REV = 'a' * 40
VALID_SHA = 'b' * 64
# The stand-in primer3 programs are #! scripts, which Windows cannot start directly.
needs_script_programs = pytest.mark.skipif(os.name == 'nt', reason='Windows cannot run #! scripts')


def _make_manifest(
    *,
    target='mac-arm64',
    path='tools/primer3/mac-arm64/archive.tar.gz',
    size=123,
    unpacked=456,
    sha256=VALID_SHA,
    revision=VALID_REV,
    entry_revision=None,
    repo='researchbyayan/bioez-assets',
    schema_version=1,
):
    entry = {'path': path, 'size': size, 'unpacked': unpacked, 'sha256': sha256}
    if entry_revision is not None:
        entry['revision'] = entry_revision
    return {
        'schemaVersion': schema_version,
        'repo': repo,
        'revision': revision,
        'tools': {'primer3': {target: entry}},
    }


def _build_tar_gz(entries: list[tuple[str, bytes | str, str]]) -> bytes:
    """Build a .tar.gz in memory. Each entry is (name, content_or_linktarget, kind)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tf:
        for name, payload, kind in entries:
            info = tarfile.TarInfo(name=name)
            if kind == 'file':
                raw = payload.encode('utf-8') if isinstance(payload, str) else payload
                info.size = len(raw)
                info.mode = 0o755
                tf.addfile(info, io.BytesIO(raw))
            elif kind == 'dir':
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tf.addfile(info)
            elif kind == 'symlink':
                info.type = tarfile.SYMTYPE
                info.linkname = str(payload)
                tf.addfile(info)
            elif kind == 'hardlink':
                info.type = tarfile.LNKTYPE
                info.linkname = str(payload)
                tf.addfile(info)
    return buf.getvalue()


def _make_mock_transport(routes: dict):
    log: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        log.append({
            'url': str(request.url),
            'path': request.url.path,
            'headers': {k.lower(): v for k, v in request.headers.items()},
        })
        route = routes.get(request.url.path)
        if route is None:
            return httpx.Response(404)
        if callable(route):
            return route(request)
        kind = route.get('kind', 'bytes')
        if kind == 'redirect':
            return httpx.Response(route.get('status', 302), headers={'Location': route['location']})
        if kind == 'error':
            raise httpx.ConnectError('Simulated offline connection error', request=request)
        data: bytes = route['data']
        declared_length = route.get('content_length')
        range_hdr = request.headers.get('range')
        if range_hdr and range_hdr.startswith('bytes=') and not route.get('ignore_range'):
            if route.get('force_416'):
                return httpx.Response(416, headers={'Content-Range': f'bytes */{len(data)}'})
            start = int(range_hdr.split('=', 1)[1].split('-', 1)[0])
            if start >= len(data):
                return httpx.Response(416, headers={'Content-Range': f'bytes */{len(data)}'})
            body = data[start:]
            return httpx.Response(
                206,
                headers={
                    'Content-Range': f'bytes {start}-{len(data) - 1}/{len(data)}',
                    'Content-Length': str(len(body)),
                },
                content=body,
            )
        return httpx.Response(
            200,
            headers={'Content-Length': str(declared_length if declared_length is not None else len(data))},
            content=data,
        )

    return httpx.MockTransport(handler), log


def _write_exec(path: Path, body: str) -> Path:
    path.write_text(f'#!{sys.executable} -S\n{body}', encoding='utf-8')
    path.chmod(0o755)
    return path


def _make_fake_primer3_scripts(directory: Path, *, mode: str = 'normal') -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    if mode == 'normal':
        oligotm_body = (
            "import os, sys\n"
            "assert 'OPENAI_API_KEY' not in os.environ\n"
            "assert 'HF_TOKEN' not in os.environ\n"
            "assert 'HTTP_PROXY' not in os.environ\n"
            "seq = sys.argv[-1]\n"
            "table = {'ATGGTGCATCTGACTCCTGA': '58.42', 'TTAGTGATACTTGTGGGCCA': '56.11'}\n"
            "print(table.get(seq, '60.04'))\n"
        )
        ntthal_body = (
            "import os, sys\n"
            "assert 'OPENAI_API_KEY' not in os.environ\n"
            "assert 'HF_TOKEN' not in os.environ\n"
            "args = sys.argv[1:]\n"
            "a = args[args.index('-a') + 1]\n"
            "s1 = args[args.index('-s1') + 1]\n"
            "s2 = args[args.index('-s2') + 1] if '-s2' in args else None\n"
            "if a == 'HAIRPIN':\n"
            "    print('Calculated thermodynamical parameters for hairpin:\\tdS = -10.0\\tdH = -5000.0\\tdG = -1250.4\\tt = 40.0')\n"
            "elif s1 == s2:\n"
            "    print('Calculated thermodynamical parameters for dimer:\\tdS = -12.0\\tdH = -6000.0\\tdG = -3456.0\\tt = 25.0')\n"
            "else:\n"
            "    print('Calculated thermodynamical parameters for dimer:\\tdS = -15.0\\tdH = -7000.0\\tdG = -4120.0\\tt = 28.0')\n"
        )
    elif mode == 'no_structure':
        oligotm_body = "print('55.0')\n"
        ntthal_body = "print('No predicted secondary structures')\n"
    elif mode == 'inf_dg':
        oligotm_body = "print('55.0')\n"
        ntthal_body = "print('Calculated thermodynamical parameters for hairpin:\\tdG = inf')\n"
    elif mode == 'crash':
        oligotm_body = "import sys\nsys.stderr.write('CRASH ' + sys.argv[-1] + '\\n')\nsys.exit(2)\n"
        ntthal_body = "import sys\nsys.stderr.write('CRASH ' + ' '.join(sys.argv[1:]) + '\\n')\nsys.exit(3)\n"
    elif mode == 'timeout':
        oligotm_body = "import time\ntime.sleep(5)\nprint('55.0')\n"
        ntthal_body = "import time\ntime.sleep(5)\n"
    elif mode == 'fail_if_called':
        oligotm_body = "import sys\nsys.exit(99)\n"
        ntthal_body = "import sys\nsys.exit(99)\n"
    else:
        raise ValueError(mode)
    _write_exec(directory / 'oligotm', oligotm_body)
    _write_exec(directory / 'ntthal', ntthal_body)
    return directory


def test_current_target_mapping():
    assert cli_tools.current_target('Darwin', 'arm64') == 'mac-arm64'
    assert cli_tools.current_target('Darwin', 'aarch64') == 'mac-arm64'
    assert cli_tools.current_target('Darwin', 'x86_64') == 'mac-x64'
    assert cli_tools.current_target('Windows', 'AMD64') == 'windows-x64'
    assert cli_tools.current_target('Linux', 'x86_64') == 'linux-x64'
    assert cli_tools.current_target('FreeBSD', 'riscv64') is None
    assert cli_tools.current_target('Linux', 'arm64') is None


def test_parse_primer3_entry_validation():
    good = _make_manifest()
    parsed = cli_tools.parse_primer3_entry(good, target='mac-arm64')
    assert parsed == {
        'url': f'https://huggingface.co/researchbyayan/bioez-assets/resolve/{VALID_REV}/tools/primer3/mac-arm64/archive.tar.gz',
        'size': 123,
        'unpacked': 456,
        'sha256': VALID_SHA,
        'target': 'mac-arm64',
    }

    entry_rev = 'c' * 40
    with_override = _make_manifest(entry_revision=entry_rev)
    parsed_override = cli_tools.parse_primer3_entry(with_override, target='mac-arm64')
    assert parsed_override is not None and f'/resolve/{entry_rev}/' in parsed_override['url']

    assert cli_tools.parse_primer3_entry(_make_manifest(schema_version=2), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(schema_version=True), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(repo='badrepo'), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(repo='../evil'), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(revision='main'), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(revision='A' * 40), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(entry_revision='main'), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(path='../escape.tar.gz'), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(path='/abs/file.tar.gz'), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(path='a\\b.tar.gz'), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(sha256='bad'), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(sha256='B' * 64), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(size=0), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(size=True), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(_make_manifest(unpacked=-5), target='mac-arm64') is None
    assert cli_tools.parse_primer3_entry(good, target='freebsd-riscv64') is None


def test_is_allowed_hf_url():
    assert cli_tools.is_allowed_hf_url('https://huggingface.co/owner/repo/resolve/' + VALID_REV + '/a.tar.gz')
    assert cli_tools.is_allowed_hf_url('https://cdn-lfs-us-1.huggingface.co/file')
    assert cli_tools.is_allowed_hf_url('https://hf.co/owner/repo/resolve/' + VALID_REV + '/a.tar.gz')
    assert cli_tools.is_allowed_hf_url('https://cas-bridge.xethub.hf.co/blob')

    assert not cli_tools.is_allowed_hf_url('http://huggingface.co/owner/repo/file')
    assert not cli_tools.is_allowed_hf_url('https://user:pass@huggingface.co/file')
    assert not cli_tools.is_allowed_hf_url('https://@huggingface.co/file')
    assert not cli_tools.is_allowed_hf_url('https://huggingface.co.evil.com/file')
    assert not cli_tools.is_allowed_hf_url('https://evilhuggingface.co/file')
    assert not cli_tools.is_allowed_hf_url('https://example.com/file')
    assert not cli_tools.is_allowed_hf_url('http://127.0.0.1:8000/file')
    assert not cli_tools.is_allowed_hf_url('http://localhost:8000/file')

    assert cli_tools.is_allowed_hf_url('http://127.0.0.1:8000/file', allow_http_loopback=True)
    assert cli_tools.is_allowed_hf_url('http://localhost:8000/file', allow_http_loopback=True)
    assert not cli_tools.is_allowed_hf_url('http://192.168.1.5:8000/file', allow_http_loopback=True)
    assert not cli_tools.is_allowed_hf_url('https://evil.example/file', allow_http_loopback=True)


def test_download_verify_redirect_and_atomic_unpack(tmp_path, monkeypatch):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    o_bytes = b'#!/bin/sh\necho 58.4\n'
    n_bytes = b'#!/bin/sh\necho No predicted secondary structures\n'
    archive = _build_tar_gz([('oligotm', o_bytes, 'file'), ('ntthal', n_bytes, 'file')])
    sha = hashlib.sha256(archive).hexdigest()
    rel = f'tools/primer3/mac-arm64/{sha}.tar.gz'
    manifest = _make_manifest(
        target='mac-arm64',
        path=rel,
        size=len(archive),
        unpacked=len(o_bytes) + len(n_bytes) + 64,
        sha256=sha,
    )
    resolve_path = f'/researchbyayan/bioez-assets/resolve/{VALID_REV}/{rel}'
    blob_path = '/cdn/blob.tar.gz'
    transport, log = _make_mock_transport({
        resolve_path: {'kind': 'redirect', 'status': 302, 'location': f'https://cdn-lfs.hf.co{blob_path}'},
        blob_path: {'data': archive},
    })
    assert cli_tools.primer3_status(data_dir=tmp_path, manifest=manifest, target='mac-arm64') == 'downloadable'
    oligotm, ntthal = cli_tools.ensure_primer3_binaries(
        data_dir=tmp_path,
        manifest=manifest,
        target='mac-arm64',
        transport=transport,
    )
    assert oligotm.is_file() and ntthal.is_file()
    if os.name != 'nt':
        assert stat.S_IMODE(oligotm.stat().st_mode) & 0o111
        assert stat.S_IMODE(ntthal.stat().st_mode) & 0o111
    part_path = tmp_path / 'hf-assets' / 'primer3' / f'{sha}.part'
    assert not part_path.exists()
    marker = json.loads((tmp_path / 'hf-assets' / 'primer3' / sha / '.bioez-asset.json').read_text(encoding='utf-8'))
    assert marker == {'version': 1, 'sha256': sha}
    assert cli_tools.primer3_status(data_dir=tmp_path, manifest=manifest, target='mac-arm64') == 'installed'
    assert len(log) == 2
    assert all('authorization' not in req['headers'] for req in log)
    assert all(req['headers'].get('accept-encoding') == 'identity' for req in log)

    # Second call uses cached installed binaries without hitting HTTP.
    oligotm2, ntthal2 = cli_tools.ensure_primer3_binaries(
        data_dir=tmp_path,
        manifest=manifest,
        target='mac-arm64',
        transport=transport,
    )
    assert (oligotm2, ntthal2) == (oligotm, ntthal)
    assert len(log) == 2


def test_download_blocks_non_hf_redirect(tmp_path, monkeypatch):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    archive = _build_tar_gz([('oligotm', b'x', 'file'), ('ntthal', b'y', 'file')])
    sha = hashlib.sha256(archive).hexdigest()
    rel = f'tools/primer3/mac-arm64/{sha}.tar.gz'
    manifest = _make_manifest(target='mac-arm64', path=rel, size=len(archive), unpacked=64, sha256=sha)
    resolve_path = f'/researchbyayan/bioez-assets/resolve/{VALID_REV}/{rel}'
    transport, _ = _make_mock_transport({
        resolve_path: {'kind': 'redirect', 'status': 302, 'location': 'https://evil.example/payload.tar.gz'},
    })
    with pytest.raises(ValueError, match='untrusted host'):
        cli_tools.ensure_primer3_binaries(
            data_dir=tmp_path,
            manifest=manifest,
            target='mac-arm64',
            transport=transport,
        )
    assert not (tmp_path / 'hf-assets' / 'primer3' / sha).exists()


def test_wrong_hash_deletes_part_and_never_unpacks(tmp_path, monkeypatch):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    archive = _build_tar_gz([('oligotm', b'x', 'file'), ('ntthal', b'y', 'file')])
    wrong_sha = '0' * 64
    rel = f'tools/primer3/mac-arm64/{wrong_sha}.tar.gz'
    manifest = _make_manifest(target='mac-arm64', path=rel, size=len(archive), unpacked=64, sha256=wrong_sha)
    resolve_path = f'/researchbyayan/bioez-assets/resolve/{VALID_REV}/{rel}'
    transport, _ = _make_mock_transport({resolve_path: {'data': archive}})
    with pytest.raises(ValueError, match='Could not verify'):
        cli_tools.ensure_primer3_binaries(
            data_dir=tmp_path,
            manifest=manifest,
            target='mac-arm64',
            transport=transport,
        )
    primer3_dir = tmp_path / 'hf-assets' / 'primer3'
    assert not (primer3_dir / f'{wrong_sha}.part').exists()
    assert not (primer3_dir / wrong_sha).exists()
    assert not list(primer3_dir.glob('.unpack-*'))


@pytest.mark.parametrize('extra_bytes', [-5, 5])
def test_wrong_size_deletes_part_and_never_unpacks(tmp_path, monkeypatch, extra_bytes):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    archive = _build_tar_gz([('oligotm', b'oligotm-bin', 'file'), ('ntthal', b'ntthal-bin', 'file')])
    sha = hashlib.sha256(archive).hexdigest()
    rel = f'tools/primer3/mac-arm64/{sha}.tar.gz'
    manifest = _make_manifest(target='mac-arm64', path=rel, size=len(archive) + extra_bytes, unpacked=128, sha256=sha)
    resolve_path = f'/researchbyayan/bioez-assets/resolve/{VALID_REV}/{rel}'
    transport, _ = _make_mock_transport({resolve_path: {'data': archive}})
    with pytest.raises(ValueError, match='Could not verify'):
        cli_tools.ensure_primer3_binaries(
            data_dir=tmp_path,
            manifest=manifest,
            target='mac-arm64',
            transport=transport,
        )
    primer3_dir = tmp_path / 'hf-assets' / 'primer3'
    assert not (primer3_dir / f'{sha}.part').exists()
    assert not (primer3_dir / sha).exists()


def test_offline_connection_refused_raises_clean_value_error(tmp_path, monkeypatch):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    rel = f'tools/primer3/mac-arm64/{VALID_SHA}.tar.gz'
    manifest = _make_manifest(target='mac-arm64', path=rel, size=100, unpacked=200, sha256=VALID_SHA)
    resolve_path = f'/researchbyayan/bioez-assets/resolve/{VALID_REV}/{rel}'
    transport, _ = _make_mock_transport({resolve_path: {'kind': 'error'}})
    with pytest.raises(ValueError, match='Could not download'):
        cli_tools.ensure_primer3_binaries(
            data_dir=tmp_path,
            manifest=manifest,
            target='mac-arm64',
            timeout=2.0,
            transport=transport,
        )


def test_resume_from_partial_206_and_restart_on_416(tmp_path, monkeypatch):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    archive = _build_tar_gz([('oligotm', b'o-bin' * 10, 'file'), ('ntthal', b'n-bin' * 10, 'file')])
    sha = hashlib.sha256(archive).hexdigest()
    rel = f'tools/primer3/mac-arm64/{sha}.tar.gz'
    manifest = _make_manifest(target='mac-arm64', path=rel, size=len(archive), unpacked=512, sha256=sha)
    resolve_path = f'/researchbyayan/bioez-assets/resolve/{VALID_REV}/{rel}'

    # Case 1: 206 Range resume from first half of archive.
    part_dir = tmp_path / 'case1' / 'hf-assets' / 'primer3'
    part_dir.mkdir(parents=True)
    split_at = len(archive) // 2
    (part_dir / f'{sha}.part').write_bytes(archive[:split_at])
    transport1, log = _make_mock_transport({resolve_path: {'data': archive}})
    bins = cli_tools.ensure_primer3_binaries(
        data_dir=tmp_path / 'case1',
        manifest=manifest,
        target='mac-arm64',
        transport=transport1,
    )
    assert bins[0].is_file() and bins[1].is_file()
    assert len(log) == 1
    assert log[0]['headers'].get('range') == f'bytes={split_at}-'

    # Case 2: 416 triggers clean restart from 0.
    part_dir2 = tmp_path / 'case2' / 'hf-assets' / 'primer3'
    part_dir2.mkdir(parents=True)
    (part_dir2 / f'{sha}.part').write_bytes(archive[:split_at])
    transport2, log2 = _make_mock_transport({resolve_path: {'data': archive, 'force_416': True}})
    bins2 = cli_tools.ensure_primer3_binaries(
        data_dir=tmp_path / 'case2',
        manifest=manifest,
        target='mac-arm64',
        transport=transport2,
    )
    assert bins2[0].is_file() and bins2[1].is_file()
    assert len(log2) == 2
    assert log2[0]['headers'].get('range') == f'bytes={split_at}-'
    assert 'range' not in log2[1]['headers']

    # Case 3: Corrupted partial prefix fails SHA-256 on resume, deletes .part, retries once from 0, and succeeds.
    part_dir3 = tmp_path / 'case3' / 'hf-assets' / 'primer3'
    part_dir3.mkdir(parents=True)
    (part_dir3 / f'{sha}.part').write_bytes(b'\x00' * split_at)
    transport3, log3 = _make_mock_transport({resolve_path: {'data': archive}})
    bins3 = cli_tools.ensure_primer3_binaries(
        data_dir=tmp_path / 'case3',
        manifest=manifest,
        target='mac-arm64',
        transport=transport3,
    )
    assert bins3[0].is_file() and bins3[1].is_file()
    assert len(log3) == 2
    assert log3[0]['headers'].get('range') == f'bytes={split_at}-'
    assert 'range' not in log3[1]['headers']


def test_download_rejects_too_many_redirects(tmp_path, monkeypatch):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    archive = _build_tar_gz([('oligotm', b'x', 'file'), ('ntthal', b'y', 'file')])
    sha = hashlib.sha256(archive).hexdigest()
    rel = f'tools/primer3/mac-arm64/{sha}.tar.gz'
    manifest = _make_manifest(target='mac-arm64', path=rel, size=len(archive), unpacked=64, sha256=sha)
    resolve_path = f'/researchbyayan/bioez-assets/resolve/{VALID_REV}/{rel}'
    routes = {resolve_path: {'kind': 'redirect', 'status': 302, 'location': '/hop1'}}
    for i in range(1, 8):
        routes[f'/hop{i}'] = {'kind': 'redirect', 'status': 302, 'location': f'/hop{i + 1}'}
    routes['/hop8'] = {'data': archive}
    transport, _ = _make_mock_transport(routes)
    with pytest.raises(ValueError, match='Too many redirects'):
        cli_tools.ensure_primer3_binaries(
            data_dir=tmp_path,
            manifest=manifest,
            target='mac-arm64',
            transport=transport,
        )


def test_unsupported_platform_is_unavailable(tmp_path, monkeypatch):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    manifest = _make_manifest(target='mac-arm64')
    assert cli_tools.primer3_status(data_dir=tmp_path, manifest=manifest, target='freebsd-riscv64') == 'unavailable'
    with pytest.raises(ValueError, match='not available on this platform'):
        cli_tools.ensure_primer3_binaries(data_dir=tmp_path, manifest=manifest, target='freebsd-riscv64')


@pytest.mark.parametrize('entries,unpacked_cap,pattern', [
    ([('../../evil.txt', b'bad', 'file'), ('oligotm', b'o', 'file'), ('ntthal', b'n', 'file')], 1024, 'unsafe path'),
    ([('/etc/evil.txt', b'bad', 'file'), ('oligotm', b'o', 'file'), ('ntthal', b'n', 'file')], 1024, 'unsafe path'),
    ([('oligotm', '/bin/sh', 'symlink'), ('ntthal', b'n', 'file')], 1024, 'unsupported entry'),
    ([('oligotm', 'ntthal', 'hardlink'), ('ntthal', b'n', 'file')], 1024, 'unsupported entry'),
    ([('oligotm', b'o' * 200, 'file'), ('ntthal', b'n' * 200, 'file')], 50, 'exceeds the expected unpacked size'),
])
def test_tar_path_traversal_symlink_and_size_cap_rejected(tmp_path, monkeypatch, entries, unpacked_cap, pattern):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    archive = _build_tar_gz(entries)
    sha = hashlib.sha256(archive).hexdigest()
    rel = f'tools/primer3/mac-arm64/{sha}.tar.gz'
    manifest = _make_manifest(target='mac-arm64', path=rel, size=len(archive), unpacked=unpacked_cap, sha256=sha)
    resolve_path = f'/researchbyayan/bioez-assets/resolve/{VALID_REV}/{rel}'
    transport, _ = _make_mock_transport({resolve_path: {'data': archive}})
    with pytest.raises(ValueError, match=pattern):
        cli_tools.ensure_primer3_binaries(
            data_dir=tmp_path,
            manifest=manifest,
            target='mac-arm64',
            transport=transport,
        )
    primer3_dir = tmp_path / 'hf-assets' / 'primer3'
    assert not (primer3_dir / sha).exists()
    assert not list(primer3_dir.glob('.unpack-*'))
    assert not (tmp_path / 'evil.txt').exists()


@needs_script_programs
def test_cli_execution_normal_pair_clean_env_and_no_shell(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_tools, 'TOOL_TIMEOUT_S', 20.0)
    tool_dir = _make_fake_primer3_scripts(tmp_path / 'tools', mode='normal')
    monkeypatch.setenv('BIOEZ_PRIMER3_DIR', str(tool_dir))
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-fake-secret-value')
    monkeypatch.setenv('HF_TOKEN', 'hf_secret_token')
    monkeypatch.setenv('HTTP_PROXY', 'http://proxy.invalid:8080')

    seen_calls = []
    real_run = subprocess.run

    def spy_run(cmd, *args, **kwargs):
        seen_calls.append((cmd, kwargs))
        assert kwargs.get('shell') is False
        assert kwargs.get('stdin') is subprocess.DEVNULL
        env = kwargs.get('env') or {}
        assert 'OPENAI_API_KEY' not in env
        assert 'HF_TOKEN' not in env
        assert 'HTTP_PROXY' not in env
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(cli_tools.subprocess, 'run', spy_run)

    primers = [
        {'name': 'F', 'sequence': 'ATGGTGCATCTGACTCCTGA'},
        {'name': 'R', 'sequence': 'TTAGTGATACTTGTGGGCCA'},
    ]
    result = bio_tools.primers_result(primers)
    assert set(result) == {'primers', 'pair', 'source'}
    assert len(result['primers']) == 2
    f_row, r_row = result['primers']
    assert (f_row['name'], f_row['length'], f_row['tm'], f_row['gc']) == ('F', 20, 58.4, 50.0)
    assert (f_row['hairpin_dg'], f_row['self_dimer_dg']) == (-1.25, -3.46)
    assert (r_row['name'], r_row['length'], r_row['tm'], r_row['gc']) == ('R', 20, 56.1, 45.0)
    assert result['pair'] == {'tm_difference': 2.3, 'cross_dimer_dg': -4.12}
    assert '\u2014' not in result['source']
    assert len(seen_calls) == 7  # 2 * (oligotm + hairpin + homodimer) + 1 heterodimer


@needs_script_programs
def test_cli_execution_no_secondary_structure_returns_none_dg(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_tools, 'TOOL_TIMEOUT_S', 20.0)
    for mode in ('no_structure', 'inf_dg'):
        tool_dir = _make_fake_primer3_scripts(tmp_path / mode, mode=mode)
        monkeypatch.setenv('BIOEZ_PRIMER3_DIR', str(tool_dir))
        res = cli_tools.primers_via_cli([{'name': 'P1', 'sequence': 'ATGGTGCATCTGACTCCTGA'}])
        assert res['pair'] is None
        row = res['primers'][0]
        assert row['tm'] == 55.0
        assert row['hairpin_dg'] is None
        assert row['self_dimer_dg'] is None


@needs_script_programs
def test_cli_tool_crash_and_timeout_do_not_leak_sequence(tmp_path, monkeypatch):
    secret_seq = 'ATGGTGCATCTGACTCCTGA'

    crash_dir = _make_fake_primer3_scripts(tmp_path / 'crash', mode='crash')
    monkeypatch.setenv('BIOEZ_PRIMER3_DIR', str(crash_dir))
    with pytest.raises(ValueError, match='failed') as crash_exc:
        cli_tools.primers_via_cli([{'name': 'F', 'sequence': secret_seq}], timeout=20.0)
    assert secret_seq not in str(crash_exc.value)

    timeout_dir = _make_fake_primer3_scripts(tmp_path / 'timeout', mode='timeout')
    monkeypatch.setenv('BIOEZ_PRIMER3_DIR', str(timeout_dir))
    with pytest.raises(ValueError, match='timed out') as timeout_exc:
        cli_tools.primers_via_cli([{'name': 'F', 'sequence': secret_seq}], timeout=0.15)
    assert secret_seq not in str(timeout_exc.value)


def test_over_limits_rejected_before_spawning_tool_or_downloading(tmp_path, monkeypatch):
    tool_dir = _make_fake_primer3_scripts(tmp_path / 'never', mode='fail_if_called')
    monkeypatch.setenv('BIOEZ_PRIMER3_DIR', str(tool_dir))

    def forbid_run(*args, **kwargs):
        raise AssertionError('subprocess.run must not be called for invalid inputs')

    def forbid_ensure(*args, **kwargs):
        raise AssertionError('ensure_primer3_binaries must not be called for invalid inputs')

    monkeypatch.setattr(cli_tools.subprocess, 'run', forbid_run)
    monkeypatch.setattr(cli_tools, 'ensure_primer3_binaries', forbid_ensure)

    valid_p = {'name': 'P', 'sequence': 'ATGGTGCATCTGACTCCTGA'}
    with pytest.raises(ValueError):
        bio_tools.primers_result([])
    with pytest.raises(ValueError):
        bio_tools.primers_result([valid_p] * 5)
    with pytest.raises(ValueError):
        bio_tools.primers_result([{'name': 'Short', 'sequence': 'ACGTACG'}])
    with pytest.raises(ValueError):
        bio_tools.primers_result([{'name': 'Long', 'sequence': 'A' * 61}])
    with pytest.raises(ValueError):
        bio_tools.primers_result([{'name': 'Bad', 'sequence': 'ATGGTGCATCTGACTCCTGX'}])


@needs_script_programs
def test_bio_tools_falls_back_to_cli_when_python_primer3_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_tools, 'TOOL_TIMEOUT_S', 20.0)
    tool_dir = _make_fake_primer3_scripts(tmp_path / 'fallback', mode='normal')
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    monkeypatch.setitem(sys.modules, 'bioez_native', None)
    monkeypatch.setitem(sys.modules, 'primer3', None)
    monkeypatch.setattr(cli_tools, 'ensure_primer3_binaries', lambda **kw: (tool_dir / 'oligotm', tool_dir / 'ntthal'))

    res = bio_tools.primers_result([
        {'name': 'F', 'sequence': 'ATGGTGCATCTGACTCCTGA'},
        {'name': 'R', 'sequence': 'TTAGTGATACTTGTGGGCCA'},
    ])
    assert [p['tm'] for p in res['primers']] == [58.4, 56.1]
    assert res['pair']['tm_difference'] == 2.3


def test_load_assets_manifest_env_override(tmp_path, monkeypatch):
    manifest_file = tmp_path / 'custom-manifest.json'
    manifest_data = _make_manifest(target='linux-x64')
    manifest_file.write_text(json.dumps(manifest_data), encoding='utf-8')
    monkeypatch.setenv('BIOEZ_ASSETS_MANIFEST', str(manifest_file))
    loaded = cli_tools.load_assets_manifest()
    assert loaded == manifest_data


@needs_script_programs
def test_real_local_http_server_download_resume_verify_and_run_primer3(tmp_path, monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    monkeypatch.setattr(cli_tools, 'TOOL_TIMEOUT_S', 20.0)

    oligotm_body = f'#!{sys.executable} -S\nprint("59.2")\n'
    ntthal_body = f'#!{sys.executable} -S\nprint("Calculated thermodynamical parameters: dG = -2100.0")\n'
    good_tar = _build_tar_gz([
        ('oligotm', oligotm_body, 'file'),
        ('ntthal', ntthal_body, 'file'),
    ])
    good_sha = hashlib.sha256(good_tar).hexdigest()
    bad_tar = bytearray(good_tar)
    bad_tar[-1] ^= 0xFF
    bad_tar = bytes(bad_tar)

    rel_path = 'tools/primer3/mac-arm64/primer3.tar.gz'
    expected_url_path = f'/researchbyayan/bioez-assets/resolve/{VALID_REV}/{rel_path}'
    state = {'range_hits': 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == '/redirect':
                self.send_response(302)
                self.send_header('Location', expected_url_path)
                self.end_headers()
                return
            if self.path == expected_url_path:
                rng = self.headers.get('Range')
                if rng and rng.startswith('bytes='):
                    start = int(rng.split('=', 1)[1].split('-', 1)[0])
                    state['range_hits'] += 1
                    chunk = good_tar[start:]
                    self.send_response(206)
                    self.send_header('Content-Range', f'bytes {start}-{len(good_tar) - 1}/{len(good_tar)}')
                    self.send_header('Content-Length', str(len(chunk)))
                    self.end_headers()
                    self.wfile.write(chunk)
                    return
                self.send_response(200)
                self.send_header('Content-Length', str(len(good_tar)))
                self.end_headers()
                self.wfile.write(good_tar)
                return
            if self.path.endswith('/bad-hash.tar.gz'):
                self.send_response(200)
                self.send_header('Content-Length', str(len(bad_tar)))
                self.end_headers()
                self.wfile.write(bad_tar)
                return
            if self.path.endswith('/bad-size.tar.gz'):
                body = b'short'
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f'http://127.0.0.1:{port}'
    try:
        manifest = _make_manifest(
            target='mac-arm64',
            path=rel_path,
            size=len(good_tar),
            unpacked=4096,
            sha256=good_sha,
        )
        # Seed partial file to exercise real HTTP 206 Range resume.
        data_dir = tmp_path / 'data-ok'
        part = data_dir / 'hf-assets' / 'primer3' / f'{good_sha}.part'
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(good_tar[: len(good_tar) // 2])

        res = cli_tools.primers_via_cli(
            [
                {'name': 'Fwd', 'sequence': 'ATGGTGCATCTGACTCCTGA'},
                {'name': 'Rev', 'sequence': 'TTAGTGATACTTGTGGGCCA'},
            ],
            data_dir=data_dir,
            manifest=manifest,
            target='mac-arm64',
            allow_http_loopback=True,
            base_url=base_url,
        )
        assert state['range_hits'] == 1
        assert [p['tm'] for p in res['primers']] == [59.2, 59.2]
        assert res['pair']['cross_dimer_dg'] == -2.1
        assert not part.exists()

        # Wrong hash deletes .part
        bad_hash_manifest = _make_manifest(
            target='mac-arm64',
            path='tools/primer3/mac-arm64/bad-hash.tar.gz',
            size=len(good_tar),
            unpacked=4096,
            sha256=good_sha,
        )
        d_bad_hash = tmp_path / 'data-bad-hash'
        with pytest.raises(ValueError, match='verify'):
            cli_tools.ensure_primer3_binaries(
                data_dir=d_bad_hash,
                manifest=bad_hash_manifest,
                target='mac-arm64',
                allow_http_loopback=True,
                base_url=base_url,
            )
        assert not (d_bad_hash / 'hf-assets' / 'primer3' / f'{good_sha}.part').exists()

        # Wrong size deletes .part
        bad_size_manifest = _make_manifest(
            target='mac-arm64',
            path='tools/primer3/mac-arm64/bad-size.tar.gz',
            size=len(good_tar),
            unpacked=4096,
            sha256=good_sha,
        )
        d_bad_size = tmp_path / 'data-bad-size'
        with pytest.raises(ValueError, match='verify'):
            cli_tools.ensure_primer3_binaries(
                data_dir=d_bad_size,
                manifest=bad_size_manifest,
                target='mac-arm64',
                allow_http_loopback=True,
                base_url=base_url,
            )
        assert not (d_bad_size / 'hf-assets' / 'primer3' / f'{good_sha}.part').exists()
    finally:
        server.shutdown()
        server.server_close()

    # Offline (closed port)
    d_offline = tmp_path / 'data-offline'
    with pytest.raises(ValueError, match='internet connection'):
        cli_tools.ensure_primer3_binaries(
            data_dir=d_offline,
            manifest=_make_manifest(
                target='mac-arm64',
                path=rel_path,
                size=len(good_tar),
                unpacked=4096,
                sha256=good_sha,
            ),
            target='mac-arm64',
            allow_http_loopback=True,
            base_url=base_url,
        )
