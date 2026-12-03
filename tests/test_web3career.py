"""web3.career source, moderator titles and the token-only pay warning. Replies are fakes."""

import pytest

from ajar.config import load_secrets
from ajar.errors import DataValidationError
from ajar.models import Match
from ajar.rules import evaluate, location_status
from ajar.safety import safety_warnings
from ajar.sources import Web3Career, build_sources
from ajar.telegram import source_label

from .helpers import NOW, PROFILE, make_job

ROW = {"id": "1", "title": "Telegram Community Moderator", "company": "Acme Protocol",
       "location": "Remote", "remote": True, "tags": ["community"],
       "description": "<p>Moderate our <b>Telegram</b> and answer questions about crypto.</p>",
       "apply_url": "https://web3.career/telegram-community-moderator/1?utm=x",
       "url": "https://web3.career/telegram-community-moderator/1",
       "salary": "$1,000/month", "postedAt": "2026-11-29T09:00:00Z"}


class StubHttp:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    def request_json(self, method, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.payload


def fetch(*rows, root=None):
    payload = root if root is not None else ["ok", "fine", list(rows)]
    return Web3Career(StubHttp(payload), "tok_abc").fetch()


def test_it_asks_for_remote_jobs_with_the_token_as_a_parameter_not_in_the_address():
    http = StubHttp(["a", "b", [ROW]])
    Web3Career(http, "tok_abc").fetch()
    url, kwargs = http.calls[0]
    assert url == "https://web3.career/api/v1" and "tok_abc" not in url
    assert kwargs["params"] == {"token": "tok_abc", "remote": "true", "limit": 100}


def test_the_job_list_is_found_wherever_it_sits_in_the_reply():
    assert len(fetch(ROW, root=[[ROW], "x"])) == 1
    assert len(fetch(ROW, root=["x", "y", [ROW]])) == 1


def test_the_link_sent_on_is_the_apply_url_unchanged():
    (job,) = fetch(ROW)
    assert job.url == ROW["apply_url"]
    assert job.source == "web3career" and job.open_listing is False
    assert job.description == "Moderate our Telegram and answer questions about crypto."
    assert job.salary == "$1,000/month"


@pytest.mark.parametrize("posted", [
    "2026-11-29T09:00:00Z", "2026-11-29 09:00:00", 1796029200,
    "Sun, 29 Nov 2026 09:00:00 +0000"])
def test_different_date_styles_are_understood(posted):
    (job,) = fetch({**ROW, "postedAt": posted})
    assert (job.published_at.year, job.published_at.month) == (2026, 11)


def test_an_unreadable_date_is_kept_as_missing_so_the_job_is_rejected_safely():
    (job,) = fetch({**ROW, "postedAt": "last Tuesday-ish"})
    assert job.published_at is None
    assert evaluate(job, PROFILE, NOW).reason == "no_publish_date"


def test_jobs_marked_not_remote_are_left_out():
    assert fetch({**ROW, "remote": False}) == []


@pytest.mark.parametrize("bad", [{**ROW, "apply_url": "http://x.com"}, {**ROW, "title": ""},
                                 {k: v for k, v in ROW.items() if k != "company"}, "text"])
def test_one_bad_record_is_skipped_and_the_rest_survive(bad):
    assert len(fetch(bad, ROW)) == 1


@pytest.mark.parametrize("payload", [{}, [], None, "no", ["a", "b"], {"jobs": []}])
def test_a_changed_reply_shape_is_reported(payload):
    with pytest.raises(DataValidationError) as caught:
        Web3Career(StubHttp(payload), "t").fetch()
    assert caught.value.code == "SOURCE_SHAPE_CHANGED"


@pytest.mark.parametrize("place, status", [
    ("Remote", "unclear"), ("Remote - Worldwide", "open"), ("Remote, United States", "closed"),
    ("", "unclear")])
def test_location_stays_unclear_unless_the_advert_says_otherwise(place, status):
    (job,) = fetch({**ROW, "location": place})
    assert location_status(job) == status


def test_the_source_is_off_without_a_token_and_on_with_one():
    names = lambda token: [s.name for s in build_sources(StubHttp(None), PROFILE, token)]
    assert "web3career" not in names("")
    assert names("tok")[4] == "web3career"
    assert source_label("web3career") == "web3.career"


def test_the_token_is_optional_and_hidden_from_logs():
    base = {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "1",
            "SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SERVICE_KEY": "k"}
    assert load_secrets(base).web3career_token == ""
    assert "tok_abc" not in load_secrets(base).sensitive_values()
    with_token = load_secrets({**base, "WEB3CAREER_TOKEN": " tok_abc "})
    assert with_token.web3career_token == "tok_abc"
    assert "tok_abc" in with_token.sensitive_values()


@pytest.mark.parametrize("title", ["Telegram Moderator", "Discord Moderator (Remote)",
                                   "Community Moderator", "Chat Moderator"])
def test_moderator_titles_match_the_community_track(title):
    job = make_job(title=title, description="Crypto community on Telegram and Discord, moderation.")
    assert isinstance(evaluate(job, PROFILE, NOW), Match)


@pytest.mark.parametrize("text", [
    "You will be paid in tokens.", "Compensation is token-only.", "Rewards paid in project tokens.",
    "Paid with our native token."])
def test_token_only_pay_is_flagged(text):
    assert any("only in tokens" in w for w in safety_warnings(text))


@pytest.mark.parametrize("text", [
    "Paid in USDT every month.", "We never pay in tokens.", "Salary $1,000 per month.",
    "Token holders can join the community."])
def test_normal_pay_wording_is_not_flagged_as_tokens(text):
    assert not any("only in tokens" in w for w in safety_warnings(text))
