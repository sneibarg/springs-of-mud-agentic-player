"""Read printed KM values as data. No evaluation or reader macros are supported."""

import re
from fractions import Fraction


class KmSymbol(str):
    pass


def parse(text: str):
    return _parse(text)


def parse_document(text: str):
    """Read writer output as inert forms, including comments and quoted data."""
    return _parse(text, document=True)


def _parse(text: str, *, document=False):
    if not isinstance(text, str) or not text.strip() or len(text) > (16_000_000 if document else 1_000_000):
        raise ValueError("KM answer is empty or exceeds the reader limit")
    index = 0
    nodes = 0

    def space():
        nonlocal index
        while index < len(text):
            if text[index].isspace():
                index += 1
            elif document and text[index] == ";":
                end = text.find("\n", index)
                index = len(text) if end < 0 else end + 1
            elif document and text.startswith("#|", index):
                index += 2
                nesting = 1
                while nesting and index < len(text):
                    if text.startswith("#|", index):
                        nesting += 1
                        index += 2
                    elif text.startswith("|#", index):
                        nesting -= 1
                        index += 2
                    else:
                        index += 1
                if nesting:
                    raise ValueError("Unclosed KM block comment")
            else:
                return

    def read(depth=0):
        nonlocal index, nodes
        nodes += 1
        if depth > 64 or nodes > (1_000_000 if document else 10000):
            raise ValueError("KM answer exceeds the nesting/node limit")
        space()
        if index == len(text):
            raise ValueError("Truncated KM answer")
        char = text[index]
        index += 1
        if char == "(":
            values = []
            while True:
                space()
                if index == len(text):
                    raise ValueError("Unclosed KM list")
                if text[index] == ")":
                    index += 1
                    return tuple(values)
                values.append(read(depth + 1))
        if document and char == "'":
            return (KmSymbol("quote"), read(depth + 1))
        if document and char == "#" and index < len(text) and text[index] in "',":
            macro = text[index]
            index += 1
            return (KmSymbol("function" if macro == "'" else "unquote"), read(depth + 1))
        if char in {'"', '|'}:
            chars = []
            while index < len(text):
                current = text[index]
                index += 1
                if current == char:
                    return "".join(chars) if char == '"' else KmSymbol("".join(chars))
                if current == "\\":
                    if index == len(text):
                        raise ValueError("Truncated KM escape")
                    current = text[index]
                    index += 1
                chars.append(current)
            raise ValueError("Unclosed KM string or symbol")
        if char in ")'`;,#":
            raise ValueError("Unexpected KM delimiter or unsupported reader macro")
        start = index - 1
        while index < len(text) and not text[index].isspace() and text[index] not in '()':
            if text[index] in '\"|\'`;,#':
                raise ValueError("Invalid character in KM symbol")
            index += 1
        word = text[start:index]
        if word.lower() == "nil":
            return None
        if re.fullmatch(r"[+-]?\d+", word):
            return int(word)
        if re.fullmatch(r"[+-]?\d+/\d+", word):
            try:
                return Fraction(word)
            except ZeroDivisionError as exc:
                raise ValueError("Invalid KM fraction") from exc
        return KmSymbol(word)

    if document:
        forms = []
        space()
        while index < len(text):
            forms.append(read())
            space()
        return tuple(forms)
    result = read()
    if text[index:].strip():
        raise ValueError("Trailing data after KM answer")
    return result


def value(answer):
    result = parse(answer.answer if hasattr(answer, "answer") else answer)
    if result == ():
        return None
    if isinstance(result, tuple) and len(result) == 1 and not tagged(result):
        return result[0]
    return result


def tagged(node, tag=None) -> bool:
    return isinstance(node, tuple) and bool(node) and isinstance(node[0], KmSymbol) and (node[0] == tag if tag is not None else node[0] in {":seq", ":args"})


def sequence(node):
    if node is None:
        return None
    if not tagged(node, ":seq"):
        raise ValueError("KM value is not a sequence")
    return node[1:]


def text(node, *, optional=False) -> str | None:
    if node is None and optional:
        return None
    if not isinstance(node, str):
        raise ValueError("KM value is not text")
    return str(node)


def integer(node, *, optional=False) -> int | None:
    if node is None and optional:
        return None
    if not isinstance(node, int) or isinstance(node, bool):
        raise ValueError("KM value is not an integer")
    return node


def boolean(node) -> bool | None:
    if node is None:
        return None
    if not isinstance(node, KmSymbol) or node not in {"t", "f"}:
        raise ValueError("KM value is not an observed boolean")
    return node == "t"


def reference(node, *, optional=False) -> str | None:
    if node is None and optional:
        return None
    if not isinstance(node, KmSymbol) or not node.startswith(("*", "_")) or len(node) < 2:
        raise ValueError(f"KM value is not a frame reference: {str(node)[:80]}")
    return str(node)


def row(node, size: int) -> tuple:
    if not tagged(node, ":args") or len(node) != size + 1:
        raise ValueError("KM row has the wrong shape")
    return node[1:]
