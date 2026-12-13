import pytest


@pytest.fixture(autouse=True)
def _short_scripts_allowed_in_tests(monkeypatch):
    """Test scripts are a few lines long; the real minimum length for a pasted long script (EXPLAINER_IMPORT_MIN_MINUTES) is tested on its own."""
    from app import config

    monkeypatch.setattr(config.get_config(), "explainer_import_min_minutes", 0.0, raising=False)


@pytest.fixture(autouse=True)
def _no_theme_needed_in_tests(monkeypatch):
    from app import config

    monkeypatch.setattr(config.get_config(), "explainer_require_theme", False, raising=False)


@pytest.fixture(autouse=True)
def _no_collage_question_in_tests(monkeypatch):
    from app.services import picture_check

    monkeypatch.setattr(picture_check, "COLLAGE_ASKER", None)
    monkeypatch.setattr(__import__("app.config", fromlist=["x"]).get_config(), "explainer_collage_check", False, raising=False)


@pytest.fixture(autouse=True)
def _no_layered_scenes_in_tests(monkeypatch):
    """Layered scenes call Cloudflare and a local cut-out model; their own tests use fakes."""
    from app import config

    monkeypatch.setattr(config.get_config(), "explainer_layered_scenes", False, raising=False)
