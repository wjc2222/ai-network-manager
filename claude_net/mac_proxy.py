"""Read-only views of macOS network settings. Never run a proxy auto-config script."""
import ipaddress
import re

from .mac_native import proxy_settings


def _automatic(settings):
    return bool(settings.get("ProxyAutoConfigEnable") or settings.get("ProxyAutoDiscoveryEnable"))


def _endpoint(settings, scheme):
    host, port = settings.get(scheme + "Proxy"), settings.get(scheme + "Port")
    if (not isinstance(host, str) or "%" in host or type(port) is not int
            or not 1 <= port <= 65535):
        raise ValueError
    ip = ipaddress.ip_address("127.0.0.1" if host.lower() == "localhost" else host)
    if not ip.is_loopback:
        raise ValueError
    return f"[{ip}]:{port}" if ip.version == 6 else f"{ip}:{port}"


def system_proxy():
    """Return the same (enabled, per-protocol endpoints, PAC) tuple as WinINET."""
    settings = proxy_settings()
    entries = []
    for scheme in ("HTTP", "HTTPS", "SOCKS"):
        if settings.get(scheme + "Enable"):
            try:
                address = _endpoint(settings, scheme)
            except ValueError:
                address = "unsupported"
            entries.append(f"{scheme.lower()}={address}")
    return int(bool(entries)), ";".join(entries), _automatic(settings)


def download_proxy():
    settings = proxy_settings()
    if not _automatic(settings):
        for scheme in ("HTTPS", "HTTP"):
            if settings.get(scheme + "Enable") == 1:
                return "http://" + _endpoint(settings, scheme)
    raise ValueError


def _browser_route(settings, bridge_port):
    # The extension can represent a single fixed HTTP proxy or direct access.
    # Do not silently flatten a PAC, SOCKS, split or scoped configuration.
    if (_automatic(settings) or settings.get("__SUPPLEMENTAL__")
            or any(key.endswith("Enable") and key not in ("HTTPEnable", "HTTPSEnable")
                   and value for key, value in settings.items())):
        raise ValueError
    if not (settings.get("HTTPEnable") or settings.get("HTTPSEnable")):
        return {"mode": "system", "proxy": "DIRECT", "bypass": []}
    if not settings.get("HTTPEnable") == settings.get("HTTPSEnable") == 1:
        raise ValueError
    address = _endpoint(settings, "HTTP")
    if (address != _endpoint(settings, "HTTPS") or not address.startswith("127.0.0.1:")
            or address == f"127.0.0.1:{bridge_port}"):
        raise ValueError
    patterns = settings.get("ExceptionsList", [])
    if (not isinstance(patterns, list) or len(patterns) > 128
            or any(not isinstance(p, str) or not re.fullmatch(r"[a-zA-Z0-9.*-]{1,128}", p) for p in patterns)):
        raise ValueError
    bypass = [p.lower() for p in patterns]
    if settings.get("ExcludeSimpleHostnames"):
        bypass.append("<local>")
    if len(bypass) > 128:
        raise ValueError
    return {"mode": "system", "proxy": "PROXY " + address, "bypass": bypass}


def browser_baseline(bridge_port):
    try:
        settings = proxy_settings()
        route = _browser_route(settings, bridge_port)
        for scoped in settings.get("__SCOPED__", {}).values():
            if _browser_route(scoped, bridge_port) != route:
                raise ValueError
        return route
    except (OSError, TypeError, AttributeError, ValueError):
        return {"mode": "unsupported"}
