"""
Personalized User Intelligence Profile manager.

Separates CONFIRMED user-provided facts from INFERRED behavioral preferences,
enforces strict per-user isolation, and supports inspect, modify, export, and
full deletion.
"""

from __future__ import annotations

import json
import time
from typing import Any

from intelligence.privacy import PrivacyManager
from storage.database import IntelligenceDB


def _empty_profile(user_id: str) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "confirmed": {
            "preferred_name": "",
            "preferred_language": "",
            "company": "",
            "professional_interests": [],
            "preferred_apps": [],
            "document_preferences": {},
            "coding_preferences": {},
            "explicit_restrictions": [],
        },
        "inferred": {
            "communication_style": {},      # intent -> style
            "frequent_tasks": {},           # intent -> count
            "accepted_workflows": [],
            "recurring_corrections": {},    # error_category -> count
            "language_counts": {},          # en/hi/hinglish -> count
        },
        "updated_at": time.time(),
    }


class ProfileManager:
    def __init__(self, db: IntelligenceDB, privacy: PrivacyManager) -> None:
        self.db = db
        self.privacy = privacy

    def get_profile(self, user_id: str = "default") -> dict[str, Any]:
        row = self.db.query_one(
            "SELECT profile_json FROM user_profiles WHERE user_id = ?", (user_id,)
        )
        if row is None:
            return _empty_profile(user_id)
        try:
            data = json.loads(row["profile_json"])
            base = _empty_profile(user_id)
            for section in ("confirmed", "inferred"):
                if isinstance(data.get(section), dict):
                    base[section].update(data[section])
            base["updated_at"] = float(data.get("updated_at", time.time()))
            return base
        except Exception:
            return _empty_profile(user_id)

    def _save_profile(self, user_id: str, profile: dict[str, Any]) -> None:
        if self.privacy.private_mode:
            return
        profile["updated_at"] = time.time()
        self.db.execute(
            "INSERT INTO user_profiles(user_id, profile_json, updated_at) VALUES(?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET profile_json=excluded.profile_json, "
            "updated_at=excluded.updated_at",
            (user_id, json.dumps(profile, ensure_ascii=False), profile["updated_at"]),
        )

    def set_confirmed_field(self, field: str, value: Any, user_id: str = "default") -> bool:
        if self.privacy.private_mode:
            return False
        if isinstance(value, str) and self.privacy.detect_secret(value):
            return False
        prof = self.get_profile(user_id)
        prof["confirmed"][field] = value
        self._save_profile(user_id, prof)
        return True

    def record_task_observation(self, intent: str, language: str,
                                user_id: str = "default") -> None:
        if not self.privacy.can_learn():
            return
        prof = self.get_profile(user_id)
        ft = prof["inferred"].setdefault("frequent_tasks", {})
        ft[intent] = int(ft.get(intent, 0)) + 1
        lc = prof["inferred"].setdefault("language_counts", {})
        lc[language] = int(lc.get(language, 0)) + 1
        self._save_profile(user_id, prof)

    def update_inferred_style(self, intent: str, style: str,
                              user_id: str = "default") -> None:
        if not self.privacy.can_learn():
            return
        prof = self.get_profile(user_id)
        styles = prof["inferred"].setdefault("communication_style", {})
        styles[intent] = style
        self._save_profile(user_id, prof)

    def record_correction_stat(self, error_category: str, user_id: str = "default") -> None:
        if not self.privacy.can_learn():
            return
        prof = self.get_profile(user_id)
        rc = prof["inferred"].setdefault("recurring_corrections", {})
        rc[error_category] = int(rc.get(error_category, 0)) + 1
        self._save_profile(user_id, prof)

    def count_learned_preferences(self, user_id: str = "default") -> int:
        prof = self.get_profile(user_id)
        n = len(prof["inferred"].get("communication_style", {}))
        n += len(prof["confirmed"].get("document_preferences", {}))
        n += len(prof["confirmed"].get("coding_preferences", {}))
        n += len(prof["confirmed"].get("explicit_restrictions", []))
        return n

    def get_effective_preference(self, key: str, default: Any = None, user_id: str = "default") -> Any:
        prof = self.get_profile(user_id)
        conf = prof.get("confirmed", {})
        if key in conf and conf[key]:
            return conf[key]
        doc_p = conf.get("document_preferences", {})
        if key in doc_p:
            return doc_p[key]
        code_p = conf.get("coding_preferences", {})
        if key in code_p:
            return code_p[key]
        inf = prof.get("inferred", {})
        if key in inf and inf[key]:
            return inf[key]
        if key == "style":
            gen = (inf.get("communication_style") or {}).get("general")
            if gen:
                return gen
        return default

    def extract_preferences_from_text(self, text: str, user_id: str = "default") -> dict[str, Any]:
        """Extract explicit standing user preferences safely from natural utterances."""
        if not self.privacy.can_learn():
            return {}
        s = str(text or "").strip()
        if not s or self.privacy.detect_secret(s):
            return {}
        low = s.casefold()
        import re as _re
        updates: dict[str, Any] = {}
        prof = self.get_profile(user_id)
        changed = False

        # Preferred document format ("always use pdf/docx/markdown for proposals/reports")
        m_fmt = _re.search(r"\b(?:prefer|always\s+use|use)\s+(pdf|docx|markdown|md|csv|json|pptx)\b", low)
        if m_fmt and any(k in low for k in ("prefer", "always", "default", "proposal", "report", "format")):
            fmt = m_fmt.group(1)
            prof["confirmed"].setdefault("document_preferences", {})["default_format"] = fmt
            updates["document_format"] = fmt
            changed = True

        # Coding language preference
        m_lang = _re.search(r"\b(?:prefer|always\s+(?:code|write)\s+in|default\s+language)\s+(python|typescript|javascript|rust|go|java|c\+\+)\b", low)
        if m_lang:
            cl = m_lang.group(1)
            prof["confirmed"].setdefault("coding_preferences", {})["language"] = cl
            updates["coding_language"] = cl
            changed = True

        # Explicit style / formatting preference ("always keep replies concise/short/detailed/bullet points")
        if any(k in low for k in ("always", "prefer", "from now on", "hamesha")):
            if any(k in low for k in ("bullet", "bullets", "bulleted", "points")):
                prof["confirmed"]["response_style"] = "bullets"
                updates["response_style"] = "bullets"
                changed = True
            if any(k in low for k in ("concise", "short", "brief", "direct", "chhota")):
                prof["inferred"].setdefault("communication_style", {})["general"] = "concise"
                updates["style"] = "concise"
                changed = True
            elif any(k in low for k in ("detailed", "thorough", "step-by-step", "step by step")):
                prof["inferred"].setdefault("communication_style", {})["general"] = "detailed"
                updates["style"] = "detailed"
                changed = True

        if changed:
            self._save_profile(user_id, prof)
        return updates

    def delete_profile(self, user_id: str = "default") -> None:
        self.db.execute("DELETE FROM user_profiles WHERE user_id = ?", (user_id,))
