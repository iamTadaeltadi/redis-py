import re
from functools import lru_cache


def _translate_class(pattern, start):
    index = start + 1
    negate = pattern[index:index + 1] in (b"^", b"!")
    if negate:
        index += 1
    first = index
    members = []
    while index < len(pattern):
        char = pattern[index:index + 1]
        if char == b"]" and index > first:
            body = b"".join(members)
            return b"[" + (b"^" if negate else b"") + body + b"]", index
        if char == b"\\" and index + 1 < len(pattern):
            index += 1
            members.append(re.escape(pattern[index:index + 1]))
        elif char == b"-" and members and pattern[index + 1:index + 2] not in (b"", b"]"):
            members.append(b"-")
        else:
            members.append(re.escape(char))
        index += 1
    return None, start


@lru_cache(maxsize=512)
def compile_pattern(pattern):
    parts = []
    index = 0
    while index < len(pattern):
        char = pattern[index:index + 1]
        if char == b"*":
            parts.append(b".*")
        elif char == b"?":
            parts.append(b".")
        elif char == b"\\" and index + 1 < len(pattern):
            index += 1
            parts.append(re.escape(pattern[index:index + 1]))
        elif char == b"[":
            translated, end = _translate_class(pattern, index)
            if translated is None:
                parts.append(re.escape(char))
            else:
                parts.append(translated)
                index = end
        else:
            parts.append(re.escape(char))
        index += 1
    return re.compile(b"".join(parts), re.DOTALL)


def glob_match(pattern, text):
    return compile_pattern(pattern).fullmatch(text) is not None
