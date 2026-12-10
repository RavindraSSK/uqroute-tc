"""Request-time formatting for registered BFCL chat templates."""


def merge_consecutive_roles(messages):
    """Join adjacent same-role messages while preserving a leading system message."""
    leading = []
    if messages and messages[0]["role"] == "system":
        leading = [messages[0].copy()]
        messages = messages[1:]

    merged = []
    for message in messages:
        if merged and merged[-1]["role"] == message["role"]:
            merged[-1]["content"] += "\n\n" + message["content"]
        else:
            merged.append(message.copy())
    return leading + merged


def request_messages(profile, messages):
    if profile.get("merge_consecutive_roles", False):
        return merge_consecutive_roles(messages)
    return messages
