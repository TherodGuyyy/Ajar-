"""AI agent evaluation and RL-environment roles (the newer layer above plain AI training) must reach the alerts."""

import pytest

from ajar.models import Match
from ajar.rules import evaluate

from .helpers import NOW, PROFILE, make_job

WORK = "Write Python tests with pytest and Docker to check how well AI agents solve developer tasks."


@pytest.mark.parametrize("title", [
    "Freelance Agent Evaluation Engineer", "RL Environment Developer", "Reinforcement Learning Environment Builder",
    "AI Agent Evaluation Specialist", "Task Creator (RL Environments)", "LLM Evaluation Engineer",
    "Coding Trainer (Python)", "Benchmark Engineer"])
def test_agent_evaluation_roles_match(title):
    result = evaluate(make_job(title=title, description=WORK), PROFILE, NOW)
    assert isinstance(result, Match), (title, result)


def test_senior_agent_evaluation_role_stays_out():
    assert evaluate(make_job(title="Senior RL Environment Engineer", description=WORK), PROFILE, NOW).reason == "excluded_title"


def test_five_years_required_is_still_rejected():
    job = make_job(title="Freelance Agent Evaluation Engineer", description=WORK + " 5+ years of software development experience.")
    assert evaluate(job, PROFILE, NOW).reason == "too_much_experience"


def test_himalayas_searches_include_the_new_roles():
    assert {"agent evaluation", "RL environment"} <= set(PROFILE["himalayas_searches"])
