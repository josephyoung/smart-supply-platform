"""Configuration is loaded by the HTTP service only, never by the worker."""

import os
import re
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network
from urllib.parse import urlsplit

from fastapi import HTTPException, Request


def positive(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def csv(name: str):
    return tuple(s.strip() for s in os.getenv(name, "").split(",") if s.strip())


def is_local(host: str):
    return host in ("localhost", "127.0.0.1", "::1")


@dataclass(frozen=True)
class Settings:
    origins: tuple[str, ...]
    trusted_proxies: tuple[IPv4Network | IPv6Network, ...]
    cookie_name: str
    secure: bool
    same_site: str
    lifetime: int
    window: int
    account_limit: int
    ip_limit: int

    @classmethod
    def load(cls):
        local = os.getenv("SUPPLY_ENV") == "local"
        secure_flag = os.getenv("SUPPLY_COOKIE_SECURE", "false" if local else "true").lower()
        if secure_flag not in ("true", "false") or (not local and secure_flag != "true"):
            raise ValueError("Only SUPPLY_ENV=local may use SUPPLY_COOKIE_SECURE=false")
        secure = secure_flag == "true"
        name = os.getenv("SUPPLY_COOKIE_NAME", "__Host-supply" if secure else "supply-local")
        site = os.getenv("SUPPLY_COOKIE_SAMESITE", "strict").lower()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or site not in ("strict", "lax"):
            raise ValueError("Invalid SUPPLY_COOKIE_NAME or SUPPLY_COOKIE_SAMESITE")
        if secure and not name.startswith("__Host-"):
            raise ValueError("Secure cookies require the __Host- prefix")
        if not secure and name.lower().startswith(("__host-", "__secure-")):
            raise ValueError("Use a different cookie name for local HTTP")
        origins = csv("SUPPLY_ADMIN_ORIGINS")
        if not origins:
            raise ValueError("SUPPLY_ADMIN_ORIGINS must list the console origins")
        for origin in origins:
            url = urlsplit(origin)
            if (
                not url.hostname
                or url.username is not None
                or url.path
                or url.query
                or url.fragment
                or "*" in origin
                or any(ch.isspace() for ch in origin)
                or url.scheme != ("https" if secure else "http")
                or (not secure and not is_local(url.hostname))
                or url.port == 0
            ):
                raise ValueError("Invalid SUPPLY_ADMIN_ORIGINS (scheme + host + optional port only)")
        proxies = tuple(ip_network(s) for s in csv("SUPPLY_TRUSTED_PROXIES"))
        if any(net.prefixlen == 0 for net in proxies):
            raise ValueError("Configure only trusted proxy addresses")
        return cls(
            origins,
            proxies,
            name,
            secure,
            site,
            positive("SUPPLY_SESSION_SECONDS", 28800),
            positive("SUPPLY_LOGIN_WINDOW_SECONDS", 60),
            positive("SUPPLY_LOGIN_ACCOUNT_LIMIT", 10),
            positive("SUPPLY_LOGIN_IP_LIMIT", 60),
        )

    def check(self, request: Request):
        origins = request.headers.getlist("origin")
        if (
            request.headers.getlist("x-requested-with") != ["SupplyConsole"]
            or request.headers.get("sec-fetch-site") == "cross-site"
            or (not origins and request.method not in {"GET", "HEAD"})
            or (origins and (len(origins) != 1 or origins[0] not in self.origins))
            or (not self.secure and not is_local(request.url.hostname or ""))
        ):
            raise HTTPException(403, "forbidden")

    def client_ip(self, request: Request) -> str | None:
        if not request.client:
            return None
        try:
            addr = ip_address(request.client.host)
        except ValueError:
            return None
        # Walk outwards only while the immediate hop is explicitly trusted.
        for value in reversed(request.headers.get("x-forwarded-for", "").split(",")):
            if not any(addr in network for network in self.trusted_proxies):
                break
            try:
                addr = ip_address(value.strip())
            except ValueError:
                break
        return str(addr)

    def cookie(self, response, token: str | None):
        response.set_cookie(
            self.cookie_name,
            token or "",
            max_age=self.lifetime if token else 0,
            path="/",
            httponly=True,
            secure=self.secure,
            samesite=self.same_site,
        )
