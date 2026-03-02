"""파일 기반 수집 데이터 캐시."""

from __future__ import annotations

import hashlib
import json
import os
import time

from config import settings


def _cache_path(key: str) -> str:
    hashed = hashlib.md5(key.encode()).hexdigest()
    os.makedirs(settings.CACHE_DIR, exist_ok=True)
    return os.path.join(settings.CACHE_DIR, f"{hashed}.json")


def get(key: str) -> dict | None:
    """캐시에서 데이터 조회. TTL 초과 시 None."""
    path = _cache_path(key)
    if not os.path.exists(path):
        return None

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # TTL 확인
        cached_at = data.get("_cached_at", 0)
        if time.time() - cached_at > settings.CACHE_TTL_HOURS * 3600:
            os.remove(path)
            return None
        return data.get("payload")
    except (json.JSONDecodeError, OSError):
        return None


def put(key: str, payload: dict) -> None:
    """데이터를 캐시에 저장."""
    path = _cache_path(key)
    os.makedirs(settings.CACHE_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"_cached_at": time.time(), "payload": payload}, f, ensure_ascii=False)


def invalidate(key: str) -> None:
    """캐시 항목 삭제."""
    path = _cache_path(key)
    if os.path.exists(path):
        os.remove(path)
