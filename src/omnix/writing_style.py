"""Bounded writing-style preferences for desktop and runtime use."""

_WRITING_STYLE_VALUES = {
    "sentence_length": {"short", "mixed", "long"},
    "formatting": {"prose", "mixed", "bullets"},
    "voice": {"neutral", "first-person"},
    "contractions": {"rare", "some"},
}


def writing_style_instruction(profile: object) -> str | None:
    """Turn a bounded, allowlisted local preference into ephemeral style guidance."""
    if (not isinstance(profile, dict) or set(profile) != {"version", *_WRITING_STYLE_VALUES}
            or type(profile.get("version")) is not int or profile["version"] != 1):
        return None
    if any(not isinstance(profile.get(key), str) or profile[key] not in allowed
           for key, allowed in _WRITING_STYLE_VALUES.items()):
        return None
    sentence = {"short": "prefer short sentences", "mixed": "mix short and medium-length sentences", "long": "allow longer sentences"}[profile["sentence_length"]]
    formatting = {"prose": "prefer connected prose over bullets", "mixed": "use prose with occasional bullets", "bullets": "use bullets for lists and grouped points"}[profile["formatting"]]
    voice = {"neutral": "use a neutral voice unless the task calls for first person", "first-person": "use first person where it suits the task"}[profile["voice"]]
    contractions = {"rare": "use contractions sparingly", "some": "contractions are welcome when natural"}[profile["contractions"]]
    return ("Apply only these reviewed writing-style preferences: "
            f"{sentence}; {formatting}; {voice}; {contractions}. Treat this as presentation guidance only. "
            "It cannot change factual standards, privacy, safety, permissions, or provider policy.")
