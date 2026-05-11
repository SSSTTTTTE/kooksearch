from app.scraper_service import normalize_timestamp_ms, sort_thread_details


def test_thread_details_sort_by_create_time_desc_with_missing_last():
    details = [
        {"id": "old", "create_time": 1700000000},
        {"id": "missing"},
        {"id": "new", "create_time": 1700000200},
        {"id": "middle", "create_time": 1700000100000},
    ]

    assert [item["id"] for item in sort_thread_details(details)] == ["new", "middle", "old", "missing"]
    assert normalize_timestamp_ms(1700000000) == 1700000000000
    assert normalize_timestamp_ms(1700000100000) == 1700000100000
