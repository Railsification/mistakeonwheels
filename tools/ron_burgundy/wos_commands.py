# tools/ron_burgundy/wos_commands.py
from __future__ import annotations
__version__ = "1.0.0"
"""Pure command parser for WoS Alliance Chat OCR; no game actions or network."""
import re
from dataclasses import dataclass

# Deliberately strict: imperfect OCR must NOT become a privileged command.
COMMANDS = {
    "events": None, "bear": None, "fortress": None, "status": None, "help": None,
    "calendar": "calendar", "mail": "mail", "task": "task_list",
}
COMMAND_PATTERN = re.compile(r"^\s*!ron\s+(events|bear|fortress|calendar|mail|task|status|help)\s*[.!]?\s*$",re.I)

@dataclass(frozen=True)
class WoSCommand:
    verb: str
    job: str | None

def parse_chat_commands(text: str) -> list[WoSCommand]:
    """Only exact standalone lines; no commands embedded in messages or quotes."""
    if not isinstance(text,str):return []
    seen=set();out=[]
    for line in text.splitlines():
        match=COMMAND_PATTERN.fullmatch(line)
        if match:
            verb=match.group(1).casefold()
            if verb not in seen:
                seen.add(verb);out.append(WoSCommand(verb,COMMANDS[verb]))
    return out
