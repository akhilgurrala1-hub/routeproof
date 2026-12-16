"""Check a static release against its intended production origin, entirely offline."""

from __future__ import annotations

import argparse
import json
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit
from xml.etree import ElementTree as ET


class Page(HTMLParser):
    def __init__(self, path: Path):
        super().__init__()
        self.ids: set[str] = set()
        self.duplicates: set[str] = set()
        self.links: list[tuple[int, str, bool]] = []
        self.canon: list[str] = []
        self.noindex = False
        self.base = ""
        self.feed(path.read_text(encoding="utf-8-sig"))
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        anchor = a.get("id") or (a.get("name") if tag == "a" else None)
        if anchor:
            if anchor in self.ids:
                self.duplicates.add(anchor)
            self.ids.add(anchor)
        if tag == "base" and not self.base:
            self.base = a.get("href", "")
        rel = a.get("rel", "").lower().split()
        if tag == "link" and "canonical" in rel:
            self.canon.append(a.get("href", ""))
        if tag == "meta" and a.get("name", "").lower() == "robots":
            self.noindex |= bool(
                {"noindex", "none"}
                & set(a.get("content", "").lower().replace(",", " ").split())
            )
        if (
            tag in ("a", "area")
            or (tag == "link" and ("stylesheet" in rel or "icon" in rel))
        ) and "href" in a:
            self.links.append((self.getpos()[0], a["href"], tag in ("a", "area")))
        if (
            tag in ("script", "img", "audio", "video", "source", "iframe")
            and "src" in a
        ):
            self.links.append((self.getpos()[0], a["src"], False))


def route(path: str) -> str:
    if path.endswith("/index.html"):
        path = path[:-10]
    elif path.endswith(".html"):
        path = path[:-5]
    return path.rstrip("/") or "/"


def audit(root: Path, origin: str) -> dict[str, object]:
    origin = origin.rstrip("/")
    host = urlsplit(origin)
    if (
        host.scheme not in ("http", "https")
        or not host.hostname
        or host.username is not None
        or host.path
        or host.query
        or host.fragment
    ):
        raise ValueError("expected an HTTP(S) origin without a path")
    _ = host.port
    if not root.is_dir():
        raise ValueError("build directory does not exist")
    findings: list[dict[str, object]] = []

    def report(code: str, at: str, target: str = "", line: int = 0) -> None:
        findings.append({"code": code, "source": at, "line": line, "target": target})

    files = {
        "/" + p.relative_to(root).as_posix(): p
        for p in sorted(root.rglob("*"))
        if not p.is_symlink() and p.is_file()
    }
    pages: dict[str, Page] = {}
    for name, file in files.items():
        if not name.endswith(".html"):
            continue
        key = route(name)
        page = Page(file)
        for anchor in sorted(page.duplicates):
            report("duplicate-id", name, anchor)
        if key in pages:
            report("route-collision", name, key)
        else:
            pages[key] = page
    if "/" not in pages:
        report("missing-home", "/")
    graph: dict[str, set[str]] = {k: set() for k in pages}
    public = {k for k, p in pages.items() if not p.noindex and k != "/404"}

    def canonical(k: str) -> str:
        return origin + quote(k, safe="/-._~")

    for key, page in pages.items():
        expected = canonical(key)
        if key in public and page.canon not in (
            [expected],
            [expected.rstrip("/") + "/"],
        ):
            report("canonical", key, expected)
        base = (
            expected + "/"
            if page.canon == [expected + "/"] and key != "/"
            else expected
        )
        for line, ref, nav in page.links:
            try:
                u = urlsplit(urljoin(urljoin(base, page.base), ref))
            except ValueError:
                report("invalid-url", key, ref, line)
                continue
            if (
                u.scheme not in ("http", "https")
                or u.netloc.lower() != host.netloc.lower()
            ):
                continue
            path = unquote(u.path) or "/"
            dest = route(path)
            if dest not in pages:
                if path not in files:
                    report("broken-link" if nav else "missing-asset", key, ref, line)
                continue
            if nav:
                graph[key].add(dest)
                if u.fragment and unquote(u.fragment) not in pages[dest].ids:
                    report("broken-anchor", key, ref, line)
    seen: set[str] = set()
    todo = ["/"] if "/" in pages else []
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        todo.extend(graph[current] - seen)
    for key in sorted(public - seen):
        report("orphan", key)

    listed: set[str] = set()
    if "/robots.txt" not in files:
        report("missing-robots", "/robots.txt")
    else:
        lines = files["/robots.txt"].read_text(encoding="utf-8-sig").splitlines()
        if not any(
            k.strip().lower() == "sitemap" and v.strip() == origin + "/sitemap.xml"
            for k, _, v in (s.partition(":") for s in lines)
        ):
            report("robots-sitemap", "/robots.txt", origin + "/sitemap.xml")
    if "/sitemap.xml" not in files:
        report("missing-sitemap", "/sitemap.xml")
    else:
        try:
            tree = ET.parse(files["/sitemap.xml"])
            if tree.getroot().tag.split("}")[-1] != "urlset":
                raise ET.ParseError()
            for node in tree.findall("./{*}url"):
                loc = (node.findtext("{*}loc") or "").strip()
                key = route(unquote(urlsplit(loc).path))
                if key not in public or loc not in pages[key].canon:
                    report("sitemap-target", "/sitemap.xml", loc)
                elif key in listed:
                    report("duplicate-url", "/sitemap.xml", loc)
                else:
                    listed.add(key)
            for key in sorted(public - listed):
                report("unlisted", key)
        except (ET.ParseError, ValueError):
            report("invalid-sitemap", "/sitemap.xml")
    return {
        "pages": len(pages),
        "reachable": len(seen),
        "listed": len(listed),
        "findings": findings,
    }


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--origin", required=True)
    cli.add_argument(
        "--json", action="store_true", help="emit a machine-readable report"
    )
    args = cli.parse_args()
    try:
        result = audit(args.directory, args.origin)
    except (OSError, ValueError) as exc:
        print(f"routeproof: {exc}", file=sys.stderr)
        return 2
    issues = result["findings"]
    assert isinstance(issues, list)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(
            "Routeproof    {pages} pages    {reachable} reachable    {listed} listed".format(
                **result
            )
        )
        for item in issues:
            place = item["source"] + (f":{item['line']}" if item["line"] else "")
            print(f"{item['code']:<20} {place:<28} {item['target']}".rstrip())
        print(f"{len(issues)} findings")
    return int(bool(issues))


if __name__ == "__main__":
    sys.exit(main())
