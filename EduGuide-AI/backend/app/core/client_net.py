"""Where a request actually came from. One place decides it.

Three code paths used to disagree, and all three were wrong (REVIEW_SECURITY C3):

* `core/activity.py` read `X-Forwarded-For` straight from the client, so an
  attacker chose the IP address written into the audit log against their own
  requests;
* `features/career_research/routes.py` trusted a client-supplied `X-Real-IP`
  the same way, so its per-IP quota was evaded by rotating a header;
* `features/auth/routes.py` used `request.client.host`, which behind nginx is
  the proxy container's address for every visitor on earth — one global bucket,
  where 20 OTP requests deny signup to all of Karnataka.

The rule: a forwarded address is believed only when the peer that sent it is a
configured trusted proxy (`TRUSTED_PROXY_IPS`). Otherwise the peer address is
the client address and its headers are ignored.

When we sit behind a trusted proxy that forwards no client address at all,
every visitor looks like that one peer. Such a request is *unattributable*:
`client_identity()` returns None, and a per-visitor limit must then not fire at
all rather than punish everyone, because a shared bucket is a denial of service
and not a rate limit. `client_ip()` still returns the peer for the log.

Note that nginx (`infrastructure/nginx/default.conf`) sets `X-Real-IP
$remote_addr` on both `/api/` locations today, so once the api's peer is inside
TRUSTED_PROXY_IPS the per-visitor limits work without an infrastructure change.
"""

from functools import lru_cache
from ipaddress import ip_address, ip_network

from .config import get_settings

# TRUSTED_PROXY_IPS defaults (core/config.py) to loopback plus the private
# ranges a compose reverse proxy reaches us from. The api is published on
# 127.0.0.1 only and nginx is its sole caller, so nothing else can present a
# forwarded header; set it to '' to trust nothing, or to the exact proxy
# address where that is known.


@lru_cache(maxsize=8)
def _trusted_networks(spec: str) -> tuple:
    networks = []
    for part in (spec or '').split(','):
        text = part.strip()
        if not text:
            continue
        try:
            networks.append(ip_network(text, strict=False))
        except ValueError:          # a typo must not widen trust
            continue
    return tuple(networks)


def is_trusted_proxy(address: str) -> bool:
    if not address:
        return False
    try:
        parsed = ip_address(address)
    except ValueError:
        return False
    return any(parsed in network for network in
               _trusted_networks(get_settings().trusted_proxy_ips))


def _peer(request) -> str:
    return (getattr(getattr(request, 'client', None), 'host', '') or '')[:64]


def _forwarded(request) -> str:
    """The client address a trusted proxy reported, if it reported one."""
    real = (request.headers.get('x-real-ip') or '').strip()
    if real:
        candidates = [real]
    else:
        chain = [part.strip() for part
                 in (request.headers.get('x-forwarded-for') or '').split(',')
                 if part.strip()]
        # nginx appends with $proxy_add_x_forwarded_for, so the right-most
        # entry that is not one of our own proxies is the real client.
        candidates = [part for part in reversed(chain)
                      if not is_trusted_proxy(part)]
    for value in candidates:
        try:
            ip_address(value)
        except ValueError:
            continue
        return value[:64]
    return ''


def client_ip(request) -> str:
    """The address to record. Never a value the client itself chose."""
    peer = _peer(request)
    if peer and is_trusted_proxy(peer):
        return _forwarded(request) or peer
    return peer


def client_identity(request) -> str | None:
    """The address a per-visitor limit may be keyed on, or None.

    None means "this request cannot be attributed to one visitor" — do not
    throttle on it, and do not substitute a shared key.
    """
    peer = _peer(request)
    if not peer:
        return None
    if not is_trusted_proxy(peer):
        return peer
    return _forwarded(request) or None
