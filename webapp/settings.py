"""Unified configuration, secrets masking, and translation-rule store for the shopping list app."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from webapp.vendor.json_io import atomic_write_json
from webapp.vendor.win_runtime import get_env_var

CONFIG_FILENAME = "config.json"
LEGACY_WAHA_FILENAME = "waha.json"

DEFAULT_WAHA_BASE_URL = "http://127.0.0.1:3000"
DEFAULT_WAHA_SESSION = "default"
DEFAULT_WAHA_TIMEOUT = 15.0
DEFAULT_POLL_INTERVAL = 5.0
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

DEFAULT_TRANSLATIONS: list[dict[str, str]] = [
    {"source": "en", "target": "he"},
    {"source": "he", "target": "ru"},
    {"source": "ru", "target": "he"},
]

SUPPORTED_LANGUAGES: list[dict[str, str]] = [
    {"code": "en", "short": "Eng", "name": "English"},
    {"code": "he", "short": "He", "name": "Hebrew"},
    {"code": "ru", "short": "Ru", "name": "Russian"},
    {"code": "ar", "short": "Ar", "name": "Arabic"},
    {"code": "fr", "short": "Fr", "name": "French"},
    {"code": "es", "short": "Es", "name": "Spanish"},
    {"code": "de", "short": "De", "name": "German"},
    {"code": "it", "short": "It", "name": "Italian"},
    {"code": "pt", "short": "Pt", "name": "Portuguese"},
    {"code": "uk", "short": "Uk", "name": "Ukrainian"},
    {"code": "pl", "short": "Pl", "name": "Polish"},
    {"code": "nl", "short": "Nl", "name": "Dutch"},
    {"code": "tr", "short": "Tr", "name": "Turkish"},
    {"code": "el", "short": "El", "name": "Greek"},
    {"code": "zh-CN", "short": "Zh", "name": "Chinese (Simplified)"},
    {"code": "zh-TW", "short": "Zh-TW", "name": "Chinese (Traditional)"},
    {"code": "ja", "short": "Ja", "name": "Japanese"},
    {"code": "ko", "short": "Ko", "name": "Korean"},
    {"code": "hi", "short": "Hi", "name": "Hindi"},
    {"code": "th", "short": "Th", "name": "Thai"},
    {"code": "vi", "short": "Vi", "name": "Vietnamese"},
    {"code": "ro", "short": "Ro", "name": "Romanian"},
    {"code": "cs", "short": "Cs", "name": "Czech"},
    {"code": "hu", "short": "Hu", "name": "Hungarian"},
    {"code": "sv", "short": "Sv", "name": "Swedish"},
    {"code": "no", "short": "No", "name": "Norwegian"},
    {"code": "da", "short": "Da", "name": "Danish"},
    {"code": "fi", "short": "Fi", "name": "Finnish"},
    {"code": "ka", "short": "Ka", "name": "Georgian"},
    {"code": "hy", "short": "Hy", "name": "Armenian"},
    {"code": "fa", "short": "Fa", "name": "Persian"},
    {"code": "bg", "short": "Bg", "name": "Bulgarian"},
    {"code": "sr", "short": "Sr", "name": "Serbian"},
    {"code": "hr", "short": "Hr", "name": "Croatian"},
    {"code": "sk", "short": "Sk", "name": "Slovak"},
    {"code": "sl", "short": "Sl", "name": "Slovenian"},
    {"code": "lt", "short": "Lt", "name": "Lithuanian"},
    {"code": "lv", "short": "Lv", "name": "Latvian"},
    {"code": "et", "short": "Et", "name": "Estonian"},
    {"code": "id", "short": "Id", "name": "Indonesian"},
    {"code": "ms", "short": "Ms", "name": "Malay"},
    {"code": "tl", "short": "Tl", "name": "Filipino"},
    {"code": "bn", "short": "Bn", "name": "Bengali"},
    {"code": "ur", "short": "Ur", "name": "Urdu"},
    {"code": "ta", "short": "Ta", "name": "Tamil"},
    {"code": "te", "short": "Te", "name": "Telugu"},
    {"code": "ml", "short": "Ml", "name": "Malayalam"},
    {"code": "kn", "short": "Kn", "name": "Kannada"},
    {"code": "gu", "short": "Gu", "name": "Gujarati"},
    {"code": "mr", "short": "Mr", "name": "Marathi"},
    {"code": "pa", "short": "Pa", "name": "Punjabi"},
    {"code": "sw", "short": "Sw", "name": "Swahili"},
    {"code": "af", "short": "Af", "name": "Afrikaans"},
    {"code": "am", "short": "Am", "name": "Amharic"},
    {"code": "az", "short": "Az", "name": "Azerbaijani"},
    {"code": "be", "short": "Be", "name": "Belarusian"},
    {"code": "bs", "short": "Bs", "name": "Bosnian"},
    {"code": "ca", "short": "Ca", "name": "Catalan"},
    {"code": "eu", "short": "Eu", "name": "Basque"},
    {"code": "gl", "short": "Gl", "name": "Galician"},
    {"code": "is", "short": "Is", "name": "Icelandic"},
    {"code": "ga", "short": "Ga", "name": "Irish"},
    {"code": "kk", "short": "Kk", "name": "Kazakh"},
    {"code": "km", "short": "Km", "name": "Khmer"},
    {"code": "ky", "short": "Ky", "name": "Kyrgyz"},
    {"code": "lo", "short": "Lo", "name": "Lao"},
    {"code": "mk", "short": "Mk", "name": "Macedonian"},
    {"code": "mn", "short": "Mn", "name": "Mongolian"},
    {"code": "my", "short": "My", "name": "Myanmar (Burmese)"},
    {"code": "ne", "short": "Ne", "name": "Nepali"},
    {"code": "ps", "short": "Ps", "name": "Pashto"},
    {"code": "si", "short": "Si", "name": "Sinhala"},
    {"code": "so", "short": "So", "name": "Somali"},
    {"code": "sq", "short": "Sq", "name": "Albanian"},
    {"code": "uz", "short": "Uz", "name": "Uzbek"},
    {"code": "yi", "short": "Yi", "name": "Yiddish"},
]

_LANG_BY_LOWER: dict[str, dict[str, str]] = {
    entry["code"].lower(): entry for entry in SUPPORTED_LANGUAGES
}
_LANG_ALIASES: dict[str, str] = {
    "iw": "he",
    "in": "id",
    "ji": "yi",
    "zh": "zh-CN",
    "zh_cn": "zh-CN",
    "zh_tw": "zh-TW",
    "nb": "no",
    "nn": "no",
}


def normalize_lang_code(code: str) -> str:
    """Normalize a language code or legacy alias to its canonical SUPPORTED_LANGUAGES code."""
    raw = (code or "").strip()
    if not raw:
        return ""
    lower = raw.lower()
    if lower in _LANG_ALIASES:
        return _LANG_ALIASES[lower]
    entry = _LANG_BY_LOWER.get(lower)
    if entry is not None:
        return entry["code"]
    return raw


def get_language_info(code: str) -> dict[str, str] | None:
    """Return metadata dict ``{code, short, name}`` for a supported language code."""
    norm = normalize_lang_code(code)
    if not norm:
        return None
    return _LANG_BY_LOWER.get(norm.lower())


def parse_bool(value: object, default: bool = True) -> bool:
    """Parse common boolean strings/values with a safe fallback."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lower = value.strip().lower()
        if lower in ("0", "false", "no", "off"):
            return False
        if lower in ("1", "true", "yes", "on"):
            return True
    return default


def parse_str_list(value: Any) -> list[str]:
    """Normalize a list or comma-separated string into unique trimmed non-empty strings."""
    raw_items: list[str]
    if isinstance(value, str):
        raw_items = value.split(",")
    elif isinstance(value, (list, tuple)):
        raw_items = [str(item) for item in value]
    else:
        return []

    seen: set[str] = set()
    result: list[str] = []
    for item in raw_items:
        cleaned = item.strip()
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
    return result


def _read_json_dict(path: Path) -> tuple[dict[str, Any], bool]:
    if not path.is_file():
        return ({}, False)
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return (loaded, True)
    except (OSError, json.JSONDecodeError):
        pass
    return ({}, False)


def load_raw_config(data_dir: Path) -> dict[str, Any]:
    """Read `<data_dir>/config.json` if present, otherwise return an empty dict."""
    raw, _exists = _read_json_dict(Path(data_dir) / CONFIG_FILENAME)
    return raw


def load_legacy_waha(data_dir: Path) -> dict[str, Any]:
    """Read legacy `<data_dir>/waha.json` if present, otherwise return an empty dict."""
    raw, _exists = _read_json_dict(Path(data_dir) / LEGACY_WAHA_FILENAME)
    return raw


def _parse_float(value: Any, default: float, *, min_val: float, max_val: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num < min_val:
        return min_val
    if num > max_val:
        return max_val
    return num


def _collect_senders(
    *,
    raw_names: Any = None,
    raw_name: Any = None,
    env_names: str = "",
    env_name: str = "",
    prefer_file: bool,
) -> list[str]:
    file_senders = parse_str_list(raw_names)
    single_file = str(raw_name or "").strip()
    if single_file and single_file.casefold() not in {s.casefold() for s in file_senders}:
        file_senders.append(single_file)

    env_senders = parse_str_list(env_names)
    single_env = env_name.strip()
    if single_env and single_env.casefold() not in {s.casefold() for s in env_senders}:
        env_senders.append(single_env)

    if prefer_file:
        return file_senders if file_senders else env_senders
    return env_senders if env_senders else file_senders


def validate_translation_rules(rules: Any) -> list[dict[str, str]]:
    """Validate and normalize a list of ``{source, target}`` translation rules."""
    if not isinstance(rules, list):
        raise ValueError("Translation rules must be a list.")

    seen_sources: set[str] = set()
    validated: list[dict[str, str]] = []
    for entry in rules:
        if not isinstance(entry, dict):
            raise ValueError("Each translation rule must be an object with source and target.")
        src_raw = str(entry.get("source") or "").strip()
        dst_raw = str(entry.get("target") or "").strip()
        src_info = get_language_info(src_raw)
        dst_info = get_language_info(dst_raw)
        if src_info is None:
            raise ValueError(f"Unsupported source language: {src_raw or '(empty)'}")
        if dst_info is None:
            raise ValueError(f"Unsupported target language: {dst_raw or '(empty)'}")
        src_code = src_info["code"]
        dst_code = dst_info["code"]
        if src_code == dst_code:
            raise ValueError("Source and target languages must be different.")
        if src_code in seen_sources:
            raise ValueError(f"Duplicate source language: {src_info['name']}")
        seen_sources.add(src_code)
        validated.append({"source": src_code, "target": dst_code})
    return validated


def _env_value(name: str) -> str:
    """Return environment variable value, checking Windows registry fallback for Gemini keys."""
    val = os.environ.get(name)
    if val is not None:
        return val
    if name in ("GEMINI_API_KEY", "GEMINI_API_KEY_PAID", "GEMINI_CUSTOM_RULES"):
        return get_env_var(name) or ""
    return ""


def _resolve_secret(
    file_val: str,
    env_name: str,
    *,
    has_config_section: bool,
) -> tuple[str, bool, bool]:
    in_file = bool(file_val)
    env_val = _env_value(env_name).strip()
    in_env = bool(env_val)
    if has_config_section:
        # Once saved in config.json, non-empty file secret wins; empty falls back to env.
        effective = file_val if in_file else env_val
    else:
        # Legacy mode: env var overrides waha.json when explicitly present in os.environ.
        if env_name in os.environ:
            effective = os.environ.get(env_name, "").strip()
        else:
            effective = file_val if in_file else env_val
    return (effective, in_file, in_env)


def load_effective_settings(data_dir: Path) -> dict[str, Any]:
    """Load merged effective settings from config.json, legacy waha.json, env vars, and defaults."""
    resolved = Path(data_dir)
    cfg_raw, has_cfg_file = _read_json_dict(resolved / CONFIG_FILENAME)
    waha_legacy, has_legacy_file = _read_json_dict(resolved / LEGACY_WAHA_FILENAME)

    cfg_waha = cfg_raw.get("waha") if isinstance(cfg_raw.get("waha"), dict) else {}
    has_cfg_waha = has_cfg_file and isinstance(cfg_raw.get("waha"), dict)
    cfg_gemini = cfg_raw.get("gemini") if isinstance(cfg_raw.get("gemini"), dict) else {}
    has_cfg_gemini = has_cfg_file and isinstance(cfg_raw.get("gemini"), dict)

    env_group_name = os.environ.get("WAHA_GROUP_NAME", "").strip()
    env_group_id = os.environ.get("WAHA_GROUP_ID", "").strip()
    env_enabled_raw = os.environ.get("WAHA_ENABLED", "").strip()
    env_listener_raw = os.environ.get("WAHA_LISTENER_ENABLED", "").strip()
    env_base_url = os.environ.get("WAHA_BASE_URL", "").strip()
    env_session = os.environ.get("WAHA_SESSION", "").strip()
    env_sender_names = os.environ.get("WAHA_SENDER_NAMES", "").strip()
    env_sender_name = os.environ.get("WAHA_SENDER_NAME", "").strip()
    env_gemini_model = os.environ.get("GEMINI_MODEL", "").strip()
    env_gemini_rules = _env_value("GEMINI_CUSTOM_RULES").strip()

    has_any_waha_source = has_cfg_waha or has_legacy_file or bool(env_group_name or env_group_id)

    # WAHA fields
    if has_cfg_waha:
        waha_enabled = parse_bool(cfg_waha.get("enabled"), False)
        listener_enabled = parse_bool(cfg_waha.get("listener_enabled"), False)
        base_url = str(cfg_waha.get("base_url") or env_base_url or DEFAULT_WAHA_BASE_URL).strip().rstrip("/")
        session = str(cfg_waha.get("session") or env_session or DEFAULT_WAHA_SESSION).strip()
        group_name = str(cfg_waha.get("group_name") if "group_name" in cfg_waha else env_group_name).strip()
        group_id = str(cfg_waha.get("group_id") if "group_id" in cfg_waha else env_group_id).strip()
        sender_names = parse_str_list(cfg_waha.get("sender_names")) if "sender_names" in cfg_waha else _collect_senders(
            raw_name=cfg_waha.get("sender_name"),
            env_names=env_sender_names,
            env_name=env_sender_name,
            prefer_file=True,
        )
        sender_ids = parse_str_list(cfg_waha.get("sender_ids"))
        timeout = _parse_float(cfg_waha.get("timeout"), DEFAULT_WAHA_TIMEOUT, min_val=1.0, max_val=120.0)
        poll_interval = _parse_float(
            cfg_waha.get("poll_interval_seconds"),
            DEFAULT_POLL_INTERVAL,
            min_val=2.0,
            max_val=300.0,
        )
        raw_api_key = str(cfg_waha.get("api_key") or "").strip()
    else:
        if has_any_waha_source:
            legacy_enabled = parse_bool(waha_legacy.get("enabled"), True)
            legacy_listener = parse_bool(waha_legacy.get("listener_enabled"), True)
            waha_enabled = parse_bool(env_enabled_raw, legacy_enabled) if env_enabled_raw else legacy_enabled
            listener_enabled = (
                parse_bool(env_listener_raw, legacy_listener)
                if "WAHA_LISTENER_ENABLED" in os.environ
                else legacy_listener
            )
        else:
            waha_enabled = False
            listener_enabled = False

        base_url = (
            env_base_url or str(waha_legacy.get("base_url") or DEFAULT_WAHA_BASE_URL)
        ).strip().rstrip("/")
        session = (
            env_session or str(waha_legacy.get("session") or DEFAULT_WAHA_SESSION)
        ).strip()
        group_name = (env_group_name or str(waha_legacy.get("group_name") or "")).strip()
        group_id = (env_group_id or str(waha_legacy.get("group_id") or "")).strip()
        sender_names = _collect_senders(
            raw_names=waha_legacy.get("sender_names"),
            raw_name=waha_legacy.get("sender_name"),
            env_names=env_sender_names,
            env_name=env_sender_name,
            prefer_file=False,
        )
        sender_ids = parse_str_list(waha_legacy.get("sender_ids"))
        timeout = _parse_float(waha_legacy.get("timeout"), DEFAULT_WAHA_TIMEOUT, min_val=1.0, max_val=120.0)
        poll_interval = _parse_float(
            waha_legacy.get("poll_interval_seconds"),
            DEFAULT_POLL_INTERVAL,
            min_val=2.0,
            max_val=300.0,
        )
        raw_api_key = str(waha_legacy.get("api_key") or "").strip()

    waha_api_key, waha_key_in_file, waha_key_in_env = _resolve_secret(
        raw_api_key,
        "WAHA_API_KEY",
        has_config_section=has_cfg_waha,
    )

    # Gemini fields
    if has_cfg_gemini:
        gemini_model = str(cfg_gemini.get("model") or env_gemini_model or DEFAULT_GEMINI_MODEL).strip()
        gemini_custom_rules = (
            str(cfg_gemini.get("custom_rules") or "")
            if "custom_rules" in cfg_gemini
            else env_gemini_rules
        ).strip()
        raw_free_key = str(cfg_gemini.get("free_api_key") or "").strip()
        raw_paid_key = str(cfg_gemini.get("paid_api_key") or "").strip()
    else:
        gemini_model = (
            env_gemini_model or str(waha_legacy.get("gemini_model") or DEFAULT_GEMINI_MODEL)
        ).strip()
        gemini_custom_rules = (
            os.environ.get("GEMINI_CUSTOM_RULES", "").strip()
            if "GEMINI_CUSTOM_RULES" in os.environ
            else (str(waha_legacy.get("gemini_custom_rules") or "").strip() or env_gemini_rules)
        )
        raw_free_key = ""
        raw_paid_key = ""

    free_api_key, free_in_file, free_in_env = _resolve_secret(
        raw_free_key,
        "GEMINI_API_KEY",
        has_config_section=has_cfg_gemini,
    )
    paid_api_key, paid_in_file, paid_in_env = _resolve_secret(
        raw_paid_key,
        "GEMINI_API_KEY_PAID",
        has_config_section=has_cfg_gemini,
    )

    # Translation rules
    translations = [dict(r) for r in DEFAULT_TRANSLATIONS]
    if has_cfg_file and isinstance(cfg_raw.get("translations"), list):
        try:
            translations = validate_translation_rules(cfg_raw["translations"])
        except ValueError:
            translations = [dict(r) for r in DEFAULT_TRANSLATIONS]

    return {
        "has_config_file": has_cfg_file,
        "has_legacy_waha": has_legacy_file,
        "has_any_waha_source": has_any_waha_source,
        "waha": {
            "enabled": waha_enabled,
            "listener_enabled": listener_enabled,
            "base_url": base_url,
            "session": session,
            "group_name": group_name,
            "group_id": group_id,
            "sender_names": sender_names,
            "sender_ids": sender_ids,
            "timeout": timeout,
            "poll_interval_seconds": poll_interval,
            "api_key": waha_api_key,
            "api_key_in_file": waha_key_in_file,
            "api_key_in_env": waha_key_in_env,
        },
        "gemini": {
            "model": gemini_model,
            "custom_rules": gemini_custom_rules,
            "free_api_key": free_api_key,
            "free_api_key_in_file": free_in_file,
            "free_api_key_in_env": free_in_env,
            "paid_api_key": paid_api_key,
            "paid_api_key_in_file": paid_in_file,
            "paid_api_key_in_env": paid_in_env,
        },
        "translations": translations,
    }


def get_translation_rules(data_dir: Path) -> list[dict[str, str]]:
    """Return validated active translation rules (falling back to defaults)."""
    return load_effective_settings(data_dir)["translations"]


def get_public_settings(
    data_dir: Path,
    *,
    access_token_active: bool = False,
) -> dict[str, Any]:
    """Return a JSON-safe settings payload with all API secrets masked."""
    eff = load_effective_settings(data_dir)
    w = eff["waha"]
    g = eff["gemini"]
    resolved = Path(data_dir)
    return {
        "config": {
            "waha": {
                "enabled": w["enabled"],
                "listener_enabled": w["listener_enabled"],
                "base_url": w["base_url"],
                "session": w["session"],
                "group_name": w["group_name"],
                "group_id": w["group_id"],
                "sender_names": list(w["sender_names"]),
                "sender_ids": list(w["sender_ids"]),
                "timeout": w["timeout"],
                "poll_interval_seconds": w["poll_interval_seconds"],
                "api_key_status": {
                    "configured_in_file": w["api_key_in_file"],
                    "configured_in_env": w["api_key_in_env"],
                },
            },
            "gemini": {
                "model": g["model"],
                "custom_rules": g["custom_rules"],
                "free_api_key_status": {
                    "configured_in_file": g["free_api_key_in_file"],
                    "configured_in_env": g["free_api_key_in_env"],
                },
                "paid_api_key_status": {
                    "configured_in_file": g["paid_api_key_in_file"],
                    "configured_in_env": g["paid_api_key_in_env"],
                },
            },
        },
        "translations": eff["translations"],
        "languages": SUPPORTED_LANGUAGES,
        "runtime": {
            "config_path": str(resolved / CONFIG_FILENAME),
            "data_dir": str(resolved),
            "access_token_active": access_token_active,
        },
    }


def _seed_config_doc(data_dir: Path) -> dict[str, Any]:
    """Load existing config.json or seed a full document from effective legacy/env settings."""
    resolved = Path(data_dir)
    raw, exists = _read_json_dict(resolved / CONFIG_FILENAME)
    eff = load_effective_settings(resolved)

    doc: dict[str, Any] = dict(raw) if exists else {}
    if not isinstance(doc.get("waha"), dict):
        w = eff["waha"]
        doc["waha"] = {
            "enabled": w["enabled"],
            "listener_enabled": w["listener_enabled"],
            "base_url": w["base_url"],
            "session": w["session"],
            "group_name": w["group_name"],
            "group_id": w["group_id"],
            "sender_names": list(w["sender_names"]),
            "sender_ids": list(w["sender_ids"]),
            "timeout": w["timeout"],
            "poll_interval_seconds": w["poll_interval_seconds"],
            "api_key": str(load_legacy_waha(resolved).get("api_key") or "").strip() if not exists else "",
        }
    if not isinstance(doc.get("gemini"), dict):
        g = eff["gemini"]
        doc["gemini"] = {
            "model": g["model"],
            "custom_rules": g["custom_rules"],
            "free_api_key": "",
            "paid_api_key": "",
        }
    if not isinstance(doc.get("translations"), list):
        doc["translations"] = [dict(r) for r in eff["translations"]]
    return doc


def save_config_section(data_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and atomically save the ``waha`` and ``gemini`` sections of config.json."""
    resolved = Path(data_dir)
    doc = _seed_config_doc(resolved)
    cur_waha = dict(doc["waha"])
    cur_gemini = dict(doc["gemini"])

    in_waha = payload.get("waha")
    if isinstance(in_waha, dict):
        if "enabled" in in_waha:
            cur_waha["enabled"] = bool(in_waha["enabled"])
        if "listener_enabled" in in_waha:
            cur_waha["listener_enabled"] = bool(in_waha["listener_enabled"])
        if "base_url" in in_waha:
            base_url = str(in_waha["base_url"] or "").strip().rstrip("/")
            if not base_url:
                raise ValueError("WAHA base URL cannot be empty.")
            if not base_url.startswith(("http://", "https://")):
                raise ValueError("WAHA base URL must start with http:// or https://.")
            cur_waha["base_url"] = base_url
        if "session" in in_waha:
            session = str(in_waha["session"] or "").strip()
            if not session:
                raise ValueError("WAHA session name cannot be empty.")
            cur_waha["session"] = session
        if "group_name" in in_waha:
            cur_waha["group_name"] = str(in_waha["group_name"] or "").strip()
        if "group_id" in in_waha:
            cur_waha["group_id"] = str(in_waha["group_id"] or "").strip()
        if "sender_names" in in_waha:
            cur_waha["sender_names"] = parse_str_list(in_waha["sender_names"])
        if "sender_ids" in in_waha:
            cur_waha["sender_ids"] = parse_str_list(in_waha["sender_ids"])
        if "timeout" in in_waha:
            try:
                t_val = float(in_waha["timeout"])
            except (TypeError, ValueError) as exc:
                raise ValueError("WAHA timeout must be a number.") from exc
            if t_val < 1.0 or t_val > 120.0:
                raise ValueError("WAHA timeout must be between 1 and 120 seconds.")
            cur_waha["timeout"] = t_val
        if "poll_interval_seconds" in in_waha:
            try:
                p_val = float(in_waha["poll_interval_seconds"])
            except (TypeError, ValueError) as exc:
                raise ValueError("Poll interval must be a number.") from exc
            if p_val < 2.0 or p_val > 300.0:
                raise ValueError("Poll interval must be between 2 and 300 seconds.")
            cur_waha["poll_interval_seconds"] = p_val

        if in_waha.get("clear_api_key"):
            cur_waha["api_key"] = ""
        elif in_waha.get("api_key") is not None:
            new_key = str(in_waha["api_key"]).strip()
            if new_key:
                cur_waha["api_key"] = new_key

    in_gemini = payload.get("gemini")
    if isinstance(in_gemini, dict):
        if "model" in in_gemini:
            model = str(in_gemini["model"] or "").strip()
            if not model:
                raise ValueError("Gemini model cannot be empty.")
            cur_gemini["model"] = model
        if "custom_rules" in in_gemini:
            cur_gemini["custom_rules"] = str(in_gemini["custom_rules"] or "").strip()

        if in_gemini.get("clear_free_api_key"):
            cur_gemini["free_api_key"] = ""
        elif in_gemini.get("free_api_key") is not None:
            new_free = str(in_gemini["free_api_key"]).strip()
            if new_free:
                cur_gemini["free_api_key"] = new_free

        if in_gemini.get("clear_paid_api_key"):
            cur_gemini["paid_api_key"] = ""
        elif in_gemini.get("paid_api_key") is not None:
            new_paid = str(in_gemini["paid_api_key"]).strip()
            if new_paid:
                cur_gemini["paid_api_key"] = new_paid

    doc["waha"] = cur_waha
    doc["gemini"] = cur_gemini
    atomic_write_json(
        resolved / CONFIG_FILENAME,
        doc,
        indent=2,
        ensure_ascii=False,
        trailing_newline=True,
    )
    return doc


def save_translation_rules(data_dir: Path, rules: list[dict[str, str]]) -> list[dict[str, str]]:
    """Validate and atomically save translation rules inside `<data_dir>/config.json`."""
    validated = validate_translation_rules(rules)
    resolved = Path(data_dir)
    doc = _seed_config_doc(resolved)
    doc["translations"] = validated
    atomic_write_json(
        resolved / CONFIG_FILENAME,
        doc,
        indent=2,
        ensure_ascii=False,
        trailing_newline=True,
    )
    return validated
