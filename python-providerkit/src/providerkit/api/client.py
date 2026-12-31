"""Ask a public address, and nothing else.

The address comes from a form, not from a developer. Whoever fills it in must not be able to
reach the services that only this machine can see, such as a database or the metadata of a cloud
provider.
"""

import base64
import ipaddress
import socket
import time
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import (
    parse_qsl,
    quote,
    quote_plus,
    urlencode,
    urljoin,
    urlsplit,
    urlunsplit,
)

import requests
from providerkit.kit.retry import (
    RateLimitError,
    call_with_rate_limit,
    is_rate_limited,
    retry_after_seconds,
)
from requests.adapters import HTTPAdapter
from requests.utils import get_environ_proxies, select_proxy
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import NewConnectionError
from urllib3.util.connection import create_connection

from .description import Authentication

_CHUNK = 1 << 16
_REDIRECTS = (301, 302, 303, 307, 308)
_MAX_REDIRECTS = 5
_PRIVATE_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".intranet",
    ".lan",
    ".home.arpa",
)
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class ApiError(Exception):
    """The API did not give a usable answer. The message never holds the key."""


class UnreachableApi(ApiError):
    """The API did not answer in time, is down, or asks to come back later."""


class ForbiddenAddress(ApiError):
    """The address is not one of the public internet."""


class _Unavailable(Exception):
    """A failure that may not last."""


@dataclass(frozen=True)
class Answer:
    status: int
    content: bytes
    #: Address that finally answered, after the redirections.
    url: str


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.partition("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        # These hold an IPv4 address, which is the one really reached.
        inner = ip.ipv4_mapped or ip.sixtofour
        if ip in _NAT64:
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return is_public(str(inner))
        if ip.teredo is not None:
            return False
    return ip.is_global and not ip.is_multicast


def _public_addresses(host, port):
    addresses = [
        item[4][0] for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ]
    if not addresses or not all(is_public(address) for address in addresses):
        raise ForbiddenAddress(f"{host} is not on the public internet.")
    return addresses


def _guarded(base, trusted):
    class Connection(base):
        """Connects to the very address that was checked: a name could change in between."""

        def _new_conn(self):
            if self.host in trusted:
                return super()._new_conn()
            try:
                addresses = _public_addresses(self.host, self.port)
            except OSError as error:
                raise NewConnectionError(self, f"unknown host: {error}") from error
            for address in addresses:
                try:
                    return create_connection(
                        (address, self.port),
                        self.timeout,
                        source_address=self.source_address,
                        socket_options=self.socket_options,
                    )
                except OSError as error:
                    failure = error
            raise NewConnectionError(self, f"cannot connect: {failure}") from failure

    return Connection


class _Adapter(HTTPAdapter):
    def __init__(self, trusted):
        self._pools = {
            "http": type(
                "Pool",
                (HTTPConnectionPool,),
                {"ConnectionCls": _guarded(HTTPConnection, trusted)},
            ),
            "https": type(
                "Pool",
                (HTTPSConnectionPool,),
                {"ConnectionCls": _guarded(HTTPSConnection, trusted)},
            ),
        }
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = self._pools


class Client:
    """Asks one API. ``trusted_hosts`` may be private, or without https.

    Behind an HTTP proxy, the proxy finds the address and connects: this client then refuses
    what it can recognize, and the rules of the proxy do the rest.
    """

    def __init__(  # nosec B107
        self,
        auth: Authentication,
        secret: str = "",
        headers: Mapping[str, str] | None = None,
        *,
        trusted_hosts: frozenset[str] = frozenset(),
        max_bytes: int = 200 << 20,
        timeout: float = 60,
        max_duration: float = 600,
        attempts: int = 3,
        max_wait: float = 60,
    ):
        if auth.kind != "none" and not secret:
            raise ApiError("This API needs a key, and none is recorded.")
        if any(char in secret for char in "\r\n"):
            raise ApiError("The key holds a line break.")
        self.auth, self.secret = auth, secret
        self.headers = dict(headers or {})
        self.trusted_hosts = trusted_hosts
        self.max_bytes, self.timeout, self.max_duration = (
            max_bytes,
            timeout,
            max_duration,
        )
        self.attempts, self.max_wait = attempts, max_wait
        self.session = requests.Session()
        # Without this, requests would add the passwords of the .netrc file of the server.
        self.session.auth = lambda request: request
        for scheme in ("http://", "https://"):
            self.session.mount(scheme, _Adapter(trusted_hosts))

    def __enter__(self):
        return self

    def __exit__(self, *_exc_info):
        self.session.close()

    def get(self, url: str, params: Mapping[str, str] | None = None) -> Answer:
        """The answer to a request, whatever its status below 500."""
        for attempt in range(1, self.attempts + 1):
            try:
                return call_with_rate_limit(
                    lambda: self._follow(url, params),
                    max_wait=self.max_wait,
                    attempts=self.attempts,
                    default_wait=5,
                    limited=lambda answer: False,  # _refuse() has said so already.
                )
            except RateLimitError as error:
                raise UnreachableApi(
                    f"{public_address(url)}: too many requests. {error}"
                ) from None
            except _Unavailable as error:
                if attempt == self.attempts:
                    raise UnreachableApi(f"{public_address(url)}: {error}") from None
                time.sleep(2**attempt)
        raise AssertionError("unreachable")

    def _follow(self, url, params):
        """Follow the redirections one by one, to check each address."""
        origin = _origin(url)
        for hop in range(_MAX_REDIRECTS + 1):
            self._check(url)
            headers, query = dict(self.headers), dict(params or {}) if hop == 0 else {}
            if _origin(url) == origin:
                self._sign(headers, query)
            elif hop:
                headers = {}  # A header may hold something meant for the first host only.
            answer, location = self._send(url, headers, query)
            if location is None:
                return answer
            url = urljoin(url, location)
            if self.secret and _origin(url) != origin:
                url = self._url_without_secret(url)
        raise ApiError(f"{public_address(url)}: too many redirections.")

    def _sign(self, headers, query):
        kind = self.auth.kind
        if kind == "query":
            query[self.auth.name] = self.secret
        elif kind == "header":
            headers[self.auth.name] = self.secret
        elif kind == "bearer":
            headers["Authorization"] = f"Bearer {self.secret}"
        elif kind == "basic":
            user, _, password = self.secret.partition(":")
            headers["Authorization"] = requests.auth._basic_auth_str(user, password)

    def _check(self, url):
        try:
            parts = urlsplit(url)
            host, port = parts.hostname, parts.port
        except ValueError:
            raise ForbiddenAddress("The address is not valid.") from None
        if host in self.trusted_hosts and parts.scheme in ("http", "https"):
            return
        if parts.scheme != "https" or not host:
            raise ForbiddenAddress(
                f"{public_address(url)}: only https addresses are allowed."
            )
        name = host.rstrip(".").lower()
        try:
            literal = is_public(name)
        except ValueError:
            literal = None
        if literal is False or (
            literal is None and ("." not in name or name.endswith(_PRIVATE_SUFFIXES))
        ):
            raise ForbiddenAddress(f"{host} is not on the public internet.")
        if select_proxy(url, get_environ_proxies(url)):
            try:
                _public_addresses(name, port or 443)
            except OSError:
                pass  # Only the proxy knows this name.

    def _send(self, url, headers, query):
        deadline = time.monotonic() + self.max_duration
        try:
            with self.session.get(
                url,
                params=query,
                headers=headers,
                stream=True,
                timeout=self.timeout,
                allow_redirects=False,
            ) as response:
                if response.status_code in _REDIRECTS and response.headers.get(
                    "Location"
                ):
                    return None, response.headers["Location"]
                if response.status_code >= 500 or response.status_code == 429:
                    self._refuse(response)
                content = bytearray()
                for chunk in response.iter_content(_CHUNK):
                    content += chunk
                    if len(content) > self.max_bytes:
                        raise ApiError(
                            f"{public_address(url)}: larger than {self.max_bytes} bytes."
                        )
                    if time.monotonic() > deadline:
                        raise UnreachableApi(
                            f"{public_address(url)}: longer than {self.max_duration} s."
                        )
                return Answer(response.status_code, bytes(content), url), None
        except requests.exceptions.ProxyError:
            raise ApiError(
                f"{public_address(url)}: the proxy of this server refuses it."
            ) from None
        except requests.exceptions.SSLError:
            raise ApiError(
                f"{public_address(url)}: its certificate is not valid."
            ) from None
        except requests.exceptions.Timeout:
            raise _Unavailable("no answer in time.") from None
        except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError):
            # Their messages hold the whole address, key included.
            raise _Unavailable("cannot connect, or the connection was lost.") from None
        except requests.RequestException as error:
            raise ApiError(f"{public_address(url)}: {type(error).__name__}.") from None

    @staticmethod
    def _refuse(response):
        if is_rate_limited(response):
            wait = retry_after_seconds(response)
            raise RateLimitError(retry_after=5 if wait is None else wait)
        raise _Unavailable(f"HTTP {response.status_code}")

    def clean(self, text: str) -> str:
        """``text`` without the key, for what an API may repeat."""
        if not self.secret:
            return text
        for form in self._secret_forms():
            text = text.replace(form, "•••")
        return text

    def _secret_forms(self) -> set[str]:
        token = base64.b64encode(self.secret.encode()).decode()
        return {
            self.secret,
            quote(self.secret, safe=""),
            quote_plus(self.secret),
            token,
        }

    def _url_without_secret(self, url: str) -> str:
        """Drop the key from a cross-origin address before it is asked."""
        forms = {form for form in self._secret_forms() if form}
        parts = urlsplit(url)
        query = parse_qsl(parts.query, keep_blank_values=True)
        kept = [
            (name, value)
            for name, value in query
            if value not in forms and name != self.auth.name
        ]
        cleaned = (
            url
            if kept == query
            else urlunsplit(
                (
                    parts.scheme,
                    parts.netloc,
                    parts.path,
                    urlencode(kept),
                    parts.fragment,
                )
            )
        )
        if any(form in cleaned for form in forms):
            raise ApiError("The redirection holds the key.")
        return cleaned


def _origin(url):
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port


def public_address(url):
    """The address without its parameters, which may hold a key."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"
