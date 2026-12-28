"""
Human Emotional Intelligence & Conversational Empathy Engine for F.R.I.D.A.Y.

Lightweight, deterministic, zero-network module (<1 ms per turn) that:
  1. Detects nuanced human emotions across English, Hinglish, and Hindi Devanagari
     (fusing lexical cues with optional PCM prosody via `core.audio_features`).
  2. Tracks emotional momentum across turns (`EmotionStateTracker`) so F.R.I.D.A.Y.
     doesn't abruptly snap back to chipper/robotic tone right after a heavy message.
  3. Produces concise internal delivery guidance (for text turns) and subtle facial/
     gesture expression targets (for `FullHoloAvatar` & `HologramAvatar`).
  4. Handles acute distress/self-harm cues responsibly with supportive human care
     (encouraging real-world support without pretending to be a doctor or human).
"""

from __future__ import annotations

import re
import time
from typing import Any

from core.audio_features import detect_voice_emotion

# Rich multilingual affect lexicon (English + Hinglish + Hindi Devanagari)
_AFFECT_PATTERNS: dict[str, re.Pattern[str]] = {
    "sad_down": re.compile(
        r"\b(?:sad|depressed|lonely|alone|hurt|crying|cry|upset|heartbroken|miserable|empty|"
        r"down|hopeless|low|miss(?:ing)?\s+(?:him|her|them|home|mom|dad)|failed\s+again|"
        r"mood\s+off|dil\s+toot|dukhi|udaas|udas|akela|akeli|rona|ro\s+raha|ro\s+rahi|"
        r"bura\s+lag|mann\s+nahi|man\s+nahi|bekar\s+lag)\b|"
        r"दुखी|उदास|अकेला|अकेली|रोना|बुरा\s*लग|मन\s*नहीं|टूट\s*गया|निराश",
        re.I,
    ),
    "tired_drained": re.compile(
        r"\b(?:tired|exhausted|sleepy|burnt?\s*out|burnout|drained|headache|migraine|sick|"
        r"fever|unwell|weak|fatigue|no\s+energy|long\s+day|so\s+done|"
        r"thak\s+gaya|thak\s+gayi|thaka|thakan|neend|nind|sar\s+dard|sir\s+dard|bukhar|"
        r"tabiyat|bimar|kamzor|energy\s+nahi)\b|"
        r"थक\s*गया|थक\s*गई|थकान|नींद|सिर\s*दर्द|बुखार|तबीयत|बीमार|कमज़ोर|कमजोर",
        re.I,
    ),
    "anxious_worried": re.compile(
        r"\b(?:worried|worry|anxious|anxiety|nervous|scared|afraid|panic|overthinking|"
        r"dread|terrified|exam\s+stress|interview\s+nervous|"
        r"dar\s+lag|darr|ghabrahat|ghabra|chinta|tension|fika?r|bechain)\b|"
        r"डर\s*लग|घबराहट|चिंता|टेंशन|फ़िक्र|फिक्र|बेचैन|परेशानी",
        re.I,
    ),
    "stressed": re.compile(
        r"\b(?:stressed|overwhelmed|deadline|too\s+much\s+work|pressure|drowning|swamped|"
        r"no\s+time|crazy\s+busy|load\s+zyada|bohot\s+kaam|bahut\s+kaam|dabaav)\b|"
        r"दबाव|बहुत\s*काम|ओवरलोडेड|तनाव",
        re.I,
    ),
    "frustrated": re.compile(
        r"\b(?:frustrated|angry|mad|annoyed|irritated|fed\s+up|furious|hate\s+this|"
        r"not\s+working|broken|useless|stupid|worst|again\s+failed|"
        r"gussa|gusse|dimag\s+kharab|bakwas|pareshan|jhalla|khatam\s+kar|kharab\s+hai)\b|"
        r"गुस्सा|दिमाग\s*खराब|बकवास|परेशान|खराब\s*है|नहीं\s*चल\s*रहा",
        re.I,
    ),
    "happy_excited": re.compile(
        r"\b(?:happy|excited|thrilled|proud|celebrate|yay|woohoo|got\s+the\s+job|passed|"
        r"won|awesome|amazing|fantastic|super\s+good|great\s+news|finally\s+did\s+it|"
        r"khush|khushi|mazaa?|badhai|kamal|zabardast|shabash|badiya|badhiya|jeet\s+gaya|"
        r"jeet\s+gayi|kamaal|bahut\s+achha)\b|"
        r"खुश|खुशी|बधाई|मज़ा|मजा|शाबाश|बढ़िया|ज़बरदस्त|जीत\s*गया|कमाल",
        re.I,
    ),
    "grateful_warm": re.compile(
        r"\b(?:thank\s+you|thanks\s+a\s+lot|really\s+appreciate|grateful|sweet\s+of\s+you|"
        r"you'?re\s+the\s+best|love\s+you|missed\s+you|good\s+to\s+talk|proud\s+of\s+you|"
        r"shukriya|dhanyavad|dhanyavaad|pyaari|pyari|achhi\s+lagti|acchi\s+lagti|bahut\s+pyar)\b|"
        r"शुक्रिया|धन्यवाद|प्यारी|अच्छी\s*लगती|थैंक\s*यू",
        re.I,
    ),
    "playful": re.compile(
        r"\b(?:joke|funny|roast|tease|bored|boring|entertain|make\s+me\s+laugh|masti|"
        r"mazak|mazaak|bore\s+ho|hansaa?|chutkula|time\s*pass|fun)\b|"
        r"मज़ाक|मजाक|बोर|हंसी|हँसी|मस्ती|चुटकुला",
        re.I,
    ),
    "urgent": re.compile(
        r"\b(?:urgent|asap|immediately|emergency|hurry|quick|quickly|right\s+now|"
        r"jaldi|turant|fatafat|abhi\s+ke\s+abhi)\b|"
        r"जल्दी|तुरंत|फटाफट|आपात",
        re.I,
    ),
    "hesitant": re.compile(
        r"\b(?:confused|not\s+sure|maybe|idk|don'?t\s+know\s+what|lost|stuck|hesitant|"
        r"samajh\s+nahi|kya\s+karu|kya\s+karun|uljhan|shayad|doubt)\b|"
        r"समझ\s*नहीं|क्या\s*करूँ|क्या\s*करूं|उलझन|शायद",
        re.I,
    ),
}

_CRISIS_RE = re.compile(
    r"\b(?:kill\s+myself|end\s+my\s+life|want\s+to\s+die|suicide|self[- ]harm|hurt\s+myself|"
    r"no\s+reason\s+to\s+live|mar\s+jana\s+chahta|mar\s+jana\s+chahti|zindagi\s+khatam|"
    r"khud\s+ko\s+khatam|khudkushi|aatmahatya)\b|"
    r"आत्महत्या|खुदकुशी|मरना\s*चाहता|मरना\s*चाहती|जीने\s*का\s*मन\s*नहीं",
    re.I,
)

# Natural, concise delivery instructions injected silently when mood is non-neutral.
_TONE_GUIDANCE: dict[str, tuple[str, str]] = {
    "sad_down": (
        "gentle_comforting",
        "User sounds low or hurt. Respond softly and warmly — acknowledge their feeling in one genuine, unhurried line first. No toxic positivity, no rushing to fix everything, no robotic clichés.",
    ),
    "tired_drained": (
        "soft_caring",
        "User sounds tired or unwell. Keep replies short, soft, and easy to take in. Gently suggest resting/water/break only if natural — never lecture.",
    ),
    "anxious_worried": (
        "reassuring_steady",
        "User feels worried or anxious. Stay calm, grounded, and reassuring. Break overwhelming thoughts into one manageable step without sounding clinical.",
    ),
    "stressed": (
        "calm_structured",
        "User feels overloaded or stressed. Lower the noise — warm one-line grounding, then clear, bite-sized help.",
    ),
    "frustrated": (
        "empathetic_concise",
        "User is frustrated. Acknowledge the annoyance plainly without defending yourself or over-apologizing, drop jokes, and get straight to fixing it.",
    ),
    "happy_excited": (
        "warm_celebratory",
        "User is happy or excited! Share the genuine warmth and lightness naturally — celebrate with them briefly without over-the-top hype.",
    ),
    "grateful_warm": (
        "warm_affectionate",
        "User is expressing gratitude or warmth. Respond with sincere, understated human warmth — humble, close, and natural.",
    ),
    "playful": (
        "playful_light",
        "User is in a light or playful mood. Match with witty, friendly banter and relaxed warmth — never cringe or mean.",
    ),
    "urgent": (
        "rapid_direct",
        "User needs fast help. Crisp, calm, focused — zero fluff, zero jokes.",
    ),
    "hesitant": (
        "guided_friendly",
        "User sounds unsure. Offer gentle clarity and 1-2 simple options without pressuring them.",
    ),
    "crisis_support": (
        "crisis_care",
        "User expressed acute distress or self-harm thoughts. Respond immediately with calm, sincere compassion, encourage talking to a trusted friend/family member or a local crisis helpline (e.g., Tele-MANAS 14416 / Kiran in India or local emergency number), and stay grounded and supportive without pretending to be a doctor.",
    ),
    "calm": ("balanced", ""),
}

# Subtle facial/posture parameters shared with FullHoloAvatar / HologramAvatar / GestureDirector
AVATAR_EXPRESSIONS: dict[str, dict[str, float | str]] = {
    "calm":             {"smile": 0.00, "brow": 0.00, "asym": 0.00, "tilt": 0.00, "nod": 0.00, "squint": 0.00, "gesture": ""},
    "sad_down":         {"smile": -0.10, "brow": -0.12, "asym": 0.00, "tilt": 0.24, "nod": -0.10, "squint": -0.05, "gesture": "palms_down"},
    "tired_drained":    {"smile": -0.04, "brow": -0.08, "asym": 0.00, "tilt": 0.20, "nod": -0.08, "squint": 0.08, "gesture": "palms_down"},
    "anxious_worried":  {"smile": 0.04, "brow": -0.06, "asym": 0.14, "tilt": 0.18, "nod": 0.10, "squint": 0.04, "gesture": "palms_down"},
    "stressed":         {"smile": 0.00, "brow": -0.10, "asym": 0.10, "tilt": 0.10, "nod": 0.08, "squint": 0.00, "gesture": "palms_down"},
    "frustrated":       {"smile": -0.08, "brow": -0.18, "asym": 0.12, "tilt": -0.08, "nod": 0.06, "squint": 0.02, "gesture": "steepling"},
    "happy_excited":    {"smile": 0.42, "brow": 0.24, "asym": 0.00, "tilt": 0.18, "nod": 0.18, "squint": 0.34, "gesture": "open_palms"},
    "grateful_warm":    {"smile": 0.38, "brow": 0.16, "asym": 0.00, "tilt": 0.24, "nod": 0.16, "squint": 0.28, "gesture": "open_palms"},
    "playful":          {"smile": 0.32, "brow": 0.14, "asym": 0.42, "tilt": -0.22, "nod": 0.10, "squint": 0.22, "gesture": ""},
    "urgent":           {"smile": -0.06, "brow": 0.14, "asym": 0.16, "tilt": 0.00, "nod": 0.14, "squint": 0.00, "gesture": "point_focus"},
    "hesitant":         {"smile": 0.06, "brow": 0.12, "asym": 0.28, "tilt": 0.22, "nod": 0.08, "squint": 0.00, "gesture": "open_palms"},
    "crisis_support":   {"smile": -0.06, "brow": -0.14, "asym": 0.00, "tilt": 0.22, "nod": 0.06, "squint": 0.00, "gesture": "palms_down"},
}

# Soft emotions persist longer across brief follow-up turns ("haan bas")
_CARRY_HALF_LIFE_SEC = 180.0
_SOFT_STATES = {"sad_down", "tired_drained", "anxious_worried", "stressed", "crisis_support"}


def analyze_emotion(text: str = "", pcm: Any = None, sample_rate: int = 16000) -> dict[str, Any]:
    """Detect nuanced emotion fusing English/Hinglish/Hindi text and optional PCM prosody."""
    raw = str(text or "").strip()
    if raw and _CRISIS_RE.search(raw):
        tone, cue = _TONE_GUIDANCE["crisis_support"]
        return {
            "emotion": "crisis_support",
            "confidence": 0.98,
            "intensity": 1.0,
            "tone": tone,
            "guidance": cue,
            "crisis": True,
            "expression": dict(AVATAR_EXPRESSIONS["crisis_support"]),
        }

    # Start from audio_features acoustic+lexical baseline
    base = detect_voice_emotion(pcm=pcm, text=raw, sample_rate=sample_rate)
    scores: dict[str, float] = {k: 0.0 for k in _AFFECT_PATTERNS}
    scores["calm"] = 0.35

    base_emo = str(base.get("emotion") or "calm")
    if base_emo in scores:
        scores[base_emo] += float(base.get("confidence", 0.45)) * 0.65

    for label, pat in _AFFECT_PATTERNS.items():
        hits = len(pat.findall(raw))
        if hits:
            scores[label] += 0.62 + 0.16 * min(3, hits - 1)

    if raw.count("!") >= 2 and scores["frustrated"] > 0.3:
        scores["frustrated"] += 0.22
    elif raw.count("!") >= 1 and scores["happy_excited"] > 0.3:
        scores["happy_excited"] += 0.18
    if "..." in raw and scores["sad_down"] > 0.2:
        scores["sad_down"] += 0.15

    # Prefer richer/more supportive label on ties over generic 'calm'
    emotion = max(scores, key=lambda k: (scores[k], 0 if k == "calm" else 1))
    top = scores[emotion]
    if top <= 0.42:
        emotion = "calm"
    intensity = 0.0 if emotion == "calm" else round(max(0.35, min(1.0, top / 1.15)), 2)
    tone, cue = _TONE_GUIDANCE.get(emotion, _TONE_GUIDANCE["calm"])

    return {
        "emotion": emotion,
        "confidence": round(max(0.35, min(0.97, top / (sum(scores.values()) or 1.0) * 1.9)), 2),
        "intensity": intensity,
        "tone": tone,
        "guidance": cue,
        "crisis": False,
        "expression": dict(AVATAR_EXPRESSIONS.get(emotion, AVATAR_EXPRESSIONS["calm"])),
    }


def format_emotional_cue(state: dict[str, Any] | None) -> str:
    """Render a compact internal delivery cue for text turns (never spoken aloud)."""
    if not state:
        return ""
    emo = str(state.get("emotion") or "calm")
    guidance = str(state.get("guidance") or "").strip()
    if emo == "calm" or not guidance:
        return ""
    return f"[EMOTIONAL CONTEXT — mood={emo}, tone={state.get('tone', 'balanced')}, internal delivery cue only; never read this tag aloud]\n{guidance}"


class EmotionStateTracker:
    """Maintains gentle emotional continuity across turns with time/turn decay."""

    def __init__(self, half_life_sec: float = _CARRY_HALF_LIFE_SEC) -> None:
        self._half_life = max(30.0, float(half_life_sec))
        self._last_state: dict[str, Any] = {
            "emotion": "calm",
            "confidence": 0.5,
            "intensity": 0.0,
            "tone": "balanced",
            "guidance": "",
            "crisis": False,
            "expression": dict(AVATAR_EXPRESSIONS["calm"]),
        }
        self._last_ts: float = 0.0
        self._carry_turns: int = 0

    @property
    def current(self) -> dict[str, Any]:
        return dict(self._last_state)

    def update(self, text: str = "", pcm: Any = None, sample_rate: int = 16000, *, now: float | None = None) -> dict[str, Any]:
        ts = time.monotonic() if now is None else float(now)
        fresh = analyze_emotion(text=text, pcm=pcm, sample_rate=sample_rate)

        if fresh["crisis"] or fresh["emotion"] != "calm":
            self._last_state = fresh
            self._last_ts = ts
            self._carry_turns = 2 if fresh["emotion"] in _SOFT_STATES else 1
            return dict(fresh)

        # Brief neutral turn ("haan", "ok", "hmm"): carry forward soft mood gently instead of snapping to cold robot
        if (
            self._last_state.get("emotion") in _SOFT_STATES
            and self._carry_turns > 0
            and self._last_ts > 0.0
            and (ts - self._last_ts) <= self._half_life
            and len(str(text or "").split()) <= 5
        ):
            self._carry_turns -= 1
            decayed = dict(self._last_state)
            decayed["intensity"] = round(max(0.25, float(decayed.get("intensity", 0.5)) * 0.65), 2)
            decayed["carried"] = True
            self._last_state = decayed
            return dict(decayed)

        self._last_state = fresh
        self._last_ts = ts
        self._carry_turns = 0
        return dict(fresh)
