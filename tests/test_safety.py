import pytest

from ajar.rules import evaluate
from ajar.safety import safety_warnings

from .helpers import NOW, PROFILE, make_job


@pytest.mark.parametrize("text,expected", [
    ("You must pay a registration fee of $20.", "fee"),
    ("No experience needed, pay the training fee to begin.", "fee"),
    ("A refundable deposit is required.", "deposit"),
    ("Send 50 USDT to unlock your tasks.", "crypto"),
    ("We will send you a cheque for equipment.", "cheque"),
    ("Please send your CV and bank account details.", "bank"),
    ("Share your seed phrase to verify your wallet.", "seed phrase"),
    ("The interview will be held on Telegram.", "Telegram"),
    ("Enjoy guaranteed daily income.", "guaranteed"),
    ("Email your CV to acme.hiring@gmail.com", "free personal email"),
])
def test_red_flags_are_found(text, expected):
    assert any(expected in warning for warning in safety_warnings(text))


@pytest.mark.parametrize("text", [
    "We will never ask you to pay a registration fee.",
    "There is no application fee.",
    "We will never ask you to send money, share your bank details or pay a training fee.",
    "We do not ask candidates to pay a processing fee.",
    "Beware of anyone asking for a security deposit.",
    "Support our customers via WhatsApp and email.",
    "You will help users keep their private key safe.",
    "Send your CV to careers@acme.com.",
    "Build bots for Telegram and Discord communities.",
])
def test_ordinary_or_reassuring_wording_is_not_flagged(text):
    assert safety_warnings(text) == ()


def test_denial_in_one_sentence_does_not_hide_a_flag_in_the_next():
    assert safety_warnings("We never charge candidates. Pay the activation fee today.")


def test_safety_warnings_come_first_and_do_not_change_the_score():
    clean = evaluate(make_job(), PROFILE, NOW)
    risky = evaluate(make_job(description=make_job().description
                              + " Pay a registration fee.", locations=("Worldwide",)),
                     PROFILE, NOW)
    assert risky.score == clean.score
    assert risky.warnings[0].startswith("Safety:")
