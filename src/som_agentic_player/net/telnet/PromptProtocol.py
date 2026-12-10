from som_agentic_player.text.OutputPatterns import match_output

def is_prompt(line: str) -> bool:
    return match_output('prompt', line.strip()) is not None


def reply_gate(line: str) -> str:
    text = line.strip().lower()
    if text.startswith("error:"):
        text = text.split(":", 1)[1].strip()
    if text.startswith("[hit enter to continue]"):
        return "pager"
    if "do you wish to connect anyway" in text or text.startswith("please type y or n"):
        return "replace"
    return ""
