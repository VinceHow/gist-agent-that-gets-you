"""Voice, via ElevenLabs: speech to text for the goal box, text to speech for the brief headline.

The key (ELEVENLABS_API_KEY, from .env.local) stays on the server: it is sent only to ElevenLabs, never logged and
never returned. With no key both routes answer 503 and /api/health reports voice: off, so the UI hides its buttons.
Spoken text never carries personal details: anything the scrubber would hide is refused before it leaves.
"""
from __future__ import annotations
import os

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app.core import events

API = "https://api.elevenlabs.io"
STT_MODEL = os.environ.get("GIST_STT_MODEL", "scribe_v1")
TTS_MODEL = os.environ.get("GIST_TTS_MODEL", "eleven_flash_v2_5")
VOICE_ID = os.environ.get("GIST_VOICE_ID", "21m00Tcm4TlvDQ8ikWAM")   # a calm stock voice; override in .env.local
_voice = VOICE_ID                     # switches to one of the account's own voices if the stock one is missing
MAX_AUDIO = 10 * 1024 * 1024          # about a minute of compressed speech, with room to spare
MAX_TTS = 500                         # characters read aloud per request
MAX_TRANSCRIPT = 2000
AUDIO_TYPES = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3",
               "audio/wav": "wav", "audio/x-wav": "wav", "audio/aac": "aac"}

router = APIRouter()


def _key() -> str:
    return (os.environ.get("ELEVENLABS_API_KEY") or "").strip()


def enabled() -> bool:
    return bool(_key())


def _need_key() -> str:
    key = _key()
    if not key:
        raise HTTPException(503, "voice is off")
    return key


@router.post("/api/voice/stt")
async def speech_to_text(request: Request):
    """Body: the raw audio blob from MediaRecorder (Content-Type audio/webm, audio/mp4, ...). Returns {text}."""
    key = _need_key()
    audio = await request.body()
    if not audio:
        raise HTTPException(400, "no audio")
    if len(audio) > MAX_AUDIO:
        raise HTTPException(413, "recording too long")
    ctype = (request.headers.get("content-type") or "audio/webm").split(";")[0].strip().lower()
    if ctype not in AUDIO_TYPES:
        ctype = "audio/webm"
    try:
        async with httpx.AsyncClient(timeout=45) as c:
            r = await c.post(f"{API}/v1/speech-to-text", headers={"xi-api-key": key},
                             data={"model_id": STT_MODEL},
                             files={"file": (f"goal.{AUDIO_TYPES[ctype]}", audio, ctype)})
    except httpx.HTTPError:
        raise HTTPException(502, "voice service unreachable")
    if r.status_code != 200:            # never pass the upstream body on
        raise HTTPException(502, f"speech to text failed ({r.status_code})")
    try:
        text = str((r.json() or {}).get("text") or "").strip()
    except ValueError:
        raise HTTPException(502, "speech to text sent something unreadable")
    return {"text": text[:MAX_TRANSCRIPT]}


class SpeakIn(BaseModel):
    text: str = ""


def _cap(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= MAX_TTS:
        return text
    cut = text[:MAX_TTS]
    return cut[: cut.rfind(" ")] if " " in cut else cut


def speakable(text: str) -> bool:
    """False when the text holds anything the scrubber hides: personal details, the card, or a key."""
    if any(t in text for t in ("[you]", "[card]", "[redacted]")):
        return False
    return events.scrub(text, name_parts=True) == text


@router.post("/api/voice/tts")
async def text_to_speech(body: SpeakIn):
    """Reads up to 500 characters aloud. Returns audio/mpeg."""
    key = _need_key()
    text = _cap(body.text or "")
    if not text:
        raise HTTPException(400, "nothing to say")
    if not speakable(text):
        raise HTTPException(422, "won't read personal details aloud")
    global _voice
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            async def say(voice: str):
                return await c.post(f"{API}/v1/text-to-speech/{voice}", params={"output_format": "mp3_44100_128"},
                                    headers={"xi-api-key": key, "accept": "audio/mpeg"},
                                    json={"text": text, "model_id": TTS_MODEL,
                                          "voice_settings": {"stability": 0.6, "similarity_boost": 0.75}})
            r = await say(_voice)
            if r.status_code == 404:   # that voice isn't on this account: use the first voice the account has
                v = await c.get(f"{API}/v1/voices", headers={"xi-api-key": key})
                ids = [x.get("voice_id") for x in (v.json().get("voices") or [])] if v.status_code == 200 else []
                if ids and ids[0]:
                    _voice = ids[0]
                    r = await say(_voice)
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "voice service unreachable")
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("audio/"):
        raise HTTPException(502, f"text to speech failed ({r.status_code})")
    return Response(content=r.content, media_type="audio/mpeg", headers={"cache-control": "no-store"})
