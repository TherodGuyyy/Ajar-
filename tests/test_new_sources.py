"""Remote OK and company career pages. Replies are fakes shaped like the documented formats."""

import pytest

from ajar.config import validate_profile
from ajar.errors import ConfigError, DataValidationError, UpstreamRejected
from ajar.pipeline import Pipeline
from ajar.models import Match
from ajar.rules import evaluate, location_status
from ajar.sources import GreenhouseBoard, Himalayas, RemoteOK, build_sources
from ajar.store import SupabaseStore
from ajar.telegram import format_job, plain_job

from .helpers import NOW, PROFILE, FakeNotifier, FakeStore

LEGAL = {"last_updated": 1795000000, "legal": "Link back and credit Remote OK."}
ROW = {"position": "Junior Python Developer", "company": "Acme",
       "url": "https://remoteOK.com/remote-jobs/123", "location": "Worldwide",
       "date": "2026-11-25T10:00:00+00:00", "salary_min": 0, "salary_max": 0,
       "description": "<p>Python and GitHub</p>"}
GH = {"id": 1, "title": "Junior Support Engineer", "updated_at": "2026-11-25T10:00:00-05:00",
      "location": {"name": "Home based - Worldwide"},
      "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1",
      "content": "&lt;p&gt;Help users &amp;amp; fix problems.&lt;/p&gt;"}


class StubHttp:
    def __init__(self, payload=None, error=None):
        self.payload, self.error, self.calls = payload, error, []

    def request_json(self, method, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return self.payload


def board(*rows):
    return GreenhouseBoard(StubHttp({"jobs": list(rows)}), "acme", "Acme")


# A title that matches one of the job tracks, first posted long ago.
OLD_FIT = {**GH, "title": "Junior Technical Support Engineer",
           "first_published": "2026-01-01T00:00:00Z"}


def at(place):
    return {**GH, "location": {"name": place}}


def test_remoteok_skips_the_legal_notice_and_reads_jobs():
    (job,) = RemoteOK(StubHttp([LEGAL, ROW])).fetch()
    assert (job.title, job.company, job.source) == ("Junior Python Developer", "Acme", "remoteok")
    assert job.description == "Python and GitHub"
    assert job.salary == ""
    assert location_status(job) == "open"


def test_remoteok_blank_location_is_unclear_not_open():
    (job,) = RemoteOK(StubHttp([LEGAL, {**ROW, "location": ""}])).fetch()
    assert location_status(job) == "unclear"


@pytest.mark.parametrize("payload", [{}, {"jobs": []}, "blocked", None, [LEGAL, {"x": 1}]])
def test_remoteok_changed_format_is_detected(payload):
    with pytest.raises(DataValidationError) as caught:
        RemoteOK(StubHttp(payload)).fetch()
    assert caught.value.code == "SOURCE_SHAPE_CHANGED"


def test_remoteok_link_must_point_back_to_remoteok():
    with pytest.raises(DataValidationError):
        RemoteOK.parse({**ROW, "url": "https://remoteok.com.evil.example/job"})


@pytest.mark.parametrize("place, status", [
    ("Home based - Worldwide", "open"),
    ("Home Based - Europe, Middle East, Africa", "open"),
    ("Remote - Nigeria", "open"),
    ("Home based - EMEA", "maybe"),
    ("Remote", "unclear"),
    ("Home based", "unclear"),
    ("Home based - Americas", "closed"),
    ("Remote, Portugal", "closed"),
])
def test_company_page_locations(place, status):
    (job,) = board(at(place)).fetch()
    assert location_status(job) == status
    assert job.location_text == place


def test_office_jobs_are_left_out():
    assert board(at("London"), at("Lagos")).fetch() == []


def test_escaped_description_becomes_plain_text():
    (job,) = board(GH).fetch()
    assert job.description == "Help users & fix problems."


def test_first_published_wins_over_updated_at():
    (job,) = board({**GH, "first_published": "2026-01-01T00:00:00Z"}).fetch()
    assert job.published_at.month == 1


def test_old_but_still_listed_company_job_is_kept_with_a_warning():
    """Bug from the first live run: open company-page jobs were dropped for their age."""
    (job,) = board(OLD_FIT).fetch()
    result = evaluate(job, PROFILE, NOW)
    assert isinstance(result, Match)
    assert any("Older advert" in warning for warning in result.warnings)
    assert not any("last 3 days" in reason for reason in result.reasons)


def test_recent_company_job_has_no_age_warning():
    (job,) = board({**OLD_FIT, "first_published": "2026-11-25T10:00:00Z"}).fetch()
    result = evaluate(job, PROFILE, NOW)
    assert isinstance(result, Match)
    assert not any("Older advert" in warning for warning in result.warnings)


def test_other_filters_still_apply_to_old_company_jobs():
    (senior,) = board({**OLD_FIT, "title": "Senior Technical Support Engineer"}).fetch()
    (closed,) = board({**OLD_FIT, "location": {"name": "Home based - Americas"}}).fetch()
    assert evaluate(senior, PROFILE, NOW).reason == "excluded_title"
    assert evaluate(closed, PROFILE, NOW).reason == "location_closed"


def test_old_feed_advert_is_still_rejected():
    (job,) = RemoteOK(StubHttp([LEGAL, {**ROW, "date": "2026-01-01T00:00:00+00:00"}])).fetch()
    assert evaluate(job, PROFILE, NOW).reason == "too_old"


def test_queue_expiry_ages_company_jobs_from_when_they_were_found():
    http = StubHttp()
    SupabaseStore(http, "https://x.supabase.co", "sb_secret_test").expire_pending(NOW)
    feeds, companies = (kwargs["params"] for _, kwargs in http.calls)
    assert feeds["and"] == "(source.not.like.greenhouse_*,source.not.like.ashby_*)"
    assert companies["or"] == "(source.like.greenhouse_*,source.like.ashby_*)"
    assert "published_at" in feeds and "first_seen_at" in companies
    assert "published_at" not in companies
    assert feeds["status"] == companies["status"] == "eq.pending"


def test_company_page_uses_its_own_name_in_the_address():
    source = board(GH)
    source.fetch()
    url, kwargs = source._http.calls[0]
    assert url == "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
    assert kwargs["params"] == {"content": "true"}


def test_new_sources_are_built_from_the_profile():
    names = [s.name for s in build_sources(StubHttp(), PROFILE)]
    assert names == ["remotive", "jobicy", "himalayas", "remoteok",
                     "greenhouse_canonical", "greenhouse_remotasks",
                     "greenhouse_consensys", "greenhouse_bitgo", "ashby_kraken.com",
                     "ashby_chainlink-labs", "ashby_phantom", "ashby_uniswap"]


def test_old_profile_without_boards_still_works():
    old = {k: v for k, v in PROFILE.items() if not k.endswith("_boards")}
    validate_profile(old)
    assert len(build_sources(StubHttp(), old)) == 4


@pytest.mark.parametrize("boards", [
    "canonical", [{"token": "../x", "company": "A"}], [{"token": "a"}], [None],
    [{"token": "a", "company": "A"}] * 2,
    [{"token": f"c{n}", "company": "C"} for n in range(11)],
])
def test_bad_board_settings_are_refused(boards):
    with pytest.raises(ConfigError):
        validate_profile({**PROFILE, "greenhouse_boards": boards})


def run(*sources):
    store, notifier = FakeStore(), FakeNotifier()
    result = Pipeline(list(sources), store, notifier, PROFILE, lambda: NOW).run()
    return result, store, notifier


def test_company_with_no_remote_jobs_is_not_a_failure():
    result, store, _ = run(board(at("London")))
    assert result["status"] == "ok"
    assert store.states["greenhouse_acme"]["consecutive_failures"] == 0


def test_empty_himalayas_is_still_allowed():
    assert Himalayas.may_be_empty


def test_one_broken_company_page_does_not_stop_other_sources():
    broken = GreenhouseBoard(StubHttp(error=UpstreamRejected("HTTP 404")), "gone", "Gone")
    result, store, _ = run(broken, board(GH))
    assert result["status"] == "partial"
    assert result["sources_ok"] == 1
    assert store.states["greenhouse_gone"]["consecutive_failures"] == 1


@pytest.mark.parametrize("source, label", [
    ("remoteok", "via Remote OK"), ("greenhouse_canonical", "careers page")])
def test_alerts_name_the_source(source, label):
    row = {"title": "T", "company": "C", "score": 70, "track": "x", "source": source,
           "url": "https://example.com/1", "fingerprint": "f"}
    assert label in format_job(row)
    assert label in plain_job(row)


def test_cleanup_never_forgets_company_jobs():
    """Forgetting a job that is still listed would alert on it a second time."""
    http = StubHttp()
    SupabaseStore(http, "https://x.supabase.co", "sb_secret_test").prune(NOW, NOW)
    jobs_delete = http.calls[0][1]["params"]
    assert jobs_delete["and"] == "(source.not.like.greenhouse_*,source.not.like.ashby_*)"
