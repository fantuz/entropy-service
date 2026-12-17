"""Bounded, verified, read-only polling of the server's existing health API."""
import errno
import http.client
import ipaddress
import json
import math
import os
import random
import selectors
import socket
import ssl
import stat
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

from .model import safe_text
from .metrics import MAX_METRICS_BYTES, MetricsError, parse_metrics


MAX_HEALTH_BYTES = 65536
MAX_METRICS_CA_BYTES = 1 << 20
_MAX_DIAL_ADDRESSES = 16
LOCAL_HEALTH_URLS = ("http://127.0.0.1:6061",
                     "https://127.0.0.1:8443", "https://[::1]:8443",
                     "http://127.0.0.1:8080", "http://[::1]:8080")
_DISCOVERY_IO_TIMEOUT = 1.0
_STOP_JOIN_TIMEOUT = .2
_CONTEXT_UNSET = object()
_TEXT_FIELDS = ("rng_source", "rng_drbg", "rng_version", "last_reseed_at", "last_reseed_error")
_NUMBER_FIELDS = ("reseed_age_ms", "reseed_failures_total", "reseed_interval_ms", "max_reseed_age_ms")


class HealthError(ValueError):
    """A response cannot safely describe current server health."""


class UntrustedHostError(HealthError):
    """The server rejected the requested DNS authority before routing."""


def normalize_url(value):
    if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(c) <= 32 or ord(c) == 127 for c in value):
        raise ValueError("Enter a complete HTTP(S) server base URL")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError as error:
        raise ValueError("Enter a valid HTTP(S) server base URL") from error
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or parts.password is not None or "?" in value or "#" in value or "\\" in value
            or port is not None and not 1 <= port <= 65535):
        raise ValueError("Use HTTP(S) without credentials, query parameters or fragments")
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def normalize_metrics_url(value):
    """Validate an exact canonical Prometheus endpoint without guessing a port."""
    endpoint = normalize_url(value)
    path = urlsplit(endpoint).path
    if path != "/metrics" and not path.endswith("/metrics"):
        raise ValueError("Enter the complete canonical metrics URL ending in /metrics")
    return endpoint


def listener_health_url(descriptor, secure, *, allow_private=True):
    """Map validated listener settings to the preferred loopback health URL.

    New servers keep operational routes on private HTTP by default. Older
    descriptions, or an explicit empty private listener, retain the public
    HTTP/HTTPS health location. A caller with an HTTPS-only trust policy can
    opt out of the plaintext private suggestion.
    """
    settings = descriptor.get("settings", {}) if isinstance(descriptor, dict) else {}
    if not isinstance(settings, dict):
        return ""
    private = settings.get("private_http_address")
    if allow_private and isinstance(private, str) and private:
        address, secure = private, False
    else:
        address = settings.get("https_address" if secure else "http_address", "")
    if not isinstance(address, str):
        return ""
    try:
        target = urlsplit("//" + address)
        port = target.port
        if not port:
            return ""
        host = target.hostname or "127.0.0.1"
        host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
        if ":" in host:
            host = "[" + host + "]"
        return f"{'https' if secure else 'http'}://{host}:{port}"
    except ValueError:
        return ""


def is_loopback_url(url):
    """Return whether a valid health URL uses a literal IPv4 or IPv6 loopback."""
    try:
        host = urlsplit(normalize_url(url)).hostname
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _json_pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise HealthError("Duplicate health field")
        value[key] = item
    return value


def _json_constant(_value):
    raise HealthError("Non-finite health value")


def _decode(data):
    try:
        value = json.loads(data, object_pairs_hook=_json_pairs, parse_constant=_json_constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise HealthError("Invalid health JSON") from error
    if not isinstance(value, dict):
        raise HealthError("Expected a health object")
    return value


def _ready(value, code):
    ready = value.get("ready")
    if (type(ready) is not bool or code != (200 if ready else 503)
            or value.get("status") != ("ok" if ready else "degraded")):
        raise HealthError("Inconsistent readiness response")
    if value.get("seed_state") not in ("fresh", "failed", "stale"):
        raise HealthError("Invalid seed state")
    if value.get("on_reseed_failure") not in ("stop", "continue") or type(value.get("generation_allowed")) is not bool:
        raise HealthError("Invalid generation policy")
    if ready and (value["seed_state"] != "fresh" or not value["generation_allowed"]):
        raise HealthError("Inconsistent generator state")
    result = {key: value[key] for key in ("seed_state", "on_reseed_failure", "generation_allowed")}
    for key in _TEXT_FIELDS:
        item = value.get(key)
        if item is None and key not in ("rng_source", "rng_drbg"):
            continue
        if not isinstance(item, str) or len(item) > 2048:
            raise HealthError("Invalid health text")
        result[key] = safe_text(item)
    for key in _NUMBER_FIELDS:
        item = value.get(key)
        if item is None and key not in ("reseed_age_ms", "reseed_failures_total"):
            continue
        if type(item) is not int or not 0 <= item < 1 << 64:
            raise HealthError("Invalid health count")
        result[key] = item
    return result


class _Control:
    def __init__(self):
        self.lock = threading.Lock()
        self.cancelled = threading.Event()
        self.connection = None
        self.socket = None
        self.connecting = set()
        self.deadline = None
        self.request_generation = 0

    def dial_opened(self, sock):
        with self.lock:
            self.connecting.add(sock)
            cancelled = self.cancelled.is_set()
        if cancelled:
            self.abort()
            raise TimeoutError("Health request cancelled")

    def dial_closed(self, sock):
        with self.lock:
            self.connecting.discard(sock)
        sock.close()

    def dial_connected(self, sock):
        with self.lock:
            self.connecting.discard(sock)
            self.socket = sock
        if self.cancelled.is_set():
            self.abort()
            raise TimeoutError("Health request cancelled")

    def connection_opened(self, connection):
        with self.lock:
            self.connection = connection
            self.socket = None
            cancelled = self.cancelled.is_set()
        if cancelled:
            self.abort()
            raise OSError("Health request cancelled")

    def socket_opened(self, connection):
        with self.lock:
            self.socket = connection.sock
        if self.cancelled.is_set():
            self.abort()
            raise OSError("Health request cancelled")

    def begin_request(self, timeout):
        with self.lock:
            if self.cancelled.is_set():
                raise TimeoutError("Health request cancelled")
            self.request_generation += 1
            self.deadline = time.monotonic() + timeout
            return self.request_generation

    def end_request(self, token):
        with self.lock:
            if token == self.request_generation:
                self.request_generation += 1

    def _cancel_locked(self):
        self.cancelled.set()
        connection = self.connection
        active = self.socket or (connection.sock if connection else None)
        sockets = set(self.connecting)
        if active is not None:
            sockets.add(active)
        return connection, sockets

    def abort_request(self, token):
        with self.lock:
            if token != self.request_generation:
                return
            active = self._cancel_locked()
        self._close_active(*active)

    def abort(self):
        with self.lock:
            self.request_generation += 1
            active = self._cancel_locked()
        self._close_active(*active)

    @staticmethod
    def _close_active(connection, sockets):
        for active in sockets:
            try:
                active.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            active.close()
        if connection is not None:
            connection.close()


def _addresses(host, port):
    """Keep resolver preference, but do not put every IPv6 address before IPv4."""
    families = {}
    seen = set()
    for item in socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM):
        family, kind, protocol, _name, address = item
        if family not in (socket.AF_INET, socket.AF_INET6):
            continue
        group = families.setdefault(family, [])
        if len(group) >= _MAX_DIAL_ADDRESSES:
            continue
        key = family, kind, protocol, address
        if key not in seen:
            seen.add(key)
            group.append(item)
    ordered = []
    while len(ordered) < _MAX_DIAL_ADDRESSES and any(families.values()):
        for group in families.values():
            if group and len(ordered) < _MAX_DIAL_ADDRESSES:
                ordered.append(group.pop(0))
    return ordered


def _connect(address, timeout, source_address, control):
    """Race a bounded address list without a thread per address or family.

    Windows can wait for an IPv6 refusal even when IPv4 is immediately usable.
    A small stagger lets the other family connect within the same I/O deadline.
    getaddrinfo itself remains an OS operation that Python cannot preempt.
    """
    deadline = min(time.monotonic() + timeout, control.deadline or float("inf"))
    candidates = iter(_addresses(*address))
    pending = set()
    winner = None
    connected = False
    next_attempt = time.monotonic()
    stagger = min(.2, timeout / 2)
    exhausted = False
    in_progress = {errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY, errno.EINTR,
                   10035, 10036, 10037}  # Winsock's nonblocking connect results.
    last_error = None
    try:
        with selectors.DefaultSelector() as selector:
            while time.monotonic() < deadline and not control.cancelled.is_set():
                now = time.monotonic()
                if not exhausted and (not pending or now >= next_attempt):
                    item = next(candidates, None)
                    if item is None:
                        exhausted = True
                    else:
                        family, kind, protocol, _name, target = item
                        try:
                            sock = socket.socket(family, kind, protocol)
                        except OSError as error:
                            last_error = error
                            next_attempt = now
                            continue
                        pending.add(sock)
                        control.dial_opened(sock)
                        try:
                            sock.setblocking(False)
                            if source_address:
                                sock.bind(source_address)
                            code = sock.connect_ex(target)
                            if code == 0:
                                winner = sock
                                break
                            if code not in in_progress:
                                raise OSError(code, "Health connection failed")
                            selector.register(sock, selectors.EVENT_WRITE)
                            next_attempt = now + stagger
                        except OSError as error:
                            last_error = error
                            pending.discard(sock)
                            control.dial_closed(sock)
                            next_attempt = now
                if exhausted and not pending:
                    if last_error:
                        raise last_error
                    raise OSError("No usable health endpoint address")
                wait = max(0, min(.05, deadline - time.monotonic(),
                                  next_attempt - time.monotonic() if not exhausted else .05))
                try:
                    events = selector.select(wait)
                except (OSError, ValueError):
                    if control.cancelled.is_set():
                        raise TimeoutError("Health request cancelled")
                    raise
                for key, _mask in events:
                    if control.cancelled.is_set():
                        raise TimeoutError("Health request cancelled")
                    sock = key.fileobj
                    code = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                    selector.unregister(sock)
                    if code == 0:
                        winner = sock
                        break
                    last_error = OSError(code, "Health connection failed")
                    pending.discard(sock)
                    control.dial_closed(sock)
                    next_attempt = time.monotonic()
                if winner is not None:
                    break
        if winner is None or control.cancelled.is_set() or time.monotonic() >= deadline:
            raise TimeoutError("Health connection timed out or was cancelled")
        winner.settimeout(max(.001, deadline - time.monotonic()))
        control.dial_connected(winner)
        connected = True
        return winner
    finally:
        for sock in pending:
            if sock is not winner or not connected or control.cancelled.is_set():
                control.dial_closed(sock)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, _request, _file, _code, _message, _headers, _newurl):
        return None


def _opener(control, context, direct):
    class Connection(http.client.HTTPConnection):
        def connect(self):
            super().connect()
            control.socket_opened(self)

    class TLSConnection(http.client.HTTPSConnection):
        def connect(self):
            # Retain urllib's CONNECT tunnel handling, then register the SSL
            # socket before its handshake so Disconnect can interrupt it too.
            http.client.HTTPConnection.connect(self)
            self.sock = self._context.wrap_socket(self.sock,
                                                  server_hostname=self._tunnel_host or self.host,
                                                  do_handshake_on_connect=False)
            control.socket_opened(self)
            self.sock.do_handshake()

    def connection(kind, host, **kwargs):
        result = kind(host, **kwargs)
        result._create_connection = lambda address, timeout, source_address=None: _connect(address, timeout, source_address, control)
        control.connection_opened(result)
        return result

    class HTTP(urllib.request.HTTPHandler):
        def http_open(self, request):
            return self.do_open(lambda host, **kw: connection(Connection, host, **kw), request)

    class HTTPS(urllib.request.HTTPSHandler):
        def __init__(self):
            # Python 3.13+ otherwise loads an implicit system trust context here,
            # even for HTTP polls. TLS uses our already initialized/reused context.
            urllib.request.AbstractHTTPHandler.__init__(self)

        def https_open(self, request):
            return self.do_open(lambda host, **kw: connection(TLSConnection, host, **kw), request,
                                context=context)

    # Automatically selected listeners must stay on loopback even on machines
    # with a system-wide proxy. Manual connections use normal proxy settings.
    proxy = urllib.request.ProxyHandler({} if direct else None)
    return urllib.request.build_opener(proxy, HTTP(), HTTPS(), _NoRedirect())


def _read(opener, url, timeout, control):
    token = control.begin_request(timeout)
    timer = threading.Timer(timeout, control.abort_request, args=(token,))
    timer.daemon = True
    timer.start()
    try:
        return _read_response(opener, url, timeout)
    finally:
        # A canceled Timer may already be executing. Invalidate its generation
        # before the next endpoint starts, so it cannot close that connection.
        control.end_request(token)
        timer.cancel()


def _read_response(opener, url, timeout):
    request = urllib.request.Request(url, headers={"Accept": "application/json", "Cache-Control": "no-cache"})
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        response = error  # A 503 readiness body is useful, not a transport failure.
    with response:
        code = response.status
        if code == 421:
            raise UntrustedHostError("Server rejected the HTTP Host")
        if code not in (200, 503):
            raise HealthError("Unexpected health HTTP status")
        if response.headers.get_content_type() != "application/json":
            raise HealthError("Health response is not JSON")
        length = response.headers.get("Content-Length")
        if length is not None and (not length.isdecimal() or int(length) > MAX_HEALTH_BYTES):
            raise HealthError("Health response exceeds 64 KiB")
        data = response.read(MAX_HEALTH_BYTES + 1)
        if len(data) > MAX_HEALTH_BYTES:
            raise HealthError("Health response exceeds 64 KiB")
        return code, _decode(data)


def _read_metrics(opener, url, timeout, control):
    token = control.begin_request(timeout)
    timer = threading.Timer(timeout, control.abort_request, args=(token,))
    timer.daemon = True
    timer.start()
    try:
        request = urllib.request.Request(url, headers={
            "Accept": "text/plain; version=0.0.4", "Cache-Control": "no-cache",
        })
        try:
            response = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            code = response.status
            if code == 421:
                raise UntrustedHostError("Server rejected the HTTP Host")
            if code in (401, 403, 404):
                return code, ()
            if code != 200:
                raise MetricsError("Unexpected metrics HTTP status")
            if response.headers.get_content_type() not in ("text/plain", "application/openmetrics-text"):
                raise MetricsError("Metrics response is not Prometheus text")
            length = response.headers.get("Content-Length")
            if length is not None and (not length.isdecimal() or int(length) > MAX_METRICS_BYTES):
                raise MetricsError("Metrics response exceeds 128 KiB")
            data = response.read(MAX_METRICS_BYTES + 1)
            if len(data) > MAX_METRICS_BYTES:
                raise MetricsError("Metrics response exceeds 128 KiB")
            return code, parse_metrics(data)
    finally:
        control.end_request(token)
        timer.cancel()


def _empty(url, state="disconnected", error="", listener="unknown"):
    return {"url": url, "state": state, "fresh": False, "listener": listener,
            "live": None, "ready": None, "health": {}, "checked_at": None, "error": error}


def _tls_context(url, ca_file):
    context = ssl.create_default_context() if urlsplit(url).scheme == "https" else None
    if context is not None and ca_file:
        context.load_verify_locations(cafile=ca_file)
    return context


def _read_metrics_ca_file(ca_file):
    """Read only a bounded regular file without waiting on a FIFO."""
    if not stat.S_ISREG(os.stat(ca_file).st_mode):
        raise ValueError("The metrics CA path must name a regular file")
    flags = os.O_RDONLY
    for name in ("O_BINARY", "O_CLOEXEC", "O_NONBLOCK", "O_NOCTTY"):
        flags |= getattr(os, name, 0)
    descriptor = os.open(ca_file, flags)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("The metrics CA path must name a regular file")
        chunks = []
        remaining = MAX_METRICS_CA_BYTES + 1
        while remaining:
            chunk = os.read(descriptor, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _metrics_tls_context(url, ca_file):
    """Add a bounded PEM bundle to default trust for metrics HTTPS only."""
    if urlsplit(url).scheme != "https" or not ca_file:
        return _tls_context(url, None)
    certificates = _read_metrics_ca_file(ca_file)
    if len(certificates) > MAX_METRICS_CA_BYTES:
        raise ValueError("The metrics CA certificate exceeds 1 MiB")
    certificates = certificates.decode("ascii")
    if "PRIVATE KEY-----" in certificates.upper():
        raise ValueError("The metrics CA file must not contain a private key")
    context = _tls_context(url, None)
    context.load_verify_locations(cadata=certificates)
    return context


def _ca_error(url):
    result = _empty(url, "tls-error", "The CA certificate could not be loaded. Check the --health-ca file.", "tls-unverified")
    result["checked_at"] = time.time()
    return result


def _poll_delay(interval, failures):
    """Return a jittered healthy cadence or bounded consecutive-error backoff.

    The production five-second cadence backs off through 5, 10, 20 and 30
    seconds. Smaller explicit test intervals retain the same proportions; an
    interval above 30 seconds is never shortened. Error jitter is clamped
    between the configured cadence and the final backoff cap, so a failing
    endpoint is neither retried more aggressively than the former poller nor
    delayed beyond its cap.
    """
    if failures:
        multiplier = (1, 2, 4, 6)[min(failures, 4) - 1]
        cap = max(interval, min(30.0, interval * 6))
        base = min(cap, interval * multiplier)
    else:
        base = interval
    delay = base * random.uniform(.8, 1.2)
    return min(cap, max(interval, delay)) if failures else delay


def _join_worker(thread):
    """Briefly drain a cancelled worker without trusting OS I/O to be cancellable."""
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=_STOP_JOIN_TIMEOUT)


def _fetch(url, timeout, control, context, *, direct=False):
    result = _empty(url)
    try:
        opener = _opener(control, context, direct)
        code, live = _read(opener, url + "/live", timeout, control)
        if code != 200 or live.get("status") != "ok":
            raise HealthError("Unexpected liveness response")
        code, ready = _read(opener, url + "/ready", timeout, control)
        health = _ready(ready, code)
        if control.cancelled.is_set():
            raise OSError("Health request cancelled")
        result.update(state="ready" if ready["ready"] else "degraded", fresh=True,
                      listener="reachable", live=True, ready=ready["ready"], health=health)
    except UntrustedHostError:
        result.update(
            state="untrusted-host",
            listener="reachable",
            error=("The server rejected this DNS Host (HTTP 421). Add the exact name to "
                   "entropy-server -trusted-hosts, or connect with a literal IP address."),
        )
    except HealthError:
        result.update(state="invalid", listener="reachable", error="The endpoint returned an invalid health response.")
    except (OSError, ValueError, http.client.HTTPException) as error:
        reason = error.reason if isinstance(error, urllib.error.URLError) else error
        # A non-TLS service on port 8443 can cause an SSL protocol error. Only
        # an actual certificate rejection prevents discovery of a local HTTP service.
        if isinstance(reason, ssl.SSLCertVerificationError) or (not direct and isinstance(reason, ssl.SSLError)):
            result.update(state="tls-error", listener="tls-unverified", error="TLS certificate verification failed; use a trusted server identity or supply its CA certificate.")
        else:
            result.update(state="unavailable", listener="unreachable", error="The health endpoint could not be reached.")
    finally:
        control.abort()
    result["checked_at"] = time.time()
    return result


def fetch_health(url, ca_file=None, timeout=2.0):
    """One bounded health observation; redirects and TLS bypasses are unsupported."""
    url = normalize_url(url)
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not .05 <= timeout <= 10:
        raise ValueError("Health timeout must be 0.05–10 seconds")
    if ca_file and urlsplit(url).scheme != "https":
        raise ValueError("A CA certificate is only used with an HTTPS health URL")
    try:
        context = _tls_context(url, ca_file)
    except (OSError, ValueError, ssl.SSLError):
        return _ca_error(url)
    return _fetch(url, timeout, _Control(), context)


class HealthSession:
    """Poll an explicit URL or discover one local listener on the polling worker."""
    def __init__(self, url, ca_file=None, interval=2.0, timeout=2.0, *, direct=False):
        self.url = normalize_url(url) if url is not None else None
        self._direct = direct or self.url is None
        if direct and self.url is not None and not is_loopback_url(self.url):
            raise ValueError("Direct health polling requires a numeric loopback address")
        if ca_file is not None:
            if not isinstance(ca_file, (str, os.PathLike)) or len(os.fspath(ca_file)) > 4096 or "\0" in os.fspath(ca_file):
                raise ValueError("Select a CA certificate file")
        if ca_file and self.url is not None and urlsplit(self.url).scheme != "https":
            raise ValueError("A CA certificate is only used with an HTTPS health URL")
        if type(interval) not in (int, float) or not math.isfinite(interval) or not .05 <= interval <= 60:
            raise ValueError("Health interval must be 0.05–60 seconds")
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not .05 <= timeout <= 10:
            raise ValueError("Health timeout must be 0.05–10 seconds")
        self.ca_file, self.interval, self.timeout = ca_file, interval, timeout
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._control = None
        self._generation = 0
        self._revision = 0
        self._value = _empty(self.url)
        self._observed = None

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise RuntimeError("The previous health request is still running or stopping")
            self._stop.clear()
            self._generation += 1
            generation = self._generation
            self._value = _empty(self.url, "discovering" if self.url is None else "checking")
            self._observed = None
            self._revision += 1
            self._thread = threading.Thread(target=self._run, args=(generation,), daemon=True,
                                            name="entropy-gui-health")
            self._thread.start()

    def _observe(self, generation, url, context, timeout):
        control = _Control()
        with self._lock:
            if generation != self._generation:
                return None, context
            self._control = control
        if context is _CONTEXT_UNSET:
            # Trust loading is outside the network deadline. Reuse the context
            # across requests, and reload it after an explicit reconnect.
            try:
                context = _tls_context(url, self.ca_file)
            except (OSError, ValueError, ssl.SSLError):
                return _ca_error(url), context
        if control.cancelled.is_set():
            return None, context
        return _fetch(url, timeout, control, context, direct=self._direct), context

    def _discover(self, generation):
        trust_failure = False
        context = _CONTEXT_UNSET
        timeout = min(self.timeout, _DISCOVERY_IO_TIMEOUT)
        for url in LOCAL_HEALTH_URLS:
            if urlsplit(url).scheme == "http":
                if trust_failure or self.ca_file:
                    continue
                context = None
            elif context is None:
                context = _CONTEXT_UNSET
            value, context = self._observe(generation, url, context, timeout)
            if value is None or value["fresh"]:
                return value, context
            if value["state"] == "tls-error":
                if context is _CONTEXT_UNSET:
                    return _ca_error(None), context
                trust_failure = True
        if trust_failure:
            detail = "Local HTTPS certificate verification failed. Check the server CA (--health-ca) and the hostname in the certificate."
            if not self.ca_file:
                detail += " If you use local HTTP, enter http://127.0.0.1:8080 and click Connect."
            value = _empty(None, "tls-error", detail, "tls-unverified")
        else:
            ports = ("HTTPS port 8443" if self.ca_file else
                     "private HTTP port 6061, HTTPS port 8443 or public HTTP port 8080")
            value = _empty(None, "not-found", f"No entropy-server found on {ports}. Enter its URL or start the server "
                           "and choose Find local. If Start failed, check Local server logs.")
        value["checked_at"] = time.time()
        return value, None

    def _run(self, generation):
        url = self.url
        context = _CONTEXT_UNSET
        try:
            while not self._stop.is_set():
                if url is None:
                    value, context = self._discover(generation)
                else:
                    value, context = self._observe(generation, url, context, self.timeout)
                with self._lock:
                    if value is None or generation != self._generation or self._stop.is_set():
                        return
                    url = value["url"]
                    self._value = value
                    self._observed = time.monotonic()
                    self._revision += 1
                    self._control = None
                if url is None or self._stop.wait(self.interval):
                    break
        finally:
            with self._lock:
                self._control = None
                self._revision += 1

    def stop(self):
        with self._lock:
            self._generation += 1
            self._stop.set()
            control = self._control
            thread = self._thread
            self._value = _empty(self.url)
            self._observed = None
            self._revision += 1
        if control:
            control.abort()
        _join_worker(thread)

    def snapshot(self):
        with self._lock:
            stale_after = max(2 * self.interval, self.interval + 2 * self.timeout + 1)
            if self._value["fresh"] and self._observed is not None and time.monotonic() - self._observed > stale_after:
                checked = self._value["checked_at"]
                self._value = _empty(self._value["url"], "unavailable", "Health data is stale; waiting for a new observation.")
                self._value["checked_at"] = checked
                self._revision += 1
            value = dict(self._value)
            value["health"] = dict(value["health"])
            active = bool(self._thread and self._thread.is_alive())
            value.update(running=active and not self._stop.is_set(), stopping=active and self._stop.is_set(), revision=self._revision)
            return value


def _empty_metrics(url, state="disconnected", error=""):
    return {"url": url, "state": state, "series": (), "checked_at": None, "error": error}


class MetricsSession:
    """Poll a bounded Prometheus view from a base or explicit endpoint.

    Automatic server-GUI monitoring retains its numeric-loopback restriction.
    An exact endpoint is accepted only when the caller explicitly opts into it;
    this lets a client operator use an already protected remote metrics route
    without deriving it from the entropy acquisition URL.
    """
    def __init__(self, url, ca_file=None, interval=5.0, timeout=2.0, *, exact=False, allow_remote=False):
        if allow_remote and not exact:
            raise ValueError("Remote metrics require an explicit canonical endpoint")
        self.url = normalize_metrics_url(url) if exact else normalize_url(url)
        self.endpoint = self.url if exact else self.url + "/metrics"
        self.exact = exact
        if not allow_remote and not is_loopback_url(self.url):
            raise ValueError("Full metrics monitoring requires a numeric loopback URL")
        if ca_file is not None:
            if not isinstance(ca_file, (str, os.PathLike)) or len(os.fspath(ca_file)) > 4096 or "\0" in os.fspath(ca_file):
                raise ValueError("Select a CA certificate file")
            if urlsplit(self.url).scheme != "https":
                raise ValueError("A CA certificate is only used with an HTTPS metrics URL")
        if type(interval) not in (int, float) or not math.isfinite(interval) or not .05 <= interval <= 60:
            raise ValueError("Metrics interval must be 0.05–60 seconds")
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not .05 <= timeout <= 10:
            raise ValueError("Metrics timeout must be 0.05–10 seconds")
        self.ca_file, self.interval, self.timeout = ca_file, interval, timeout
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._control = None
        self._generation = 0
        self._revision = 0
        self._observed = None
        self._value = _empty_metrics(self.url)

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise RuntimeError("The previous metrics request is still running or stopping")
            self._stop.clear()
            self._generation += 1
            generation = self._generation
            self._value = _empty_metrics(self.url, "checking")
            self._observed = None
            self._revision += 1
            self._thread = threading.Thread(target=self._run, args=(generation,), daemon=True,
                                            name="entropy-gui-metrics")
            self._thread.start()

    def _observe(self, generation, context):
        control = _Control()
        with self._lock:
            if generation != self._generation:
                return None, context
            self._control = control
        if context is _CONTEXT_UNSET:
            # urllib's proxy-aware handler deliberately closes each HTTP
            # connection. Reusing the verified SSLContext is the safe session
            # reuse available without replacing proxy/CONNECT/TLS behavior.
            try:
                context = _metrics_tls_context(self.url, self.ca_file)
            except (OSError, ValueError, ssl.SSLError):
                value = _empty_metrics(self.url, "tls-error", "The metrics CA certificate could not be loaded.")
                value["checked_at"] = time.time()
                return value, context
        value = _empty_metrics(self.url)
        scope = "configured" if self.exact else "local"
        try:
            # Loopback targets bypass ambient proxies. An explicitly configured
            # remote endpoint follows the same system proxy and TLS trust policy
            # as other manual GUI connections. Redirects remain disabled.
            opener = _opener(control, context, is_loopback_url(self.endpoint))
            code, series = _read_metrics(opener, self.endpoint, self.timeout, control)
            if code == 200:
                value.update(state="ready", series=series)
            elif self.exact:
                value.update(state="unavailable", error=f"The configured metrics endpoint returned HTTP {code}.")
            else:
                value.update(
                    state="unavailable",
                    error=("Full metrics are unavailable on this local listener. Select the private listener "
                           "(normally http://127.0.0.1:6061)."),
                )
        except UntrustedHostError:
            value.update(state="untrusted-host", error="The server rejected this metrics Host (HTTP 421).")
        except MetricsError:
            value.update(state="invalid", error=f"The {scope} endpoint returned invalid Prometheus metrics.")
        except (OSError, ValueError, http.client.HTTPException) as error:
            reason = error.reason if isinstance(error, urllib.error.URLError) else error
            if isinstance(reason, ssl.SSLError):
                value.update(state="tls-error", error=f"TLS verification failed for the {scope} metrics endpoint.")
            else:
                value.update(state="unavailable", error=f"The {scope} metrics endpoint could not be reached.")
        finally:
            control.abort()
        value["checked_at"] = time.time()
        return value, context

    def _run(self, generation):
        context = _CONTEXT_UNSET
        failures = 0
        try:
            while not self._stop.is_set():
                value, context = self._observe(generation, context)
                with self._lock:
                    if value is None or generation != self._generation or self._stop.is_set():
                        return
                    self._value = value
                    self._observed = time.monotonic()
                    self._revision += 1
                    self._control = None
                failures = 0 if value["state"] == "ready" else failures + 1
                if self._stop.wait(_poll_delay(self.interval, failures)):
                    break
        finally:
            with self._lock:
                self._control = None
                self._revision += 1

    def stop(self):
        with self._lock:
            self._generation += 1
            self._stop.set()
            control = self._control
            thread = self._thread
            self._value = _empty_metrics(self.url)
            self._observed = None
            self._revision += 1
        if control:
            control.abort()
        _join_worker(thread)

    def snapshot(self):
        with self._lock:
            stale_after = max(2 * self.interval, self.interval + 2 * self.timeout + 1)
            if (self._value["state"] == "ready" and self._observed is not None
                    and time.monotonic() - self._observed > stale_after):
                checked = self._value["checked_at"]
                self._value = _empty_metrics(self.url, "unavailable", "Metrics data is stale; waiting for a new observation.")
                self._value["checked_at"] = checked
                self._revision += 1
            value = dict(self._value)
            # parse_metrics returns an immutable tuple of read-only mappings;
            # share it rather than copying every series on the GTK 50 ms tick.
            value["series"] = self._value["series"]
            active = bool(self._thread and self._thread.is_alive())
            value.update(running=active and not self._stop.is_set(), stopping=active and self._stop.is_set(), revision=self._revision)
            return value
