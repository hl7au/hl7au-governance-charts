"""Parse `governance.md` into the model the diagrams draw from.

The markdown is deliberately plain: headings for structure, bullets for content.
Prose between headings is ignored, so the source file can carry its own
instructions without confusing the parser.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Sequence

# "Name — Role", "Name -- Role" and "Name - Role" all split the same way.
ROLE_SPLIT = re.compile(r"\s+(?:—|–|--|-)\s+")
BULLET = re.compile(r"^\s*[-*]\s+(.*\S)\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")

# A member line may end with a term in brackets: "(until Dec 2027)",
# "(begins Jan 2027)" or both, "(begins Jan 2027, until Dec 2029)". Anything in
# brackets that names no term — "(acting)" — is left alone as part of the text.
TRAILING_BRACKET = re.compile(r"\s*\(([^()]*)\)\s*$")
TERM_CLAUSE = re.compile(
    r"\b(?P<kind>begins?|beginning|starts?|starting|from|joins?|joining"
    r"|until|till|through|ends?|ending|to)\b"
    r"\s+(?:(?P<month>[A-Za-z]{3,9})\s+)?(?P<year>(?:19|20)\d{2})", re.I)

MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTH_FULL = ("January", "February", "March", "April", "May", "June", "July",
              "August", "September", "October", "November", "December")
MONTHS = {name.lower(): i
          for names in (MONTH_ABBR, MONTH_FULL)
          for i, name in enumerate(names, 1)}
STARTING = {"begin", "begins", "beginning", "start", "starts", "starting",
            "from", "join", "joins", "joining"}


@dataclass(frozen=True)
class Term:
    """When someone's appointment runs. Months, not days — a term is announced
    as "until Dec 2027", and ends with that month rather than on a given date."""
    begins: date | None = None      # first day of the month named
    ends: date | None = None        # last day of the month named

    def started(self, when: date) -> bool:
        return self.begins is None or when >= self.begins

    def expired(self, when: date) -> bool:
        return self.ends is not None and when > self.ends

    def note(self, when: date) -> str | None:
        """What to print under the name. Incoming members advertise the start;
        once the term is running the end date is the useful fact, so the start
        note is replaced by it the day the term begins."""
        if not self.started(when) and self.begins is not None:
            return f"begins {MONTH_ABBR[self.begins.month - 1]} {self.begins.year}"
        if self.ends is not None:
            return f"until {MONTH_ABBR[self.ends.month - 1]} {self.ends.year}"
        return None


def split_term(text: str) -> tuple[str, Term | None]:
    """'Kate Ebrill — Chair (until Dec 2027)' -> ('Kate Ebrill — Chair', Term)."""
    match = TRAILING_BRACKET.search(text)
    if not match:
        return text, None
    begins = ends = None
    for clause in TERM_CLAUSE.finditer(match.group(1)):
        month = MONTHS.get((clause.group("month") or "").lower())
        year = int(clause.group("year"))
        if clause.group("kind").lower() in STARTING:
            begins = date(year, month or 1, 1)
        else:
            month = month or 12
            ends = date(year, month, calendar.monthrange(year, month)[1])
    if begins is None and ends is None:
        return text, None                       # "(acting)" and friends
    return text[:match.start()].rstrip(), Term(begins, ends)


@dataclass
class Member:
    name: str
    role: str | None = None
    term: Term | None = None

    def active(self, when: date) -> bool:
        """Members stay in the charts until their term ends, and appear as soon
        as they are announced — an incoming member is shown before they start."""
        return self.term is None or not self.term.expired(when)

    def note(self, when: date) -> str | None:
        return self.term.note(when) if self.term else None

    def subtitle(self, when: date) -> str | None:
        """The small line under the name: role, term, or 'role · term'."""
        return " · ".join(p for p in (self.role, self.note(when)) if p) or None


def member(text: str, *, split_role: bool = True) -> Member:
    body, term = split_term(text)
    if not split_role:
        return Member(body, None, term)
    parts = ROLE_SPLIT.split(body, maxsplit=1)
    return Member(parts[0].strip(),
                  parts[1].strip() if len(parts) > 1 else None, term)


@dataclass
class Project:
    name: str
    # FHIR Accelerator running the project, e.g. "Sparked". Project-level only —
    # work groups do not have one.
    accelerator: str | None = None


@dataclass
class WorkGroup:
    name: str
    cochairs: list[Member] = field(default_factory=list)
    projects: list[Project] = field(default_factory=list)


@dataclass
class Model:
    title: str = "HL7 Australia"
    meta: dict[str, str] = field(default_factory=dict)
    board_members: list[Member] = field(default_factory=list)
    tsc: list[Member] = field(default_factory=list)
    work_groups: list[WorkGroup] = field(default_factory=list)

    @property
    def date(self) -> str:
        return self.meta.get("date", "")

    @property
    def board(self) -> str:
        return self.meta.get("board", "HL7 Australia Board")

    @property
    def tsc_title(self) -> str:
        return self.meta.get("tsc-title", "AU Technical Steering Committee (AU-TSC)")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def parse(markdown: str) -> Model:
    model = Model()
    section = None          # 'meta' | 'tsc' | 'workgroups'
    subsection = None       # 'cochairs' | 'projects'
    current_wg: WorkGroup | None = None

    for raw in markdown.splitlines():
        heading = HEADING.match(raw)
        if heading:
            level, text = len(heading.group(1)), heading.group(2)
            if level == 1:
                model.title = text
            elif level == 2:
                key = _slug(text)
                section = {"meta": "meta", "autsc": "tsc", "tsc": "tsc",
                           "board": "board", "boardmembers": "board",
                           "workgroups": "workgroups"}.get(key)
                current_wg, subsection = None, None
            elif level == 3 and section == "workgroups":
                current_wg = WorkGroup(name=text)
                model.work_groups.append(current_wg)
                subsection = None
            elif level == 4 and current_wg is not None:
                key = _slug(text)
                subsection = {"cochairs": "cochairs", "chairs": "cochairs",
                              "projects": "projects"}.get(key)
            continue

        bullet = BULLET.match(raw)
        if not bullet:
            continue
        item = bullet.group(1)

        if section == "meta":
            if ":" in item:
                key, value = item.split(":", 1)
                model.meta[key.strip().lower()] = value.strip()
        elif section in ("tsc", "board"):
            (model.tsc if section == "tsc"
             else model.board_members).append(member(item))
        elif section == "workgroups" and current_wg is not None:
            if subsection == "cochairs":
                # No role split here: a co-chair line is a name, and a hyphen in
                # it belongs to the name. A term in brackets still applies.
                current_wg.cochairs.append(member(item, split_role=False))
            elif subsection == "projects":
                parts = ROLE_SPLIT.split(item, maxsplit=1)
                current_wg.projects.append(
                    Project(parts[0].strip(),
                            parts[1].strip() if len(parts) > 1 else None))

    return model


def select(model: Model, slugs: Sequence[str]) -> Model:
    """Filtered, re-ordered copy. Unknown slugs are ignored; empty means all."""
    if not slugs:
        return model
    from .options import slug as _slug

    index = {_slug(wg.name): wg for wg in model.work_groups}
    chosen = [index[s] for s in slugs if s in index]
    if not chosen:
        return model
    return Model(title=model.title, meta=model.meta, tsc=model.tsc,
                 board_members=model.board_members, work_groups=chosen)


def at(model: Model, when: date | None = None) -> Model:
    """Copy holding only the people serving on `when`.

    Someone whose term ran out is dropped; someone whose term has not started is
    kept, because an incoming appointment is news worth showing. Everything else
    about the model is unchanged.
    """
    when = when or date.today()
    if not _has_terms(model):
        return model

    def serving(members: Sequence[Member]) -> list[Member]:
        return [m for m in members if m.active(when)]

    return Model(
        title=model.title, meta=model.meta,
        board_members=serving(model.board_members),
        tsc=serving(model.tsc),
        work_groups=[WorkGroup(wg.name, serving(wg.cochairs), wg.projects)
                     for wg in model.work_groups])


def _has_terms(model: Model) -> bool:
    return any(m.term for m in model.board_members) \
        or any(m.term for m in model.tsc) \
        or any(m.term for wg in model.work_groups for m in wg.cochairs)


def parse_file(path: str | Path) -> Model:
    return parse(Path(path).read_text(encoding="utf-8"))
