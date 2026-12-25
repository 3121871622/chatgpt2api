from __future__ import annotations

import pytest

from services.epay_service import EpayError, EpayService


def _service(tmp_path) -> EpayService:
    return EpayService(tmp_path, f"sqlite:///{(tmp_path / 'epay.db').as_posix()}")


def test_epay_amount_options_default_and_roundtrip(tmp_path):
    service = _service(tmp_path)
    defaults = service.public_settings()
    assert defaults["amount_options_cents"] == [1000, 2000, 5000, 10000, 20000, 50000]
    assert defaults["amount_options"][0] == "10.00"

    view = service.update_settings({"amount_options": "10, 20.50, 50, 20.50"})
    assert view["amount_options_cents"] == [1000, 2050, 5000]
    assert view["amount_options"] == ["10.00", "20.50", "50.00"]

    cleared = service.update_settings({"amount_options_cents": []})
    assert cleared["amount_options_cents"] == []
    # The raw cents key takes precedence when both are sent.
    again = service.update_settings({"amount_options": [10], "amount_options_cents": [1500, 3000]})
    assert again["amount_options_cents"] == [1500, 3000]


def test_epay_amount_options_reject_bad_values(tmp_path):
    service = _service(tmp_path)
    for bad in ([-1], [0], ["abc"], [10_000_000_000], [1] * 25):
        with pytest.raises(EpayError):
            service.update_settings({"amount_options_cents": bad})
