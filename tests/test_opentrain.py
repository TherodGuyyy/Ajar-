"""OpenTrain source: its public API, shown as 'via OpenTrain'. Replies are fakes."""

import pytest

from ajar.errors import DataValidationError
from ajar.models import Match
from ajar.rules import evaluate
from ajar.sources import OpenTrain, build_sources
from ajar.telegram import source_label

from .helpers import NOW, PROFILE

ROW = {"id": "abc", "title": "AI Agent Evaluation Specialist", "company": "OpenTrain AI",
       "url": "https://www.opentrain.ai/jobs/ai-agent-evaluation-abc/", "pay": "$30 per hour",
       "payType": "PAY_PER_HOUR", "jobType": "contract", "remote": True,
       "location": ["Nigeria", "Kenya"], "countries": ["NG", "KE"],
       "datePosted": "2026-11-25T09:00:00Z",
       "description": "Write Python tests with pytest to check how well AI agents solve tasks."}


class StubHttp:
    def __init__(self, *pages):
        self.pages, self.calls, self.slept = list(pages), [], []

    def request_json(self, method, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.pages.pop(0)

    def sleep(self, seconds):
        self.slept.append(seconds)


def page(*rows, cursor=None):
    return {"generatedAt": "2026-11-26T00:00:00Z", "jobs": list(rows), "nextCursor": cursor}


def test_it_asks_for_newest_jobs_open_to_nigeria():
    http = StubHttp(page(ROW))
    OpenTrain(http).fetch()
    url, kwargs = http.calls[0]
    assert url == "https://www.opentrain.ai/app/api/public/v1/jobs"
    assert kwargs["params"] == {"order": "newest", "limit": 25, "country": "NG"}


def test_the_job_keeps_its_own_link_title_and_pay():
    (job,) = OpenTrain(StubHttp(page(ROW))).fetch()
    assert job.url == ROW["url"] and job.title == ROW["title"] and job.salary == "$30 per hour"
    assert job.source == "opentrain" and job.locations == ("Nigeria", "Kenya")


def test_it_follows_the_page_cursor_but_stops_after_three_pages():
    http = StubHttp(page(ROW, cursor="c1"), page({**ROW, "id": "b", "title": "Other Role"}, cursor="c2"),
                    page({**ROW, "title": "Third Role"}, cursor="c3"))
    jobs = OpenTrain(http).fetch()
    assert len(jobs) == 3 and len(http.calls) == 3
    assert http.calls[1][1]["params"]["cursor"] == "c1"
    assert http.slept == [1.0, 1.0]


def test_a_job_with_no_country_list_counts_as_open_to_everyone():
    (job,) = OpenTrain(StubHttp(page({**ROW, "location": None, "countries": None}))).fetch()
    assert job.locations == () and job.location_text == "Worldwide"


def test_a_changed_reply_shape_is_reported_not_guessed():
    with pytest.raises(DataValidationError) as error:
        OpenTrain(StubHttp({"oops": 1})).fetch()
    assert error.value.code == "SOURCE_SHAPE_CHANGED"


def test_one_bad_record_is_skipped_but_the_rest_survive():
    jobs = OpenTrain(StubHttp(page(ROW, {"id": "x"}, {**ROW, "title": "Second Role"}))).fetch()
    assert len(jobs) == 2


def test_an_insecure_link_is_refused():
    jobs = OpenTrain(StubHttp(page(ROW, {**ROW, "url": "http://example.com/x", "title": "Bad"}))).fetch()
    assert [j.title for j in jobs] == [ROW["title"]]


def test_a_recent_matching_job_becomes_an_alert():
    (job,) = OpenTrain(StubHttp(page(ROW))).fetch()
    assert isinstance(evaluate(job, PROFILE, NOW), Match)


def test_it_is_registered_and_labelled():
    names = [s.name for s in build_sources(StubHttp(), PROFILE)]
    assert "opentrain" in names
    assert source_label("opentrain") == "OpenTrain"
