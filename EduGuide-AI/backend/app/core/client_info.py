"""Readable device and place for a request, for the audit trail."""
import logging
import re
from functools import lru_cache
from ipaddress import ip_address

import httpx

from .config import get_settings

log = logging.getLogger("eduguide.client")

_BROWSERS = (
    ("Edge", r"Edg(?:A|iOS)?/(\d+)"), ("Opera", r"(?:OPR|Opera)/(\d+)"), ("Samsung Internet", r"SamsungBrowser/(\d+)"),
    ("Firefox", r"(?:Firefox|FxiOS)/(\d+)"), ("Chrome", r"(?:Chrome|CriOS)/(\d+)"), ("Safari", r"Version/(\d+)[\d.]* .*Safari"),
)


def describe_device(user_agent: str | None) -> str:
    """'Chrome 142 on Windows, computer' from a User-Agent header."""
    ua = user_agent or ""
    if not ua:
        return "Unknown device"
    browser = next((f"{name} {m.group(1)}" for name, pattern in _BROWSERS if (m := re.search(pattern, ua))), None)
    if re.search(r"iPhone", ua):
        system, kind = "iPhone", "phone"
    elif re.search(r"iPad", ua):
        system, kind = "iPad", "tablet"
    elif m := re.search(r"Android (\d+)", ua):
        model = re.search(r"Android [^;)]+; ([^;)]+?)(?: Build|\))", ua)
        name = model.group(1).strip() if model and model.group(1).strip() not in ("K", "Mobile") else ""
        system, kind = f"Android {m.group(1)}" + (f" ({name[:40]})" if name else ""), "phone" if "Mobile" in ua else "tablet"
    elif "Windows" in ua:
        system, kind = "Windows", "computer"
    elif "Mac OS X" in ua:
        system, kind = "macOS", "computer"
    elif "CrOS" in ua:
        system, kind = "ChromeOS", "computer"
    elif "Linux" in ua:
        system, kind = "Linux", "computer"
    else:
        return ua.split(" ")[0][:120]      # scripts and bots: curl/8.5, python-httpx/0.28
    return f"{browser or 'Browser'} on {system}, {kind}"[:120]


def header_location(headers) -> str | None:
    """City sent by Cloudflare when the site runs behind it with visitor location headers on."""
    parts = [headers.get(h) for h in ("cf-ipcity", "cf-region", "cf-ipcountry")]
    place = ", ".join(dict.fromkeys(p.strip() for p in parts if p and p.strip()))
    return place[:160] or None


@lru_cache(maxsize=4096)
def locate(ip: str) -> str | None:
    """Approximate city for a public address. Mobile networks often resolve to a nearby hub."""
    try:
        address = ip_address(ip)
    except ValueError:
        return None
    if not address.is_global:
        return "Local network"
    if get_settings().geoip_lookup == "off":
        return None
    try:
        data = httpx.get(f"https://ipwho.is/{address}", timeout=3,
                         params={"fields": "success,city,region,country"}).json()
    except Exception as exc:
        log.info("location lookup failed: %s", type(exc).__name__)
        return None
    if not data.get("success"):
        return None
    return ", ".join(dict.fromkeys(x for x in (data.get("city"), data.get("region"), data.get("country")) if x))[:160] or None


def wants_location(category: str, actor_role: str | None) -> bool:
    """Visitors' addresses are only looked up where the audit trail needs a place."""
    mode = get_settings().geoip_lookup
    return mode == "all" or (mode == "staff" and (category in ("auth", "payment", "admin", "outbound")
                                                  or actor_role in ("super_admin", "admin", "data_admin")))
