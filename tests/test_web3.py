"""Web3 sources, job tracks and scam warnings. Replies are fakes in Ashby's documented shape."""

import pytest

from ajar.config import validate_profile
from ajar.errors import ConfigError, DataValidationError
from ajar.models import Match, is_company_source
from ajar.rules import evaluate, location_status
from ajar.safety import safety_warnings
from ajar.sources import AshbyBoard
from ajar.telegram import source_label

from .helpers import NOW, PROFILE, make_job

ROW = {"title": "Trading Operations Associate", "location": "Remote",
       "secondaryLocations": [], "isListed": True, "isRemote": True,
       "workplaceType": "Remote", "publishedAt": "2026-11-28T10:00:00.000+00:00",
       "descriptionPlain": "Crypto trading,\n\nwallets and DeFi.",
       "jobUrl": "https://jobs.ashbyhq.com/acme/1"}


class StubHttp:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    def request_json(self, method, url, **kwargs):
        self.calls.append(url)
        return self.payload


def fetch(*rows):
    return AshbyBoard(StubHttp({"apiVersion": "1", "jobs": list(rows)}), "acme", "Acme").fetch()


def test_ashby_uses_the_documented_address_and_reads_a_job():
    http = StubHttp({"jobs": [ROW]})
    (job,) = AshbyBoard(http, "acme", "Acme").fetch()
    assert http.calls == ["https://api.ashbyhq.com/posting-api/job-board/acme"]
    assert (job.source, job.company, job.open_listing) == ("ashby_acme", "Acme", True)
    assert job.description == "Crypto trading, wallets and DeFi."
    assert job.published_at.day == 28


@pytest.mark.parametrize("change", [
    {"isListed": False},
    {"workplaceType": "OnSite", "isRemote": False},
    {"workplaceType": "Hybrid", "isRemote": True},
    {"workplaceType": None, "isRemote": False},
])
def test_ashby_leaves_out_hidden_office_and_hybrid_jobs(change):
    assert fetch({**ROW, **change}) == []


def test_ashby_keeps_a_job_flagged_remote_without_a_workplace_type():
    assert len(fetch({**ROW, "workplaceType": None})) == 1


@pytest.mark.parametrize("main, extra, status", [
    ("Remote", [], "unclear"),
    ("Remote - Worldwide", [], "open"),
    ("Remote - EMEA", [], "maybe"),
    ("United States", [], "closed"),
    ("Remote", ["United States"], "closed"),
    ("United States", ["Nigeria"], "open"),
    ("", [], "unclear"),
])
def test_ashby_locations_never_become_open_by_accident(main, extra, status):
    (job,) = fetch({**ROW, "location": main,
                    "secondaryLocations": [{"location": name} for name in extra]})
    assert location_status(job) == status


@pytest.mark.parametrize("payload", [
    {}, [], None, {"jobs": "no"}, {"jobs": [{"title": "x", "jobUrl": "https://a.b"}]}])
def test_ashby_changed_format_is_detected(payload):
    with pytest.raises(DataValidationError) as caught:
        AshbyBoard(StubHttp(payload), "acme", "Acme").fetch()
    assert caught.value.code == "SOURCE_SHAPE_CHANGED"


def test_ashby_empty_board_is_not_a_failure():
    assert fetch() == []


def test_ashby_counts_as_a_company_page():
    assert is_company_source("ashby_kraken.com")
    assert source_label("ashby_kraken.com") == "the company's careers page"
    assert not is_company_source("remoteok")


@pytest.mark.parametrize("token", ["../x", "a..b", "a/b", "a?b=1", ".hidden", ""])
def test_unsafe_ashby_tokens_are_refused(token):
    with pytest.raises(ConfigError):
        validate_profile({**PROFILE, "ashby_boards": [{"token": token, "company": "X"}]})


@pytest.mark.parametrize("title", [
    "Trading Operations Associate", "Junior Market Analyst", "On-chain Analyst",
    "Community Specialist", "Client Service Associate"])
def test_web3_titles_now_match(title):
    job = make_job(title=title, description="Crypto trading, wallets, DeFi and Discord.")
    assert isinstance(evaluate(job, PROFILE, NOW), Match)


def test_senior_trading_titles_stay_out():
    job = make_job(title="Senior Trading Analyst")
    assert evaluate(job, PROFILE, NOW).reason == "excluded_title"


def test_search_list_fits_the_himalayas_limit():
    assert len(PROFILE["himalayas_searches"]) <= 12


@pytest.mark.parametrize("text, expected", [
    ("Download our meeting app before the call.", "install software"),
    ("Please install this tool to join the interview.", "install software"),
    ("Connect your wallet to apply.", "connect a wallet"),
    ("Clone our repository and run the project before we talk.", "run their code"),
    ("You will be trading with your own funds.", "your own money"),
    ("There is a small evaluation fee.", "Do not pay"),
])
def test_web3_scam_wording_is_flagged(text, expected):
    assert any(expected in warning for warning in safety_warnings(text))


@pytest.mark.parametrize("text", [
    "Help users who cannot connect their wallet to our app.",
    "You will guide customers to connect your wallet support team with product.",
    "We will never ask you to download meeting software.",
    "There is no evaluation fee.",
    "Install and configure monitoring tools for our servers.",
])
def test_ordinary_web3_wording_is_not_flagged(text):
    assert safety_warnings(text) == ()
