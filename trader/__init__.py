"""Polymarket football trading package.

Fix proxy environment variables before any httpx.Client is constructed.

py_clob_client_v2 creates a global httpx.Client at import time.  On Linux the
system shell exports ``all_proxy=socks://...`` which httpx cannot parse (it
needs ``socks5://``).  We read proxy overrides from ``.env.local`` and patch
both upper- and lower-case env variants before any sub-module runs.

This is safe on Windows too: if ``.env.local`` has no proxy lines, or the
file does not exist, nothing changes.
"""

import os as _os

_PROXY_KEYS = (
    "ALL_PROXY", "all_proxy",
    "HTTP_PROXY", "http_proxy",
    "HTTPS_PROXY", "https_proxy",
)


def _find_env_local() -> str | None:
    """Locate .env.local in CWD or the project root (parent of trader/)."""
    cwd_path = _os.path.join(_os.getcwd(), ".env.local")
    if _os.path.exists(cwd_path):
        return cwd_path
    pkg_parent = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    pkg_path = _os.path.join(pkg_parent, ".env.local")
    if _os.path.exists(pkg_path):
        return pkg_path
    return None


def _parse_env_local(path: str) -> dict[str, str]:
    """Parse .env.local and return all key-value pairs."""
    result: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[len("export "):].strip()
                name, sep, val = line.partition("=")
                if not sep:
                    continue
                name = name.strip()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
                    val = val[1:-1]
                result[name] = val
    except Exception:
        pass
    return result


# --- Apply proxy overrides from .env.local ---
_env = _parse_env_local(_find_env_local() or "")
_upper_proxy_values: dict[str, str] = {}
for _key, _val in _env.items():
    if _key.upper() in {"ALL_PROXY", "HTTP_PROXY", "HTTPS_PROXY"}:
        _upper_proxy_values[_key.upper()] = _val
        _upper_proxy_values[_key.lower()] = _val

for _key in _PROXY_KEYS:
    _upper_name = _key.upper()
    if _upper_name in _upper_proxy_values:
        _os.environ[_key] = _upper_proxy_values[_upper_name]
