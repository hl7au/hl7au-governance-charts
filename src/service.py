"""Request -> SVG. Shared by the dev server, the Lambda handler and the site build.

Keeping routing here means a query parameter behaves identically however the
image is served, and there is one place to change caching or headers.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence
from urllib.parse import parse_qs, urlparse

from .diagrams import DIAGRAMS
from .events import Events, parse_file as parse_events
from .options import Options
from .pages import PAGES
from .parse import Model, parse_file, select
from .theme import Theme

SVG_TYPE = "image/svg+xml; charset=utf-8"
HTML_TYPE = "text/html; charset=utf-8"

# Browsers cache briefly; the CDN holds it longer and is invalidated on publish.
CACHE_CONTROL = "public, max-age=300, s-maxage=86400"

# Shown on the index page. A diagram or page missing from these falls back to its
# key, so the gallery never silently drops a newly registered view.
DIAGRAM_LABELS = {
    "cochairs": ("Co-chairs",
                 "Work groups and their co-chairs, under the AU-TSC and its roles"),
    "governance": ("Governance",
                   "Board members and roles, the AU-TSC, and the work groups &mdash; "
                   "structure only, no membership"),
    "projects": ("Projects",
                 "Work groups and the projects each one owns, with accelerator subtitles"),
}

PAGE_LABELS = {
    "ballots": ("Ballot announcements",
                "the full standalone page: every ballot cycle, key dates and content"),
    "ballots-embed": ("Ballot announcements (embed)",
                      "the same content with scoped CSS, for framing in another site"),
}


@dataclass
class Response:
    status: int
    content_type: str
    body: str
    etag: str | None = None

    def headers(self, cache_control: str | None = None) -> dict[str, str]:
        """`cache_control` overrides the default — the dev server passes
        `no-store` so an edit to governance.md shows on the next refresh."""
        h = {
            "Content-Type": self.content_type,
            "Cache-Control": (cache_control or CACHE_CONTROL)
            if self.status == 200 else "no-store",
            # Diagrams are public reference material; allow cross-origin embedding.
            "Access-Control-Allow-Origin": "*",
        }
        if self.etag:
            h["ETag"] = self.etag
        return h


class Renderer:
    """Holds the parsed model. Reloads when governance.md changes on disk."""

    def __init__(self, source: str | Path, events: str | Path | None = None):
        self.source = Path(source)
        self.events_source = Path(events) if events else self.source.parent / "events.md"
        self._mtime: float | None = None
        self._model: Model | None = None
        self._events_mtime: float | None = None
        self._events: Events | None = None

    @property
    def model(self) -> Model:
        mtime = self.source.stat().st_mtime
        if self._model is None or mtime != self._mtime:
            self._model, self._mtime = parse_file(self.source), mtime
        return self._model

    @property
    def events(self) -> Events | None:
        if not self.events_source.exists():
            return None
        mtime = self.events_source.stat().st_mtime
        if self._events is None or mtime != self._events_mtime:
            self._events, self._events_mtime = parse_events(self.events_source), mtime
        return self._events

    def svg(self, diagram: str, options: Options) -> str:
        _, render = DIAGRAMS[diagram]
        return render(select(self.model, options.groups), Theme(), options)

    def handle(self, path: str, query: Mapping[str, Sequence[str] | str] | str = "",
               *, if_none_match: str | None = None) -> Response:
        name = _diagram_name(path)
        params = parse_qs(query) if isinstance(query, str) else query

        page = _page_name(path)
        if page is not None:
            events = self.events
            if events is None:
                return Response(404, "text/plain; charset=utf-8",
                                "No events.md — nothing to show here.\n")
            _, render = PAGES[page]
            return Response(200, HTML_TYPE, render(events, Theme()))

        if name is None:
            if path.rstrip("/") in ("", "/index.html"):
                return Response(200, HTML_TYPE, index_html())
            if path.rstrip("/") == "/health":
                return Response(200, "text/plain; charset=utf-8", "ok")
            known = ", ".join(f"/{k}.svg" for k in sorted(DIAGRAMS))
            return Response(404, "text/plain; charset=utf-8",
                            f"Not found. Try {known} or /index.html\n")

        options = Options.from_query(params)
        body = self.svg(name, options)
        etag = '"%s"' % hashlib.sha256(body.encode("utf-8")).hexdigest()[:32]
        if if_none_match and if_none_match.strip() == etag:
            return Response(304, SVG_TYPE, "", etag)
        return Response(200, SVG_TYPE, body, etag)


def _diagram_name(path: str) -> str | None:
    """`/charts/projects.svg` -> `projects`. Anything else -> None."""
    stem = urlparse(path).path.rstrip("/").rsplit("/", 1)[-1]
    if stem.endswith(".svg"):
        stem = stem[:-4]
    return stem if stem in DIAGRAMS else None


def _page_name(path: str) -> str | None:
    """`/charts/ballots.html` -> `ballots`."""
    stem = urlparse(path).path.rstrip("/").rsplit("/", 1)[-1]
    if stem.endswith(".html"):
        stem = stem[:-5]
    return stem if stem in PAGES else None


def index_html(base: str = "", static: bool = False) -> str:
    """Endpoint documentation with live previews of every view.

    The gallery enumerates `DIAGRAMS` and `PAGES`, so a new view appears here the
    moment it is registered — there is no second list to keep in step.

    `static=True` builds the copy published to S3 alongside the charts: S3 cannot
    apply a query string, so it links the pre-built filenames instead.
    """
    def svg_url(key: str) -> str:
        return f"{key}.svg" if static else f"{base}/{key}.svg"

    figures = [(*DIAGRAM_LABELS.get(key, (key.replace("-", " ").capitalize(),
                                          "Generated from governance.md")),
                svg_url(key)) for key in sorted(DIAGRAMS)]

    if static:
        note = ("<p>Every diagram is pre-built in four variants: <code>name.svg</code>, "
                "<code>-dark</code>, <code>-transparent</code> and "
                "<code>-dark-transparent</code>. These are fixed files, so a query "
                "string on them does nothing: a subset of work groups, a custom "
                "width or an <code>asof</code> date needs the <code>/render/</code> "
                "endpoint. Committee terms are still applied &mdash; the charts are "
                "rebuilt daily, so these always speak for today.</p>")
    else:
        note = ""
        first = "cochairs" if "cochairs" in DIAGRAMS else sorted(DIAGRAMS)[0]
        figures += [
            ("Dark", "the same diagram on a dark page", f"{base}/{first}.svg?dark=1"),
            ("Selected groups", "filters and re-orders the columns",
             f"{base}/{first}.svg?groups=fhir,aucore"),
        ]

    rows = "\n".join(
        f'<figure><figcaption><b>{label}</b> &mdash; {blurb}<br>'
        f'<code>&lt;img src="{url}"&gt;</code></figcaption>'
        f'<img src="{url}" alt="{label}" loading="lazy"></figure>'
        for label, blurb, url in figures)

    pages = "\n".join(
        f'<li><a href="{filename}">{filename}</a> &mdash; '
        f'{PAGE_LABELS.get(key, (key, ""))[1] or key}</li>'
        for key, (filename, _) in sorted(PAGES.items())
        if filename.endswith(".html"))

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>HL7 AU governance charts</title>
<style>
 :root {{ color-scheme: light dark; }}
 body {{ font: 16px/1.55 "Segoe UI", system-ui, sans-serif; margin: 0 auto; padding: 2rem 1.25rem;
        max-width: 68rem; }}
 h1 {{ font-size: 1.6rem; margin: 0 0 .25rem; }}
 h2 {{ font-size: 1.15rem; margin: 2.5rem 0 .75rem; }}
 p.lede {{ margin: 0 0 2rem; opacity: .75; }}
 figure {{ margin: 0 0 2.5rem; }}
 figcaption {{ margin-bottom: .5rem; font-size: .9rem; }}
 code {{ background: rgba(127,127,127,.16); padding: .15em .4em; border-radius: 4px;
         font-size: .85em; }}
 img {{ width: 100%; height: auto; border-radius: 10px; }}
 table {{ border-collapse: collapse; margin-bottom: 2.5rem; font-size: .92rem; }}
 th, td {{ text-align: left; padding: .35rem .9rem .35rem 0; vertical-align: top; }}
 th {{ font-weight: 600; }}
 ul {{ margin: 0 0 2.5rem; padding-left: 1.2rem; }}
 li {{ margin-bottom: .35rem; }}
</style></head><body>
<h1>HL7 AU governance charts</h1>
<p class="lede">Every view in one place. The diagrams are SVG endpoints built from
<code>governance.md</code>; the pages are built from <code>events.md</code>.</p>
{note}
<h2>Parameters</h2>
<table>
<tr><th>Parameter</th><th>Values</th><th>Effect</th></tr>
<tr><td><code>groups</code></td><td><code>fhir,aucore,auerequesting,terminology</code></td>
    <td>Which work groups appear, and in what order</td></tr>
<tr><td><code>dark</code></td><td><code>1</code> / <code>0</code></td><td>Dark palette</td></tr>
<tr><td><code>w</code></td><td><code>320</code>&ndash;<code>4000</code></td>
    <td>Rendered width; the drawing scales, it does not reflow</td></tr>
<tr><td><code>transparent</code></td><td><code>1</code> / <code>0</code></td>
    <td>Omit the background rectangle</td></tr>
<tr><td><code>date</code></td><td>any text</td>
    <td>Replaces the date stamp in the bottom right</td></tr>
<tr><td><code>title</code></td><td>any text</td>
    <td>Accessible name for the image (not drawn)</td></tr>
<tr><td><code>asof</code></td><td><code>2027-01-01</code></td>
    <td>The day the chart speaks for; committee terms resolve against it</td></tr>
</table>
<h2>Pages</h2>
<ul>
{pages}
</ul>
<h2>Diagrams</h2>
{rows}
</body></html>
"""
