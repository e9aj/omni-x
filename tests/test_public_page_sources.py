from omnix.public_page import PublicPageSources


def test_public_page_sources_are_bounded_hashed_and_expire():
    now = [0.0]
    sources = PublicPageSources(clock=lambda: now[0])
    source_id = sources.add("https://example.org/a", "Untrusted page text:\n" + "x" * 7000)
    item = sources.get([source_id])[0]
    assert len(item["excerpt"]) == 6000
    assert len(item["sha256"]) == 64
    assert item["reference"] == "S1"
    now[0] += sources.IDLE_SECONDS
    try:
        sources.get([source_id])
    except ValueError as exc:
        assert "expired" in str(exc)
    else:
        raise AssertionError("expired page excerpt remained selectable")


def test_public_page_sources_validate_selection_and_clear():
    sources = PublicPageSources()
    source_id = sources.add("https://example.org/a", "evidence")
    for selection in ([source_id, source_id], [object()], ["bad"], [source_id] * 6):
        try:
            sources.get(selection)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid source selection was accepted")
    try:
        sources.add("http://example.org/a", "not HTTPS")
    except ValueError:
        pass
    else:
        raise AssertionError("non-HTTPS source was accepted")
    sources.clear()
    try:
        sources.get([source_id])
    except ValueError:
        pass
    else:
        raise AssertionError("cleared source remained selectable")
