# tests/test_ron_chat_messages.py
from __future__ import annotations

__version__ = '1.0.0'

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'
sys.path.insert(0, str(ROOT))
import pi_agent  # noqa: E402

# What tesseract reads off tests/fixtures/rescue_chat_plain.jpg with the Pi's chat settings.
REAL_CHAT = """more powerful now!

@ [APXJAlaska TF 5000

fa

aaa

10:06

va?

[APx]Stinkification

e?

\u2018=

Bl Ss

@ [APXJAlaska TF 5000

=>

Wa

Hi stinky

=

[APX|Stinkification

a 1 fked up the online reward

=

[APX|Stinkification

is

do we go against HOT in FDT?

=

[APX]Stinkification

ea can we just rally tanke

=

r 4"""


class ChatMessageTests(unittest.TestCase):
    def test_names_go_out_with_what_was_said(self):
        self.assertEqual(pi_agent.split_chat_messages(REAL_CHAT), [
            ('', ['more powerful now!']),
            ('[APX]Alaska TF 5000', ['Hi stinky']),
            ('[APX]Stinkification', ['a 1 fked up the online reward']),
            ('[APX]Stinkification', ['do we go against HOT in FDT?']),
            ('[APX]Stinkification', ['ea can we just rally tanke']),
        ])

    def test_a_name_with_nothing_readable_after_it_is_not_posted(self):
        text = '[APX|dx/dy\n= VIP9[APX|SabakSabak\n=\n[APX]Phoenix\nWa\n10:06'
        self.assertEqual(pi_agent.split_chat_messages(text), [])

    def test_share_cards_and_commands_stay_with_the_player(self):
        text = '[APX|dx/dy\nFurnace Upgrade Pack\n[APX]lollol mini $2\n!ron help'
        self.assertEqual(pi_agent.split_chat_messages(text), [
            ('[APX]dx/dy', ['Furnace Upgrade Pack']),
            ('[APX]lollol mini $2', ['!ron help']),
        ])

    def test_alliance_notices_above_the_first_name_read_as_before(self):
        text = "alc left your Alliance\nLet's welcome Lord Addition, who just joined the alliance,\nok"
        self.assertEqual(pi_agent.split_chat_messages(text),
                         [('', ['alc left your Alliance']),
                          ('', ["Let's welcome Lord Addition, who just joined the alliance,"])])
        self.assertEqual([line for _, lines in pi_agent.split_chat_messages(text) for line in lines],
                         pi_agent.extract_chat_lines(text))

    def test_old_reader_is_unchanged(self):
        self.assertIn('[APX]Phoenix', pi_agent.extract_chat_lines('[APX]Phoenix\nHi stinky'))


if __name__ == '__main__':
    unittest.main()
