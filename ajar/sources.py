"""Job-board adapters. Each one translates a board's own format into Ajar's Job shape.

To add a board: write a class with name, label, min_interval_hours and fetch(),
then add it to build_sources().
"""

import html
import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from .errors import DataValidationError, UpstreamError
from .logs import log
from .models import Job

# Job boards limit how often we may call, so retry once and slowly.
POLITE = {"attempts": 2, "min_wait": 35}


def strip_html(text: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(without_tags)).strip()


def parse_time(value) -> datetime | None:
    """Accept Unix seconds or ISO text. Times without a zone are treated as UTC."""
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 10_000_000_000 else value
            return datetime.fromtimestamp(seconds, timezone.utc)
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _required(raw: dict, key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise DataValidationError(f"missing '{key}'")
    return html.unescape(value).strip()


def _web_link(raw: dict, key: str) -> str:
    link = _required(raw, key)
    if not link.startswith("https://"):
        raise DataValidationError(f"'{key}' is not a secure web link")
    return link


def _strings(value) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [value]
    return tuple(str(v) for v in value or [] if v)


def _split_places(text: str) -> tuple[str, ...] | None:
    places = tuple(p.strip() for p in re.split(r"[,;/|]", text or "") if p.strip())
    return places or None


def parse_all(source: str, payload, parser) -> list[Job]:
    """Parse a feed reply, skipping bad records and detecting a changed format."""
    rows = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise DataValidationError(f"{source}: no 'jobs' list in reply",
                                  code="SOURCE_SHAPE_CHANGED")
    jobs, bad = [], 0
    for row in rows:
        try:
            if not isinstance(row, dict):
                raise DataValidationError("record is not an object")
            jobs.append(parser(row))
        except (DataValidationError, TypeError, AttributeError, ValueError, KeyError) as exc:
            bad += 1
            if bad <= 5:
                log(logging.WARNING, "bad_record_skipped", source=source, detail=str(exc))
    if rows and bad > len(rows) / 2:
        raise DataValidationError(f"{source}: {bad} of {len(rows)} records unreadable",
                                  code="SOURCE_SHAPE_CHANGED")
    return jobs


class Remotive:
    name, label = "remotive", "Remotive"
    min_interval_hours = 5.0  # their limit: about 4 requests a day

    def __init__(self, http):
        self._http = http

    def fetch(self) -> list[Job]:
        payload = self._http.request_json("GET", "https://remotive.com/api/remote-jobs",
                                          service=self.name, **POLITE)
        return parse_all(self.name, payload, self.parse)

    @staticmethod
    def parse(raw: dict) -> Job:
        place = raw.get("candidate_required_location") or ""
        return Job(source="remotive", title=_required(raw, "title"),
                   company=_required(raw, "company_name"), url=_web_link(raw, "url"),
                   description=strip_html(raw.get("description", "")),
                   published_at=parse_time(raw.get("publication_date")),
                   location_text=place, locations=_split_places(place),
                   salary=raw.get("salary") or "")


class Jobicy:
    name, label = "jobicy", "Jobicy"
    min_interval_hours = 5.0  # their limit: never more than once an hour

    def __init__(self, http):
        self._http = http

    def fetch(self) -> list[Job]:
        payload = self._http.request_json("GET", "https://jobicy.com/api/v2/remote-jobs",
                                          service=self.name, params={"count": 200}, **POLITE)
        return parse_all(self.name, payload, self.parse)

    @staticmethod
    def parse(raw: dict) -> Job:
        place = raw.get("jobGeo") or ""
        salary = ""
        if raw.get("salaryMin"):
            parts = [str(raw["salaryMin"]), str(raw.get("salaryMax") or "")]
            salary = " ".join(filter(None, [
                raw.get("salaryCurrency"), "-".join(filter(None, parts)),
                raw.get("salaryPeriod")]))
        return Job(source="jobicy", title=_required(raw, "jobTitle"),
                   company=_required(raw, "companyName"), url=_web_link(raw, "url"),
                   description=strip_html(raw.get("jobDescription")
                                          or raw.get("jobExcerpt", "")),
                   published_at=parse_time(raw.get("pubDate")),
                   location_text=place, locations=_split_places(place),
                   seniority=_strings(raw.get("jobLevel")), salary=salary)


class Himalayas:
    name, label = "himalayas", "Himalayas"
    may_be_empty = True  # searches can all come back with nothing
    min_interval_hours = 20.0  # their data refreshes once a day
    URL = "https://himalayas.app/jobs/api/search"
    MAX_SEARCHES = 12

    def __init__(self, http, searches: list[str]):
        self._http = http
        self._searches = searches[: self.MAX_SEARCHES]

    def fetch(self) -> list[Job]:
        jobs: dict[str, Job] = {}
        failures: list[Exception] = []
        for number, query in enumerate(self._searches):
            if number:
                self._http.sleep(1.5)
            try:
                payload = self._http.request_json(
                    "GET", self.URL, service=self.name,
                    params={"q": query, "country": "NG", "sort": "recent", "page": 1})
                for job in parse_all(self.name, payload, self.parse):
                    jobs[job.url] = job
            except (UpstreamError, DataValidationError) as exc:
                failures.append(exc)
                log(logging.WARNING, "search_failed", source=self.name, query=query,
                    error_code=exc.code)
                if exc.code in ("UPSTREAM_429", "UPSTREAM_AUTH", "CIRCUIT_OPEN"):
                    break  # more searches would only make it worse
        if failures and not jobs:
            raise failures[0]
        return list(jobs.values())

    @staticmethod
    def parse(raw: dict) -> Job:
        restrictions = raw.get("locationRestrictions")
        locations = None
        if isinstance(restrictions, list):
            # The docs show both plain names and objects, so accept either.
            names = [item.get("name") or item.get("alpha2") if isinstance(item, dict)
                     else item for item in restrictions]
            locations = tuple(str(n) for n in names if n)
            if restrictions and not locations:
                locations = None
        salary = ""
        if raw.get("minSalary"):
            top = f"-{raw['maxSalary']}" if raw.get("maxSalary") else ""
            salary = " ".join(filter(None, [
                raw.get("currency"), f"{raw['minSalary']}{top}", raw.get("salaryPeriod")]))
        if locations is None:
            place = ""
        else:
            place = ", ".join(locations[:6]) if locations else "Worldwide"
        return Job(source="himalayas", title=_required(raw, "title"),
                   company=_required(raw, "companyName"),
                   url=_web_link(raw, "applicationLink"),
                   description=strip_html(raw.get("description") or raw.get("excerpt", "")),
                   published_at=parse_time(raw.get("pubDate")),
                   expires_at=parse_time(raw.get("expiryDate")),
                   location_text=place, locations=locations,
                   timezones=tuple(float(z) for z in raw.get("timezoneRestrictions") or []
                                   if isinstance(z, (int, float))),
                   seniority=_strings(raw.get("seniority")), salary=salary)


class RemoteOK:
    """Their terms ask for a link back to their post and for them to be named as the source."""

    name, label = "remoteok", "Remote OK"
    min_interval_hours = 5.0  # no published limit found; kept gentle (the feed runs a day late)
    URL = "https://remoteok.com/api"

    def __init__(self, http):
        self._http = http

    def fetch(self) -> list[Job]:
        payload = self._http.request_json("GET", self.URL, service=self.name, **POLITE)
        if not isinstance(payload, list):
            raise DataValidationError(f"{self.name}: reply is not a list",
                                      code="SOURCE_SHAPE_CHANGED")
        # The first entry is a legal notice, not a job.
        rows = [row for row in payload
                if not (isinstance(row, dict) and "legal" in row)]
        return parse_all(self.name, {"jobs": rows}, self.parse)

    @staticmethod
    def parse(raw: dict) -> Job:
        url = _web_link(raw, "url")
        if not url.lower().startswith("https://remoteok.com/"):
            raise DataValidationError("'url' does not point to Remote OK")
        place = html.unescape(str(raw.get("location") or "")).strip()
        low, high = raw.get("salary_min"), raw.get("salary_max")
        salary = "-".join(str(v) for v in (low, high) if v)
        return Job(source="remoteok", title=_required(raw, "position"),
                   company=_required(raw, "company"), url=url,
                   description=strip_html(raw.get("description", "")),
                   published_at=parse_time(raw.get("date") or raw.get("epoch")),
                   location_text=place, locations=_split_places(place),
                   salary=f"{salary} (as listed on Remote OK)" if salary else "")


REMOTE_WORDS = re.compile(r"\b(remote|home[ -]based|anywhere|worldwide|distributed)\b",
                          re.IGNORECASE)
REMOTE_PREFIX = re.compile(r"^\s*(fully\s+remote|remote|home[ -]based)\b[\s\-–—:,]*",
                           re.IGNORECASE)


class CompanyBoard:
    """What every company careers page shares.

    Each company is a separate source, so one broken page raises its own alert
    and cannot stop the others.
    """

    ats = ""  # the hiring system the page runs on
    min_interval_hours = 5.0
    may_be_empty = True  # a company can have no remote openings

    def __init__(self, http, token: str, company: str):
        self._http = http
        self.token, self.company = token, company
        self.name = f"{self.ats}_{token}"
        self.label = f"{company} careers page"


class GreenhouseBoard(CompanyBoard):
    """Read through Greenhouse's public Job Board API."""

    ats = "greenhouse"

    def fetch(self) -> list[Job]:
        payload = self._http.request_json(
            "GET", f"https://boards-api.greenhouse.io/v1/boards/{self.token}/jobs",
            service=self.name, params={"content": "true"})
        jobs = parse_all(self.name, payload, self.parse)
        remote = [job for job in jobs if REMOTE_WORDS.search(job.location_text)]
        log(logging.INFO, "remote_filter", source=self.name, listed=len(jobs),
            remote=len(remote))
        return remote

    def parse(self, raw: dict) -> Job:
        location = raw.get("location")
        place = ""
        if isinstance(location, dict):
            place = str(location.get("name") or "").strip()
        # "Home based - Worldwide" means: remote, and the place is "Worldwide".
        area = REMOTE_PREFIX.sub("", place).strip(" ()")
        # The reply may send the description as escaped HTML, so unescape before stripping.
        description = strip_html(html.unescape(raw.get("content") or ""))
        return Job(source=self.name, title=_required(raw, "title"), company=self.company,
                   url=_web_link(raw, "absolute_url"), description=description,
                   # updated_at is the documented date; it can be later than the posting date.
                   published_at=parse_time(raw.get("first_published")
                                           or raw.get("updated_at")),
                   open_listing=True, location_text=place,
                   locations=_split_places(area) or (("remote",) if place else None))


def _place_texts(raw: dict) -> list[str]:
    """The main location plus any extra ones, as written."""
    extra = raw.get("secondaryLocations")
    items = [raw.get("location")]
    if isinstance(extra, list):
        items += [item.get("location") for item in extra if isinstance(item, dict)]
    return [item.strip() for item in items if isinstance(item, str) and item.strip()]


def _open_places(texts: list[str]) -> tuple[str, ...] | None:
    """Turn location texts into places. Never returns an empty tuple, which would read as 'open to all'."""
    places: list[str] = []
    for text in texts:
        area = REMOTE_PREFIX.sub("", text).strip(" ()")
        places += _split_places(area) or ()
    return tuple(places) or (("remote",) if texts else None)


def _is_remote_row(row) -> bool:
    if not isinstance(row, dict):
        return True  # keep it, so the parser counts it as a bad record
    kind = row.get("workplaceType")
    # "Hybrid" means some days in an office, even when isRemote is also true.
    return kind == "Remote" or (not kind and row.get("isRemote") is True)


class AshbyBoard(CompanyBoard):
    """Read through Ashby's public Job Postings API (used by many web3 companies)."""

    ats = "ashby"

    def fetch(self) -> list[Job]:
        payload = self._http.request_json(
            "GET", f"https://api.ashbyhq.com/posting-api/job-board/{self.token}",
            service=self.name)
        rows = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise DataValidationError(f"{self.name}: no 'jobs' list in reply",
                                      code="SOURCE_SHAPE_CHANGED")
        # If the remote fields vanished, every job would be dropped without a word.
        if rows and not any(isinstance(r, dict) and ("workplaceType" in r or "isRemote" in r)
                            for r in rows):
            raise DataValidationError(f"{self.name}: remote fields are missing",
                                      code="SOURCE_SHAPE_CHANGED")
        # Unlisted jobs are not meant to be shown.
        listed = [r for r in rows
                  if not (isinstance(r, dict) and r.get("isListed") is False)]
        remote = parse_all(self.name, {"jobs": [r for r in listed if _is_remote_row(r)]},
                           self.parse)
        log(logging.INFO, "remote_filter", source=self.name, listed=len(listed),
            remote=len(remote))
        return remote

    def parse(self, raw: dict) -> Job:
        texts = _place_texts(raw)
        description = (raw.get("descriptionPlain")
                       or strip_html(raw.get("descriptionHtml") or ""))
        return Job(source=self.name, title=_required(raw, "title"), company=self.company,
                   url=_web_link(raw, "jobUrl"),
                   description=re.sub(r"\s+", " ", description).strip(),
                   published_at=parse_time(raw.get("publishedAt")),
                   open_listing=True, location_text="; ".join(texts[:6]),
                   locations=_open_places(texts))


def _posted_time(value) -> datetime | None:
    """web3.career says its date format varies, so try ISO, Unix and email-style dates."""
    parsed = parse_time(value)
    if parsed or not isinstance(value, str) or not value.strip():
        return parsed
    try:
        stamp = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, IndexError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


class Web3Career:
    """web3.career's free API. The terms: show each job with its own apply_url, unchanged and
    followable, and keep the token private. Only the 'apply_url' link is ever sent on."""

    name, label = "web3career", "web3.career"
    min_interval_hours = 5.0
    URL = "https://web3.career/api/v1"

    def __init__(self, http, token: str):
        self._http, self._token = http, token

    def fetch(self) -> list[Job]:
        # The token travels as a query parameter; the HTTP layer never logs web addresses.
        payload = self._http.request_json(
            "GET", self.URL, service=self.name, **POLITE,
            params={"token": self._token, "remote": "true", "limit": 100})
        # The jobs sit in a nested list inside a mixed root list, so find it, not a fixed position.
        rows = next((item for item in payload if isinstance(item, list)), None) \
            if isinstance(payload, list) else None
        if rows is None:
            raise DataValidationError(f"{self.name}: no job list in reply",
                                      code="SOURCE_SHAPE_CHANGED")
        remote = [r for r in rows if not (isinstance(r, dict) and r.get("remote") is False)]
        return parse_all(self.name, {"jobs": remote}, self.parse)

    @staticmethod
    def parse(raw: dict) -> Job:
        place = html.unescape(str(raw.get("location") or "")).strip()
        return Job(source="web3career", title=_required(raw, "title"),
                   company=_required(raw, "company"), url=_web_link(raw, "apply_url"),
                   description=strip_html(raw.get("description") or ""),
                   published_at=_posted_time(raw.get("postedAt")),
                   location_text=place, locations=_open_places([place] if place else []),
                   salary=str(raw.get("salary") or "").strip())


class OpenTrain:
    """OpenTrain's public jobs API: per-task and contract AI-training work, built for sites like this.

    Their request: keep each job's own link, keep title and pay accurate, show 'via OpenTrain'.
    No key is needed. Asking with country=NG returns jobs open to Nigeria and jobs with no limit.
    """

    name, label = "opentrain", "OpenTrain"
    min_interval_hours = 5.0
    URL = "https://www.opentrain.ai/app/api/public/v1/jobs"
    PAGE_SIZE, MAX_PAGES = 25, 3  # newest first, and a 3-day rule needs few pages

    def __init__(self, http):
        self._http = http

    def fetch(self) -> list[Job]:
        rows: list = []
        cursor = None
        for page in range(self.MAX_PAGES):
            if page:
                self._http.sleep(1.0)
            params = {"order": "newest", "limit": self.PAGE_SIZE, "country": "NG"}
            if cursor:
                params["cursor"] = cursor
            payload = self._http.request_json("GET", self.URL, service=self.name,
                                              params=params, **POLITE)
            page_rows = payload.get("jobs") if isinstance(payload, dict) else None
            if not isinstance(page_rows, list):
                raise DataValidationError(f"{self.name}: no 'jobs' list in reply",
                                          code="SOURCE_SHAPE_CHANGED")
            rows.extend(page_rows)
            cursor = payload.get("nextCursor")
            if not cursor:
                break
        return parse_all(self.name, {"jobs": rows}, self.parse)

    @staticmethod
    def parse(raw: dict) -> Job:
        places = raw.get("location")
        if isinstance(places, str):
            places = _split_places(places) or ()
        names = tuple(str(p) for p in places or [] if p)
        description = raw.get("description") or strip_html(raw.get("descriptionHtml") or "")
        return Job(source="opentrain", title=_required(raw, "title"),
                   company=str(raw.get("company") or "OpenTrain AI").strip() or "OpenTrain AI",
                   url=_web_link(raw, "url"), description=strip_html(str(description)),
                   published_at=parse_time(raw.get("datePosted")),
                   location_text=", ".join(names[:6]) or "Worldwide", locations=names,
                   salary=str(raw.get("pay") or "").strip())


BOARD_TYPES = (("greenhouse_boards", GreenhouseBoard), ("ashby_boards", AshbyBoard))


def build_sources(http, profile: dict, web3career_token: str = "") -> list:
    boards = [board_type(http, board["token"], board["company"])
              for key, board_type in BOARD_TYPES
              for board in profile.get(key, [])]
    optional = [Web3Career(http, web3career_token)] if web3career_token else []
    if not optional:
        log(logging.INFO, "source_not_configured", source="web3career",
            detail="WEB3CAREER_TOKEN is not set, so web3.career is skipped")
    return [Remotive(http), Jobicy(http), Himalayas(http, profile["himalayas_searches"]),
            RemoteOK(http), OpenTrain(http), *optional, *boards]
