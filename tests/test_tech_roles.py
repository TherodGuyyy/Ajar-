"""Backend, cloud, DevOps and AI-automation roles must reach the alerts (they were being missed)."""

import pytest

from ajar.models import Match
from ajar.rules import evaluate

from .helpers import NOW, PROFILE, make_job

STACK = "We use Python, AWS, Docker, PostgreSQL and GitHub Actions to build APIs."


@pytest.mark.parametrize("title", [
    "Backend Engineer", "Back-end Developer (Python)", "Software Engineer", "Software Developer",
    "Python Developer", "DevOps Engineer", "Cloud Engineer", "Site Reliability Engineer",
    "Platform Engineer", "Automation Engineer", "AI Automation Specialist",
    "Workflow Automation Engineer", "Integration Engineer", "Full-Stack Developer",
    "Data Engineer", "AI Agent Developer", "Associate Software Engineer",
    "Junior DevOps Engineer", "Node.js Developer", "SRE", "Solutions Engineer"])
def test_building_roles_now_match(title):
    result = evaluate(make_job(title=title, description=STACK), PROFILE, NOW)
    assert isinstance(result, Match), (title, result)
    assert result.track == "Backend / cloud / DevOps / AI automation" or "Automation" in result.track


@pytest.mark.parametrize("title, reason", [
    ("Senior Backend Engineer", "excluded_title"),
    ("Staff Software Engineer", "excluded_title"),
    ("Software Engineer III", "excluded_title"),
    ("Lead DevOps Engineer", "excluded_title"),
    ("Cloud Architect", "excluded_title"),
    ("Sales Representative", "no_matching_role"),
])
def test_senior_or_unrelated_titles_stay_out(title, reason):
    assert evaluate(make_job(title=title, description=STACK), PROFILE, NOW).reason == reason


def test_a_role_asking_for_five_years_is_still_too_much():
    job = make_job(title="Backend Engineer", description=STACK + " 5+ years of experience.")
    assert evaluate(job, PROFILE, NOW).reason == "too_much_experience"


def test_the_himalayas_searches_cover_building_roles_within_the_limit():
    searches = PROFILE["himalayas_searches"]
    assert len(searches) <= 12
    assert {"backend developer", "cloud devops", "AI automation", "software engineer"} <= set(searches)
