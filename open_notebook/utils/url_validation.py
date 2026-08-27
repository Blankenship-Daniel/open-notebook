"""
URL validation shared by the credentials API and the AI provisioning layer.

Lives in open_notebook.utils (not api/) so it can be imported both by the API
layer (credential create/update, source-URL ingestion) and by open_notebook's
own AI layer (connection_tester.py, ModelManager) to re-validate a
provider-configured URL immediately before it is actually used - closing most
of the DNS-rebinding TOCTOU window left by validating only once, at save time.

For outbound HTTP to user-supplied hostnames, prefer
``prepare_pinned_http_target``: it resolves DNS once, rejects dangerous
addresses, and returns a URL pinned to the vetted IP so httpx cannot
re-resolve to a metadata endpoint (while Host/SNI stay on the original host).
"""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass, field
from typing import Any, Dict, Optional
from urllib.parse import urljoin, urlparse, urlunparse

import httpx
from loguru import logger

# AWS's IMDSv6 metadata endpoint. Unlike the IPv4 metadata address
# (169.254.169.254), this is a Unique Local Address, not link-local, so it is
# not caught by ip.is_link_local and must be checked explicitly.
_AWS_IMDS_V6_ADDRESS = ipaddress.ip_address("fd00:ec2::254")


@dataclass(frozen=True)
class PinnedHttpTarget:
    """Outbound request target pinned to a DNS-vetted IP address.

    Pass ``url`` / ``headers`` / ``extensions`` to httpx so the TCP connection
    uses the pinned address while Host and TLS SNI still use the original
    hostname.
    """

    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    extensions: Dict[str, Any] = field(default_factory=dict)


# Redirect-chain limits for ``resolve_ingestion_url``.
INGESTION_MAX_REDIRECTS = 5
INGESTION_HOP_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class ResolvedIngestionUrl:
    """Outcome of ``resolve_ingestion_url``.

    ``url`` is the final URL after following (and vetting) every redirect hop;
    ``ip`` is the address it resolved to; ``is_private`` is True when that
    address is loopback/private (RFC 1918, ULA) - i.e. an intranet target.
    """

    url: str
    ip: str
    is_private: bool
    hops: int


async def validate_url(url: str, provider: str, purpose: str = "provider") -> None:
    """
    Validate URL format for API endpoints.

    ``purpose`` selects how an unresolvable hostname is treated:

    - ``"provider"`` (default): allowed. Provider endpoints (Azure, internal
      DNS names) may only resolve inside the deployment network.
    - ``"source"``: rejected. A source URL is fetched by this server right
      away, so a name that does not resolve now is useless - and an
      NXDOMAIN-now / resolve-later name is a classic SSRF-bypass vector.

    This is a self-hosted application, so we allow:
    - Private IPs (10.x, 172.16-31.x, 192.168.x) for self-hosted services
    - Localhost for local services (Ollama, LM Studio, etc.)

    We only block:
    - Invalid schemes (must be http or https)
    - Malformed URLs
    - Link-local addresses (169.254.x.x) - used for cloud metadata endpoints
    - AWS's IPv6 metadata address (fd00:ec2::254)
    - Hostnames that resolve to any of the above

    Args:
        url: The URL to validate
        provider: The provider name (for logging/context)
        purpose: "provider" (lenient DNS) or "source" (strict DNS)

    Raises:
        ValueError: If the URL is invalid
    """
    if not url or not url.strip():
        return  # Empty URLs handled elsewhere
    strict_dns = purpose == "source"

    try:
        parsed = urlparse(url.strip())

        # Validate scheme - only http/https allowed
        if parsed.scheme not in ("http", "https"):
            raise ValueError(
                f"Invalid URL scheme: '{parsed.scheme}'. Only http and https are allowed."
            )

        # Extract hostname
        hostname = parsed.hostname
        if not hostname:
            raise ValueError("Invalid URL: hostname could not be determined.")

        # Try to parse as IP address to check for dangerous addresses
        try:
            ip = ipaddress.ip_address(hostname)
            _reject_dangerous_ip(ip, hostname)

        except ValueError as ve:
            # Re-raise our own ValueErrors
            if (
                "Link-local" in str(ve)
                or "Invalid URL" in str(ve)
                or "metadata" in str(ve)
            ):
                raise
            # Not an IP address, it's a hostname - need to resolve and check
            try:
                # Resolve hostname to IP address. This is a blocking call -
                # run it off the event loop so a slow/hanging DNS lookup
                # doesn't stall every other concurrent request (this is
                # called on the hot path of model provisioning, potentially
                # once per chat message/transformation).
                safe_ips = await _resolve_safe_ips(hostname)
            except socket.gaierror as exc:
                if strict_dns:
                    raise ValueError(
                        f"Could not resolve hostname '{hostname}'."
                    ) from exc
                # Could not resolve hostname - allow it since the URL may be
                # valid in the deployment environment (e.g., Azure endpoints,
                # internal DNS names). We only block link-local addresses.
                safe_ips = None
            if strict_dns and not safe_ips:
                raise ValueError(f"Could not resolve hostname '{hostname}'.")

    except ValueError:
        raise
    except Exception:
        raise ValueError("Invalid URL format. Check server logs for details.")


async def prepare_pinned_http_target(url: str, provider: str) -> PinnedHttpTarget:
    """
    Validate ``url``, resolve DNS once, and pin the outbound target to a vetted IP.

    Unlike ``validate_url`` alone (which still leaves a DNS-rebinding window
    because httpx resolves again at connect time), this rewrites the request
    URL to the vetted address and sets Host / ``sni_hostname`` so routing and
    TLS verification keep the original hostname.

    ``provider`` is accepted for call-site parity with ``validate_url``.

    Raises:
        ValueError: If the URL is invalid, resolves to a blocked address, or
            cannot be resolved for an outbound request.
    """
    if not url or not url.strip():
        raise ValueError("Invalid URL: hostname could not be determined.")

    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(
            f"Invalid URL scheme: '{parsed.scheme}'. Only http and https are allowed."
        )

    hostname = parsed.hostname
    if not hostname:
        raise ValueError("Invalid URL: hostname could not be determined.")

    try:
        ip = ipaddress.ip_address(hostname)
        _reject_dangerous_ip(ip, hostname)
        # Already an IP literal — no rewrite / Host / SNI override needed.
        return PinnedHttpTarget(url=url.strip())
    except ValueError as ve:
        if "Link-local" in str(ve) or "Invalid URL" in str(ve) or "metadata" in str(ve):
            raise

    try:
        safe_ips = await _resolve_safe_ips(hostname)
    except socket.gaierror as exc:
        raise ValueError(
            f"Could not resolve hostname '{hostname}' for outbound request."
        ) from exc

    if not safe_ips:
        raise ValueError(
            f"Could not resolve hostname '{hostname}' for outbound request."
        )

    # Prefer IPv4 when available (simpler URL form; same vetted set).
    pinned_ip = next((ip for ip in safe_ips if ":" not in ip), safe_ips[0])
    host_for_url = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    # HTTP Host / TLS SNI must be ASCII; IDNA-encode internationalized names.
    ascii_hostname = hostname.encode("idna").decode("ascii")
    if parsed.port is not None:
        netloc = f"{host_for_url}:{parsed.port}"
        host_header = f"{ascii_hostname}:{parsed.port}"
    else:
        netloc = host_for_url
        host_header = ascii_hostname

    pinned_url = urlunparse(
        (
            parsed.scheme,
            netloc,
            parsed.path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        )
    )
    extensions: Dict[str, Any] = {}
    if parsed.scheme == "https":
        extensions["sni_hostname"] = ascii_hostname

    return PinnedHttpTarget(
        url=pinned_url,
        headers={"Host": host_header},
        extensions=extensions,
    )


async def _resolve_safe_ips(hostname: str) -> list[str]:
    """Resolve ``hostname`` and return safe IP strings; raise on blocked addresses."""
    resolved_ips = await asyncio.to_thread(socket.getaddrinfo, hostname, None)
    safe: list[str] = []
    for _family, _, _, _, sockaddr in resolved_ips:
        ip_addr = str(sockaddr[0])
        try:
            parsed_ip = ipaddress.ip_address(ip_addr)
            _reject_dangerous_ip(parsed_ip, hostname, resolved=True)
            safe.append(ip_addr)
        except ValueError as inner_ve:
            if (
                "link-local" in str(inner_ve).lower()
                or "metadata" in str(inner_ve).lower()
            ):
                raise
            # Skip non-IP addresses (e.g., IPv6 zones)
            continue
    return safe


def _reject_dangerous_ip(
    ip: "ipaddress.IPv4Address | ipaddress.IPv6Address",
    hostname: str,
    resolved: bool = False,
) -> None:
    """Raise ValueError if `ip` is a link-local or cloud-metadata address."""
    is_ipv4_mapped_link_local = (
        hasattr(ip, "ipv4_mapped") and ip.ipv4_mapped and ip.ipv4_mapped.is_link_local
    )

    # Block link-local addresses (169.254.x.x / fe80::/10) - used for cloud
    # metadata - including IPv4-mapped IPv6 addresses pointing to link-local
    # (e.g. ::ffff:169.254.169.254 bypasses IPv6 is_link_local check).
    if ip.is_link_local or is_ipv4_mapped_link_local:
        if resolved:
            raise ValueError(
                f"Hostname '{hostname}' resolves to a link-local address (169.254.x.x) "
                "which is not allowed for security reasons. These addresses are used "
                "for cloud metadata endpoints."
            )
        raise ValueError(
            "Link-local addresses (169.254.x.x) are not allowed for security reasons. "
            "These addresses are used for cloud metadata endpoints."
        )

    # Block AWS's IMDSv6 metadata address - a Unique Local Address, not
    # link-local, so it needs its own explicit check. Compare without scope
    # ID so scoped forms (fd00:ec2::254%eth0) cannot bypass the sentinel.
    is_aws_imds_v6 = isinstance(ip, ipaddress.IPv6Address) and int(ip) == int(
        _AWS_IMDS_V6_ADDRESS
    )
    if is_aws_imds_v6:
        if resolved:
            raise ValueError(
                f"Hostname '{hostname}' resolves to the AWS IMDSv6 metadata address "
                "(fd00:ec2::254), which is not allowed for security reasons."
            )
        raise ValueError(
            "The AWS IMDSv6 metadata address (fd00:ec2::254) is not allowed for "
            "security reasons."
        )


def _is_private_ip(ip: "ipaddress.IPv4Address | ipaddress.IPv6Address") -> bool:
    """Loopback / RFC 1918 / ULA / IPv4-mapped equivalents - an intranet target."""
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(ip.is_private or ip.is_loopback)


def _pinned_ip_from_target(target: PinnedHttpTarget, original_url: str) -> str:
    """The address a pinned target will connect to."""
    host = urlparse(target.url).hostname or urlparse(original_url).hostname or ""
    return host


# Indirection so tests can substitute an offline client without touching the
# global ``httpx.AsyncClient`` (other libraries subclass / isinstance it).
_ASYNC_CLIENT_FACTORY = httpx.AsyncClient


async def resolve_ingestion_url(
    url: str,
    *,
    transport: Optional[httpx.AsyncBaseTransport] = None,
    max_redirects: int = INGESTION_MAX_REDIRECTS,
    timeout: float = INGESTION_HOP_TIMEOUT_SECONDS,
) -> ResolvedIngestionUrl:
    """
    Resolve a source URL for ingestion, vetting every redirect hop.

    content-core fetches URLs with its own DNS lookup and follows redirects
    itself, so validating the user-supplied URL once is not enough: a public
    host can 302 to ``http://169.254.169.254/`` (or rebind its DNS) after the
    check. This walks the redirect chain manually - each hop is DNS-pinned via
    ``prepare_pinned_http_target`` (which rejects link-local / cloud-metadata
    addresses and unresolvable names) and requested with
    ``follow_redirects=False`` - and returns the *final* URL, which the caller
    then hands to content-core. Private/loopback targets are allowed (this is
    a self-hosted app) but reported via ``is_private`` so the caller can keep
    intranet pages away from third-party extraction services.

    Network failures on a hop are not fatal here (content-core will surface
    them, and a remote engine such as Jina may still reach the page); only
    validation failures raise.

    Raises:
        ValueError: Invalid scheme, blocked or unresolvable address on any hop,
            or too many redirects.
    """
    current = url.strip()
    hops = 0
    client = _ASYNC_CLIENT_FACTORY(
        follow_redirects=False, timeout=timeout, transport=transport
    )
    try:
        while True:
            # Validates scheme/host, resolves DNS, rejects blocked addresses,
            # raises on unresolvable names.
            target = await prepare_pinned_http_target(current, "source")
            pinned_ip = _pinned_ip_from_target(target, current)

            location = await _probe_redirect(client, target)
            if location is None:
                try:
                    private = _is_private_ip(ipaddress.ip_address(pinned_ip))
                except ValueError:
                    private = False
                return ResolvedIngestionUrl(
                    url=current, ip=pinned_ip, is_private=private, hops=hops
                )

            hops += 1
            if hops > max_redirects:
                raise ValueError(
                    f"Too many redirects (more than {max_redirects}) while "
                    "resolving the source URL."
                )
            next_url = urljoin(current, location)
            if urlparse(next_url).scheme not in ("http", "https"):
                raise ValueError(
                    "Redirect to a non-http(s) URL is not allowed for source ingestion."
                )
            logger.debug(f"Source URL redirect hop {hops}: {current} -> {next_url}")
            current = next_url
    finally:
        await client.aclose()


async def _probe_redirect(
    client: httpx.AsyncClient, target: PinnedHttpTarget
) -> Optional[str]:
    """Return the Location of a redirect response for ``target``, else None."""
    request_kwargs: Dict[str, Any] = {
        "headers": target.headers,
        "extensions": target.extensions,
    }
    try:
        response = await client.head(target.url, **request_kwargs)
        if response.status_code in (405, 501):
            # Servers that reject HEAD: retry with a GET whose body is never read.
            async with client.stream("GET", target.url, **request_kwargs) as stream:
                if stream.is_redirect:
                    return stream.headers.get("location")
                return None
    except httpx.HTTPError as e:
        # Unreachable right now: nothing to follow. content-core reports the
        # failure (or a remote engine may still fetch it).
        logger.warning(
            f"Could not probe source URL for redirects ({type(e).__name__}); "
            "continuing with the validated URL."
        )
        return None
    if response.is_redirect:
        return response.headers.get("location")
    return None
