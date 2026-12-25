"""Declarative server-output rules; matching never mutates game state."""
import re
from functools import lru_cache

from som_agentic_player.text.SocialMessages import SOCIAL_MESSAGES


def _social_pattern() -> str:
    """Match recipient-rendered ROM social templates without inferring actions."""
    patterns = []
    for template in SOCIAL_MESSAGES:
        parts = []
        start = 0
        for token in re.finditer(r'\$[nNeEmMsS$]|%actor%|%target%', template):
            parts.append(re.escape(template[start:token.start()]))
            value = token.group()
            parts.append(r'.+?' if value in {"$n", "$N", "%actor%", "%target%"} else r'\$' if value == "$$" else r'(?:it|he|she|him|her|his|its)')
            start = token.end()
        parts.append(re.escape(template[start:]))
        patterns.append("".join(parts))
    return "(?:" + "|".join(patterns) + ")"


# Movement command payloads shared by north/east/south/west/up/down, flee and recall.
_MOVEMENT_DENIAL = r"cannot go|can['’]t go|couldn['’]t escape|could not escape|is closed|is locked|it['’]s locked|too exhausted|not enough movement|you can['’]t fly|you need a boat to go there|that room is private right now|you aren['’]t allowed in there|leave your beloved master|you are still fighting|you are hurt far too bad|you feel too relaxed|better stand up first|in your dreams, or what|you are too stunned|lie still; you are dead|mota has forsaken you|you are completely lost|^You failed!\.$"


OUTPUT_PATTERNS = {
    'wealth_worth': (r'^You have (?P<gold>\d+) gold(?:, | and )(?P<silver>\d+) silver(?:, and [+-]?\d+ experience \([+-]?\d+ exp to level\))?\.$', 0, 'fullmatch'),
    'wealth_quote': (r"^I'll give you (?P<silver>\d+) silver and (?P<gold>\d+) gold coins for (?P<name>.+)\.$", 0, 'fullmatch'),
    'provision_need': (r'^You are (?P<need>hungry|thirsty)\.$', 0, 'fullmatch'),
    'provision_inventory_row': (r'^(?:\(\s*(?P<count>[1-9]\d*)\)\s+)?(?P<name>\S.+)$', 0, 'fullmatch'),
    'provision_equipment_row': (r'^<(?P<slot>[^>]+)>\s+(?P<name>\S.*?)\s*$', 0, 'fullmatch'),
    'provision_container': (r'^(?P<short>\S.+) holds$', 0, 'fullmatch'),
    'provision_shop_row': (r'^\[\s*(?P<level>\d+)\s+(?P<price>\d+)\s+(?P<quantity>--|[1-9]\d*)\s*\]\s+(?P<name>\S.+)$', 0, 'fullmatch'),
    'provision_identify': (r"^Object '(?P<name>.+)' is type (?P<kind>[a-z_]+), extra flags .+\.$", 0, 'fullmatch'),
    'provision_liquid': (r'^It holds .+-colored (?P<liquid>.+)\.$', 0, 'fullmatch'),
    'provision_contents': (r"^(?:(?P<empty>It is empty\.)|It's (?:(?:less than|about|more than) half-|partly )?filled with a (?P<color>.+) liquid\.)$", 0, 'fullmatch'),
    'provision_money': (r'^You have scored [+-]?\d+ exp, and have (?P<gold>\d+) gold and (?P<silver>\d+) silver coins\.$', 0, 'fullmatch'),
    'provision_bought': (r'^You buy (?P<name>.+) for (?P<price>\d+) silver\.$', 0, 'fullmatch'),
    'provision_filled': (r'^You fill (?P<vessel>.+) with (?P<liquid>.+) from (?P<source>.+)\.$', 0, 'fullmatch'),
    'social_catalog': (_social_pattern(), re.IGNORECASE, 'fullmatch'),
    'named_speech': (r'^(?P<actor>[^:\r\n]+): (?P<message>.*)$', 0, 'fullmatch'),
    'spell_notice': (r"^.+ appears to be blinded\.$|^The shield protecting .+ vanishes\.$|^The white aura around .+'s body vanishes\.$|^Your sores vanish\.$|^The (?:red|gold) in your vision disappears\.$", 0, 'fullmatch'),
    'environment': (r'The sky is getting cloudy\.|It starts to rain\.|The clouds disappear\.|Lightning flashes in the sky\.|The rain stopped\.|The lightning has stopped\.|The day has begun\.|The sun rises in the east\.|The sun slowly disappears in the west\.|The night has begun\.|The sky is [\s\S]* and [\s\S]*', 0, 'fullmatch'),
    'presence': (r' is here', 0, 'search'),
    'social': (r'(?:smiles?|laughs?|grins?|nods?|waves?|bows?|chuckles?|sighs?|cheers?|dances?|hugs?|kisses?)\b', re.IGNORECASE, 'match'),
    'no_exit': (r"cannot go|can['’]t go", re.IGNORECASE, 'search'),
    'shared_reward': (r'group|share|split|raise a level|advance a level', re.IGNORECASE, 'search'),
    'gear_change': (r'disarm|you are dead|you have been killed|you (?:get|drop|give|buy|sell|wear|wield|hold|remove|stop using)\b|you lose .*\b(?:item|equipment)\b', re.IGNORECASE, 'search'),
    'speech': (r"^(?P<actor>.+?) (?P<channel>says|say|tells you|tells the group|tell the group|tells your group|tell your group|tell (?P<recipient>\S+)|tell|asks|ask|exclaims|exclaim|whispers|whisper|yells|yell|shouts|shout|gossips|gossip|chats|chat|auctions|auction|sings|sing|mumbles|mumble|screams|scream|congratulates|congratulate|grats|gtells|gtell|immtalks|immtalk|prays|pray|oocs|ooc|questions|question|answers|answer|quotes|quote|clans|clan|MUSIC:) '(?P<message>.*)'[.!]?$", re.IGNORECASE, 'fullmatch'),
    'arrival': (r'^(?P<actor>.+?) (?:has arrived(?: through .+)?|arrives(?: from .+| suddenly)?|appears in (?:the room|a swirling mist))[.!]$', re.IGNORECASE, 'fullmatch'),
    'departure': (r'^(?P<actor>.+?) (?:leaves(?: .+)?|has left|has fled|disappears(?: suddenly| in (?:a swirling mist|a mushroom cloud))?|vanishes|flees(?: .+)?|steps through a gate and vanishes|steps into .+)[.!]$', re.IGNORECASE, 'fullmatch'),
    'exchange': (r'^(?P<actor>.+?) (?P<action>gets?|drops?|gives?|puts?|buys?|sells?|wears?|wields?|holds?|removes?|donates?|sacrifices?|lights?|releases?|stops? using) (?P<detail>.+)[.!]$', re.IGNORECASE, 'fullmatch'),
    'equipment_zap': (r'^(?P<actor>.+?) is zapped by (?P<detail>.+) and (?P<action>drops?) it[.!]$', re.IGNORECASE, 'fullmatch'),
    'combat': (r'^(?P<actor>.+?) (?:[*=<> ]*)(?P<action>miss(?:es)?|scratch(?:es)?|graze[sd]?|hits?|injures?|wounds?|mauls?|decimates?|devastates?|maims?|mutilates?|disembowels?|dismembers?|massacres?|mangles?|demolish(?:es)?|obliterates?|annihilates?|eradicates?|destroys?|(?:do|does) UNSPEAKABLE things to)(?:[*=<> ]*) (?P<target>.+?)[.!]$', re.IGNORECASE, 'fullmatch'),
    'outcome': ("^You receive [+-]?\\d+ experience points\\.$|^.+ is DEAD!!$|^They're not here\\.$", 0, 'fullmatch'),
    'negative': ("\\bcannot\\b|\\bcan't\\b|\\bdoesn't\\b|\\bdon't\\b|\\bcouldn't\\b|\\bdo not\\b|\\bnot enough\\b|\\bunable\\b|\\bfail(?:ed)? to\\b", re.IGNORECASE, 'search'),
    'fighting_you': ('^(?P<name>.+) is here, fighting YOU!$', re.IGNORECASE, 'match'),
    'score_level': ('^You are .+?, level (?P<level>\\d+), (?P<age>\\d+) years old \\((?P<hours>\\d+) hours\\)\\.$', 0, 'match'),
    'score_vitals': (r'^You have (?P<hit>[+-]?\d+)/(?P<max_hit>\d+) hit, [+-]?\d+/\d+ mana, [+-]?\d+/\d+ movement\.$', 0, 'fullmatch'),
    'score_exp': (r'^You need (?P<exp>[+-]?\d+) exp to level\.$', 0, 'fullmatch'),
    'score_lessons': (r'^You have (?P<practices>\d+) practices and (?P<trains>\d+) training sessions\.?$', 0, 'fullmatch'),
    'score_position': ('^You are (?P<position>standing|resting|sitting|sleeping|fighting)\\.$', 0, 'match'),
    'experience': ('^You receive (?P<amount>[+-]?\\d+) experience points\\.$', 0, 'fullmatch'),
    'death': ('^(?P<name>.+?) is DEAD!!$', 0, 'fullmatch'),
    'refusal': (r"cannot|can't|could not|couldn't|not here|not enough|can't afford|cannot afford|is closed|is locked|too exhausted|don't have|do not have|not carrying|don't sell|doesn't sell|do not sell|they aren't here|you aren't wearing|you haven't got|you must remove it first|it won't fit|it is too heavy|you need two hands free|you must be level|your hands are tied up|you already wear|hands full|carry that much weight|" + _MOVEMENT_DENIAL, re.IGNORECASE, 'search'),
    'peer': ('^You peer intently (?P<direction>north|south|east|west|up|down)\\.$', re.IGNORECASE, 'match'),
    'sighting': ('^(?P<name>.+), (?:right |nearby to the |not far |off in the distance )(?P<place>here|north|south|east|west|up|down)\\.$', re.IGNORECASE, 'match'),
    'nearby': ('^(?P<name>.+), nearby to the (?P<direction>north|south|east|west|up|down)\\.$', re.IGNORECASE, 'match'),
    'area': ('^(?:\\[(?P<levels>[^\\]]+)\\]\\s*)?(?:(?P<author>[^:\\[]+):\\s*)?(?P<name>\\S.*?)\\s*$', 0, 'match'),
    'area_credit': (r'^\{(?P<levels>[^}]+)\}\s+(?P<author>\S+)\s+(?P<name>\S.*?)\s*$', 0, 'fullmatch'),
    'compact_exits': (r'^\[Exits:\s*(?P<exits>(?:north|east|south|west|up|down)(?:\s+(?:north|east|south|west|up|down))*|none)\]$', re.IGNORECASE, 'fullmatch'),
    'exit_header': (r'^Obvious exits(?: from room \S+)?:$|^\[Exits:\s*(?:(?:north|east|south|west|up|down)(?:\s+(?:north|east|south|west|up|down))*|none)\]$', re.IGNORECASE, 'fullmatch'),
    'furniture_presence': (r'^(?P<name>.+?) is (?P<pose>sleeping|resting|sitting|standing) (?P<detail>(?:at|on|in) .+)\.$', 0, 'fullmatch'),
    'who': ('^\\[(?P<level>\\d+)\\s+(?P<race>\\S+)\\s+(?P<class_name>\\S+)\\](?P<flags>(?:\\s+\\([^)]+\\))*)\\s+(?P<name>\\S+)\\s*(?P<title>.*)$', 0, 'match'),
    'look_prefix': ('^\\((?P<label>[^)\\n]+)\\)\\s*(?P<rest>[\\s\\S]*)', 0, 'match'),
    'movement_refusal': (_MOVEMENT_DENIAL, re.IGNORECASE, 'search'),
    'prompt_hit': (r'^(?:<AFK>)?<\s*(?P<hit>[+-]?\d+)\s*hp\b', re.IGNORECASE, 'search'),
    'background': ('^.+ utters? (?:the words?|a word|an incantation)\\b|^You (?:are (?:hungry|thirsty)\\.|feel .+[.!]$)', re.IGNORECASE, 'search'),
    'area_row': ('^\\s*(?:\\[[^\\]]+\\]|\\{[^}]+\\}|[^:]+:)\\s*\\S', 0, 'match'),
    'prompt': (r'^(?:<AFK>)?<\s*[+-]?\d+(?:\s*(?:hp|mv|m|xp)\b|/\d+|(?=\s|>))[^>\r\n]*>$', re.IGNORECASE, 'fullmatch'),
    'command_name': (r"[a-z][a-z']*|[.,;]", 0, 'fullmatch'),
    'consider_naked': ('^You can kill (?P<name>.+) naked and weaponless\\.$', 0, "match"),
    'consider_no_match': ('^(?P<name>.+) is no match for you\\.$', 0, "match"),
    'consider_easy_kill': ('^(?P<name>.+) looks like an easy kill\\.$', 0, "match"),
    'consider_even': ('^The perfect match!$', 0, "match"),
    'consider_lucky': ("^(?P<name>.+) says 'Do you feel lucky, punk\\?'\\.$", 0, "match"),
    'consider_laughs': ('^(?P<name>.+) laughs at you mercilessly\\.$', 0, "match"),
    'consider_death': ('^Death will thank you for your gift\\.$', 0, "match"),
    'consider_protected': (r"^(?:The shopkeeper wouldn't like that\.|I don't think Mota would approve\.|But (?:they look|.+ looks?) so cute and cuddly\.\.\.|You don't own that monster\.|Not in this room\.|Don't even think about it\.|Lie still; you are dead\.|You are hurt far too bad for that\.|You are too stunned to do that\.|In your dreams, or what\?)$", re.IGNORECASE, 'fullmatch'),
}


@lru_cache(maxsize=256)
def _compile(pattern: str, flags: int) -> re.Pattern:
    return re.compile(pattern, flags)


def lambda_match(pattern: str | re.Pattern, text: str, *, flags: int = 0, method: str = "search") -> dict[str, str | None] | None:
    """Return named captures, or None for no match; a capture-free match is {}.

    Optional groups retain None and repeated group names follow Python's re
    semantics. Use match/fullmatch explicitly when search is too permissive.
    Invalid patterns and incompatible compiled-pattern flags raise normally.
    """
    if method not in {"search", "match", "fullmatch"}:
        raise ValueError(f"Unsupported matching method: {method}")
    compiled = re.compile(pattern, flags) if isinstance(pattern, re.Pattern) else _compile(pattern, flags)
    found = getattr(compiled, method)(text)
    return found.groupdict() if found is not None else None


def match_output(name: str, text: str) -> dict[str, str | None] | None:
    pattern, flags, method = OUTPUT_PATTERNS[name]
    return lambda_match(pattern, text, flags=flags, method=method)
