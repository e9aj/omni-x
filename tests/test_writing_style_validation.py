from omnix.writing_style import writing_style_instruction


def test_style_requires_exact_scalar_types():
    profile = {"version": 1, "sentence_length": "short", "formatting": "bullets",
               "voice": "neutral", "contractions": "some"}
    assert writing_style_instruction(profile)
    for version in (True, 1.0, "1", [1]):
        assert writing_style_instruction({**profile, "version": version}) is None
    for key in ("sentence_length", "formatting", "voice", "contractions"):
        assert writing_style_instruction({**profile, key: [profile[key]]}) is None
