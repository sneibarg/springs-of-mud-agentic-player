import re


_PROMPT = re.compile(r"^<[^>\n]*\d+\s*hp\b[^>]*>$", re.IGNORECASE)


def is_prompt(line: str) -> bool:
    return _PROMPT.match(line.strip()) is not None


def reply_gate(line: str) -> str:
    text = line.strip().lower()
    if text.startswith("error:"):
        text = text.split(":", 1)[1].strip()
    if text.startswith("[hit enter to continue]"):
        return "pager"
    if "do you wish to connect anyway" in text or text.startswith("please type y or n"):
        return "replace"
    return ""
