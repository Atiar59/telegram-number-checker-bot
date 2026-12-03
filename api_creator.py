"""
api_creator.py — Custom API Link & Token Generator + Render Hosting Sync for Python Bot
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, List, Optional, Tuple
import aiohttp

import config  # noqa: F401 - ensures .env is loaded
import database as db
import vexora

RENDER_API_BASE_URL = os.getenv("RENDER_API_BASE_URL", "https://telegram-number-checker-api.onrender.com").strip()
TOKEN_SIGNING_SECRET = os.getenv("TOKEN_SIGNING_SECRET", "").strip()
ADMIN_API_SECRET = os.getenv("ADMIN_API_SECRET", "").strip()
SETTINGS_KEY_CREATED_TOKENS = "custom_created_api_tokens"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def generate_signed_api_token(
    name: str = "External Bot",
    rate_limit: int = 600,
    max_batch: int = 500,
) -> Dict[str, Any]:
    client_id = f"bot_{secrets.token_hex(4)}"
    clean_name = str(name or "External Bot").strip()[:40] or "External Bot"
    payload = {
        "cid": client_id,
        "n": clean_name,
        "rpm": rate_limit,
        "max": max_batch,
        "iat": int(time.time()),
    }
    json_str = json.dumps(payload, separators=(",", ":"))
    payload_b64 = _b64url_encode(json_str.encode("utf-8"))
    sig = hmac.new(
        TOKEN_SIGNING_SECRET.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()[:24]
    return {
        "client_id": client_id,
        "name": clean_name,
        "api_key": f"tg_live_{payload_b64}.{sig}",
        "rate_limit": rate_limit,
        "max_batch": max_batch,
    }


import asyncio


async def _persist_tokens_to_render_env(lst: List[Dict[str, Any]]) -> None:
    api_key = os.getenv("RENDER_API_KEY", "").strip()
    svc_id = os.getenv("RENDER_SERVICE_ID", "").strip()
    if not api_key or not svc_id:
        return
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            await session.put(
                f"https://api.render.com/v1/services/{svc_id}/env-vars/CREATED_TOKENS_SEED_JSON",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json={"value": json.dumps(lst)},
            )
    except Exception:
        pass


def get_created_api_tokens() -> List[Dict[str, Any]]:
    raw = db.get_setting(SETTINGS_KEY_CREATED_TOKENS, "")
    if not raw or raw == "[]":
        seed_raw = os.getenv("CREATED_TOKENS_SEED_JSON", "").strip()
        if seed_raw:
            try:
                parsed_seed = json.loads(seed_raw)
                if isinstance(parsed_seed, list) and parsed_seed:
                    db.set_setting(SETTINGS_KEY_CREATED_TOKENS, json.dumps(parsed_seed))
                    return parsed_seed
            except Exception:
                pass
    try:
        parsed = json.loads(raw or "[]")
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def save_created_api_tokens(lst: List[Dict[str, Any]]) -> None:
    db.set_setting(SETTINGS_KEY_CREATED_TOKENS, json.dumps(lst))
    try:
        loop = asyncio.get_running_loop()
        if os.getenv("RENDER_API_KEY", "").strip() and os.getenv("RENDER_SERVICE_ID", "").strip():
            loop.create_task(_persist_tokens_to_render_env(list(lst)))
    except RuntimeError:
        pass


async def sync_vexora_accounts_to_render() -> Dict[str, Any]:
    try:
        accounts = vexora.get_vexora_accounts()
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{RENDER_API_BASE_URL}/api/v1/admin/vexora",
                headers={
                    "Content-Type": "application/json",
                    "X-Admin-Secret": ADMIN_API_SECRET,
                },
                json={"accounts": accounts},
            ) as resp:
                data = await resp.json(content_type=None)
                return {
                    "ok": resp.status == 200 and bool(data and data.get("ok")),
                    "syncedCount": (data or {}).get("synced_count", len(accounts)),
                    "error": (data or {}).get("detail") or (f"HTTP {resp.status}" if resp.status != 200 else ""),
                }
    except Exception as e:
        return {"ok": False, "syncedCount": 0, "error": str(e)}


async def create_and_save_api_token(name: str = "External Bot") -> Dict[str, Any]:
    gen = generate_signed_api_token(name, 600, 500)
    entry = {
        "client_id": gen["client_id"],
        "name": gen["name"],
        "api_key": gen["api_key"],
        "endpoint_single": f"{RENDER_API_BASE_URL}/api/v1/check",
        "endpoint_bulk": f"{RENDER_API_BASE_URL}/api/v1/check/bulk",
        "rate_limit": gen["rate_limit"],
        "max_batch": gen["max_batch"],
        "created_at": int(time.time() * 1000),
        "active": True,
    }
    lst = get_created_api_tokens()
    lst.insert(0, entry)
    save_created_api_tokens(lst)
    try:
        await sync_vexora_accounts_to_render()
    except Exception:
        pass
    return entry


async def revoke_and_delete_api_token(idx: int) -> Optional[Dict[str, Any]]:
    lst = get_created_api_tokens()
    if idx < 0 or idx >= len(lst):
        return None
    removed = lst.pop(idx)
    save_created_api_tokens(lst)
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            await session.post(
                f"{RENDER_API_BASE_URL}/api/v1/admin/keys/revoke",
                headers={
                    "Content-Type": "application/json",
                    "X-Admin-Secret": ADMIN_API_SECRET,
                },
                json={"client_id": removed["client_id"]},
            )
    except Exception:
        pass
    return removed


async def test_created_token_live(api_key: str) -> Tuple[bool, str]:
    try:
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{RENDER_API_BASE_URL}/api/v1/check",
                headers={
                    "Content-Type": "application/json",
                    "X-API-Key": api_key,
                },
                json={"phone": "+8801712345678"},
            ) as resp:
                data = await resp.json(content_type=None)
                if resp.status == 200 and data and data.get("results"):
                    r = data["results"][0]
                    return True, (
                        "✅ **Token Live Test Passed!**\n"
                        f"• Endpoint: `{RENDER_API_BASE_URL}/api/v1/check`\n"
                        f"• Test Phone: `{r['phone']}` ➔ `{r['status']}` (`{r['method']}`)"
                    )
                return False, f"❌ HTTP {resp.status}: {(data or {}).get('detail', 'Render may still be waking up.')}"
    except Exception as e:
        return False, f"❌ Error: {e}"
