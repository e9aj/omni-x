from omnix.agent_backend import _router_option_names


def test_router_options_are_resolved_without_invoking_provider():
    def modern(messages, schemas, recorder, *, deadline, on_delta=None):
        raise AssertionError("must not invoke")

    def flexible(messages, schemas, recorder, **kwargs):
        raise AssertionError("must not invoke")

    def legacy(messages, schemas, recorder):
        raise AssertionError("must not invoke")

    options = {"deadline", "cancel_event", "on_delta"}
    assert _router_option_names(modern, options) == {"deadline", "on_delta"}
    assert _router_option_names(flexible, options) == options
    assert _router_option_names(legacy, options) == set()


def test_unbindable_router_uses_legacy_seam():
    def missing(messages, schemas, recorder, required):
        raise AssertionError("must not invoke")

    assert _router_option_names(missing, {"deadline"}) is None
