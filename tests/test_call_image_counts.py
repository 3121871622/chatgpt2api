from services.call_view import call_image_counts


def _base(item):
    return {
        "business": "image_edit",
        "endpoint": "/v1/images/edits",
        "request_meta": {"n": 4},
        "attempts": [
            {"slot": 1, "status": "success"},
            {"slot": 2, "status": "success"},
            {"slot": 3, "status": "success"},
            {"slot": 4, "status": "success"},
        ],
        "image_urls": [{"url": f"https://example.test/{i}.png"} for i in range(5)],
    }


def test_extra_upstream_images_do_not_inflate_requested_count():
    requested, succeeded, failed, status = call_image_counts(_base({}))
    assert (requested, succeeded, failed, status) == (4, 5, 0, "success")


def test_legacy_record_without_metadata_uses_delivered_count():
    item = {
        "business": "image_generation",
        "endpoint": "/v1/images/generations",
        "image_urls": [{"url": f"https://example.test/{i}.png"} for i in range(3)],
    }
    assert call_image_counts(item) == (3, 3, 0, "success")
