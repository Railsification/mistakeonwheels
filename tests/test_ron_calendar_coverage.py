# tests/test_ron_calendar_coverage.py
from __future__ import annotations
__version__ = "1.0.0"

import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parents[1]/"tools"/"ron_burgundy"
sys.path.insert(0,str(ROOT))
import calendar_events
from calendar_events import inspect_page, _bands
from pi_agent import Agent, Journal


def calendar_fixture(bars):
    im=Image.new("RGB",(1200,1920),(25,34,47))
    draw=ImageDraw.Draw(im)
    for y,height,color in bars:
        draw.rectangle((90,y,1080,y+height),fill=color)
    return im


class CalendarCoverageRegressionTests(unittest.TestCase):
    def test_first_event_below_heading_is_not_merged(self):
        # Two separate coloured rows 32 px apart: the old 32 px cleanup
        # discarded the second even though it was a distinct event.
        im=calendar_fixture([(675,20,(220,45,30)),(708,20,(50,195,65))])
        found=_bands(im)
        self.assertGreaterEqual(len(found),2,found)
        self.assertTrue(any(abs(y-687)<=17 for _,y,_,_ in found))
        self.assertTrue(any(abs(y-720)<=17 for _,y,_,_ in found))

    def test_bar_newly_visible_at_top_not_dropped(self):
        im=calendar_fixture([(635,29,(220,45,30))])
        with patch.object(calendar_events,"_week_start",return_value=None):
            detected=inspect_page(im,identify=False)
        self.assertEqual(len(detected),1,detected)
        self.assertLess(detected[0]["tap"][1]/im.height,.345)

    def test_adjacent_different_coloured_rows_do_not_join(self):
        im=calendar_fixture([(800,28,(220,45,30)),(836,28,(50,195,65))])
        self.assertGreaterEqual(len(_bands(im)),2)

    def test_same_colour_different_titles_do_not_collide(self):
        im=calendar_fixture([(740,28,(220,45,30)),(815,28,(220,45,30))])
        d=ImageDraw.Draw(im)
        d.text((210,744),'FOUND RY',fill='white')
        d.text((210,819),'BEAR HUNT',fill='white')
        with patch.object(calendar_events,"_week_start",return_value=None):
            rows=inspect_page(im,identify=False)
        self.assertEqual(len(rows),2,rows)
        self.assertNotEqual(rows[0]['bar_id'],rows[1]['bar_id'])

    def test_same_row_keeps_identity_when_scrolled(self):
        a=calendar_fixture([(740,28,(220,45,30))])
        b=calendar_fixture([(890,28,(220,45,30))])
        ImageDraw.Draw(a).text((210,744),'FOUND RY',fill='white')
        ImageDraw.Draw(b).text((210,894),'FOUND RY',fill='white')
        with patch.object(calendar_events,"_week_start",return_value=None):
            old=inspect_page(a,identify=False)
            moved=inspect_page(b,identify=False)
        self.assertEqual(old[0]['bar_id'],moved[0]['bar_id'])

    def test_title_crop_does_not_absorb_previous_section(self):
        # Test the exact image passed into OCR; first event title follows
        # a category heading immediately above it.
        im=calendar_fixture([(670,20,(220,45,30))])
        samples=[]
        def probe(crop,psm=7,scale=2):
            samples.append((crop.size,psm))
            return "Foundry Battle"
        with (patch.object(calendar_events,"_week_start",return_value=None),
              patch.object(calendar_events,"read_text",side_effect=probe)):
            entries=inspect_page(im)
        self.assertEqual(len(entries),1)
        self.assertTrue(samples)
        self.assertLessEqual(samples[0][0][1],70)

    def test_existing_queue_is_durable_and_increases_capacity(self):
        class T:
            pass
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            journal=Journal(root/'ron.sqlite3')
            self.addCleanup(journal.close)
            agent=Agent({'data_dir':str(root)},journal,T(),None)
            screen=Image.new('RGB',(1200,1920),(1,2,3))
            for _ in range(53):
                self.assertTrue(agent.queue_screenshot('calendar',screen))
            self.assertEqual(journal.db.execute('SELECT COUNT(*) FROM pending_ocr').fetchone()[0],53)
            journal.close()
            # An interrupted scan must retain the pending OCR jobs on disk.
            new=Journal(root/'ron.sqlite3')
            self.assertEqual(new.db.execute('SELECT COUNT(*) FROM pending_ocr').fetchone()[0],53)
            new.close()


if __name__ == "__main__":
    unittest.main()
