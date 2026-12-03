"""
vexora.py — Vexora World Shop (https://vexoraworldshop.com/) Integration
Multi-account Web Login + Pending Device Approval + /api/tgcheck Pool Rotation
"""

import asyncio
import datetime
import json
import os
import re
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
import aiohttp

import database as db

VEXORA_BASE_URL = "https://vexoraworldshop.com"
SETTINGS_KEY_VEXORA_ACCOUNTS = "vexora_accounts"
SETTINGS_KEY_VEXORA_SEEDED = "vexora_seeded_v1"

VEXORA_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_BD_TZ = datetime.timezone(datetime.timedelta(hours=6))
_admin_notifier: Optional[Callable[[str], Awaitable[None]]] = None
_last_persisted_sig: Optional[str] = None
_startup_seed_merged: bool = False


def set_admin_notifier(fn: Optional[Callable[[str], Awaitable[None]]]) -> None:
    """Registers an async callback used to notify admins of session logouts & re-logins."""
    global _admin_notifier
    _admin_notifier = fn


def _format_bd_time(ms_ts: Optional[int] = None) -> str:
    sec = (ms_ts / 1000.0) if ms_ts else time.time()
    dt = datetime.datetime.fromtimestamp(sec, tz=_BD_TZ)
    return dt.strftime("%Y-%m-%d %I:%M:%S %p (BD)")


async def _notify_admins(text: str) -> None:
    if _admin_notifier is None:
        return
    try:
        await _admin_notifier(text)
    except Exception:
        pass


def _accounts_persist_signature(accounts: List[Dict[str, Any]]) -> str:
    slim = [
        (
            a.get("identifier", ""),
            a.get("password", ""),
            a.get("vexora_dev", ""),
            a.get("vexora_session", ""),
            a.get("status", ""),
        )
        for a in accounts
    ]
    return json.dumps(slim, sort_keys=False)


async def persist_vexora_to_render_env(
    accounts: List[Dict[str, Any]],
    force: bool = False,
    allow_shrink: bool = False,
) -> bool:
    """Saves Vexora accounts JSON into Render VEXORA_SEED_JSON env var (no redeploy triggered)."""
    global _last_persisted_sig
    api_key = os.getenv("RENDER_API_KEY", "").strip()
    svc_id = os.getenv("RENDER_SERVICE_ID", "").strip()
    if not api_key or not svc_id:
        return False

    if not allow_shrink:
        seed_now = _load_initial_vexora_seed()
        if seed_now and len(accounts) < len(seed_now):
            return False

    sig = _accounts_persist_signature(accounts)
    if not force and sig == _last_persisted_sig:
        return True

    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.put(
                f"https://api.render.com/v1/services/{svc_id}/env-vars/VEXORA_SEED_JSON",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json={"value": json.dumps(accounts)},
            ) as resp:
                if resp.status in (200, 201):
                    _last_persisted_sig = sig
                    return True
    except Exception:
        pass
    return False


def _load_initial_vexora_seed() -> List[Dict[str, Any]]:
    raw = os.getenv("VEXORA_SEED_JSON", "").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _extract_cookies_from_headers(resp: aiohttp.ClientResponse) -> Dict[str, str]:
    cookies: Dict[str, str] = {}
    for raw_val in resp.headers.getall("Set-Cookie", []):
        first_part = raw_val.split(";")[0].strip()
        if "=" in first_part:
            name, val = first_part.split("=", 1)
            name = name.strip()
            val = val.strip()
            if name and val:
                cookies[name] = val
    for name, morsel in resp.cookies.items():
        if morsel.value:
            cookies[name] = morsel.value
    return cookies


def _build_cookie_header(account: Optional[Dict[str, Any]]) -> str:
    if not account:
        return ""
    parts = []
    if account.get("vexora_dev"):
        parts.append(f"vexora_dev={account['vexora_dev']}")
    if account.get("vexora_session"):
        parts.append(f"vexora_session={account['vexora_session']}")
    return "; ".join(parts)


def _vexora_headers(account: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    headers = {
        "User-Agent": VEXORA_USER_AGENT,
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Origin": VEXORA_BASE_URL,
        "Referer": f"{VEXORA_BASE_URL}/",
    }
    ck = _build_cookie_header(account)
    if ck:
        headers["Cookie"] = ck
    return headers


def get_vexora_accounts() -> List[Dict[str, Any]]:
    global _startup_seed_merged
    raw = db.get_setting(SETTINGS_KEY_VEXORA_ACCOUNTS, "")
    parsed: List[Dict[str, Any]] = []
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, list):
                parsed = loaded
        except Exception:
            parsed = []

    if not _startup_seed_merged:
        _startup_seed_merged = True
        seed_accounts = _load_initial_vexora_seed()
        if seed_accounts:
            existing_ids = {str(a.get("identifier", "")).strip() for a in parsed}
            added_any = False
            for sa in seed_accounts:
                sid = str(sa.get("identifier", "")).strip()
                if sid and sid not in existing_ids:
                    parsed.append(dict(sa))
                    existing_ids.add(sid)
                    added_any = True
            if added_any or not parsed:
                db.set_setting(SETTINGS_KEY_VEXORA_SEEDED, "1")
                db.set_setting(SETTINGS_KEY_VEXORA_ACCOUNTS, json.dumps(parsed))

    return parsed


def save_vexora_accounts(accounts: List[Dict[str, Any]], allow_shrink: bool = False) -> None:
    db.set_setting(SETTINGS_KEY_VEXORA_SEEDED, "1")
    db.set_setting(SETTINGS_KEY_VEXORA_ACCOUNTS, json.dumps(accounts))
    try:
        loop = asyncio.get_running_loop()
        if os.getenv("RENDER_API_KEY", "").strip() and os.getenv("RENDER_SERVICE_ID", "").strip():
            loop.create_task(persist_vexora_to_render_env([dict(a) for a in accounts], allow_shrink=allow_shrink))
    except RuntimeError:
        pass


def remove_vexora_account(identifier: str) -> bool:
    target = str(identifier or "").strip()
    accounts = get_vexora_accounts()
    filtered = [a for a in accounts if str(a.get("identifier", "")).strip() != target]
    save_vexora_accounts(filtered, allow_shrink=True)
    return len(filtered) < len(accounts)


def clear_all_vexora_accounts() -> None:
    save_vexora_accounts([], allow_shrink=True)


async def fetch_vexora_account_status(account: Dict[str, Any]) -> Dict[str, Any]:
    timeout = aiohttp.ClientTimeout(total=15)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(
                f"{VEXORA_BASE_URL}/api/tgcheck",
                headers=_vexora_headers(account),
            ) as resp:
                if resp.status in (401, 403):
                    return {"ok": False, "unauthorized": True, "error": "Session expired (401)"}
                if resp.status != 200:
                    return {"ok": False, "error": f"HTTP {resp.status}"}
                data = await resp.json(content_type=None)
                if not data or not data.get("ok") or not data.get("status"):
                    return {"ok": False, "error": (data or {}).get("error", "Invalid /api/tgcheck response")}
                st = data["status"]
                first_name = account.get("first_name", "")
                if not first_name:
                    try:
                        async with session.get(
                            f"{VEXORA_BASE_URL}/api/bootstrap",
                            headers=_vexora_headers(account),
                        ) as b_resp:
                            if b_resp.status == 200:
                                b_data = await b_resp.json(content_type=None)
                                if b_data and b_data.get("first_name"):
                                    first_name = b_data["first_name"]
                    except Exception:
                        pass
                available = 999999 if st.get("admin") else int(st.get("available") or 0)
                return {
                    "ok": True,
                    "available": available,
                    "daily_cap": int(st.get("daily_cap") or 0),
                    "used_today": int(st.get("used_today") or 0),
                    "daily_left": int(st.get("daily_left") or 0),
                    "quota_left": int(st.get("quota_left") or 0),
                    "blocked": bool(st.get("blocked")),
                    "enabled": st.get("enabled", True) is not False,
                    "first_name": first_name,
                }
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def login_vexora_account(
    identifier: str,
    password: str,
    existing_dev_cookie: str = "",
) -> Dict[str, Any]:
    id_clean = str(identifier or "").strip()
    pw_clean = str(password or "").strip()
    if not id_clean or not pw_clean:
        return {"ok": False, "status": "error", "error": "ID or password missing."}

    timeout = aiohttp.ClientTimeout(total=15)
    try:
        temp_acc = {"vexora_dev": existing_dev_cookie} if existing_dev_cookie else None
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{VEXORA_BASE_URL}/auth/web/login",
                headers=_vexora_headers(temp_acc),
                json={"identifier": id_clean, "password": pw_clean, "website": ""},
            ) as resp:
                new_cookies = _extract_cookies_from_headers(resp)
                vexora_dev = new_cookies.get("vexora_dev") or existing_dev_cookie or ""
                vexora_session = new_cookies.get("vexora_session") or ""
                data = await resp.json(content_type=None)

                if resp.status >= 400 or (isinstance(data, dict) and data.get("ok") is False):
                    return {
                        "ok": False,
                        "status": "error",
                        "identifier": id_clean,
                        "password": pw_clean,
                        "vexora_dev": vexora_dev,
                        "error": (data or {}).get("error") or f"Login failed (HTTP {resp.status})",
                    }

                if isinstance(data, dict) and data.get("pending"):
                    return {
                        "ok": True,
                        "status": "pending",
                        "identifier": id_clean,
                        "password": pw_clean,
                        "vexora_dev": vexora_dev,
                        "vexora_session": "",
                        "message": data.get("message")
                        or "Approve this login in Vexora Mini App: More > Website login.",
                    }

                logged_acc = {
                    "identifier": id_clean,
                    "password": pw_clean,
                    "vexora_dev": vexora_dev,
                    "vexora_session": vexora_session,
                }
                st_res = await fetch_vexora_account_status(logged_acc)
                if not st_res.get("ok"):
                    return {
                        "ok": False,
                        "status": "pending" if st_res.get("unauthorized") else "error",
                        "identifier": id_clean,
                        "password": pw_clean,
                        "vexora_dev": vexora_dev,
                        "vexora_session": vexora_session,
                        "error": st_res.get("error", "Status error"),
                    }

                active_state = (
                    "active"
                    if (not st_res.get("blocked") and st_res.get("enabled") and st_res.get("available", 0) > 0)
                    else "exhausted"
                )
                return {
                    "ok": True,
                    "status": active_state,
                    "identifier": id_clean,
                    "password": pw_clean,
                    "vexora_dev": vexora_dev,
                    "vexora_session": vexora_session,
                    "available": st_res.get("available", 0),
                    "daily_cap": st_res.get("daily_cap", 1000),
                    "used_today": st_res.get("used_today", 0),
                    "quota_left": st_res.get("quota_left", 0),
                    "first_name": st_res.get("first_name") or id_clean,
                    "last_error": "Blocked by Vexora" if st_res.get("blocked") else "",
                    "added_at": int(time.time() * 1000),
                    "last_checked": int(time.time() * 1000),
                }
    except Exception as e:
        return {
            "ok": False,
            "status": "error",
            "identifier": id_clean,
            "password": pw_clean,
            "error": str(e),
        }


async def check_pending_approval(account: Dict[str, Any]) -> Dict[str, Any]:
    if not account.get("vexora_dev"):
        res = await login_vexora_account(account["identifier"], account["password"], "")
        merged = dict(account)
        merged.update(res)
        return merged

    timeout = aiohttp.ClientTimeout(total=15)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{VEXORA_BASE_URL}/auth/web/login-status",
                headers=_vexora_headers({"vexora_dev": account["vexora_dev"]}),
                json={},
            ) as resp:
                new_cookies = _extract_cookies_from_headers(resp)
                data = await resp.json(content_type=None)
                if isinstance(data, dict) and data.get("status") == "approved":
                    updated = dict(account)
                    updated["vexora_dev"] = new_cookies.get("vexora_dev") or account["vexora_dev"]
                    updated["vexora_session"] = new_cookies.get("vexora_session") or account.get("vexora_session", "")
                    st_res = await fetch_vexora_account_status(updated)
                    if st_res.get("ok"):
                        now_ms = int(time.time() * 1000)
                        updated.update({
                            "status": "active"
                            if (not st_res.get("blocked") and st_res.get("enabled") and st_res.get("available", 0) > 0)
                            else "exhausted",
                            "available": st_res.get("available", 0),
                            "daily_cap": st_res.get("daily_cap", 1000),
                            "used_today": st_res.get("used_today", 0),
                            "quota_left": st_res.get("quota_left", 0),
                            "first_name": st_res.get("first_name") or account.get("first_name") or account["identifier"],
                            "last_error": "",
                            "last_relogin_at": now_ms,
                            "last_checked": now_ms,
                        })
                        await _notify_admins(
                            "✅ **Vexora ডিভাইস Approval সম্পন্ন ও লগ-ইন সফল!**\n"
                            "━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"🆔 **অ্যাকাউন্ট:** `{updated['identifier']}` ({updated['first_name']})\n"
                            f"🕒 **সময়:** `{_format_bd_time(now_ms)}`\n"
                            f"🎟️ **বাকি চেক:** `{updated['available']}` / `{updated['daily_cap']}`"
                        )
                        return updated
                    re_login = await login_vexora_account(
                        account["identifier"], account["password"], updated["vexora_dev"]
                    )
                    if re_login.get("ok") and re_login.get("status") != "pending":
                        now_ms = int(time.time() * 1000)
                        merged = dict(account)
                        merged.update(re_login)
                        merged["last_relogin_at"] = now_ms
                        await _notify_admins(
                            "✅ **Vexora ডিভাইস Approval সম্পন্ন ও লগ-ইন সফল!**\n"
                            "━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"🆔 **অ্যাকাউন্ট:** `{merged['identifier']}`\n"
                            f"🕒 **সময়:** `{_format_bd_time(now_ms)}`\n"
                            f"🎟️ **বাকি চেক:** `{merged.get('available', 0)}` / `{merged.get('daily_cap', 1000)}`"
                        )
                        return merged
                elif isinstance(data, dict) and data.get("status") in ("denied", "expired"):
                    now_ms = int(time.time() * 1000)
                    updated = dict(account)
                    updated["status"] = "error"
                    updated["last_error"] = (
                        "Login denied in Vexora app"
                        if data.get("status") == "denied"
                        else "Approval request expired"
                    )
                    updated["last_checked"] = now_ms
                    if account.get("status") != "error":
                        await _notify_admins(
                            "❌ **Vexora Approval বাতিল/মেয়াদোত্তীর্ণ!**\n"
                            "━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"🆔 **অ্যাকাউন্ট:** `{updated['identifier']}`\n"
                            f"🕒 **সময়:** `{_format_bd_time(now_ms)}`\n"
                            f"⚠️ **কারণ:** `{updated['last_error']}`"
                        )
                    return updated
    except Exception as e:
        updated = dict(account)
        updated["last_error"] = str(e)
        return updated

    updated = dict(account)
    updated["status"] = "pending"
    updated["last_checked"] = int(time.time() * 1000)
    return updated


async def refresh_single_vexora_account(account: Dict[str, Any]) -> Dict[str, Any]:
    if account.get("status") == "pending":
        return await check_pending_approval(account)

    logout_reason = "Session missing"
    if account.get("vexora_session"):
        st_res = await fetch_vexora_account_status(account)
        if st_res.get("ok"):
            updated = dict(account)
            updated.update({
                "status": "active"
                if (not st_res.get("blocked") and st_res.get("enabled") and st_res.get("available", 0) > 0)
                else "exhausted",
                "available": st_res.get("available", 0),
                "daily_cap": st_res.get("daily_cap", 1000),
                "used_today": st_res.get("used_today", 0),
                "quota_left": st_res.get("quota_left", 0),
                "first_name": st_res.get("first_name") or account.get("first_name") or account["identifier"],
                "last_error": "Account blocked" if st_res.get("blocked") else "",
                "last_checked": int(time.time() * 1000),
            })
            return updated
        if not st_res.get("unauthorized"):
            updated = dict(account)
            updated["last_error"] = st_res.get("error", "Check failed")
            updated["last_checked"] = int(time.time() * 1000)
            return updated
        logout_reason = st_res.get("error", "Session expired (401)")

    now_ms = int(time.time() * 1000)
    acc_name = account.get("first_name") or account.get("identifier")
    if account.get("status") not in ("error", "pending"):
        await _notify_admins(
            "⚠️ **Vexora সেশন লগ আউট হয়েছে!**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 **অ্যাকাউন্ট:** `{account['identifier']}` ({acc_name})\n"
            f"🕒 **শনাক্তের সময়:** `{_format_bd_time(now_ms)}`\n"
            f"📄 **কারণ:** `{logout_reason}`\n"
            "🔄 **অ্যাকশন:** বট স্বয়ংক্রিয়ভাবে রি-লগইন করার চেষ্টা করছে..."
        )

    re_login = await login_vexora_account(
        account["identifier"], account["password"], account.get("vexora_dev", "")
    )
    updated = dict(account)
    updated["last_logout_at"] = account.get("last_logout_at") or now_ms
    updated["last_login_attempt_at"] = now_ms
    if re_login.get("ok"):
        updated.update(re_login)
        if re_login.get("status") == "pending":
            await _notify_admins(
                "⏳ **Vexora রি-লগইন অ্যাপ্রুভাল প্রয়োজন!**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆔 **অ্যাকাউন্ট:** `{account['identifier']}`\n"
                f"🕒 **চেষ্টার সময়:** `{_format_bd_time(now_ms)}`\n"
                "👉 Vexora অ্যাপে `More > Website login`-এ গিয়ে Approve করে বটে `🔄 Refresh / Approve` চাপুন।"
            )
        else:
            updated["last_relogin_at"] = int(time.time() * 1000)
            await _notify_admins(
                "✅ **Vexora অটো রি-লগইন সফল!**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆔 **অ্যাকাউন্ট:** `{account['identifier']}` ({updated.get('first_name') or acc_name})\n"
                f"🕒 **সময়:** `{_format_bd_time(updated['last_relogin_at'])}`\n"
                f"🎟️ **বাকি চেক:** `{updated.get('available', 0)}` / `{updated.get('daily_cap', 1000)}`"
            )
    else:
        updated["status"] = "error"
        updated["last_error"] = re_login.get("error", "Re-login failed")
        updated["last_checked"] = int(time.time() * 1000)
        await _notify_admins(
            "❌ **Vexora অটো রি-লগইন ব্যর্থ হয়েছে!**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 **অ্যাকাউন্ট:** `{account['identifier']}`\n"
            f"🕒 **সময়:** `{_format_bd_time(now_ms)}`\n"
            f"⚠️ **কারণ:** `{updated['last_error']}`"
        )
    return updated


async def refresh_all_vexora_accounts() -> List[Dict[str, Any]]:
    accounts = get_vexora_accounts()
    updated: List[Dict[str, Any]] = []
    for i in range(0, len(accounts), 5):
        batch = accounts[i : i + 5]
        res_list = await asyncio.gather(*[refresh_single_vexora_account(a) for a in batch])
        updated.extend(res_list)
    save_vexora_accounts(updated)
    return updated


def parse_credential_pairs(raw_text: str) -> List[Dict[str, str]]:
    text = str(raw_text or "").strip()
    if not text:
        return []
    lines = [l.strip() for l in re.split(r"[\r\n]+", text) if l.strip()]
    if len(lines) == 2 and not re.search(r"[:|,\s]", lines[0]) and not re.search(r"[:|,\s]", lines[1]):
        return [{"identifier": lines[0], "password": lines[1]}]

    pairs: List[Dict[str, str]] = []
    seen = set()
    for line in lines:
        m = re.match(r"^([^\s:|,]+)\s*[:|,\s]\s*([^\s]+)$", line)
        id_val = ""
        pw_val = ""
        if m:
            id_val, pw_val = m.group(1).strip(), m.group(2).strip()
        else:
            parts = [p.strip() for p in re.split(r"[:|,\t\s]+", line) if p.strip()]
            if len(parts) >= 2:
                id_val, pw_val = parts[0], parts[1]
        if id_val and pw_val and id_val not in seen:
            seen.add(id_val)
            pairs.append({"identifier": id_val, "password": pw_val})
    return pairs


async def add_multiple_vexora_accounts(raw_text: str) -> Dict[str, Any]:
    pairs = parse_credential_pairs(raw_text)
    if not pairs:
        return {
            "addedActive": [],
            "addedPending": [],
            "failed": [{"identifier": "Input", "reason": "No valid ID & Password pairs found. Use ID:PASSWORD"}],
            "totalCount": len(get_vexora_accounts()),
        }

    existing = get_vexora_accounts()
    account_map = {str(a.get("identifier", "")).strip(): a for a in existing}

    added_active = []
    added_pending = []
    failed = []

    for i in range(0, len(pairs), 5):
        batch = pairs[i : i + 5]
        res_list = await asyncio.gather(*[
            login_vexora_account(
                p["identifier"],
                p["password"],
                (account_map.get(p["identifier"]) or {}).get("vexora_dev", ""),
            )
            for p in batch
        ])
        for res in res_list:
            if res.get("ok") and res.get("status") == "pending":
                acc_obj = {
                    "identifier": res["identifier"],
                    "password": res["password"],
                    "vexora_dev": res.get("vexora_dev", ""),
                    "vexora_session": "",
                    "status": "pending",
                    "available": 0,
                    "daily_cap": 1000,
                    "used_today": 0,
                    "quota_left": 0,
                    "first_name": res["identifier"],
                    "last_error": res.get("message", "Pending device approval"),
                    "added_at": int(time.time() * 1000),
                    "last_checked": int(time.time() * 1000),
                }
                account_map[res["identifier"]] = acc_obj
                added_pending.append(acc_obj)
            elif res.get("ok"):
                acc_obj = {
                    "identifier": res["identifier"],
                    "password": res["password"],
                    "vexora_dev": res.get("vexora_dev", ""),
                    "vexora_session": res.get("vexora_session", ""),
                    "status": res.get("status", "active"),
                    "available": int(res.get("available") or 0),
                    "daily_cap": int(res.get("daily_cap") or 1000),
                    "used_today": int(res.get("used_today") or 0),
                    "quota_left": int(res.get("quota_left") or 0),
                    "first_name": res.get("first_name") or res["identifier"],
                    "last_error": res.get("last_error", ""),
                    "added_at": int(time.time() * 1000),
                    "last_checked": int(time.time() * 1000),
                }
                account_map[res["identifier"]] = acc_obj
                added_active.append(acc_obj)
            else:
                failed.append({
                    "identifier": res.get("identifier", "Unknown"),
                    "reason": res.get("error", "Login failed"),
                })

    final_list = list(account_map.values())
    save_vexora_accounts(final_list)
    return {
        "addedActive": added_active,
        "addedPending": added_pending,
        "failed": failed,
        "totalCount": len(final_list),
    }


async def test_vexora_connection() -> Tuple[bool, str]:
    accounts = await refresh_all_vexora_accounts()
    if not accounts:
        return False, "⚠️ No Vexora accounts added yet. Tap **➕ Add ID & Password** first."

    active = [a for a in accounts if a.get("status") == "active" and int(a.get("available") or 0) > 0]
    pending = [a for a in accounts if a.get("status") == "pending"]

    if not active:
        if pending:
            return False, (
                f"⏳ **{len(pending)} account(s) waiting for approval!**\n"
                "Open Vexora World Shop (`More > Website login`), click **Approve**, then click **🔄 Refresh / Approve**."
            )
        return False, "❌ All Vexora accounts are exhausted or disconnected. Please refresh or add new ID & Password accounts."

    total_avail = sum(int(a.get("available") or 0) for a in active)
    return True, (
        "✅ **Vexora World Shop API Connected!**\n"
        f"• **Active Accounts:** `{len(active)}` / `{len(accounts)}`\n"
        f"• **Pending Approval:** `{len(pending)}`\n"
        f"• **Total Available Checks:** `{total_avail:,}`"
    )


def map_vexora_result_item(item: Dict[str, Any], fallback_phone: str = "", fallback_country: str = "UNKNOWN") -> Dict[str, Any]:
    phone = item.get("phone") or fallback_phone
    st = str(item.get("status") or "").lower().strip()
    country = item.get("country") or fallback_country

    if st == "valid":
        return {
            "success": True,
            "exists": False,
            "banned": False,
            "status_badge": "FRESH",
            "status": "FRESH",
            "valid": True,
            "phone": phone,
            "country": country,
            "details": "✦ এই নম্বরে কোনো টেলিগ্রাম অ্যাকাউন্ট নেই (Non-Registered / Fresh)।",
        }
    if st == "session":
        return {
            "success": True,
            "exists": True,
            "banned": False,
            "status_badge": "USED",
            "status": "USED",
            "valid": True,
            "phone": phone,
            "country": country,
            "full_name": "টেলিগ্রাম অ্যাকাউন্ট সক্রিয় (Session)",
            "username": "নেই",
            "user_id": "সুরক্ষিত",
            "tg_status": "সক্রিয় অ্যাকাউন্ট (Already Registered)",
            "is_premium": False,
            "is_bot": False,
            "is_verified": False,
            "is_scam": False,
            "is_fake": False,
            "details": "🔐 এই নম্বরে আগে থেকেই টেলিগ্রাম অ্যাকাউন্ট খোলা আছে (Already Registered / Session)।",
        }
    if st == "banned":
        return {
            "success": True,
            "exists": False,
            "banned": True,
            "status_badge": "BANNED",
            "status": "BANNED",
            "valid": True,
            "phone": phone,
            "country": country,
            "details": "🚫 এই নম্বরটি টেলিগ্রাম কর্তৃপক্ষ দ্বারা ব্যান (Banned) করা হয়েছে।",
        }
    if st == "flood":
        return {
            "success": False,
            "exists": False,
            "banned": False,
            "status_badge": "FLOOD",
            "status": "INVALID",
            "valid": False,
            "phone": phone,
            "country": country,
            "error": "⏳ টেলিগ্রাম রেট লিমিট (Flood)। অনুগ্রহ করে একটু পর আবার চেক করুন।",
        }
    return {
        "success": False,
        "exists": False,
        "banned": False,
        "status_badge": "INVALID",
        "status": "INVALID",
        "valid": False,
        "phone": phone,
        "country": country,
        "error": "⚠️ নম্বরটি অবৈধ বা চেক করা যায়নি।",
    }


async def _call_vexora_tgcheck_chunk(
    account: Dict[str, Any],
    phone_chunk: List[str],
) -> Dict[str, Any]:
    timeout = aiohttp.ClientTimeout(total=90)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async def _do_call(acc: Dict[str, Any]) -> Tuple[int, Any]:
                last_err: Optional[Exception] = None
                for attempt in range(2):
                    try:
                        async with session.post(
                            f"{VEXORA_BASE_URL}/api/tgcheck",
                            headers=_vexora_headers(acc),
                            json={"action": "check", "numbers": phone_chunk},
                        ) as resp:
                            data = await resp.json(content_type=None)
                            return resp.status, data
                    except (asyncio.TimeoutError, aiohttp.ClientError) as net_err:
                        last_err = net_err
                        if attempt == 0:
                            await asyncio.sleep(1.0)
                raise last_err if last_err else RuntimeError("Network error")

            res_status, data = await _do_call(account)

            if res_status in (401, 403):
                now_ms = int(time.time() * 1000)
                acc_name = account.get("first_name") or account.get("identifier")
                account["last_logout_at"] = now_ms
                account["last_login_attempt_at"] = now_ms
                await _notify_admins(
                    "⚠️ **Vexora সেশন লগ আউট হয়েছে (চেক করার সময়)!**\n"
                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🆔 **অ্যাকাউন্ট:** `{account['identifier']}` ({acc_name})\n"
                    f"🕒 **সময়:** `{_format_bd_time(now_ms)}`\n"
                    f"📄 **কারণ:** `HTTP {res_status}`\n"
                    "🔄 **অ্যাকশন:** স্বয়ংক্রিয়ভাবে রি-লগইন চেষ্টা করা হচ্ছে..."
                )
                re_login = await login_vexora_account(
                    account["identifier"], account["password"], account.get("vexora_dev", "")
                )
                if re_login.get("ok") and re_login.get("status") == "active":
                    re_ms = int(time.time() * 1000)
                    account["vexora_dev"] = re_login["vexora_dev"]
                    account["vexora_session"] = re_login["vexora_session"]
                    account["status"] = re_login["status"]
                    account["available"] = re_login["available"]
                    account["last_relogin_at"] = re_ms
                    await _notify_admins(
                        "✅ **Vexora অটো রি-লগইন সফল!**\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"🆔 **অ্যাকাউন্ট:** `{account['identifier']}` ({acc_name})\n"
                        f"🕒 **সময়:** `{_format_bd_time(re_ms)}`\n"
                        f"🎟️ **বাকি চেক:** `{account['available']}`"
                    )
                    res_status, data = await _do_call(account)
                elif re_login.get("ok") and re_login.get("status") == "pending":
                    account["status"] = "pending"
                    account["vexora_dev"] = re_login.get("vexora_dev", "")
                    account["vexora_session"] = ""
                    account["last_error"] = "Approval required in Vexora app"
                    await _notify_admins(
                        "⏳ **Vexora রি-লগইন অ্যাপ্রুভাল প্রয়োজন!**\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"🆔 **অ্যাকাউন্ট:** `{account['identifier']}`\n"
                        f"🕒 **সময়:** `{_format_bd_time(now_ms)}`\n"
                        "👉 Vexora অ্যাপে `More > Website login` অ্যাপ্রুভ করুন।"
                    )
                    return {"ok": False, "rotate": True, "error": "Account pending approval"}
                else:
                    account["status"] = "error"
                    account["last_error"] = re_login.get("error", "Session expired")
                    await _notify_admins(
                        "❌ **Vexora রি-লগইন ব্যর্থ!**\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"🆔 **অ্যাকাউন্ট:** `{account['identifier']}`\n"
                        f"🕒 **সময়:** `{_format_bd_time(now_ms)}`\n"
                        f"⚠️ **কারণ:** `{account['last_error']}`"
                    )
                    return {"ok": False, "rotate": True, "error": account["last_error"]}
    except Exception as e:
        err_msg = f"Vexora request timeout/error: {type(e).__name__}"
        account["last_error"] = err_msg
        return {"ok": False, "rotate": True, "error": err_msg}

    if res_status in (402, 429) or (isinstance(data, dict) and data.get("ok") is False):
        err_text = str((data or {}).get("error") or f"HTTP {res_status}")
        if re.search(r"limit|quota|available|blocked|expired|wait", err_text, re.I) or res_status == 402:
            account["available"] = 0
            account["status"] = "exhausted"
        account["last_error"] = err_text
        return {"ok": False, "rotate": True, "error": err_text}

    if res_status != 200 or not isinstance(data, dict) or not data.get("ok") or not isinstance(data.get("results"), list):
        return {"ok": False, "rotate": True, "error": (data or {}).get("error") or f"Vexora HTTP {res_status}"}

    if data.get("status"):
        st = data["status"]
        account["available"] = 999999 if st.get("admin") else int(st.get("available") or 0)
        account["used_today"] = int(st.get("used_today") or account.get("used_today") or 0)
        account["daily_cap"] = int(st.get("daily_cap") or account.get("daily_cap") or 1000)
        account["quota_left"] = int(st.get("quota_left") or 0)
        account["status"] = "active" if (account["available"] > 0 and not st.get("blocked")) else "exhausted"
        account["last_checked"] = int(time.time() * 1000)
        account["last_error"] = ""

    return {"ok": True, "results": data["results"]}


async def check_numbers_with_vexora(
    normalized_items: List[Dict[str, str]],
) -> Dict[str, Any]:
    accounts = get_vexora_accounts()

    for i, acc in enumerate(accounts):
        if acc.get("status") == "pending" and acc.get("vexora_dev"):
            accounts[i] = await check_pending_approval(acc)

    usable = [
        a for a in accounts
        if a.get("status") == "active" and (int(a.get("available") or 0) > 0 or a.get("vexora_session"))
    ]

    if not usable:
        pending_count = sum(1 for a in accounts if a.get("status") == "pending")
        return {
            "ok": False,
            "error": (
                f"⏳ {pending_count}টি Vexora অ্যাকাউন্ট Approval-এর অপেক্ষায় আছে। Vexora অ্যাপে Approve করে বটে Refresh দিন।"
                if pending_count
                else "⚠️ কোনো সক্রিয় Vexora অ্যাকাউন্ট পাওয়া যায়নি বা সব অ্যাকাউন্টের লিমিট শেষ। Admin Panel থেকে নতুন ID ও Password যোগ করুন।"
            ),
        }

    total = len(normalized_items)
    result_map: Dict[str, Dict[str, Any]] = {}
    acc_idx = 0
    offset = 0

    while offset < total and acc_idx < len(usable):
        acc = usable[acc_idx]
        cap = min(40, int(acc.get("available") or 40)) if int(acc.get("available") or 0) > 0 else 40
        chunk_items = normalized_items[offset : offset + cap]
        if not chunk_items:
            break

        chunk_phones = [it["e164"] for it in chunk_items]
        call_res = await _call_vexora_tgcheck_chunk(acc, chunk_phones)
        if not call_res.get("ok"):
            acc_idx += 1
            continue

        for r_item in call_res["results"]:
            mapped = map_vexora_result_item(r_item)
            result_map[r_item["phone"]] = mapped

        offset += len(chunk_items)
        if int(acc.get("available") or 0) <= 0 or acc.get("status") == "exhausted":
            acc_idx += 1

    save_vexora_accounts(accounts)
    return {
        "ok": True,
        "resultMap": result_map,
        "uncheckedCount": max(0, total - offset),
    }
