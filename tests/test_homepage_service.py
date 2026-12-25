import pytest

from services.homepage_service import HomepageError, HomepageService


def test_homepage_defaults_to_disabled(tmp_path):
    service = HomepageService(tmp_path)
    assert service.public_html() == ""
    assert service.view()["enabled"] is False


def test_homepage_enable_requires_html(tmp_path):
    service = HomepageService(tmp_path)
    with pytest.raises(HomepageError):
        service.update(enabled=True, html="  ")


def test_homepage_roundtrip(tmp_path):
    service = HomepageService(tmp_path)
    state = service.update(enabled=True, html="<h1>hello</h1>")
    assert state["enabled"] is True
    assert service.public_html() == "<h1>hello</h1>"
    assert state["updated_at"]
    service.update(enabled=False, html="<h1>hello</h1>")
    assert service.public_html() == ""
