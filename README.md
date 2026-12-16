# Routeproof

Catch broken routes and search metadata before a static site ships. Routeproof reads a local build directory, follows links from the homepage and compares the resulting navigation graph with your sitemap. It never sends a network request.

## Run

Use Python 3.9 or later. The single file uses only the standard library.

```sh
python3 routeproof.py dist --origin https://example.org
python3 routeproof.py dist --origin https://example.org --json > report.json
```

Point the command at the directory containing the published index.html. Supply the intended production origin even when testing a preview build. Run it after the build and before deployment.

| Exit | Meaning |
| ---: | --- |
| 0 | All checks passed |
| 1 | Review the reported findings |
| 2 | Invalid arguments or unreadable input |

## Read the report

Each finding includes a code, source route, line number and target. Line zero means the finding applies to a page or file. For canonical errors the target is the expected production URL.

- **Navigation** detects missing local pages, broken fragment identifiers, duplicate IDs and missing linked assets. Query strings are ignored. External destinations are skipped.
- **Reachability** finds orphan pages, including entire cycles of pages linked only to each other.
- **Routing** treats /guide, /guide.html and /guide/index.html as the same public route. Publishing both files creates a collision. The canonical trailing slash determines the base for relative links.
- **Discovery** requires a single absolute self-canonical per indexable page, a root robots.txt pointing to sitemap.xml and a flat XML sitemap matching those canonicals. Duplicate, missing and stale entries are reported. The /404 route and pages marked noindex are excluded from discovery.

## Scope

Use trusted static builds with clean URLs. The checker does not execute JavaScript, interpret server redirects, evaluate robots access rules, inspect CSS references or support sitemap indexes. A passing build cannot confirm DNS or production availability.

## Development

```sh
python3 -m unittest -v
python3 -m compileall -q routeproof.py
ruff check .
mypy --strict routeproof.py test_routeproof.py
```
