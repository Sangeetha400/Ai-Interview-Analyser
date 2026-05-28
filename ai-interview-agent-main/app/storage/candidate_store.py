from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.schemas.context import utc_now


def normalize_candidate_name(name: str) -> str:
    return " ".join((name or "").strip().split()).casefold()


def normalize_candidate_email(email: str) -> str:
    return (email or "").strip().casefold()


def normalize_name_email_key(name: str, email: str) -> str:
    return f"{normalize_candidate_name(name)}|{normalize_candidate_email(email)}"


def mask_email(email: str) -> str:
    raw = (email or "").strip()
    if "@" not in raw:
        return raw[:1] + "***" if raw else ""
    local, domain = raw.split("@", 1)
    if not local:
        return "***@" + domain
    if len(local) <= 2:
        return local[:1] + "***@" + domain
    return local[:1] + "***" + local[-1:] + "@" + domain


def _candidate_id_for(name: str, email: str) -> str:
    key = normalize_name_email_key(name, email)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def normalize_topic(topic: str) -> str:
    t = " ".join((topic or "").strip().split()).casefold()
    allowed = []
    for ch in t:
        if ch.isalnum() or ch in (" ", "_", "-", "/"):
            allowed.append(ch)
    return "".join(allowed).strip()


def _action_signature(action: str) -> str:
    v = " ".join((action or "").strip().split()).casefold()
    return hashlib.sha256(v.encode("utf-8")).hexdigest()[:16]


def _parse_iso(ts: str) -> datetime | None:
    try:
        if not ts:
            return None
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except Exception:
        return None


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _default_analysis_store() -> dict[str, Any]:
    return {
        "version": 1,
        "weak_points": [],
        "strength_points": [],
        "advice_registry": [],
        "learning_plan_board": [],
        "progress_reviews": [],
        "session_digests": [],
        "trend_metrics": {
            "avg_expertise": 0.0,
            "avg_clarity": 0.0,
            "avg_detailedness": 0.0,
            "sessions_count": 0,
            "last_session_id": "",
            "last_updated_at": "",
        },
        "last_merge_at": "",
    }


class CandidateStore:
    """File-based candidate storage, designed for future DB migration."""

    def __init__(
        self,
        base: Path,
        *,
        split_storage_enabled: bool | None = None,
        legacy_mirror_write: bool | None = None,
    ) -> None:
        self.base = base
        self.base.mkdir(parents=True, exist_ok=True)
        self._index_path = self.base / "index.json"
        self._lock = threading.RLock()
        if split_storage_enabled is None or legacy_mirror_write is None:
            try:
                from app.config import get_settings

                s = get_settings()
            except Exception:
                s = None
        else:
            s = None
        self.split_storage_enabled = (
            bool(split_storage_enabled)
            if split_storage_enabled is not None
            else bool(getattr(s, "candidate_split_storage_enabled", True))
        )
        self.legacy_mirror_write = (
            bool(legacy_mirror_write)
            if legacy_mirror_write is not None
            else bool(getattr(s, "candidate_legacy_mirror_write", False))
        )

    def candidate_dir(self, candidate_id: str) -> Path:
        return self.base / candidate_id

    def candidate_json_path(self, candidate_id: str) -> Path:
        return self.candidate_dir(candidate_id) / "candidate.json"

    def candidate_meta_path(self, candidate_id: str) -> Path:
        return self.candidate_dir(candidate_id) / "candidate.meta.json"

    def profile_snapshot_path(self, candidate_id: str) -> Path:
        return self.candidate_dir(candidate_id) / "profile.snapshot.json"

    def profile_library_path(self, candidate_id: str) -> Path:
        return self.candidate_dir(candidate_id) / "profile.library.json"

    def analysis_store_path(self, candidate_id: str) -> Path:
        return self.candidate_dir(candidate_id) / "analysis.store.json"

    def learning_board_path(self, candidate_id: str) -> Path:
        return self.candidate_dir(candidate_id) / "learning.board.json"

    def advice_registry_path(self, candidate_id: str) -> Path:
        return self.candidate_dir(candidate_id) / "advice.registry.json"

    def _read_json(self, path: Path, fallback: dict[str, Any]) -> dict[str, Any]:
        if not path.is_file():
            return dict(fallback)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except Exception:
            pass
        return dict(fallback)

    def _write_json_atomic(self, path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def _load_index(self) -> dict[str, Any]:
        return self._read_json(self._index_path, {"by_name_email": {}, "updated_at": utc_now()})

    def _save_index(self, index_data: dict[str, Any]) -> None:
        index_data["updated_at"] = utc_now()
        self._write_json_atomic(self._index_path, index_data)

    def _default_candidate_meta(self, candidate_id: str = "", name: str = "", email: str = "") -> dict[str, Any]:
        now = utc_now()
        return {
            "candidate_id": candidate_id,
            "name": name,
            "email": email,
            "email_masked": mask_email(email),
            "aliases": [],
            "created_at": now,
            "updated_at": now,
            "last_session_at": "",
            "resume_assets": {},
            "sessions": [],
            "tags": [],
            "notes": "",
            "status": "active",
            "profile_snapshot_updated_at": "",
            "library_profile_updated_at": "",
        }

    def _compose_candidate_view(
        self,
        meta: dict[str, Any],
        profile_snapshot: dict[str, Any],
        profile_library: dict[str, Any],
        analysis_store: dict[str, Any],
        learning_board: list[dict[str, Any]],
        advice_registry: list[dict[str, Any]],
    ) -> dict[str, Any]:
        rec = dict(meta)
        rec["candidate_profile_snapshot"] = profile_snapshot if isinstance(profile_snapshot, dict) else {}
        rec["candidate_library_profile"] = profile_library if isinstance(profile_library, dict) else {}
        analysis = analysis_store if isinstance(analysis_store, dict) else _default_analysis_store()
        analysis = dict(analysis)
        analysis["learning_plan_board"] = learning_board if isinstance(learning_board, list) else []
        analysis["advice_registry"] = advice_registry if isinstance(advice_registry, list) else []
        rec["analysis_store"] = analysis
        return self._ensure_candidate_shape(rec)

    def _split_files_exist(self, candidate_id: str) -> bool:
        return any(
            p.is_file()
            for p in (
                self.candidate_meta_path(candidate_id),
                self.profile_snapshot_path(candidate_id),
                self.profile_library_path(candidate_id),
                self.analysis_store_path(candidate_id),
                self.learning_board_path(candidate_id),
                self.advice_registry_path(candidate_id),
            )
        )

    def _read_from_split_files(self, candidate_id: str) -> dict[str, Any] | None:
        if not self._split_files_exist(candidate_id):
            return None
        meta = self._read_json(self.candidate_meta_path(candidate_id), self._default_candidate_meta(candidate_id))
        if not meta.get("candidate_id"):
            meta["candidate_id"] = candidate_id
        profile_snapshot = self._read_json(self.profile_snapshot_path(candidate_id), {})
        profile_library = self._read_json(self.profile_library_path(candidate_id), {})
        analysis = self._read_json(self.analysis_store_path(candidate_id), _default_analysis_store())
        board_raw = self._read_json(self.learning_board_path(candidate_id), {"items": []})
        advice_raw = self._read_json(self.advice_registry_path(candidate_id), {"items": []})
        board = list(board_raw.get("items") or [])
        advice = list(advice_raw.get("items") or [])
        if not board:
            board = list(analysis.get("learning_plan_board") or [])
        if not advice:
            advice = list(analysis.get("advice_registry") or [])
        return self._compose_candidate_view(meta, profile_snapshot, profile_library, analysis, board, advice)

    def _read_legacy_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        path = self.candidate_json_path(candidate_id)
        if not path.is_file():
            return None
        raw = self._read_json(path, {})
        if not raw:
            return None
        return self._ensure_candidate_shape(raw)

    def get_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        with self._lock:
            if self.split_storage_enabled:
                rec = self._read_from_split_files(candidate_id)
                if rec:
                    return rec
                return self._read_legacy_candidate(candidate_id)
            rec = self._read_legacy_candidate(candidate_id)
            if rec:
                return rec
            return self._read_from_split_files(candidate_id)

    def _ensure_candidate_shape(self, rec: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(rec.get("candidate_profile_snapshot"), dict):
            rec["candidate_profile_snapshot"] = {}
        if not isinstance(rec.get("candidate_library_profile"), dict):
            rec["candidate_library_profile"] = {}
        if "analysis_store" not in rec or not isinstance(rec.get("analysis_store"), dict):
            rec["analysis_store"] = _default_analysis_store()
        a = rec["analysis_store"]
        if not isinstance(a.get("weak_points"), list):
            a["weak_points"] = []
        if not isinstance(a.get("strength_points"), list):
            a["strength_points"] = []
        if not isinstance(a.get("advice_registry"), list):
            a["advice_registry"] = []
        if not isinstance(a.get("learning_plan_board"), list):
            a["learning_plan_board"] = []
        if not isinstance(a.get("progress_reviews"), list):
            a["progress_reviews"] = []
        if not isinstance(a.get("session_digests"), list):
            a["session_digests"] = []
        if not isinstance(a.get("trend_metrics"), dict):
            a["trend_metrics"] = _default_analysis_store()["trend_metrics"]
        return rec

    def _meta_from_record(self, rec: dict[str, Any]) -> dict[str, Any]:
        out = self._default_candidate_meta(
            str(rec.get("candidate_id", "")).strip(),
            str(rec.get("name", "")).strip(),
            str(rec.get("email", "")).strip(),
        )
        for k in (
            "candidate_id",
            "name",
            "email",
            "email_masked",
            "aliases",
            "created_at",
            "updated_at",
            "last_session_at",
            "resume_assets",
            "sessions",
            "tags",
            "notes",
            "status",
            "profile_snapshot_updated_at",
            "library_profile_updated_at",
        ):
            if k in rec:
                out[k] = rec.get(k)
        return out

    def _analysis_from_record(self, rec: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        analysis = dict(rec.get("analysis_store") or _default_analysis_store())
        board = list(analysis.get("learning_plan_board") or [])
        advice = list(analysis.get("advice_registry") or [])
        analysis["learning_plan_board"] = []
        analysis["advice_registry"] = []
        return analysis, board, advice

    def _write_split_candidate(self, rec: dict[str, Any], parts: set[str] | None = None) -> None:
        cid = str(rec.get("candidate_id", "")).strip()
        if not cid:
            return
        chosen = parts or {"meta", "profile_snapshot", "profile_library", "analysis", "learning_board", "advice_registry"}
        if "meta" in chosen:
            self._write_json_atomic(self.candidate_meta_path(cid), self._meta_from_record(rec))
        if "profile_snapshot" in chosen:
            self._write_json_atomic(
                self.profile_snapshot_path(cid),
                rec.get("candidate_profile_snapshot") if isinstance(rec.get("candidate_profile_snapshot"), dict) else {},
            )
        if "profile_library" in chosen:
            self._write_json_atomic(
                self.profile_library_path(cid),
                rec.get("candidate_library_profile") if isinstance(rec.get("candidate_library_profile"), dict) else {},
            )
        if "analysis" in chosen or "learning_board" in chosen or "advice_registry" in chosen:
            analysis, board, advice = self._analysis_from_record(rec)
            if "analysis" in chosen:
                self._write_json_atomic(self.analysis_store_path(cid), analysis)
            if "learning_board" in chosen:
                self._write_json_atomic(self.learning_board_path(cid), {"items": board})
            if "advice_registry" in chosen:
                self._write_json_atomic(self.advice_registry_path(cid), {"items": advice})

    def _save_candidate_record(self, rec: dict[str, Any], *, changed_parts: set[str] | None = None) -> None:
        rec = self._ensure_candidate_shape(rec)
        cid = str(rec.get("candidate_id", "")).strip()
        if not cid:
            return
        if self.split_storage_enabled:
            self._write_split_candidate(rec, changed_parts)
            if self.legacy_mirror_write:
                self._write_json_atomic(self.candidate_json_path(cid), rec)
            return
        self._write_json_atomic(self.candidate_json_path(cid), rec)

    def storage_status(self, candidate_id: str) -> dict[str, Any]:
        files = {
            "legacy": self.candidate_json_path(candidate_id),
            "meta": self.candidate_meta_path(candidate_id),
            "profile_snapshot": self.profile_snapshot_path(candidate_id),
            "profile_library": self.profile_library_path(candidate_id),
            "analysis": self.analysis_store_path(candidate_id),
            "learning_board": self.learning_board_path(candidate_id),
            "advice_registry": self.advice_registry_path(candidate_id),
        }
        out: dict[str, Any] = {"candidate_id": candidate_id, "split_storage_enabled": self.split_storage_enabled}
        for key, p in files.items():
            out[key] = {"exists": p.is_file(), "size": int(p.stat().st_size) if p.is_file() else 0}
        return out

    def migrate_candidate_to_split(self, candidate_id: str) -> dict[str, Any]:
        with self._lock:
            legacy = self._read_legacy_candidate(candidate_id)
            if not legacy:
                rec = self._read_from_split_files(candidate_id)
                if rec:
                    return {"candidate_id": candidate_id, "status": "already_split"}
                return {"candidate_id": candidate_id, "status": "missing"}
            self._write_split_candidate(legacy)
            verify = self._read_from_split_files(candidate_id)
            ok = bool(verify and str(verify.get("candidate_id", "")) == str(legacy.get("candidate_id", "")))
            legacy_analysis = (legacy.get("analysis_store") or {}) if isinstance(legacy, dict) else {}
            verify_analysis = (verify.get("analysis_store") or {}) if isinstance(verify, dict) else {}
            checks = {
                "sessions_count_match": len(legacy.get("sessions") or []) == len((verify or {}).get("sessions") or []),
                "trend_metrics_match": (legacy_analysis.get("trend_metrics") or {}) == (verify_analysis.get("trend_metrics") or {}),
                "learning_plan_size_match": len(legacy_analysis.get("learning_plan_board") or [])
                == len(verify_analysis.get("learning_plan_board") or []),
                "advice_registry_size_match": len(legacy_analysis.get("advice_registry") or [])
                == len(verify_analysis.get("advice_registry") or []),
            }
            ok = ok and all(bool(v) for v in checks.values())
            return {
                "candidate_id": candidate_id,
                "status": "migrated" if ok else "failed",
                "sessions_count": len(legacy.get("sessions") or []),
                "advice_registry_size": len((legacy.get("analysis_store") or {}).get("advice_registry") or []),
                "learning_plan_size": len((legacy.get("analysis_store") or {}).get("learning_plan_board") or []),
                "checks": checks,
            }

    def migrate_all_candidates_to_split(self) -> dict[str, Any]:
        with self._lock:
            idx = self._load_index()
            ids = sorted(set(str(v) for v in (idx.get("by_name_email") or {}).values() if str(v).strip()))
            rows = [self.migrate_candidate_to_split(cid) for cid in ids]
            return {
                "total": len(rows),
                "migrated": len([x for x in rows if x.get("status") == "migrated"]),
                "already_split": len([x for x in rows if x.get("status") == "already_split"]),
                "missing": len([x for x in rows if x.get("status") == "missing"]),
                "failed": len([x for x in rows if x.get("status") == "failed"]),
                "items": rows,
            }

    def get_candidate_by_name_email(self, name: str, email: str) -> dict[str, Any] | None:
        key = normalize_name_email_key(name, email)
        with self._lock:
            idx = self._load_index()
            cid = str((idx.get("by_name_email") or {}).get(key, "")).strip()
            if not cid:
                return None
            return self.get_candidate(cid)

    def get_or_create_candidate(self, name: str, email: str) -> dict[str, Any]:
        clean_name = " ".join((name or "").strip().split())
        clean_email = (email or "").strip()
        if not clean_name or not clean_email:
            raise ValueError("candidate name/email required")

        key = normalize_name_email_key(clean_name, clean_email)
        with self._lock:
            idx = self._load_index()
            by = idx.setdefault("by_name_email", {})
            cid = str(by.get(key, "")).strip()
            now = utc_now()
            if cid:
                rec = self.get_candidate(cid) or {}
                if rec:
                    aliases = rec.get("aliases") or []
                    if key not in aliases:
                        aliases.append(key)
                        rec["aliases"] = aliases
                    rec["updated_at"] = now
                    self._save_candidate_record(rec, changed_parts={"meta"})
                    return rec

            cid = _candidate_id_for(clean_name, clean_email)
            rec = {
                "candidate_id": cid,
                "name": clean_name,
                "email": clean_email,
                "email_masked": mask_email(clean_email),
                "aliases": [key],
                "created_at": now,
                "updated_at": now,
                "last_session_at": "",
                "resume_assets": {},
                "candidate_profile_snapshot": {},
                "candidate_library_profile": {},
                "sessions": [],
                "tags": [],
                "notes": "",
                "status": "active",
                "analysis_store": _default_analysis_store(),
            }
            by[key] = cid
            self._save_index(idx)
            self._save_candidate_record(rec)
            return rec

    def link_session(self, candidate_id: str, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self.get_candidate(candidate_id)
            if not rec:
                return None
            sessions = rec.get("sessions") or []
            if session_id not in sessions:
                sessions.append(session_id)
            rec["sessions"] = sessions
            rec["last_session_at"] = utc_now()
            rec["updated_at"] = rec["last_session_at"]
            self._save_candidate_record(rec, changed_parts={"meta"})
            return rec

    def update_candidate_snapshot(
        self,
        candidate_id: str,
        *,
        candidate_profile_snapshot: dict[str, Any] | None = None,
        candidate_library_profile: dict[str, Any] | None = None,
        resume_raw_text: str | None = None,
        resume_pdf_path: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            rec = self.get_candidate(candidate_id)
            if not rec:
                return None
            if isinstance(candidate_profile_snapshot, dict) and candidate_profile_snapshot:
                rec["candidate_profile_snapshot"] = candidate_profile_snapshot
                rec["profile_snapshot_updated_at"] = utc_now()
            if isinstance(candidate_library_profile, dict):
                rec["candidate_library_profile"] = candidate_library_profile
                rec["library_profile_updated_at"] = utc_now()
            assets = rec.get("resume_assets") or {}
            if resume_raw_text:
                assets["resume_raw_text"] = resume_raw_text
            if resume_pdf_path:
                assets["resume_pdf_path"] = resume_pdf_path
            rec["resume_assets"] = assets
            rec["updated_at"] = utc_now()
            self._save_candidate_record(rec, changed_parts={"meta", "profile_snapshot", "profile_library"})
            return rec

    def register_advice_candidates(
        self,
        candidate_id: str,
        advice_candidates: list[dict[str, Any]],
        *,
        session_id: str = "",
        cooldown_days: int = 14,
    ) -> dict[str, list[dict[str, Any]]]:
        """Register advice by topic+action signature; return new/reused split."""
        with self._lock:
            rec = self.get_candidate(candidate_id)
            if not rec:
                return {"new": [], "reused": []}
            rec = self._ensure_candidate_shape(rec)
            analysis = rec["analysis_store"]
            reg = analysis.get("advice_registry") or []
            now = utc_now()
            now_dt = _now_dt()
            out_new: list[dict[str, Any]] = []
            out_reused: list[dict[str, Any]] = []
            for row in advice_candidates or []:
                if not isinstance(row, dict):
                    continue
                topic = str(row.get("topic", "")).strip()
                action = str(row.get("action", "")).strip()
                if not topic or not action:
                    continue
                topic_norm = normalize_topic(topic)
                sign = _action_signature(action)
                existed = None
                for r in reg:
                    if (
                        isinstance(r, dict)
                        and str(r.get("topic_norm", "")) == topic_norm
                        and str(r.get("action_signature", "")) == sign
                    ):
                        existed = r
                        break
                if existed is None:
                    row_out = {
                        "topic": topic,
                        "topic_norm": topic_norm,
                        "action": action,
                        "action_signature": sign,
                        "advice_type": str(row.get("advice_type", "generic")),
                        "first_seen_at": now,
                        "last_seen_at": now,
                        "first_session_id": session_id,
                        "last_session_id": session_id,
                        "count": 1,
                    }
                    reg.append(row_out)
                    out_new.append({"topic": topic, "action": action, "status": "new"})
                    continue
                # cooldown hint: recently reused -> keep as reused_recent
                status = "reused"
                dt = _parse_iso(str(existed.get("last_seen_at", "")))
                if dt is not None:
                    delta = now_dt - dt
                    if delta.days <= cooldown_days:
                        status = "reused_recent"
                existed["last_seen_at"] = now
                existed["last_session_id"] = session_id
                existed["count"] = int(existed.get("count", 0) or 0) + 1
                out_reused.append({"topic": topic, "action": action, "status": status})
            analysis["advice_registry"] = reg
            analysis["last_merge_at"] = now
            rec["analysis_store"] = analysis
            rec["updated_at"] = now
            self._save_candidate_record(rec, changed_parts={"meta", "analysis", "advice_registry"})
            return {"new": out_new, "reused": out_reused}

    def merge_session_delta(
        self,
        candidate_id: str,
        session_delta: dict[str, Any],
        *,
        keep_recent_digests: int = 30,
        keep_recent_reviews: int = 50,
    ) -> dict[str, Any] | None:
        with self._lock:
            rec = self.get_candidate(candidate_id)
            if not rec:
                return None
            rec = self._ensure_candidate_shape(rec)
            analysis = rec["analysis_store"]
            weak = list(analysis.get("weak_points") or [])
            strong = list(analysis.get("strength_points") or [])
            digests = list(analysis.get("session_digests") or [])
            reviews = list(analysis.get("progress_reviews") or [])
            board = list(analysis.get("learning_plan_board") or [])

            sid = str(session_delta.get("session_id", "")).strip()
            created_at = str(session_delta.get("created_at", "")).strip()
            scores_count = int(session_delta.get("scores_count", 0) or 0)
            avg_scores = session_delta.get("avg_scores") or {}
            weak_rows = session_delta.get("weak_points") or []
            strong_rows = session_delta.get("strength_points") or []
            digest = session_delta.get("session_digest") or {}

            def merge_points(target: list[dict[str, Any]], rows: list[dict[str, Any]], key_name: str) -> list[dict[str, Any]]:
                out = list(target)
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    topic = str(row.get("topic", "")).strip()
                    if not topic:
                        continue
                    topic_norm = normalize_topic(topic)
                    found = None
                    for x in out:
                        if isinstance(x, dict) and str(x.get("normalized_topic", "")) == topic_norm:
                            found = x
                            break
                    if found is None:
                        out.append(
                            {
                                "topic": topic,
                                "normalized_topic": topic_norm,
                                "severity": int(row.get("severity", 2) or 2),
                                "count": 1,
                                "first_seen_session_id": sid,
                                "last_seen_session_id": sid,
                                "first_seen_at": created_at or utc_now(),
                                "last_seen_at": created_at or utc_now(),
                                "evidences": [str(row.get("evidence", ""))[:220]],
                                "source": key_name,
                            }
                        )
                        continue
                    found["count"] = int(found.get("count", 0) or 0) + 1
                    found["last_seen_session_id"] = sid
                    found["last_seen_at"] = created_at or utc_now()
                    found["severity"] = max(int(found.get("severity", 2) or 2), int(row.get("severity", 2) or 2))
                    evs = list(found.get("evidences") or [])
                    ev = str(row.get("evidence", "")).strip()
                    if ev:
                        evs.append(ev[:220])
                    found["evidences"] = evs[-8:]
                return out

            weak = merge_points(weak, weak_rows, "weak")
            strong = merge_points(strong, strong_rows, "strong")

            def _norm_set(rows: list[str]) -> set[str]:
                return {normalize_topic(str(x or "")) for x in rows if normalize_topic(str(x or ""))}

            def _board_signature(horizon: str, title: str, action: str) -> str:
                raw = f"{normalize_topic(horizon)}|{normalize_topic(title)}|{normalize_topic(action)}"
                return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

            def _board_add(horizon: str, title: str, action: str) -> None:
                nonlocal board
                now = utc_now()
                sign = _board_signature(horizon, title, action)
                existed = None
                for x in board:
                    if isinstance(x, dict) and str(x.get("signature", "")) == sign:
                        existed = x
                        break
                if existed is None:
                    board.append(
                        {
                            "item_id": sign,
                            "signature": sign,
                            "horizon": horizon,
                            "title": title[:180],
                            "action": action[:280],
                            "status": "todo",
                            "count": 1,
                            "first_session_id": sid,
                            "last_session_id": sid,
                            "first_added_at": now,
                            "last_added_at": now,
                        }
                    )
                else:
                    existed["count"] = int(existed.get("count", 0) or 0) + 1
                    existed["last_session_id"] = sid
                    existed["last_added_at"] = now

            if sid and scores_count > 0:
                prev_digest = digests[-1] if digests else {}
                prev_weak_topics = [
                    str(x)[:120] for x in (prev_digest.get("new_weak_topics") or []) if str(x).strip()
                ]
                cur_weak_topics = [str(x.get("topic", ""))[:120] for x in weak_rows[:24] if isinstance(x, dict)]
                prev_norm = _norm_set(prev_weak_topics)
                cur_norm = _norm_set(cur_weak_topics)
                repeated_norm = prev_norm & cur_norm
                new_norm = cur_norm - prev_norm
                fixed_norm = prev_norm - cur_norm
                repeated_topics = [t for t in cur_weak_topics if normalize_topic(t) in repeated_norm][:10]
                new_topics = [t for t in cur_weak_topics if normalize_topic(t) in new_norm][:10]
                fixed_topics = [t for t in prev_weak_topics if normalize_topic(t) in fixed_norm][:10]
                digest_row = {
                    "session_id": sid,
                    "created_at": created_at,
                    "avg_scores": {
                        "expertise": float(avg_scores.get("expertise", 0) or 0),
                        "clarity": float(avg_scores.get("clarity", 0) or 0),
                        "detailedness": float(avg_scores.get("detailedness", 0) or 0),
                    },
                    "summary": str(digest.get("summary", "") or "")[:500],
                    "new_weak_topics": [str(x.get("topic", ""))[:120] for x in weak_rows[:6] if isinstance(x, dict)],
                    "new_strength_topics": [str(x.get("topic", ""))[:120] for x in strong_rows[:6] if isinstance(x, dict)],
                }
                digests = [d for d in digests if str((d or {}).get("session_id", "")) != sid]
                digests.append(digest_row)
                digests.sort(key=lambda x: str((x or {}).get("created_at", "")))
                digests = digests[-keep_recent_digests:]

                review = {
                    "session_id": sid,
                    "created_at": created_at or utc_now(),
                    "repeated_issues": repeated_topics,
                    "new_issues": new_topics,
                    "fixed_issues": fixed_topics,
                    "counts": {
                        "repeated": len(repeated_topics),
                        "new": len(new_topics),
                        "fixed": len(fixed_topics),
                    },
                    "summary": f"重复 {len(repeated_topics)} / 新增 {len(new_topics)} / 改正 {len(fixed_topics)}",
                }
                reviews = [r for r in reviews if str((r or {}).get("session_id", "")) != sid]
                reviews.append(review)
                reviews.sort(key=lambda x: str((x or {}).get("created_at", "")))
                reviews = reviews[-keep_recent_reviews:]

                # 自动把“重复问题/新增问题”落到学习看板，避免每次手动重建计划
                for topic in repeated_topics[:6]:
                    _board_add(
                        "auto_repeat_fix",
                        topic,
                        "该问题连续出现：请复盘上次答案并重答，补充结构化表达（结论-方法-结果）与量化指标。",
                    )
                for topic in new_topics[:6]:
                    _board_add(
                        "auto_new_gap",
                        topic,
                        "新发现薄弱项：请补基础概念、做1道针对练习，并产出错因与改写答案。",
                    )
                board = board[-200:]

            trend = analysis.get("trend_metrics") or {}
            sessions_count = int(trend.get("sessions_count", 0) or 0)
            prev_e = float(trend.get("avg_expertise", 0) or 0)
            prev_c = float(trend.get("avg_clarity", 0) or 0)
            prev_d = float(trend.get("avg_detailedness", 0) or 0)
            cur_e = float(avg_scores.get("expertise", 0) or 0)
            cur_c = float(avg_scores.get("clarity", 0) or 0)
            cur_d = float(avg_scores.get("detailedness", 0) or 0)
            n = sessions_count + (1 if (sid and scores_count > 0) else 0)
            if sid and scores_count > 0 and n > 0:
                trend["avg_expertise"] = round((prev_e * sessions_count + cur_e) / n, 3)
                trend["avg_clarity"] = round((prev_c * sessions_count + cur_c) / n, 3)
                trend["avg_detailedness"] = round((prev_d * sessions_count + cur_d) / n, 3)
                trend["sessions_count"] = n
                trend["last_session_id"] = sid
                trend["last_updated_at"] = utc_now()

            analysis["weak_points"] = sorted(
                weak,
                key=lambda x: (int((x or {}).get("severity", 0)), int((x or {}).get("count", 0))),
                reverse=True,
            )[:60]
            analysis["strength_points"] = sorted(
                strong,
                key=lambda x: (int((x or {}).get("severity", 0)), int((x or {}).get("count", 0))),
                reverse=True,
            )[:60]
            analysis["session_digests"] = digests
            analysis["progress_reviews"] = reviews
            analysis["learning_plan_board"] = board
            analysis["trend_metrics"] = trend
            analysis["last_merge_at"] = utc_now()
            rec["analysis_store"] = analysis
            rec["updated_at"] = utc_now()
            self._save_candidate_record(rec, changed_parts={"meta", "analysis", "learning_board", "advice_registry"})
            return rec

    def get_analysis_view(self, candidate_id: str) -> dict[str, Any] | None:
        rec = self.get_candidate(candidate_id)
        if not rec:
            return None
        rec = self._ensure_candidate_shape(rec)
        analysis = rec.get("analysis_store") or _default_analysis_store()
        weak = list(analysis.get("weak_points") or [])
        strong = list(analysis.get("strength_points") or [])
        advice = list(analysis.get("advice_registry") or [])
        board = list(analysis.get("learning_plan_board") or [])
        reviews = list(analysis.get("progress_reviews") or [])
        digests = list(analysis.get("session_digests") or [])
        return {
            "candidate_id": rec.get("candidate_id"),
            "trend_metrics": analysis.get("trend_metrics") or {},
            "top_weak_points": weak[:12],
            "top_strength_points": strong[:12],
            "advice_registry_size": len(advice),
            "learning_plan_size": len(board),
            "learning_plan_board": board[-80:],
            "latest_progress_review": reviews[-1] if reviews else {},
            "recent_progress_reviews": reviews[-8:],
            "recent_session_digests": digests[-8:],
            "last_merge_at": analysis.get("last_merge_at", ""),
        }

    def add_learning_plan_items(
        self,
        candidate_id: str,
        coaching: dict[str, Any],
        *,
        session_id: str = "",
        keep_recent: int = 200,
    ) -> dict[str, Any]:
        with self._lock:
            rec = self.get_candidate(candidate_id)
            if not rec:
                return {"added": 0, "reused": 0, "total": 0, "items": []}
            rec = self._ensure_candidate_shape(rec)
            analysis = rec["analysis_store"]
            board = list(analysis.get("learning_plan_board") or [])
            now = utc_now()

            def signature(horizon: str, title: str, action: str) -> str:
                raw = f"{normalize_topic(horizon)}|{normalize_topic(title)}|{normalize_topic(action)}"
                return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

            candidates: list[dict[str, str]] = []
            for row in coaching.get("knowledge_gaps", []) or []:
                if not isinstance(row, dict):
                    continue
                topic = str(row.get("topic", "")).strip()
                reason = str(row.get("reason", "")).strip()
                if topic and reason:
                    candidates.append({"horizon": "gap", "title": topic, "action": reason})
            for row in coaching.get("learning_plan_1w", []) or []:
                if not isinstance(row, dict):
                    continue
                task = str(row.get("task", "")).strip()
                deliverable = str(row.get("deliverable", "")).strip()
                if task:
                    candidates.append({"horizon": "1w", "title": task, "action": deliverable or task})
            for row in coaching.get("learning_plan_2w", []) or []:
                if not isinstance(row, dict):
                    continue
                focus = str(row.get("focus", "")).strip()
                deliverable = str(row.get("deliverable", "")).strip()
                if focus:
                    candidates.append({"horizon": "2w", "title": focus, "action": deliverable or focus})
            for row in coaching.get("mock_interview_tasks", []) or []:
                if not isinstance(row, dict):
                    continue
                goal = str(row.get("goal", "")).strip()
                question = str(row.get("question", "")).strip()
                if goal or question:
                    title = goal or question[:80]
                    candidates.append({"horizon": "mock", "title": title, "action": question or title})

            added = 0
            reused = 0
            for c in candidates:
                sign = signature(c["horizon"], c["title"], c["action"])
                existed = None
                for x in board:
                    if isinstance(x, dict) and str(x.get("signature", "")) == sign:
                        existed = x
                        break
                if existed is None:
                    board.append(
                        {
                            "item_id": sign,
                            "signature": sign,
                            "horizon": c["horizon"],
                            "title": c["title"][:180],
                            "action": c["action"][:280],
                            "status": "todo",
                            "count": 1,
                            "first_session_id": session_id,
                            "last_session_id": session_id,
                            "first_added_at": now,
                            "last_added_at": now,
                        }
                    )
                    added += 1
                else:
                    existed["count"] = int(existed.get("count", 0) or 0) + 1
                    existed["last_session_id"] = session_id
                    existed["last_added_at"] = now
                    reused += 1

            board = board[-keep_recent:]
            analysis["learning_plan_board"] = board
            analysis["last_merge_at"] = now
            rec["analysis_store"] = analysis
            rec["updated_at"] = now
            self._save_candidate_record(rec, changed_parts={"meta", "analysis", "learning_board"})
            return {"added": added, "reused": reused, "total": len(board), "items": board[-80:]}

    def clear_analysis_store(self, candidate_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self.get_candidate(candidate_id)
            if not rec:
                return None
            rec["analysis_store"] = _default_analysis_store()
            rec["updated_at"] = utc_now()
            self._save_candidate_record(rec, changed_parts={"meta", "analysis", "learning_board", "advice_registry"})
            return rec

    def list_candidates(self, q: str = "") -> list[dict[str, Any]]:
        term = (q or "").strip().casefold()
        with self._lock:
            idx = self._load_index()
            ids = sorted(set(str(v) for v in (idx.get("by_name_email") or {}).values() if str(v).strip()))
            out: list[dict[str, Any]] = []
            for cid in ids:
                rec = self.get_candidate(cid)
                if not rec:
                    continue
                if term:
                    hay = " ".join(
                        [
                            str(rec.get("name", "")),
                            str(rec.get("email", "")),
                            str(rec.get("email_masked", "")),
                        ]
                    ).casefold()
                    if term not in hay:
                        continue
                out.append(
                    {
                        "candidate_id": rec.get("candidate_id"),
                        "name": rec.get("name", ""),
                        "email_masked": rec.get("email_masked", ""),
                        "status": rec.get("status", "active"),
                        "sessions_count": len(rec.get("sessions") or []),
                        "last_session_at": rec.get("last_session_at", ""),
                        "updated_at": rec.get("updated_at", ""),
                    }
                )
            out.sort(key=lambda x: str(x.get("last_session_at", "")), reverse=True)
            return out
