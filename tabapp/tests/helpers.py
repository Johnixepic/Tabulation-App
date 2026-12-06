"""Shared factory helpers for the test suite.

Keep these tiny and side-effect free — every test builds its own fixtures so
tests stay independent and readable.
"""
from tabapp.models import Candidate, Judge, Round, Score, User

# The five rounds from the August 2026 workbook (same as seed_event defaults).
FIVE_ROUNDS = [
    ("Production Number", 10),
    ("Talent", 10),
    ("Interview", 30),
    ("Swimsuit", 25),
    ("Evening Gown", 25),
]


def make_user(username="judge1", password="judge123", role="judge", is_staff=False, email=None):
    """Create a tabapp.User (AUTH_USER_MODEL is swapped)."""
    return User.objects.create_user(
        username=username,
        email=email or f"{username}@event.local",
        password=password,
        role=role,
        is_staff=is_staff,
    )


def make_judge(name="Judge One", email=None, user=None):
    """Create a Judge identity; link a login account when asked."""
    email = email or f"{name.lower().replace(' ', '.')}@event.local"
    return Judge.objects.create(name=name, email=email, user=user)


def make_candidate(number=1, name="Alice Santos", active=True):
    return Candidate.objects.create(number=number, name=name, active=active)


def make_round(name="Talent", max_score=10, min_score=0, order=1, finalized=False, description="", stage=1):
    return Round.objects.create(
        name=name, max_score=max_score, min_score=min_score, order=order,
        finalized=finalized, description=description, stage=stage,
    )


def seed_five_rounds():
    """Create the five event rounds in workbook order; returns them as a list."""
    return [
        Round.objects.create(name=name, max_score=max_score, order=i)
        for i, (name, max_score) in enumerate(FIVE_ROUNDS, start=1)
    ]


def add_score(round_obj, candidate, judge, value):
    return Score.objects.create(round_field=round_obj, candidate=candidate, judge=judge, value=value)