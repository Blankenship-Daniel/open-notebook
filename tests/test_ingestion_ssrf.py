"""
Tests for the ingestion SSRF guard (ON-02 / ON-17).

``resolve_ingestion_url`` walks a source URL's redirect chain itself - DNS
pinned, link-local/metadata addresses rejected on every hop - and returns the
final URL that content-core is allowed to fetch. DNS and HTTP are both mocked:
``socket.getaddrinfo`` via patch, HTTP via ``httpx.MockTransport``.
"""

import socket
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from open_notebook.utils.url_validation import (
    resolve_ingestion_url,
    validate_url,
)

pytestmark = pytest.mark.asyncio

DNS = {
    "public.example": "93.184.216.34",
    "other.example": "198.51.100.7",
    "evil.example": "169.254.169.254",
    "intranet.corp": "10.1.2.3",
    "aws6.example": "fd00:ec2::254",
}


def fake_getaddrinfo(host, port, *args, **kwargs):
    ip = DNS.get(host)
    if ip is None:
        raise socket.gaierror(8, "nodename nor servname provided")
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    return [(family, socket.SOCK_STREAM, 6, "", (ip, 0))]


def transport_for(routes):
    """
    Build a MockTransport. ``routes`` maps ``"host/path"`` (original Host
    header + path) to either a redirect Location string or a status int.
    """
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.headers.get("host") or request.url.host
        key = f"{host}{request.url.path}"
        calls.append((request.method, str(request.url), host))
        spec = routes.get(key, 200)
        if isinstance(spec, str):
            return httpx.Response(302, headers={"location": spec})
        return httpx.Response(spec)

    return httpx.MockTransport(handler), calls


@pytest.fixture(autouse=True)
def _dns():
    with patch(
        "open_notebook.utils.url_validation.socket.getaddrinfo",
        side_effect=fake_getaddrinfo,
    ):
        yield


class TestResolveIngestionUrl:
    async def test_no_redirect_returns_original(self):
        transport, calls = transport_for({})
        result = await resolve_ingestion_url(
            "https://public.example/page", transport=transport
        )
        assert result.url == "https://public.example/page"
        assert result.ip == "93.184.216.34"
        assert result.is_private is False
        assert result.hops == 0
        # The probe connected to the pinned IP with the original Host header
        assert calls == [("HEAD", "https://93.184.216.34/page", "public.example")]

    async def test_redirect_to_metadata_ip_rejected(self):
        transport, _ = transport_for(
            {"public.example/go": "http://169.254.169.254/latest/meta-data/"}
        )
        with pytest.raises(ValueError, match="Link-local"):
            await resolve_ingestion_url(
                "https://public.example/go", transport=transport
            )

    async def test_redirect_to_hostname_resolving_to_metadata_rejected(self):
        transport, _ = transport_for({"public.example/go": "http://evil.example/x"})
        with pytest.raises(ValueError, match="link-local"):
            await resolve_ingestion_url(
                "https://public.example/go", transport=transport
            )

    async def test_redirect_to_aws_imds_v6_rejected(self):
        transport, _ = transport_for({"public.example/go": "http://aws6.example/"})
        with pytest.raises(ValueError, match="IMDSv6"):
            await resolve_ingestion_url(
                "https://public.example/go", transport=transport
            )

    async def test_redirect_to_unresolvable_host_rejected(self):
        transport, _ = transport_for({"public.example/go": "http://nxdomain.example/"})
        with pytest.raises(ValueError, match="Could not resolve"):
            await resolve_ingestion_url(
                "https://public.example/go", transport=transport
            )

    async def test_unresolvable_initial_host_rejected(self):
        transport, _ = transport_for({})
        with pytest.raises(ValueError, match="Could not resolve"):
            await resolve_ingestion_url(
                "https://nxdomain.example/", transport=transport
            )

    async def test_redirect_to_non_http_scheme_rejected(self):
        transport, _ = transport_for({"public.example/go": "file:///etc/passwd"})
        with pytest.raises(ValueError, match="non-http"):
            await resolve_ingestion_url(
                "https://public.example/go", transport=transport
            )

    async def test_follows_public_redirect_chain(self):
        transport, calls = transport_for(
            {
                "public.example/a": "https://other.example/b",
                "other.example/b": "/c",  # relative Location
            }
        )
        result = await resolve_ingestion_url(
            "https://public.example/a", transport=transport
        )
        assert result.url == "https://other.example/c"
        assert result.hops == 2
        assert [c[2] for c in calls] == [
            "public.example",
            "other.example",
            "other.example",
        ]

    async def test_too_many_redirects(self):
        transport, _ = transport_for({"public.example/loop": "/loop"})
        with pytest.raises(ValueError, match="Too many redirects"):
            await resolve_ingestion_url(
                "https://public.example/loop", transport=transport, max_redirects=3
            )

    async def test_private_target_reported(self):
        transport, _ = transport_for({})
        result = await resolve_ingestion_url(
            "http://intranet.corp/wiki", transport=transport
        )
        assert result.is_private is True
        assert result.ip == "10.1.2.3"

    async def test_loopback_literal_reported_private(self):
        transport, _ = transport_for({})
        result = await resolve_ingestion_url(
            "http://127.0.0.1:8080/status", transport=transport
        )
        assert result.is_private is True
        assert result.url == "http://127.0.0.1:8080/status"

    async def test_metadata_literal_rejected_before_any_request(self):
        transport, calls = transport_for({})
        with pytest.raises(ValueError, match="Link-local"):
            await resolve_ingestion_url("http://169.254.169.254/", transport=transport)
        assert calls == []

    async def test_head_not_allowed_falls_back_to_get(self):
        seen = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request.method)
            if request.method == "HEAD":
                return httpx.Response(405)
            if request.headers.get("host") == "public.example":
                return httpx.Response(
                    302, headers={"location": "https://other.example/x"}
                )
            return httpx.Response(200)

        result = await resolve_ingestion_url(
            "https://public.example/doc", transport=httpx.MockTransport(handler)
        )
        assert seen[:2] == ["HEAD", "GET"]
        assert result.url == "https://other.example/x"

    async def test_network_error_keeps_validated_url(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        result = await resolve_ingestion_url(
            "https://public.example/down", transport=httpx.MockTransport(handler)
        )
        assert result.url == "https://public.example/down"
        assert result.hops == 0


class TestValidateUrlPurpose:
    async def test_provider_purpose_allows_unresolvable(self):
        await validate_url("https://nxdomain.example", "azure")

    async def test_source_purpose_rejects_unresolvable(self):
        with pytest.raises(ValueError, match="Could not resolve"):
            await validate_url("https://nxdomain.example", "source", purpose="source")

    async def test_source_purpose_accepts_resolvable(self):
        await validate_url("https://public.example/x", "source", purpose="source")

    async def test_source_purpose_still_blocks_metadata(self):
        with pytest.raises(ValueError, match="link-local"):
            await validate_url("https://evil.example/x", "source", purpose="source")


class TestContentProcessEngineOverride:
    """graphs/source.content_process forces the local engine for private targets."""

    async def _run(self, resolved, engine_setting):
        from open_notebook.utils.url_validation import ResolvedIngestionUrl

        source_graph = pytest.importorskip("open_notebook.graphs.source")

        settings = MagicMock()
        settings.default_content_processing_engine_url = engine_setting
        settings.default_content_processing_engine_doc = None
        settings.docling_ocr = None
        settings.docling_formulas = None
        settings.docling_vision = None

        defaults = MagicMock()
        defaults.default_speech_to_text_model = None
        manager = MagicMock()
        manager.get_defaults = AsyncMock(return_value=defaults)

        extraction = MagicMock(title="Page", content="hello world")
        extract = AsyncMock(return_value=extraction)

        with (
            patch.object(
                source_graph.ContentSettings,
                "get_instance",
                new=AsyncMock(return_value=settings),
            ),
            patch.object(source_graph, "ModelManager", return_value=manager),
            patch.object(
                source_graph,
                "resolve_ingestion_url",
                new=AsyncMock(return_value=ResolvedIngestionUrl(**resolved)),
            ),
            patch.object(source_graph, "extract_content", new=extract),
            patch.object(source_graph, "engine_runtime_missing", return_value=None),
        ):
            await source_graph.content_process(
                {"content_state": {"url": "http://intranet.corp/wiki"}}  # type: ignore[arg-type]
            )
        assert extract.await_args is not None
        return extract.await_args.kwargs

    async def test_private_target_forces_simple_engine(self):
        kwargs = await self._run(
            {
                "url": "http://intranet.corp/wiki",
                "ip": "10.1.2.3",
                "is_private": True,
                "hops": 0,
            },
            engine_setting="auto",
        )
        assert kwargs["config"].url_engine == "simple"

    async def test_private_target_respects_explicit_engine(self):
        kwargs = await self._run(
            {
                "url": "http://intranet.corp/wiki",
                "ip": "10.1.2.3",
                "is_private": True,
                "hops": 0,
            },
            engine_setting="jina",
        )
        assert kwargs["config"].url_engine == "jina"

    async def test_public_target_keeps_auto(self):
        kwargs = await self._run(
            {
                "url": "https://public.example/final",
                "ip": "93.184.216.34",
                "is_private": False,
                "hops": 1,
            },
            engine_setting=None,
        )
        assert kwargs["config"].url_engine == "auto"
        # content-core receives the final (post-redirect) URL
        assert kwargs["url"] == "https://public.example/final"

    async def test_rejected_url_raises_value_error(self):
        source_graph = pytest.importorskip("open_notebook.graphs.source")
        with (
            patch.object(
                source_graph.ContentSettings,
                "get_instance",
                new=AsyncMock(side_effect=RuntimeError("no db")),
            ),
            patch.object(
                source_graph, "ModelManager", side_effect=RuntimeError("no db")
            ),
            patch.object(
                source_graph,
                "resolve_ingestion_url",
                new=AsyncMock(
                    side_effect=ValueError("Link-local addresses are not allowed")
                ),
            ),
        ):
            with pytest.raises(ValueError, match="Source URL rejected: Link-local"):
                await source_graph.content_process(
                    # A public URL that passes the first-hop guard; the resolver
                    # (mocked) rejects where its redirect chain ends up.
                    {"content_state": {"url": "https://public.example/redirects"}}  # type: ignore[arg-type]
                )
