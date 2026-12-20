"""Count recognised visible media blocks without reading their contents."""

_MEDIA_TYPES = frozenset({
    "image", "document", "file", "audio", "video", "image_asset_pointer",
    "audio_asset_pointer", "video_asset_pointer", "file_reference",
})


def recognised_media_blocks(parts: object) -> int:
    if not isinstance(parts, list):
        return 0
    return sum(
        1 for part in parts
        if isinstance(part, dict)
        and part.get("is_hidden", False) is False
        and part.get("is_visually_hidden_from_conversation", False) is False
        and isinstance(part.get("type", part.get("content_type")), str)
        and part.get("type", part.get("content_type")) in _MEDIA_TYPES
    )
