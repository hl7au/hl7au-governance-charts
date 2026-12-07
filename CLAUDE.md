# HL7 AU governance charts

Renders the HL7 Australia governance diagrams as 16:9 SVGs from one markdown file, as
files, from a local server, or from CloudFront for embedding in web pages.
`governance.md` is the only file anyone should need to edit to change what they say.

```
governance.md           diagram content — Board, TSC, work groups, co-chairs, projects
events.md               ballot announcements — one date per ballot, the rest derived
build.py                CLI: files into out/, or a publishable tree with --site
serve.py                local dev server (stdlib http.server)
lambda_function.py      AWS Lambda entry point for the /render/* endpoint
src/parse.py            markdown -> Model; select() filters and re-orders work groups
src/options.py          query string -> Options; the one definition of every parameter
src/service.py          routing, caching headers, ETag, the index page
src/theme.py            palette (light and dark), type scale, canvas geometry
src/diagrams/base.py    SVG primitives: canvas, bands, cards, connectors, text fitting
src/diagrams/*.py       one module per diagram
src/events.py           events.md -> ballots, with the derived-date rules
src/pages.py            HTML views (the ballot page) — anything that must collapse
out/, site/             generated (gitignored — regenerate, don't edit)
```

`python build.py` after any change. No dependencies; standard library only, which is
also why the Lambda needs no layer.

## Conventions

- **Never hand-edit generated SVG.** Fix the markdown, the theme, or a diagram module.
- **No colour or font size literals in `src/diagrams/`.** They live in `Theme`. A new
  colour is a new field on `Theme` *and* an entry in `DARK`, or dark mode silently keeps
  the light value.
- **The diagrams carry no title or byline.** They are embedded in pages that already
  have a heading. The only text outside the boxes is a small date stamp bottom right,
  drawn by `Canvas.footer_date` into the margin the cards already leave clear. `title`
  survives as the SVG's accessible name only — it is not drawn.
- **A parameter is defined once, in `src/options.py`.** Both the static build and the
  HTTP endpoints construct `Options`, so they cannot drift. Adding one means: a field,
  parsing in `from_query`, use in the diagrams, a row in the README table and in
  `index_html()`.
- **Layout scales with content.** Column count comes from the number of work groups;
  card titles shrink then wrap; project chips shrink before they overflow a card. Keep
  that property — test 3, 5 and 6 work groups before calling a layout change done.
- **`Name — Value` is the one markdown idiom for an optional qualifier.** TSC members use
  it for a role, projects for a FHIR Accelerator. Both parse through `ROLE_SPLIT` and
  render as a smaller muted line under the name. Reuse it rather than inventing brackets
  or a second separator.
- **A term in brackets is the one way a member line carries dates.** `(until Dec 2027)`,
  `(begins Jan 2027)` or both. `split_term()` in `src/parse.py` strips it before the
  role split, so it works with or without a role and on work group co-chairs, who have
  no role. Months, not days: a term ends with the month named, because that is how
  appointments are announced. Brackets with no recognised clause are left in the text,
  so `(acting)` still reads as part of the name.
- **Expiry removes, incoming does not.** `at(model, when)` drops anyone whose term has
  ended and keeps anyone whose term has not started — an announced successor should be
  visible before they take the seat. Every diagram calls it on the way in; the day it
  resolves against is `Options.when`, which is `asof` or today. Because the note flips
  from "begins" to "until" the moment the term starts, the same markdown is correct on
  both sides of 1 January with no edit.
- **Terms make a diagram time-dependent, so the publish has to be periodic.** A chart
  built in December and never rebuilt still shows December's committee. The scheduled
  rebuild in the workflow is load-bearing, not a convenience.
- **Each diagram answers one question.** Co-chairs: who is on what. Projects: what each
  work group owns. Governance: who governs what — so it names the Board's members and
  deliberately leaves the levels below unpopulated rather than repeating the co-chairs
  view at a smaller size.
- **SVG for diagrams, HTML for anything interactive.** A ballot list has to collapse, so
  it is a page in `src/pages.py`, not a diagram. Both draw their palette from `Theme`, so
  they stay one visual system.
- **Ballot dates are derived, not transcribed.** `OFFSETS` in `src/events.py` encodes
  *Process: HL7 AU Balloting*; a ballot states its voting open date and the rest follows.
  Verified against Ballot 2026-08, which matches to the day. If a published ballot ever
  disagrees, pin that date in `events.md` rather than changing the offsets — the offsets
  are the process, the pin is the exception.
- **Header tone carries the state, and the label reads off the tone.** Green OPEN for a
  ballot running, blue CLOSED for the one that just finished, orange NEXT for the one
  coming up, grey CLOSED for older ballots, and the card background with TENTATIVE for
  anything beyond the next. `presentation()` in `src/pages.py` decides it; the script
  re-derives the same thing on load. Change one and change the other.
- **Ballot item fields are matched by shape, not position.** A version
  (`3.0.0-ballot1`) and a URL are recognised wherever they appear in the bullet; the
  remaining parts stay ordered name, type, work group. It keeps a five-field bullet
  readable and lets either optional field be omitted.
- **Published links are derived from the version, not typed.** `Events.published_url()`
  joins the publication base, the IG's path segment and the version; the longest matching
  name prefix wins so "AU Core" is not shadowed. The link is withheld until the ballot's
  published date, because the build does not exist before then. Verified against the live
  site: `/fhir/core/3.0.0-ballot1` and `/fhir/7.0.0-ballot1` both resolve.
- **Key-date rows are tinted by where today sits in them.** Grey before, light green
  during, light blue after; a single date is a one-day period, so it goes green only on
  the day. `row_state()` decides it and the script re-derives it on load.
- **Status is recomputed in the browser.** The build stamps a status, then a small inline
  script re-evaluates it from `data-opens`/`data-closes` on load, so a page built weeks
  earlier still reads correctly. Without JavaScript the build-time status stands.
- **Adding a diagram:** a module in `src/diagrams/` exposing
  `render(model, theme, options) -> str`, registered in `src/diagrams/__init__.py`.
  It picks up `--only`, `--site`, the routes and every parameter for free.

## Serving

Charts are published into an **existing** CloudFront distribution that this repo does not
own, under the `charts/` prefix of its S3 origin. There is deliberately no Terraform: two
states describing one distribution would fight. `src/service.py` is shared by the dev
server, the Lambda and the site build, so a route behaves the same in all three.
`docs/deploy.md` has the detail.

Two invariants in the workflow protect a bucket and a distribution we share with other
content: the S3 sync's source and destination are both `charts/`, so `--delete` cannot
reach anything else; and the invalidation is `/charts/*`, never `/*`. Keep both.

Publishing has to update **both** origins: the Lambda bundles `governance.md`, so a
content change that only syncs S3 leaves `/render/*` stale. The workflow does both.

## Text fitting

Width is estimated from character counts (`CHAR_WIDTH`, `CHAR_WIDTH_BOLD` in
`src/diagrams/base.py`), calibrated for Segoe UI / Arial — what Windows and PowerPoint
actually use. If you QA by rasterising with cairosvg or rsvg, those substitute DejaVu Sans,
which is noticeably wider: mild apparent tightness in a PNG preview is expected and is not
a real overflow. Judge fit in a browser.

## Background

`docs/session-history.md` records where the content came from, which options were
considered and rejected, and the layout traps already hit. Read it before reworking
the layout or the data sources.

## Provenance

Content originates from the HL7 AU Confluence spaces (work group space home pages) and the
draw.io source of *Process: Work Groups and Projects* in the HA space. When those change,
update `governance.md` — the diagrams are not live views.
