"""Test suite for the tabapp scoring application.

Run with:  python manage.py test tabapp -v 2

Layout:
    helpers.py        : factory functions shared across test modules
    test_models.py    : model constraints, ordering, singletons
    test_services.py  : scoring engine (compute_leaderboard) + brand utils
    test_views_score.py : judge-facing flows (login routing, score submit)
    test_views_admin.py : staff/admin flows (finalize, export, reset, CRUD)
    test_commands.py  : seed_event / reset_scores management commands
    test_consumers.py : WebSocket board consumer (no DB access; mocked)
"""