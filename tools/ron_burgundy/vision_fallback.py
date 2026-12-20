# tools/ron_burgundy/vision_fallback.py
from __future__ import annotations

__version__ = "1.0.0"

"""Optional low-frequency visual disambiguation; local recognition stays primary.

An existing OpenAI API credential on Railway is NOT available to the Pi by
magic. For use directly on the Pi, configure OPENAI_API_KEY in a protected
service environment. No API calls and no screenshots leave the Pi by default.

This module ONLY suggests tab coordinates from a screenshot; it never performs
remote commands, purchases, postings, or taps. EventTabFinder still confirms
that the destination panel matches the requested target after the tap.
"""

import base64
from io import BytesIO
import json
import logging
import os
import urllib.request
from typing import Callable

from PIL import Image

LOG = logging.getLogger(__name__)
TARGETS = ('calendar', 'foundry', 'canyon')


def bounded_candidate(payload: object, name: str, size: tuple[int,int]) -> tuple[int,int] | None:
    """Treat every AI response as untrusted; enforce tab-strip bounds."""
    if not isinstance(payload,dict) or payload.get('name') != name or payload.get('visible') is not True:
        return None
    w,h=size
    try:
        confidence=float(payload['confidence']); x=float(payload['x']);y=float(payload['y'])
    except (KeyError,TypeError,ValueError):return None
    if not .95 <= confidence <= 1.0 or not .06 <= x <= .94 or not .07 <= y <= .15:
        return None
    return int(x*w),int(y*h)


class VisionFallback:
    def __init__(self, *, api_key: str = '', model: str = 'gpt-4o-mini', transport: Callable | None = None):
        self.api_key=api_key
        self.model=model
        self.transport=transport or urllib.request.urlopen
        self.calls=0

    @classmethod
    def from_environment(cls) -> 'VisionFallback':
        # No hidden credentials, no Railways secrets inferred from the Pi.
        return cls(api_key=os.getenv('RON_OPENAI_API_KEY') or os.getenv('OPENAI_API_KEY',''))

    def locate(self, image: Image.Image, name: str) -> tuple[int,int] | None:
        if not self.api_key or name not in TARGETS or self.calls>=2:
            return None
        self.calls+=1
        # Only send the Events header/tab strip, NEVER chat, mail or other data.
        w,h=image.size
        segment=image.crop((0,0,w,round(h*.17)))
        buffer=BytesIO()
        segment.save(buffer,format='JPEG',quality=78)
        image_url='data:image/jpeg;base64,'+base64.b64encode(buffer.getvalue()).decode()
        prompt=("Look ONLY at horizontal TOP event tabs in this Whiteout Survival Events screenshot. "
                f"Find the tab named {name}. The strip may be horizontally scrolled. "
                "Answer strictly JSON with keys name, visible (boolean), confidence (0..1), "
                "x,y (centre normalized to FULL screenshot 0..1). NEVER identify text in event BODY as tab. "
                "If not clearly visible, set visible=false. No game instructions.")
        payload={'model':self.model,'max_tokens':120,'response_format':{'type':'json_object'},
                 'messages':[{'role':'user','content':[{'type':'text','text':prompt},
                    {'type':'image_url','image_url':{'url':image_url,'detail':'low'}}]}]}
        request=urllib.request.Request('https://api.openai.com/v1/chat/completions',
               data=json.dumps(payload).encode(),method='POST',headers={
                   'Authorization':'Bearer '+self.api_key,'Content-Type':'application/json'})
        try:
            with self.transport(request,timeout=12) as response:
                raw=json.load(response)
            parsed=json.loads(raw['choices'][0]['message']['content'])
            return bounded_candidate(parsed,name,image.size)
        except (OSError,ValueError,KeyError,IndexError,TypeError) as exc:
            LOG.warning('Optional vision could not resolve %s (%s)',name,type(exc).__name__)
            return None
