import pytest

from omnix.callback_contract import call_with_optional_deadline


def test_deadline_is_only_passed_to_compatible_callbacks():
    assert call_with_optional_deadline(lambda value: value, "plain", deadline=12) == "plain"
    assert call_with_optional_deadline(lambda value, *, deadline: (value, deadline), "timed", deadline=12) == ("timed", 12)


def test_callback_error_is_not_retried():
    calls = []

    def failing(*, deadline):
        calls.append(deadline)
        raise TypeError("callback failed")

    with pytest.raises(TypeError, match="callback failed"):
        call_with_optional_deadline(failing, deadline=12)
    assert calls == [12]
