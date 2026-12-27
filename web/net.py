"""Outbound connections for the web version.

On a desktop, BioEZ may call an AI service running on the same computer. On a shared server that same
request would reach the server's own private network, so every address is resolved and checked here, and
the connection goes to the address that was checked (a name cannot change its answer in between).
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket

import httpx

BLOCKED = 'This address cannot be used on the web. Use a public HTTPS address, or the BioEZ desktop app for services on your own computer.'


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if inner is not None:
            return is_public(str(inner))
        # NAT64 wraps an IPv4 address in its last four bytes.
        if ip in ipaddress.ip_network('64:ff9b::/96'):
            return is_public(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
    return ip.is_global and not ip.is_multicast


async def resolve(host: str, port: int) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(item[4][0] for item in found))


class PublicOnlyTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport | None = None, resolver=resolve):
        self.inner = inner or httpx.AsyncHTTPTransport()
        self.resolver = resolver

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.scheme != 'https' or not url.host:
            raise httpx.ConnectError(BLOCKED, request=request)
        try:
            addresses = await self.resolver(url.host, url.port or 443)
        except OSError as exc:
            raise httpx.ConnectError('The service address could not be found.', request=request) from exc
        # One private answer among several is enough to refuse.
        if not addresses or not all(is_public(address) for address in addresses):
            raise httpx.ConnectError(BLOCKED, request=request)
        # Prefer IPv4: many hosts have no IPv6 route.
        address = sorted(addresses, key=lambda value: ':' in value)[0]
        request.extensions = {**request.extensions, 'sni_hostname': url.host}
        request.url = url.copy_with(host=address)  # the Host header was set from the original address
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self.inner.aclose()
