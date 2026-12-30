"""Compare two running local previews: reachable pages, links and form fields.

Start the current UI on 8097 and the redesigned UI on 8098, then run
  python scripts/compare_previews.py
It follows links as every demo role and reports anything the new UI lost.
It cannot see what JavaScript does; check recording and saving in a browser.
"""

import argparse
from collections import deque
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import re
import sys
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, build_opener

ROLES = ("student", "new-student", "certified-student", "ungraded-student",
         "teacher", "master", "admin")
SKIP = ("/__preview__", "/static/", "/auth/logout")
SAMPLES = 2  # Pages opened per address shape, e.g. two of the /voca/level/N pages.


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.forms, self._form = set(), [], None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self.links.add(attrs["href"])
        elif tag == "iframe" and attrs.get("src"):
            self.links.add(attrs["src"])
        elif tag == "form":
            self._form = (attrs.get("method", "get").lower(), attrs.get("action") or "", set())
            self.forms.append(self._form)
        elif tag in ("input", "select", "textarea", "button") and attrs.get("name"):
            if self._form:
                self._form[2].add(attrs["name"])

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None


def shape(url):
    """/voca/level/3?grade=2 -> /voca/level/N?grade"""
    parts = urlsplit(url)
    names = sorted({pair.split("=")[0] for pair in parts.query.split("&") if pair})
    path = re.sub(r"(?<=/)\d+(?=/|$)", "N", parts.path).rstrip("/") or "/"
    return path + ("?" + "&".join(names) if names else "")


def crawl(origin, role):
    opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def get(url):
        try:
            response = opener.open(url, timeout=60)
        except HTTPError as error:
            response = error
        with response:
            if response.headers.get("X-VICABC-Preview") != "synthetic-local-only":
                raise SystemExit(f"{url} is not a local preview; stopped.")
            html = "html" in response.headers.get("Content-Type", "")
            body = response.read().decode("utf-8", "replace") if html else ""
            return response.status, response.url, body

    get(f"{origin}/__preview__/{role}")
    queue, queued, opened = deque([origin + "/"]), {origin + "/"}, {}
    pages, forms = {}, set()
    while queue:
        url = queue.popleft()
        key = shape(url)
        if opened.get(key, 0) >= SAMPLES:
            continue
        opened[key] = opened.get(key, 0) + 1
        status, final, body = get(url)
        pages.setdefault(key, set()).add((status, shape(final)))
        page = Page()
        page.feed(body)
        for method, action, fields in page.forms:
            target = shape(urljoin(final, action))
            forms.add((method, target.split("?")[0], tuple(sorted(fields))))
        for link in sorted(page.links):
            target = urljoin(final, link).split("#")[0]
            if (target.startswith(origin + "/") and target not in queued
                    and not urlsplit(target).path.startswith(SKIP)):
                queued.add(target)
                queue.append(target)
    return pages, forms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", type=int, default=8097)
    parser.add_argument("--new", type=int, default=8098)
    parser.add_argument("--list", action="store_true", help="also print every page of the current UI")
    args = parser.parse_args()
    lost = 0
    for role in ROLES:
        old_pages, old_forms = crawl(f"http://127.0.0.1:{args.current}", role)
        new_pages, new_forms = crawl(f"http://127.0.0.1:{args.new}", role)
        problems = [f"사라진 페이지  {key}" for key in sorted(old_pages.keys() - new_pages.keys())]
        problems += [f"결과가 다름    {key}: {sorted(old_pages[key])} -> {sorted(new_pages[key])}"
                     for key in sorted(old_pages.keys() & new_pages.keys())
                     if old_pages[key] != new_pages[key]]
        problems += [f"사라진 입력폼  {method.upper()} {target} {list(fields)}"
                     for method, target, fields in sorted(old_forms - new_forms)]
        broken = [f"오류 페이지    {key} {sorted(result)}" for key, result in sorted(new_pages.items())
                  if any(status >= 400 for status, _ in result)]
        added = sorted(new_pages.keys() - old_pages.keys())
        lost += len(problems)
        print(f"[{role}] 페이지 {len(old_pages)} -> {len(new_pages)}, "
              f"입력폼 {len(old_forms)} -> {len(new_forms)}, 달라진 것 {len(problems)}")
        for line in problems + broken + [f"새 페이지      {key}" for key in added]:
            print("   ", line)
        if args.list:
            for key, result in sorted(old_pages.items()):
                print("    ·", key, sorted({status for status, _ in result}))
    sys.exit(1 if lost else 0)


if __name__ == "__main__":
    main()
