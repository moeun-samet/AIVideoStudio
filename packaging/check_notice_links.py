"""
T-L6: every source link in the notices must work, so the offer of source is real.

    python packaging/check_notice_links.py build/licenses/notices.json [--skip-prefix URL ...]

Each component's source_url (and homepage) must answer HTTP 200, after redirects. A HEAD is
tried first; servers that refuse HEAD get a GET of the first byte. Each URL is tried three
times before it counts as broken. --skip-prefix leaves out links that only exist after the
release is published (its own assets). Exit 1 lists the broken links.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, Iterable, List, Optional

USER_AGENT = "AIVideoStudio-notice-check/1.0"
TRIES = 3


def links(notices: dict, skip: Iterable[str] = ()) -> Dict[str, List[str]]:
    """URL -> the components that cite it (source_url and homepage)."""
    out: Dict[str, List[str]] = {}
    for c in notices.get("components", []):
        for key in ("source_url", "homepage"):
            url = (c.get(key) or "").strip()
            if url.startswith(("http://", "https://")) and not any(url.startswith(s) for s in skip):
                out.setdefault(url, []).append(c.get("name", "?"))
    return out


def _status(url: str, timeout: float) -> int:
    for method, headers in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT, **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return 200 if resp.status in (200, 206) else resp.status
        except urllib.error.HTTPError as e:
            if method == "HEAD" and e.code in (403, 405, 501):
                continue                      # HEAD not allowed: try a 1-byte GET
            return e.code
    return 0


def check(urls: Iterable[str], status: Optional[Callable[[str], int]] = None, timeout: float = 30.0,
          sleep: Callable[[float], None] = time.sleep) -> Dict[str, str]:
    """URL -> problem, for the URLs that do not answer 200 after TRIES attempts."""
    status = status or (lambda u: _status(u, timeout))

    def one(url):
        last = ""
        for attempt in range(TRIES):
            try:
                code = status(url)
            except Exception as e:  # noqa: BLE001 - network errors count as a failed try
                code, last = 0, f"{type(e).__name__}: {e}"
            if code == 200:
                return url, ""
            last = f"HTTP {code}" if code else last or "no answer"
            sleep(2 * (attempt + 1))
        return url, last

    with ThreadPoolExecutor(max_workers=8) as pool:
        return {u: p for u, p in pool.map(one, sorted(set(urls))) if p}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("notices", help="notices.json written by make_notices.py")
    ap.add_argument("--skip-prefix", action="append", default=[], help="leave out URLs starting with this")
    args = ap.parse_args(argv)
    with open(args.notices, encoding="utf-8") as f:
        cited = links(json.load(f), args.skip_prefix)
    broken = check(cited)
    for url, problem in sorted(broken.items()):
        print(f"BROKEN {problem}: {url} ({', '.join(cited[url])})", file=sys.stderr)
    print(f"notice links: {len(cited) - len(broken)}/{len(cited)} ok")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
