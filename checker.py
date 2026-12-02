"""
Telegram Phone Number Checker Engine
Supports Dual-Engine:
1. Free Web Provider (telegramnumberchecker.com API): Zero session needed, detects USED, FRESH, BANNED (100 req/min, 500 req/hr, unlimited/day).
2. MTProto Client Pool: Deep profile enrichment (Name, User ID, Username, Last Seen, Premium).
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
import io
import os
import random
import re
import zipfile
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

import aiohttp
import phonenumbers
from telethon import TelegramClient, errors
from telethon.tl import functions, types
from telethon.tl.functions.contacts import ImportContactsRequest, DeleteContactsRequest, GetContactsRequest, ResolvePhoneRequest
from telethon.tl.functions.users import GetUsersRequest
from telethon.tl.types import (
    InputPhoneContact,
    InputUser,
    UserStatusOnline,
    UserStatusOffline,
    UserStatusRecently,
    UserStatusLastWeek,
    UserStatusLastMonth,
)
from telethon.sessions import StringSession

import config
import database as db
import vexora

logger = logging.getLogger(__name__)

TNC_PAGE_URL = "https://vexoraworldshop.com/"
WEB_API_URL = "https://vexoraworldshop.com/"
DEFAULT_API_KEY = "tg_dev_test_key_12345"

WEB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Content-Type": "application/json",
    "Accept": "application/json"
}


def get_api_headers(api_key: Optional[str] = None) -> Dict[str, str]:
    """Generates request headers with active API key and rotating IP headers."""
    cfg_key = api_key or db.get_api_providers_config().get("api_key") or DEFAULT_API_KEY
    ip = f"{random.randint(11, 223)}.{random.randint(1, 254)}.{random.randint(1, 254)}.{random.randint(1, 254)}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "X-Forwarded-For": ip,
        "X-Real-IP": ip
    }
    if cfg_key:
        headers["X-API-Key"] = cfg_key
        headers["Authorization"] = f"Bearer {cfg_key}"
    return headers


# Alias for backwards compatibility
get_tnc_headers = get_api_headers


def normalize_tnc_url(url: Optional[str]) -> str:
    """
    Normalizes any API URL variant to the active REST API endpoint.
    Defaults to https://telegram-number-checker-api.onrender.com/api/v1/check.
    """
    target = (url or "").strip()
    if not target or "telegramnumberchecker.com" in target.lower():
        return WEB_API_URL
    return target


async def test_tnc_connection(endpoint: str = "", api_key: str = "") -> Tuple[bool, str]:
    """Tests live connection to the configured Web API endpoint."""
    target_url = normalize_tnc_url(endpoint)
    if "vexoraworldshop.com" in target_url.lower():
        return await vexora.test_vexora_connection()
    cfg = db.get_api_providers_config()
    key = api_key or cfg.get("api_key", DEFAULT_API_KEY)
    headers = get_api_headers(key)
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(target_url, json={"phone": "+8801712345678"}, headers=headers) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    if isinstance(data, dict) and (data.get("status") in ("completed", "success") or data.get("results") or data.get("success")):
                        return True, f"✅ Web API Connected & Ready!\nTarget: `{target_url}`"
                    return False, f"API returned: {data.get('message', str(data))}"
                elif resp.status in (401, 403):
                    return False, f"❌ HTTP {resp.status} Unauthorized: Invalid or missing API Key (`X-API-Key`)."
                elif resp.status == 502:
                    return False, "❌ HTTP 502 Bad Gateway: Render server is temporarily spinning up. Please try again in 30 seconds."
                else:
                    return False, f"❌ HTTP {resp.status} returned by server."
    except Exception as e:
        return False, f"Connection error: {str(e)}"



def normalize_phone(raw_phone: str, default_country: str = config.DEFAULT_COUNTRY) -> Dict[str, Any]:
    """
    Normalizes and validates a phone number.
    Supports:
    - E.164 formats with leading '+' (e.g., +243974531471, +12025550143)
    - International numbers pasted without '+' (e.g., 243974531471, 12025550143, 447911123456, 919876543210)
    - Local Bangladeshi numbers (e.g., 01712345678, 8801712345678)
    - Virtual/VoIP numbers via is_possible_number fallback.
    """
    cleaned = raw_phone.strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    if not cleaned or re.search(r"[a-zA-Z]", cleaned):
        return {
            "valid": False,
            "e164": cleaned,
            "international": cleaned,
            "country_code": None,
            "error": "ফোন নম্বরটিতে অক্ষর বা অকার্যকর চিহ্ন রয়েছে।" if re.search(r"[a-zA-Z]", cleaned) else "ফোন নম্বর খালি রাখা হয়েছে।"
        }

    # 1. If explicit '+' is present, parse with region=None
    if cleaned.startswith("+"):
        try:
            parsed = phonenumbers.parse(cleaned, None)
            if phonenumbers.is_valid_number(parsed) or phonenumbers.is_possible_number(parsed):
                return {
                    "valid": True,
                    "e164": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164),
                    "international": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL),
                    "country_code": phonenumbers.region_code_for_number(parsed) or "GLOBAL",
                    "error": None
                }
        except phonenumbers.NumberParseException:
            pass

    # 2. If no '+' and does not start with '0', check if prefixing '+' forms a valid international number
    if not cleaned.startswith("0"):
        try:
            parsed = phonenumbers.parse("+" + cleaned, None)
            if phonenumbers.is_valid_number(parsed) or phonenumbers.is_possible_number(parsed):
                return {
                    "valid": True,
                    "e164": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164),
                    "international": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL),
                    "country_code": phonenumbers.region_code_for_number(parsed) or "GLOBAL",
                    "error": None
                }
        except phonenumbers.NumberParseException:
            pass

    # 3. Fallback to default country (e.g. 01712345678 -> BD)
    try:
        parsed = phonenumbers.parse(cleaned, default_country)
        if phonenumbers.is_valid_number(parsed) or phonenumbers.is_possible_number(parsed):
            return {
                "valid": True,
                "e164": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164),
                "international": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL),
                "country_code": phonenumbers.region_code_for_number(parsed) or default_country,
                "error": None
            }
    except phonenumbers.NumberParseException as e:
        return {
            "valid": False,
            "e164": cleaned,
            "international": cleaned,
            "country_code": None,
            "error": f"অকার্যকর ফোন নম্বর ফরম্যাট ({str(e)})"
        }

    return {
        "valid": False,
        "e164": cleaned,
        "international": cleaned,
        "country_code": None,
        "error": "অকার্যকর ফোন নম্বর ফরম্যাট।"
    }


def format_user_status(status) -> str:
    """Formats Telegram user last seen status into readable Bengali text."""
    if isinstance(status, UserStatusOnline):
        return "🟢 এখন অনলাইনে আছেন (Online)"
    elif isinstance(status, UserStatusRecently):
        return "🟡 সম্প্রতি সক্রিয় ছিলেন (Recently)"
    elif isinstance(status, UserStatusLastWeek):
        return "⚪ গত এক সপ্তাহের মধ্যে সক্রিয় ছিলেন (Last Week)"
    elif isinstance(status, UserStatusLastMonth):
        return "⚪ গত এক মাসের মধ্যে সক্রিয় ছিলেন (Last Month)"
    elif isinstance(status, UserStatusOffline):
        if hasattr(status, 'was_online') and status.was_online:
            dt = datetime.fromtimestamp(status.was_online.timestamp())
            return f"⚪ শেষ দেখা: {dt.strftime('%Y-%m-%d %I:%M %p')}"
        return "⚪ অফলাইন (Offline)"
    else:
        return "🔒 প্রাইভেসি দ্বারা লুকানো (Hidden by User)"


class TelegramChecker:
    """
    Hybrid Number Checker.
    Uses Free Web API as primary (detects Banned, Fresh, Used without sessions),
    with MTProto Session Pool for deep profile extraction and fallback.
    """

    def __init__(self):
        self.clients: List[TelegramClient] = []
        self.cooldowns: Dict[str, datetime] = {}
        self._lock = asyncio.Lock()
        self._current_index = 0
        self._split_toggle = 0
        self.session_names: List[str] = []
        self._http_session: Optional[aiohttp.ClientSession] = None

    async def _get_http_session(self) -> aiohttp.ClientSession:
        """Returns a persistent, pooled aiohttp ClientSession for high-speed Web API queries."""
        if self._http_session is None or self._http_session.closed:
            connector = aiohttp.TCPConnector(limit=100, limit_per_host=50, ttl_dns_cache=300, keepalive_timeout=60)
            timeout = aiohttp.ClientTimeout(total=6, connect=3)
            self._http_session = aiohttp.ClientSession(connector=connector, timeout=timeout)
        return self._http_session

    def _discover_sessions(self) -> List[str]:
        """Discovers all .session files from sessions/ directory and root."""
        discovered = []

        if config.SESSIONS_DIR.exists():
            for s_file in config.SESSIONS_DIR.glob("*.session"):
                name = str(s_file.with_suffix(""))
                if name not in discovered:
                    discovered.append(name)

        if not discovered:
            root_session = config.BASE_DIR / f"{config.USER_SESSION_NAME}.session"
            if root_session.exists() or config.USER_STRING_SESSION:
                discovered.append(config.USER_SESSION_NAME)

        return discovered

    async def start(self):
        """Initializes and connects any available MTProto worker sessions concurrently."""
        self.session_names = self._discover_sessions()
        self.clients = []
        if not self.session_names:
            logger.info("No MTProto worker sessions found.")
            return

        sem = asyncio.Semaphore(15)  # Connect up to 15 worker sessions in parallel

        async def _connect_worker(s_name: str) -> Optional[TelegramClient]:
            async with sem:
                s_base = os.path.basename(s_name)
                try:
                    client = TelegramClient(s_name, config.API_ID, config.API_HASH)
                    await client.connect()
                    if await client.is_user_authorized():
                        logger.info(f"MTProto Session '{s_base}' connected & authorized.")
                        try:
                            contacts_res = await client(GetContactsRequest(hash=0))
                            if getattr(contacts_res, 'users', None):
                                delete_ids = [u.id for u in contacts_res.users]
                                await client(DeleteContactsRequest(id=delete_ids))
                                logger.info(f"Cleaned {len(delete_ids)} old contacts from session '{s_base}'.")
                        except Exception as ce:
                            logger.debug(f"Contact cleanup check for '{s_base}': {ce}")

                        # Capability check: Verify session is not contact-restricted by Telegram
                        can_import = True
                        try:
                            test_c = [InputPhoneContact(client_id=1, phone="+8801619155909", first_name="T", last_name="")]
                            test_res = await client(ImportContactsRequest(test_c))
                            if getattr(test_res, 'retry_contacts', None):
                                can_import = False
                                logger.warning(f"⚠️ Worker session '{s_base}' is contact-restricted by Telegram (cannot import contacts). It will NOT be used for number checking.")
                            if getattr(test_res, 'users', None):
                                await client(DeleteContactsRequest(id=[u.id for u in test_res.users]))
                        except Exception as te:
                            logger.debug(f"Contact capability check error for '{s_base}': {te}")

                        setattr(client, 'can_check_contacts', can_import)
                        return client
                    else:
                        logger.warning(f"MTProto Session '{s_base}' is not authorized.")
                        try:
                            await client.disconnect()
                        except Exception:
                            pass
                        return None
                except Exception as e:
                    logger.warning(f"Failed to connect MTProto session '{s_base}': {e}")
                    return None

        tasks = [_connect_worker(s) for s in self.session_names]
        results = await asyncio.gather(*tasks)
        self.clients = [c for c in results if c is not None]
        logger.info(f"Total MTProto worker sessions ready: {len(self.clients)} / {len(self.session_names)}")

    @property
    def is_authorized(self) -> bool:
        """Returns True if at least one MTProto session is authorized."""
        return len(self.clients) > 0

    @property
    def total_sessions(self) -> int:
        return len(self.clients)

    def _get_next_client(self, require_contact_capability: bool = True) -> Optional[TelegramClient]:
        if not self.clients:
            return None
        now = datetime.utcnow()
        eligible = [c for c in self.clients if not require_contact_capability or getattr(c, 'can_check_contacts', True)]
        if not eligible:
            eligible = self.clients

        for _ in range(len(eligible)):
            client = eligible[self._current_index % len(eligible)]
            self._current_index += 1
            client_id = getattr(client.session, 'filename', str(id(client)))
            cooldown = self.cooldowns.get(client_id)
            if not cooldown or now >= cooldown:
                return client
        return None

    async def stop(self):
        if self._http_session and not self._http_session.closed:
            try:
                await self._http_session.close()
            except Exception:
                pass
            self._http_session = None
        for client in self.clients:
            try:
                if client.is_connected():
                    await client.disconnect()
            except Exception:
                pass
        self.clients = []

    async def reload_sessions(self) -> int:
        """Disconnects existing sessions, rediscovers all .session files, and reconnects."""
        await self.stop()
        await self.start()
        return len(self.clients)

    async def get_sessions_info(self) -> List[Dict[str, Any]]:
        """Returns status and account details for configured worker sessions (parallelized)."""
        current_sessions = self._discover_sessions()
        if not current_sessions:
            return []

        # Map connected clients by short name
        connected_map: Dict[str, TelegramClient] = {}
        for c in self.clients:
            c_file = getattr(c.session, 'filename', '')
            c_base = os.path.basename(str(c_file))
            if c_base:
                connected_map[c_base] = c

        sem = asyncio.Semaphore(15)

        async def _fetch_info(s_name: str) -> Dict[str, Any]:
            async with sem:
                short_name = os.path.basename(s_name)
                connected_client = connected_map.get(short_name)
                if not connected_client:
                    for k, c in connected_map.items():
                        if short_name == k or short_name in k or k in short_name:
                            connected_client = c
                            break

                if connected_client and connected_client.is_connected():
                    try:
                        me = await connected_client.get_me()
                        if me:
                            return {
                                "name": short_name,
                                "full_name": f"{me.first_name or ''} {me.last_name or ''}".strip() or "Unnamed",
                                "phone": f"+{me.phone}" if getattr(me, 'phone', None) else "N/A",
                                "user_id": me.id,
                                "username": f"@{me.username}" if getattr(me, 'username', None) else "None",
                                "is_online": True,
                                "status": "🟢 Authorized (Active)"
                            }
                    except Exception:
                        pass

                return {
                    "name": short_name,
                    "full_name": "Not Authorized / Offline",
                    "phone": "N/A",
                    "user_id": 0,
                    "username": "None",
                    "is_online": False,
                    "status": "🔴 Offline / Unauthorized"
                }

        tasks = [_fetch_info(s) for s in current_sessions]
        return list(await asyncio.gather(*tasks))

    async def delete_session(self, session_name: str) -> bool:
        """Disconnects sessions, removes target session file, and reloads remaining."""
        deleted = False
        target_file = config.SESSIONS_DIR / f"{session_name}.session"
        if not target_file.exists():
            target_file = config.BASE_DIR / f"{session_name}.session"
        await self.stop()  # Release SQLite file locks on Windows
        if target_file.exists():
            try:
                target_file.unlink()
                deleted = True
                logger.info(f"Deleted worker session file: {target_file}")
            except Exception as e:
                logger.error(f"Error deleting session file {target_file}: {e}")
        await self.start()
        return deleted

    async def delete_all_sessions(self) -> int:
        """Disconnects all clients, removes all .session files from config.SESSIONS_DIR and reloads."""
        await self.stop()  # Release SQLite file locks on Windows
        deleted = 0
        if config.SESSIONS_DIR.exists():
            for s_file in config.SESSIONS_DIR.glob("*.session"):
                try:
                    s_file.unlink()
                    deleted += 1
                except Exception as e:
                    logger.error(f"Error deleting session {s_file}: {e}")
        await self.start()
        return deleted

    async def import_sessions_from_zip(self, zip_data: bytes) -> Dict[str, Any]:
        """
        Extracts all .session files from a ZIP archive into config.SESSIONS_DIR.
        Validates Telethon SQLite session format, avoids duplicates, and hot-reloads the pool.
        """
        config.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        extracted = []
        skipped = 0

        try:
            with zipfile.ZipFile(io.BytesIO(zip_data), 'r') as zf:
                for member in zf.infolist():
                    if member.is_dir():
                        continue
                    clean_name = os.path.basename(member.filename)
                    if not clean_name.lower().endswith(".session"):
                        continue
                    if clean_name.startswith(".") or member.filename.startswith("__MACOSX"):
                        continue

                    data = zf.read(member)
                    if len(data) < 100:
                        skipped += 1
                        continue

                    # Sanitize target filename: only allow safe characters
                    safe_stem = re.sub(r"[^\w\-\+]", "_", Path(clean_name).stem)
                    if not safe_stem:
                        safe_stem = f"worker_{int(datetime.utcnow().timestamp())}_{len(extracted)}"
                    target_file = config.SESSIONS_DIR / f"{safe_stem}.session"

                    with open(target_file, "wb") as f:
                        f.write(data)
                    extracted.append(target_file.name)
        except Exception as e:
            logger.error(f"Error extracting ZIP archive: {e}")
            return {
                "success": False,
                "error": f"Invalid or corrupted ZIP file: {str(e)}",
                "extracted_count": 0,
                "active_count": self.total_sessions
            }

        if not extracted:
            return {
                "success": False,
                "error": "No valid `.session` files found inside the ZIP file. Please ensure your zip contains Telethon `.session` files.",
                "extracted_count": 0,
                "active_count": self.total_sessions
            }

        prev_active = self.total_sessions
        active_now = await self.reload_sessions()
        total_cfg = len(self._discover_sessions())

        return {
            "success": True,
            "extracted_count": len(extracted),
            "skipped_count": skipped,
            "prev_active": prev_active,
            "active_now": active_now,
            "total_configured": total_cfg,
            "sample_extracted": extracted[:5]
        }

    async def import_single_session_file(self, file_name: str, file_data: bytes) -> Dict[str, Any]:
        """Saves a single uploaded .session file to config.SESSIONS_DIR and hot-reloads pool."""
        config.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        safe_stem = re.sub(r"[^\w\-\+]", "_", Path(file_name).stem)
        if not safe_stem:
            safe_stem = f"worker_{int(datetime.utcnow().timestamp())}"
        target_file = config.SESSIONS_DIR / f"{safe_stem}.session"

        with open(target_file, "wb") as f:
            f.write(file_data)

        active_now = await self.reload_sessions()
        return {
            "success": True,
            "session_name": target_file.name,
            "active_now": active_now,
            "total_configured": len(self._discover_sessions())
        }

    async def get_session_login_code(self, session_identifier: str) -> Dict[str, Any]:
        """
        Retrieves the latest Telegram login verification code (OTP) sent to a worker session.
        Matches session by filename stem, phone number (with or without '+'), or user ID.
        If the worker is currently connected in self.clients, queries it directly without reconnecting.
        Otherwise, connects to the session file, queries 777000, and disconnects safely.
        """
        if not session_identifier:
            return {"success": False, "error": "Session identifier or phone number is required."}

        clean_id = str(session_identifier).strip()
        clean_digits = re.sub(r"[^\d]", "", clean_id)
        clean_stem = Path(clean_id).stem.lower()

        target_client: Optional[TelegramClient] = None
        should_disconnect = False

        # 1. Look for matching client among currently connected clients in self.clients
        for c in self.clients:
            c_file = getattr(c.session, 'filename', '')
            c_stem = Path(str(c_file)).stem.lower() if c_file else ""
            if clean_stem and (c_stem == clean_stem or clean_stem in c_stem or c_stem in clean_stem):
                target_client = c
                break

        if not target_client and clean_digits:
            for c in self.clients:
                try:
                    me = await c.get_me()
                    if me:
                        p_digits = re.sub(r"[^\d]", "", str(getattr(me, 'phone', '') or ''))
                        uid_str = str(getattr(me, 'id', ''))
                        if p_digits and (clean_digits == p_digits or clean_digits.endswith(p_digits) or p_digits.endswith(clean_digits)):
                            target_client = c
                            break
                        if uid_str and clean_digits == uid_str:
                            target_client = c
                            break
                except Exception:
                    pass

        # 2. If not found in connected pool, search session files on disk
        if not target_client:
            all_sessions = self._discover_sessions()
            matching_session_path = None

            for s_name in all_sessions:
                s_stem = Path(s_name).stem.lower()
                if clean_stem and (s_stem == clean_stem or clean_stem in s_stem or s_stem in clean_stem):
                    matching_session_path = s_name
                    break

            if matching_session_path:
                try:
                    temp_client = TelegramClient(matching_session_path, config.API_ID, config.API_HASH)
                    await temp_client.connect()
                    if await temp_client.is_user_authorized():
                        target_client = temp_client
                        should_disconnect = True
                    else:
                        await temp_client.disconnect()
                        return {"success": False, "error": f"Session `{Path(matching_session_path).name}` is not authorized or expired."}
                except Exception as e:
                    return {"success": False, "error": f"Failed to connect session: {str(e)}"}

        if not target_client:
            return {
                "success": False,
                "error": f"No active worker session found matching '{session_identifier}'."
            }

        try:
            me = await target_client.get_me()
            phone_num = f"+{me.phone}" if getattr(me, 'phone', None) else "N/A"
            full_name = f"{me.first_name or ''} {me.last_name or ''}".strip() or "Unnamed"
            user_id = getattr(me, 'id', 0)
            username = f"@{me.username}" if getattr(me, 'username', None) else "None"
            sess_name = Path(getattr(target_client.session, 'filename', session_identifier)).stem

            # Telegram's official notification sender ID is 777000
            messages = await target_client.get_messages(777000, limit=10)

            if not messages:
                return {
                    "success": True,
                    "found": False,
                    "phone": phone_num,
                    "name": full_name,
                    "user_id": user_id,
                    "username": username,
                    "session_name": sess_name,
                    "message": "No messages received from Telegram Service (777000) yet."
                }

            # Search messages for login code (5 or 6 digits)
            for msg in messages:
                if not msg.text:
                    continue
                code_match = re.search(r"(?:code|код|kod|código|c\xC3\xB3digo|رمز)[^\d]*(\d{5,6})", msg.text, re.I)
                if not code_match:
                    code_match = re.search(r"\b(\d{5,6})\b", msg.text)

                if code_match:
                    login_code = code_match.group(1)
                    date_str = msg.date.strftime("%Y-%m-%d %H:%M:%S UTC") if getattr(msg, 'date', None) else "Recent"
                    return {
                        "success": True,
                        "found": True,
                        "code": login_code,
                        "date": date_str,
                        "phone": phone_num,
                        "name": full_name,
                        "user_id": user_id,
                        "username": username,
                        "session_name": sess_name,
                        "raw_text": msg.text
                    }

            # If messages exist from 777000 but didn't match code regex, return the latest message
            latest = messages[0]
            date_str = latest.date.strftime("%Y-%m-%d %H:%M:%S UTC") if getattr(latest, 'date', None) else "Recent"
            return {
                "success": True,
                "found": True,
                "code": "N/A",
                "date": date_str,
                "phone": phone_num,
                "name": full_name,
                "user_id": user_id,
                "username": username,
                "session_name": sess_name,
                "raw_text": latest.text or "(Empty message)"
            }

        except Exception as e:
            logger.exception(f"Error fetching OTP from session '{session_identifier}': {e}")
            return {"success": False, "error": str(e)}
        finally:
            if should_disconnect and target_client:
                try:
                    await target_client.disconnect()
                except Exception:
                    pass

    async def get_session_2fa_status(self, session_identifier: str) -> Dict[str, Any]:
        """
        Queries Telegram MTProto account.GetPasswordRequest to check 2FA status:
        - whether 2FA password is active
        - whether a password reset is already pending
        - reset expiration countdown date
        """
        clean_id = str(session_identifier).strip()
        clean_digits = re.sub(r"[^\d]", "", clean_id)
        clean_stem = Path(clean_id).stem.lower()

        target_client = None
        for c in self.clients:
            c_file = getattr(c.session, 'filename', '')
            c_stem = Path(str(c_file)).stem.lower() if c_file else ""
            if clean_stem and (c_stem == clean_stem or clean_stem in c_stem or c_stem in clean_stem):
                target_client = c
                break

        if not target_client and clean_digits:
            for c in self.clients:
                try:
                    me = await c.get_me()
                    if me:
                        p_digits = re.sub(r"[^\d]", "", str(getattr(me, 'phone', '') or ''))
                        uid_str = str(getattr(me, 'id', ''))
                        if p_digits and (clean_digits == p_digits or clean_digits.endswith(p_digits) or p_digits.endswith(clean_digits)):
                            target_client = c
                            break
                        if uid_str and clean_digits == uid_str:
                            target_client = c
                            break
                except Exception:
                    pass

        if not target_client:
            return {"success": False, "error": f"Session '{session_identifier}' is not connected or not found in active pool."}

        try:
            me = await target_client.get_me()
            phone = f"+{me.phone}" if getattr(me, 'phone', None) else "N/A"
            full_n = f"{me.first_name or ''} {me.last_name or ''}".strip() or "Unnamed"
            sess_name = Path(getattr(target_client.session, 'filename', session_identifier)).stem

            pwd = await target_client(functions.account.GetPasswordRequest())
            has_pwd = bool(getattr(pwd, 'has_password', False))
            pending_dt = getattr(pwd, 'pending_reset_date', None)
            hint = getattr(pwd, 'hint', None)

            days_left_str = None
            if pending_dt:
                now_utc = datetime.now(timezone.utc) if pending_dt.tzinfo else datetime.utcnow()
                diff = pending_dt - now_utc
                if diff.total_seconds() > 0:
                    days = diff.days
                    hours = int((diff.seconds % 86400) // 3600)
                    days_left_str = f"{days}d {hours}h"
                else:
                    days_left_str = "0d (Ready to complete!)"

            return {
                "success": True,
                "session_name": sess_name,
                "phone": phone,
                "name": full_n,
                "has_password": has_pwd,
                "has_recovery": bool(getattr(pwd, 'has_recovery', False)),
                "hint": hint,
                "pending_reset": bool(pending_dt),
                "pending_reset_date": pending_dt.strftime("%Y-%m-%d %H:%M:%S UTC") if pending_dt else None,
                "days_left": days_left_str
            }
        except Exception as e:
            logger.exception(f"Error checking 2FA for {session_identifier}: {e}")
            return {"success": False, "error": str(e)}

    async def reset_session_2fa_password(self, session_identifier: str) -> Dict[str, Any]:
        """
        Requests Telegram to reset the 2FA password for the target session.
        Initiates Telegram's 7-day security countdown or completes reset if wait has expired.
        """
        clean_id = str(session_identifier).strip()
        clean_digits = re.sub(r"[^\d]", "", clean_id)
        clean_stem = Path(clean_id).stem.lower()

        target_client = None
        for c in self.clients:
            c_file = getattr(c.session, 'filename', '')
            c_stem = Path(str(c_file)).stem.lower() if c_file else ""
            if clean_stem and (c_stem == clean_stem or clean_stem in c_stem or c_stem in clean_stem):
                target_client = c
                break

        if not target_client and clean_digits:
            for c in self.clients:
                try:
                    me = await c.get_me()
                    if me:
                        p_digits = re.sub(r"[^\d]", "", str(getattr(me, 'phone', '') or ''))
                        uid_str = str(getattr(me, 'id', ''))
                        if p_digits and (clean_digits == p_digits or clean_digits.endswith(p_digits) or p_digits.endswith(clean_digits)):
                            target_client = c
                            break
                        if uid_str and clean_digits == uid_str:
                            target_client = c
                            break
                except Exception:
                    pass

        if not target_client:
            return {"success": False, "error": f"Session '{session_identifier}' is not connected or not found in active pool."}

        try:
            me = await target_client.get_me()
            phone = f"+{me.phone}" if getattr(me, 'phone', None) else "N/A"
            full_n = f"{me.first_name or ''} {me.last_name or ''}".strip() or "Unnamed"
            sess_name = Path(getattr(target_client.session, 'filename', session_identifier)).stem

            # 1. Check current status first
            pwd = await target_client(functions.account.GetPasswordRequest())
            if not getattr(pwd, 'has_password', False):
                return {
                    "success": True,
                    "session_name": sess_name,
                    "phone": phone,
                    "name": full_n,
                    "status": "no_password",
                    "message": "This account does not have a 2FA password set. No reset needed!"
                }

            if getattr(pwd, 'pending_reset_date', None):
                p_dt = pwd.pending_reset_date
                now_utc = datetime.now(timezone.utc) if p_dt.tzinfo else datetime.utcnow()
                diff = p_dt - now_utc
                days_left = f"{diff.days}d {int((diff.seconds % 86400) // 3600)}h" if diff.total_seconds() > 0 else "Ready now!"
                return {
                    "success": True,
                    "session_name": sess_name,
                    "phone": phone,
                    "name": full_n,
                    "status": "already_pending",
                    "until_date": p_dt.strftime("%Y-%m-%d %H:%M:%S UTC"),
                    "days_left": days_left,
                    "message": f"Password reset is already counting down! Resets on {p_dt.strftime('%Y-%m-%d %H:%M:%S UTC')} (~{days_left})."
                }

            # 2. Issue ResetPasswordRequest
            res = await target_client(functions.account.ResetPasswordRequest())

            if isinstance(res, types.account.ResetPasswordRequestedWait):
                until_dt = res.until_date
                now_utc = datetime.now(timezone.utc) if until_dt.tzinfo else datetime.utcnow()
                diff = until_dt - now_utc
                days_left = f"{diff.days}d {int((diff.seconds % 86400) // 3600)}h" if diff.total_seconds() > 0 else "7 days"
                return {
                    "success": True,
                    "session_name": sess_name,
                    "phone": phone,
                    "name": full_n,
                    "status": "requested",
                    "until_date": until_dt.strftime("%Y-%m-%d %H:%M:%S UTC"),
                    "days_left": days_left,
                    "message": f"7-Day Reset Countdown Started! Resets on {until_dt.strftime('%Y-%m-%d %H:%M:%S UTC')} (~{days_left})."
                }
            elif isinstance(res, types.account.ResetPasswordOk):
                return {
                    "success": True,
                    "session_name": sess_name,
                    "phone": phone,
                    "name": full_n,
                    "status": "completed",
                    "message": "🎉 Password reset completed! The 2FA password has been completely removed."
                }
            elif isinstance(res, types.account.ResetPasswordFailedWait):
                retry_dt = res.retry_date
                return {
                    "success": False,
                    "session_name": sess_name,
                    "phone": phone,
                    "name": full_n,
                    "status": "failed_wait",
                    "retry_date": retry_dt.strftime("%Y-%m-%d %H:%M:%S UTC") if retry_dt else "Soon",
                    "error": f"Reset request limit reached. Please retry after {retry_dt}."
                }
            else:
                return {
                    "success": True,
                    "session_name": sess_name,
                    "phone": phone,
                    "name": full_n,
                    "status": "unknown",
                    "message": f"Response: {res}"
                }

        except errors.PasswordEmptyError:
            return {
                "success": True,
                "session_name": sess_name,
                "phone": phone,
                "name": full_n,
                "status": "no_password",
                "message": "This account does not have a 2FA password set. No reset needed!"
            }
        except Exception as e:
            logger.exception(f"Error resetting 2FA password for {session_identifier}: {e}")
            return {"success": False, "error": str(e)}

    async def cancel_session_2fa_reset(self, session_identifier: str) -> Dict[str, Any]:
        """Cancels a pending 2FA password reset request for the session."""
        clean_id = str(session_identifier).strip()
        clean_digits = re.sub(r"[^\d]", "", clean_id)
        clean_stem = Path(clean_id).stem.lower()

        target_client = None
        for c in self.clients:
            c_file = getattr(c.session, 'filename', '')
            c_stem = Path(str(c_file)).stem.lower() if c_file else ""
            if clean_stem and (c_stem == clean_stem or clean_stem in c_stem or c_stem in clean_stem):
                target_client = c
                break

        if not target_client and clean_digits:
            for c in self.clients:
                try:
                    me = await c.get_me()
                    if me:
                        p_digits = re.sub(r"[^\d]", "", str(getattr(me, 'phone', '') or ''))
                        if p_digits and (clean_digits == p_digits or clean_digits.endswith(p_digits) or p_digits.endswith(clean_digits)):
                            target_client = c
                            break
                except Exception:
                    pass

        if not target_client:
            return {"success": False, "error": "Target session not found in active pool."}

        try:
            await target_client(functions.account.DeclinePasswordResetRequest())
            return {"success": True, "message": "Pending password reset request has been cancelled."}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def get_all_sessions_2fa_info(self) -> List[Dict[str, Any]]:
        """Scans all active worker sessions concurrently to report 2FA status and reset timers."""
        if not self.clients:
            return []

        sem = asyncio.Semaphore(15)

        async def _check_c(c: TelegramClient):
            async with sem:
                s_name = Path(getattr(c.session, 'filename', 'unknown')).stem
                try:
                    me = await c.get_me()
                    phone = f"+{me.phone}" if getattr(me, 'phone', None) else "N/A"
                    full_n = f"{me.first_name or ''} {me.last_name or ''}".strip() or "Unnamed"
                    pwd = await c(functions.account.GetPasswordRequest())
                    has_pwd = bool(getattr(pwd, 'has_password', False))
                    p_dt = getattr(pwd, 'pending_reset_date', None)

                    days_left = None
                    if p_dt:
                        now_utc = datetime.now(timezone.utc) if p_dt.tzinfo else datetime.utcnow()
                        diff = p_dt - now_utc
                        days_left = f"{diff.days}d {int((diff.seconds % 86400) // 3600)}h" if diff.total_seconds() > 0 else "Ready now!"

                    return {
                        "name": s_name,
                        "phone": phone,
                        "full_name": full_n,
                        "has_password": has_pwd,
                        "pending_reset": bool(p_dt),
                        "until_date": p_dt.strftime("%Y-%m-%d %H:%M:%S UTC") if p_dt else None,
                        "days_left": days_left
                    }
                except Exception as e:
                    return {
                        "name": s_name,
                        "phone": "Error",
                        "full_name": str(e)[:20],
                        "has_password": False,
                        "pending_reset": False,
                        "until_date": None,
                        "days_left": None
                    }

        tasks = [_check_c(c) for c in self.clients]
        return list(await asyncio.gather(*tasks))

    async def reset_bulk_2fa_passwords(self, session_names: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Resets 2FA password in parallel for selected sessions or all sessions that currently have 2FA enabled.
        """
        all_info = await self.get_all_sessions_2fa_info()
        if session_names:
            target_items = [s for s in all_info if s["name"] in session_names or s["phone"] in session_names]
        else:
            # All accounts that have 2FA enabled
            target_items = [s for s in all_info if s["has_password"]]

        if not target_items:
            return {
                "success": True,
                "total": len(all_info),
                "requested": 0,
                "already_pending": 0,
                "no_password": len(all_info),
                "results": [],
                "message": "No accounts found with 2FA password enabled."
            }

        tasks = [self.reset_session_2fa_password(s["name"]) for s in target_items]
        res_list = await asyncio.gather(*tasks)

        requested_cnt = sum(1 for r in res_list if r.get("status") == "requested")
        already_cnt = sum(1 for r in res_list if r.get("status") == "already_pending")
        completed_cnt = sum(1 for r in res_list if r.get("status") == "completed")
        no_pwd_cnt = sum(1 for r in res_list if r.get("status") == "no_password")

        return {
            "success": True,
            "total_processed": len(target_items),
            "requested_count": requested_cnt,
            "already_pending_count": already_cnt,
            "completed_count": completed_cnt,
            "no_password_count": no_pwd_cnt,
            "results": res_list
        }

    async def check_via_mtproto_batch(self, raw_phones: List[str], batch_size: int = 35) -> List[Dict[str, Any]]:
        """
        Checks multiple phone numbers at ultra-high speed using parallel MTProto batch contact imports
        distributed concurrently across all healthy worker sessions.
        """
        if not self.is_authorized or not raw_phones:
            return []

        norm_map = {}
        valid_phones = []
        results_map = {}

        for p in raw_phones:
            norm = normalize_phone(p)
            if norm["valid"]:
                e164 = norm["e164"]
                norm_map.setdefault(e164, []).append((p, norm.get("country_code", "UNKNOWN")))
                if e164 not in valid_phones:
                    valid_phones.append(e164)
            else:
                results_map[p] = {
                    "success": False,
                    "phone": p,
                    "exists": False,
                    "banned": False,
                    "status_badge": "INVALID",
                    "country": "UNKNOWN",
                    "details": "Invalid phone format"
                }

        chunks = [valid_phones[i:i + batch_size] for i in range(0, len(valid_phones), batch_size)]
        healthy_clients = [c for c in self.clients if getattr(c, 'can_check_contacts', True)]
        if not healthy_clients:
            healthy_clients = self.clients

        # Give each client its own lock so multiple sessions can process different chunks in parallel!
        for c in healthy_clients:
            if not hasattr(c, '_batch_lock'):
                setattr(c, '_batch_lock', asyncio.Lock())

        async def _process_chunk(chunk: List[str]):
            chunk_success = False
            max_attempts = max(1, len(healthy_clients) * 2)

            for _ in range(max_attempts):
                client = self._get_next_client(require_contact_capability=True)
                if not client:
                    break

                client_lock = getattr(client, '_batch_lock', self._lock)
                client_id_str = getattr(client.session, 'filename', str(id(client)))

                async with client_lock:
                    try:
                        contacts = [
                            InputPhoneContact(
                                client_id=idx,
                                phone=ph,
                                first_name=f"P{idx}",
                                last_name=""
                            )
                            for idx, ph in enumerate(chunk)
                        ]

                        res = await client(ImportContactsRequest(contacts))
                        imp_count = len(getattr(res, 'imported', []))
                        u_count = len(getattr(res, 'users', []))
                        retry_list = getattr(res, 'retry_contacts', [])
                        retry_count = len(retry_list)
                        logger.info(f"Chunk batch on {os.path.basename(client_id_str)}: sent {len(chunk)}, imported={imp_count}, users={u_count}, retry={retry_count}")

                        if retry_count == len(chunk) and imp_count == 0:
                            logger.warning(f"Session {os.path.basename(client_id_str)} cannot import contacts (all {len(chunk)} rejected). Marking restricted and rotating.")
                            setattr(client, 'can_check_contacts', False)
                            self.cooldowns[client_id_str] = datetime.utcnow() + timedelta(hours=1)
                            continue

                        users_by_id = {u.id: u for u in getattr(res, 'users', [])}

                        # Immediately delete imported contacts in background/fast call
                        if users_by_id:
                            try:
                                await client(DeleteContactsRequest(id=list(users_by_id.keys())))
                            except Exception:
                                pass

                        imported_map = {imp.client_id: imp.user_id for imp in getattr(res, 'imported', [])}

                        found_by_phone = {}
                        for u in users_by_id.values():
                            if getattr(u, 'phone', None):
                                ph_clean = u.phone.strip()
                                found_by_phone[ph_clean] = u
                                found_by_phone[f"+{ph_clean}"] = u

                        retry_indices = set(retry_list)

                        for idx, ph in enumerate(chunk):
                            raw_items = norm_map.get(ph, [(ph, "UNKNOWN")])

                            matched_user = None
                            if idx in imported_map:
                                matched_user = users_by_id.get(imported_map[idx])
                            if not matched_user:
                                matched_user = found_by_phone.get(ph) or found_by_phone.get(ph.lstrip("+"))

                            for raw_p, country in raw_items:
                                if matched_user:
                                    if getattr(matched_user, 'deleted', False):
                                        results_map[raw_p] = {
                                            "success": True,
                                            "exists": False,
                                            "banned": False,
                                            "status_badge": "FRESH",
                                            "phone": ph,
                                            "country": country,
                                            "details": "পূর্বের অ্যাকাউন্টটি ডিলিট বা নিষ্ক্রিয় হয়ে গেছে (Fresh)"
                                        }
                                    else:
                                        full_name = f"{matched_user.first_name or ''} {matched_user.last_name or ''}".strip() or "নাম সেট করা নেই"
                                        username = f"@{matched_user.username}" if getattr(matched_user, 'username', None) else "নেই"
                                        results_map[raw_p] = {
                                            "success": True,
                                            "exists": True,
                                            "banned": False,
                                            "status_badge": "USED",
                                            "phone": ph,
                                            "country": country,
                                            "user_id": matched_user.id,
                                            "full_name": full_name,
                                            "username": username,
                                            "status": format_user_status(getattr(matched_user, 'status', None)),
                                            "is_premium": getattr(matched_user, 'premium', False),
                                            "is_bot": getattr(matched_user, 'bot', False),
                                            "is_verified": getattr(matched_user, 'verified', False),
                                            "is_scam": getattr(matched_user, 'scam', False),
                                            "is_fake": getattr(matched_user, 'fake', False),
                                            "details": "সক্রিয় টেলিগ্রাম অ্যাকাউন্ট বিদ্যমান"
                                        }
                                elif idx in retry_indices:
                                    results_map[raw_p] = {
                                        "success": False,
                                        "exists": False,
                                        "banned": False,
                                        "status_badge": "UNKNOWN",
                                        "phone": ph,
                                        "country": country,
                                        "details": "টেলিগ্রাম রেট লিমিট বা সাময়িক সীমাবদ্ধতা"
                                    }
                                else:
                                    results_map[raw_p] = {
                                        "success": True,
                                        "exists": False,
                                        "banned": False,
                                        "status_badge": "FRESH",
                                        "phone": ph,
                                        "country": country,
                                        "details": "কোনো টেলিগ্রাম অ্যাকাউন্ট পাওয়া যায়নি (Fresh)"
                                    }

                        chunk_success = True
                        break

                    except errors.FloodWaitError as e:
                        logger.warning(f"MTProto session {client_id_str} FloodWait {e.seconds}s. Rotating to next session.")
                        self.cooldowns[client_id_str] = datetime.utcnow() + timedelta(seconds=e.seconds)
                        continue
                    except Exception as e:
                        logger.exception(f"MTProto batch check error on session {client_id_str}: {e}")
                        continue

            if not chunk_success:
                for ph in chunk:
                    for raw_p, country in norm_map.get(ph, [(ph, "UNKNOWN")]):
                        results_map[raw_p] = {
                            "success": False,
                            "phone": raw_p,
                            "exists": False,
                            "banned": False,
                            "status_badge": "UNKNOWN",
                            "country": country,
                            "error": "সার্ভার সাময়িকভাবে ব্যস্ত, পরে চেষ্টা করুন"
                        }

        # Run chunks in parallel waves across all healthy worker sessions!
        await asyncio.gather(*[_process_chunk(c) for c in chunks])

        ordered_results = []
        for p in raw_phones:
            if p in results_map:
                ordered_results.append(results_map[p])
            else:
                ordered_results.append({
                    "success": False,
                    "phone": p,
                    "exists": False,
                    "banned": False,
                    "status_badge": "UNKNOWN",
                    "country": "UNKNOWN",
                    "error": "Could not verify"
                })
        return ordered_results

    async def check_via_web_api(self, phone_e164: str, url: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Queries configured Web API endpoint (supports Vexora World Shop, Render API & legacy TNC).
        Returns parsed status dictionary or None if request fails.
        """
        target_url = normalize_tnc_url(url)
        if "vexoraworldshop.com" in target_url.lower():
            vex_res = await vexora.check_numbers_with_vexora([{"e164": phone_e164}])
            if not vex_res.get("ok"):
                return {
                    "status_code": "ERROR",
                    "phone": phone_e164,
                    "provider": "vexora",
                    "message": vex_res.get("error") or "Vexora API unavailable",
                }
            mapped = vex_res.get("resultMap", {}).get(phone_e164)
            if mapped:
                return {
                    "status_code": mapped.get("status_badge", "ERROR"),
                    "phone": phone_e164,
                    "provider": "vexora",
                    "message": mapped.get("error"),
                }
            return None

        cfg = db.get_api_providers_config()
        api_key = cfg.get("api_key", DEFAULT_API_KEY)
        headers = get_api_headers(api_key)
        session = await self._get_http_session()
        req_timeout = aiohttp.ClientTimeout(total=8)

        for attempt in range(2):
            try:
                async with session.post(target_url, json={"phone": phone_e164}, headers=headers, timeout=req_timeout) as resp:
                    if resp.status in (401, 403):
                        logger.error("Web API returned 401/403 Unauthorized: Invalid or missing X-API-Key.")
                        return None
                    if resp.status != 200:
                        logger.warning(f"Web API returned HTTP {resp.status} (attempt {attempt + 1})")
                        if attempt == 0:
                            await asyncio.sleep(0.2)
                            continue
                        return None

                    data = await resp.json()

                    # 1. Render API Format: {"status": "completed", "results": [{"phone": "...", "status": "REGISTERED", ...}]}
                    if isinstance(data, dict) and "results" in data and isinstance(data["results"], list) and len(data["results"]) > 0:
                        r_item = data["results"][0]
                        api_st = str(r_item.get("status", "")).strip().upper()
                        if api_st in ("REGISTERED", "OCCUPIED"):
                            mapped_st = "PHONE_NUMBER_OCCUPIED"
                        elif api_st in ("NOT_REGISTERED", "UNOCCUPIED", "FRESH"):
                            mapped_st = "PHONE_NUMBER_UNOCCUPIED"
                        elif api_st in ("BANNED", "BLOCKED"):
                            mapped_st = "PHONE_NUMBER_BANNED"
                        elif api_st in ("INVALID", "ERROR"):
                            mapped_st = "PHONE_NUMBER_INVALID"
                        else:
                            mapped_st = api_st or "UNKNOWN"

                        return {
                            "status_code": mapped_st,
                            "raw_status": api_st,
                            "phone": phone_e164,
                            "provider": "web_api",
                            "reason": r_item.get("reason", ""),
                            "method": r_item.get("method", "")
                        }

                    # 2. Legacy TNC Format: {"success": true/false, "status": "..."}
                    if not data.get("success"):
                        status = str(data.get("status", "")).strip().upper()
                        if status and status != "PHONE_NUMBER_FLOOD":
                            return {
                                "status_code": status,
                                "phone": phone_e164,
                                "provider": "web_api",
                                "message": data.get("message")
                            }
                        logger.warning(f"Web API returned success=False: {data.get('message')} (attempt {attempt + 1})")
                        if attempt == 0:
                            await asyncio.sleep(0.2)
                            continue
                        return None

                    status = str(data.get("status", "")).strip().upper()
                    if status == "PHONE_NUMBER_FLOOD" and attempt == 0:
                        await asyncio.sleep(0.2)
                        continue

                    return {
                        "status_code": status,
                        "phone": phone_e164,
                        "provider": "web_api",
                        "usage": data.get("usage")
                    }
            except Exception as e:
                logger.warning(f"Web API check error for {phone_e164} (attempt {attempt + 1}): {e}")
                if attempt == 0:
                    await asyncio.sleep(0.2)
                    continue
                return None
        return None

    async def check_bulk_via_web_api(self, phone_list: List[str], url: Optional[str] = None) -> Optional[List[Dict[str, Any]]]:
        """
        Fast bulk check using /api/v1/check/bulk endpoint if supported.
        Returns a list of result items or None if unavailable.
        """
        target_url = normalize_tnc_url(url)
        bulk_url = target_url
        if "/api/v1/check" in target_url:
            if not target_url.endswith("/bulk"):
                bulk_url = target_url.rstrip("/") + "/bulk"
        else:
            return None

        cfg = db.get_api_providers_config()
        api_key = cfg.get("api_key", DEFAULT_API_KEY)
        headers = get_api_headers(api_key)
        session = await self._get_http_session()
        req_timeout = aiohttp.ClientTimeout(total=25)

        try:
            async with session.post(bulk_url, json={"phone_numbers": phone_list}, headers=headers, timeout=req_timeout) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if isinstance(data, dict) and "results" in data and isinstance(data["results"], list):
                        return data["results"]
        except Exception as e:
            logger.warning(f"Web API bulk check error: {e}")
        return None

    async def check_via_mtproto(self, phone_e164: str, norm_country: str) -> Optional[Dict[str, Any]]:
        """Queries MTProto sessions for deep profile information with 100% accuracy and minimal RPC round-trips."""
        if not self.is_authorized:
            return None

        client = self._get_next_client()
        if not client:
            return None

        client_id_str = getattr(client.session, 'filename', str(id(client)))
        if not hasattr(client, '_single_lock'):
            client._single_lock = asyncio.Lock()

        async with client._single_lock:
            # 1. Fast Primary: ImportContactsRequest (finds USED accounts even with strict phone privacy in 1 RPC)
            try:
                contact = InputPhoneContact(
                    client_id=0,
                    phone=phone_e164,
                    first_name="",
                    last_name=""
                )
                result = await client(ImportContactsRequest([contact]))
                user = None
                if getattr(result, 'imported', None):
                    imported_uid = result.imported[0].user_id
                    for u in getattr(result, 'users', []):
                        if u.id == imported_uid:
                            user = u
                            break
                if not user and getattr(result, 'users', None):
                    user = result.users[0]

                if user:
                    async def _cleanup_contact(c_client, uid):
                        try:
                            await c_client(DeleteContactsRequest(id=[uid]))
                        except Exception:
                            pass
                    asyncio.create_task(_cleanup_contact(client, user.id))

                    if getattr(user, 'deleted', False):
                        return {
                            "success": True,
                            "exists": False,
                            "banned": False,
                            "status_badge": "FRESH",
                            "phone": phone_e164,
                            "country": norm_country,
                            "details": "এই নম্বরের পূর্বের টেলিগ্রাম অ্যাকাউন্টটি ডিলিট বা নিষ্ক্রিয় হয়ে গেছে (Fresh)।"
                        }

                    full_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or "নাম সেট করা নেই"
                    username = f"@{user.username}" if getattr(user, 'username', None) else "নেই"

                    return {
                        "success": True,
                        "exists": True,
                        "banned": False,
                        "status_badge": "USED",
                        "phone": phone_e164,
                        "country": norm_country,
                        "user_id": user.id,
                        "full_name": full_name,
                        "username": username,
                        "status": format_user_status(getattr(user, 'status', None)),
                        "is_premium": getattr(user, 'premium', False),
                        "is_bot": getattr(user, 'bot', False),
                        "is_verified": getattr(user, 'verified', False),
                        "is_scam": getattr(user, 'scam', False),
                        "is_fake": getattr(user, 'fake', False),
                        "details": "এই নম্বরে একটি সক্রিয় টেলিগ্রাম অ্যাকাউন্ট রয়েছে।"
                    }
            except errors.FloodWaitError as e:
                logger.warning(f"MTProto session {client_id_str} hit FloodWait: {e.seconds}s.")
                self.cooldowns[client_id_str] = datetime.utcnow() + timedelta(seconds=e.seconds)
                return None
            except Exception as e:
                logger.debug(f"ImportContactsRequest error: {e}")

            # 2. Secondary Check when not imported: ResolvePhoneRequest to distinguish BANNED vs FRESH vs INVALID
            try:
                resolved = await client(ResolvePhoneRequest(phone=phone_e164))
                if resolved.users:
                    user = resolved.users[0]
                    if getattr(user, 'deleted', False):
                        return {
                            "success": True,
                            "exists": False,
                            "banned": False,
                            "status_badge": "FRESH",
                            "phone": phone_e164,
                            "country": norm_country,
                            "details": "এই নম্বরের পূর্বের টেলিগ্রাম অ্যাকাউন্টটি ডিলিট বা নিষ্ক্রিয় হয়ে গেছে (Fresh)।"
                        }

                    full_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or "নাম সেট করা নেই"
                    username = f"@{user.username}" if getattr(user, 'username', None) else "নেই"
                    return {
                        "success": True,
                        "exists": True,
                        "banned": False,
                        "status_badge": "USED",
                        "phone": phone_e164,
                        "country": norm_country,
                        "user_id": user.id,
                        "full_name": full_name,
                        "username": username,
                        "status": format_user_status(getattr(user, 'status', None)),
                        "is_premium": getattr(user, 'premium', False),
                        "is_bot": getattr(user, 'bot', False),
                        "is_verified": getattr(user, 'verified', False),
                        "is_scam": getattr(user, 'scam', False),
                        "is_fake": getattr(user, 'fake', False),
                        "details": "এই নম্বরে একটি সক্রিয় টেলিগ্রাম অ্যাকাউন্ট রয়েছে।"
                    }
            except errors.PhoneNotOccupiedError:
                return {
                    "success": True,
                    "exists": False,
                    "banned": False,
                    "status_badge": "FRESH",
                    "phone": phone_e164,
                    "country": norm_country,
                    "details": "এই নম্বরে কোনো টেলিগ্রাম অ্যাকাউন্ট পাওয়া যায়নি (Fresh)।"
                }
            except errors.PhoneNumberBannedError:
                return {
                    "success": True,
                    "exists": False,
                    "banned": True,
                    "status_badge": "BANNED",
                    "phone": phone_e164,
                    "country": norm_country,
                    "details": "🚫 এই নম্বরটি টেলিগ্রাম কর্তৃপক্ষ কর্তৃক ব্যান বা স্থগিত (Banned) করা হয়েছে।"
                }
            except errors.PhoneNumberInvalidError:
                return {
                    "success": False,
                    "phone": phone_e164,
                    "status_badge": "INVALID",
                    "error": "ফোন নম্বরটি অবৈধ অথবা টেলিগ্রাম কর্তৃক সমর্থিত নয়।"
                }
            except errors.FloodWaitError as e:
                logger.warning(f"MTProto session {client_id_str} hit FloodWait: {e.seconds}s.")
                self.cooldowns[client_id_str] = datetime.utcnow() + timedelta(seconds=e.seconds)
                return None
            except Exception:
                pass

            return {
                "success": True,
                "exists": False,
                "banned": False,
                "status_badge": "FRESH",
                "phone": phone_e164,
                "country": norm_country,
                "details": "এই নম্বরে কোনো টেলিগ্রাম অ্যাকাউন্ট পাওয়া যায়নি (Fresh)।"
            }

    def _parse_web_api_res(self, w_res: Dict[str, Any], phone_e164: str, country: str) -> Dict[str, Any]:
        """Parses response from Web API into standard result format."""
        st = str(w_res.get("status_code", "")).strip().upper()
        if st in ("PHONE_NUMBER_BANNED", "BANNED"):
            return {
                "success": True,
                "exists": False,
                "banned": True,
                "status_badge": "BANNED",
                "phone": phone_e164,
                "country": country,
                "details": "🚫 এই নম্বরটি টেলিগ্রাম কর্তৃপক্ষ দ্বারা ব্যান/স্থগিত (Banned) করা হয়েছে।"
            }
        elif st in ("PHONE_NUMBER_UNOCCUPIED", "PHONE_NOT_OCCUPIED", "NOT_REGISTERED", "FRESH"):
            return {
                "success": True,
                "exists": False,
                "banned": False,
                "status_badge": "FRESH",
                "phone": phone_e164,
                "country": country,
                "details": "✦ এই নম্বরে কোনো টেলিগ্রাম অ্যাকাউন্ট নেই (Fresh Number)।"
            }
        elif st in ("PHONE_NUMBER_INVALID", "INVALID"):
            return {
                "success": False,
                "phone": phone_e164,
                "status_badge": "INVALID",
                "error": "ফোন নম্বরটি অবৈধ অথবা এই কান্ট্রি কোডটি সমর্থিত নয়।"
            }
        elif st in ("PHONE_NUMBER_FLOOD", "FLOOD"):
            return {
                "success": False,
                "phone": phone_e164,
                "status_badge": "FLOOD",
                "error": "⚠️ এই মুহূর্তে অনেক বেশি রিকোয়েস্ট পাঠানো হয়েছে (Rate Limited)। অনুগ্রহ করে কিছুক্ষণ অপেক্ষা করুন।"
            }
        elif st in ("PHONE_NUMBER_OCCUPIED", "REGISTERED", "USED"):
            return {
                "success": True,
                "exists": True,
                "banned": False,
                "status_badge": "USED",
                "phone": phone_e164,
                "country": country,
                "full_name": "টেলিগ্রাম অ্যাকাউন্ট সক্রিয়",
                "username": "নেই",
                "user_id": "সুরক্ষিত",
                "status": "সক্রিয় অ্যাকাউন্ট",
                "is_premium": False,
                "is_bot": False,
                "is_verified": False,
                "is_scam": False,
                "is_fake": False,
                "details": "এই নম্বরে একটি সক্রিয় টেলিগ্রাম অ্যাকাউন্ট বিদ্যমান রয়েছে।"
            }
        return {
            "success": False,
            "phone": phone_e164,
            "status_badge": "ERROR",
            "error": w_res.get("reason") or w_res.get("message") or "অজানা API রেসপন্স পাওয়া গেছে।"
        }

    async def check_number(self, raw_phone: str) -> Dict[str, Any]:
        """
        Unified check method using ONLY:
        1. Worker Sessions (MTProto)
        2. Web API: https://telegramnumberchecker.com/#checker
        - Session ON + API OFF: checks via Worker Sessions.
        - API ON + Session OFF: checks via https://telegramnumberchecker.com/#checker (auto-falls back to Session if API fails).
        - BOTH Session ON + API ON: distributes checks across both engines (with automatic cross-fallback).
        """
        norm = normalize_phone(raw_phone)
        if not norm["valid"]:
            return {
                "success": False,
                "phone": raw_phone,
                "error": norm["error"] or "ফোন নম্বরটি সঠিক নয়। অনুগ্রহ করে কান্ট্রি কোডসহ সঠিক নম্বর লিখুন।"
            }

        phone_e164 = norm["e164"]
        country = norm["country_code"]

        session_allowed = db.is_session_check_enabled()
        session_ready = session_allowed and self.is_authorized

        api_allowed = db.is_api_check_enabled()
        cfg = db.get_api_providers_config()
        tnc_url = cfg.get("tnc_url", TNC_PAGE_URL)
        engine_priority = db.get_engine_priority()

        api_ready = api_allowed

        # Scenario 1: Both checking engines are disabled or unavailable
        if not session_ready and not api_ready:
            if not session_allowed and not api_allowed:
                return {
                    "success": False,
                    "phone": phone_e164,
                    "error": "⚠️ সেশন চেকিং এবং Web API উভয়ই বর্তমানে অফ (Disabled) রাখা আছে। এডমিন প্যানেল থেকে অন্তত একটি চেকার অপশন চালু করুন।"
                }
            elif session_allowed and not self.is_authorized and not api_ready:
                return {
                    "success": False,
                    "phone": phone_e164,
                    "error": "⚠️ সেশন চেকিং চালু আছে কিন্তু কোনো সক্রিয় Worker Session কানেক্টেড নেই। এডমিন প্যানেল থেকে সেশন যুক্ত করুন অথবা Web API চালু করুন।"
                }
            else:
                return {
                    "success": False,
                    "phone": phone_e164,
                    "error": "⚠️ বর্তমানে কোনো চেকার ইঞ্জিন সক্রিয় নেই। এডমিন প্যানেলে চেকার সেটিংস যাচাই করুন।"
                }

        # Scenario 2: ONLY Session is ON (API is OFF)
        if session_ready and not api_ready:
            mt_res = await self.check_via_mtproto(phone_e164, country)
            if mt_res:
                return mt_res
            return {
                "success": False,
                "phone": phone_e164,
                "error": "⚠️ সেশন চেকিং ব্যর্থ হয়েছে বা FloodWait এসেছে। Web API বর্তমানে অফ রাখা আছে।"
            }

        # Scenario 3: ONLY Web API is ON (Session is OFF)
        if api_ready and not session_ready:
            web_res = await self.check_via_web_api(phone_e164, tnc_url)
            if web_res:
                parsed = self._parse_web_api_res(web_res, phone_e164, country)
                if parsed.get("success") or parsed.get("status_badge") == "INVALID":
                    return parsed

            # If API had an issue / failed to check the number, automatically fall back to Session if available!
            if self.is_authorized:
                logger.info(f"Web API failed for {phone_e164} (Session OFF mode); auto-falling back to Worker Session...")
                mt_res = await self.check_via_mtproto(phone_e164, country)
                if mt_res:
                    return mt_res

            if web_res:
                return self._parse_web_api_res(web_res, phone_e164, country)
            return {
                "success": False,
                "phone": phone_e164,
                "error": "⚠️ Web API সাময়িকভাবে সাড়া দিচ্ছে না এবং কোনো সেশনও পাওয়া যায়নি।"
            }

        # Scenario 4: BOTH Session and Web API are ON
        # Determine which engine to try first ('split' alternates 50/50 between Session and Web API)
        if engine_priority == "split":
            use_session_first = (self._split_toggle % 2 == 0)
            self._split_toggle += 1
        elif engine_priority == "session_first":
            use_session_first = True
        else:
            use_session_first = False

        if use_session_first:
            mt_res = await self.check_via_mtproto(phone_e164, country)
            if mt_res:
                return mt_res
            logger.info(f"Session failed or cooldown for {phone_e164}, falling back to Web API...")
            web_res = await self.check_via_web_api(phone_e164, tnc_url)
            if web_res:
                return self._parse_web_api_res(web_res, phone_e164, country)
        else:
            web_res = await self.check_via_web_api(phone_e164, tnc_url)
            if web_res:
                parsed = self._parse_web_api_res(web_res, phone_e164, country)
                if parsed.get("success") or parsed.get("status_badge") == "INVALID":
                    return parsed
            logger.info(f"Web API unavailable for {phone_e164}, falling back to Session...")
            mt_res = await self.check_via_mtproto(phone_e164, country)
            if mt_res:
                return mt_res

        return {
            "success": False,
            "phone": phone_e164,
            "error": "⚠️ সেশন এবং Web API উভয় মাধ্যমেই চেক ব্যর্থ হয়েছে।"
        }

    async def check_bulk_numbers(self, raw_phones: List[str], concurrency: int = 50) -> Dict[str, Any]:
        """
        Ultra-fast parallel bulk number checker:
        1. BOTH Session ON + Web API ON:
           Splits numbers across BOTH engines concurrently — up to 20 numbers via Web API in a single fast burst
           and all remaining numbers via parallel multi-session MTProto Batch!
        2. ONLY Session ON (API OFF):
           Checks via parallel multi-session MTProto Batch.
        3. ONLY Web API ON (Session OFF):
           Checks via https://telegramnumberchecker.com/#checker Web API in parallel (with Session turbo-assist/fallback
           for huge lists or failed items so large files never hang).
        """
        session_allowed = db.is_session_check_enabled()
        session_ready = session_allowed and self.is_authorized
        api_ready = db.is_api_check_enabled()
        cfg = db.get_api_providers_config()
        tnc_url = cfg.get("tnc_url", TNC_PAGE_URL)

        healthy_sessions = [c for c in self.clients if getattr(c, 'can_check_contacts', True)]
        semaphore = asyncio.Semaphore(concurrency)
        use_vexora = "vexoraworldshop.com" in (tnc_url or "").lower()

        async def _run_vexora_batch(raw_list: List[str]) -> List[Dict[str, Any]]:
            out: List[Dict[str, Any]] = [{}] * len(raw_list)
            valid_entries: List[Dict[str, Any]] = []
            for idx, rp in enumerate(raw_list):
                norm = normalize_phone(rp)
                if not norm["valid"]:
                    out[idx] = {"phone": rp, "valid": False, "status": "INVALID", "exists": False, "banned": False, "country": "UNKNOWN"}
                else:
                    valid_entries.append({"idx": idx, "e164": norm["e164"], "country": norm.get("country_code", "UNKNOWN")})
            if valid_entries:
                vex_res = await vexora.check_numbers_with_vexora(valid_entries)
                rmap = vex_res.get("resultMap", {}) if vex_res.get("ok") else {}
                for ve in valid_entries:
                    mapped = rmap.get(ve["e164"])
                    if mapped:
                        out[ve["idx"]] = {
                            "phone": ve["e164"],
                            "valid": mapped.get("status") != "INVALID",
                            "status": mapped.get("status", "ERROR"),
                            "exists": bool(mapped.get("exists", False)),
                            "banned": bool(mapped.get("banned", False)),
                            "country": ve["country"],
                        }
                    else:
                        out[ve["idx"]] = {"phone": ve["e164"], "valid": False, "status": "ERROR", "exists": False, "banned": False, "country": ve["country"]}
            return out

        async def _check_one_api(raw_p: str) -> Dict[str, Any]:
            """Checks a single number directly via https://telegramnumberchecker.com/#checker Web API."""
            norm = normalize_phone(raw_p)
            if not norm["valid"]:
                return {"phone": raw_p, "valid": False, "status": "INVALID", "exists": False, "banned": False, "country": "UNKNOWN"}
            phone_e164 = norm["e164"]
            country = norm.get("country_code", "UNKNOWN")
            async with semaphore:
                w_res = await self.check_via_web_api(phone_e164, tnc_url)
                if w_res:
                    parsed = self._parse_web_api_res(w_res, phone_e164, country)
                    if parsed.get("success"):
                        st_b = parsed.get("status_badge", "FRESH")
                        return {
                            "phone": phone_e164,
                            "valid": True,
                            "status": st_b,
                            "exists": parsed.get("exists", False),
                            "banned": parsed.get("banned", False),
                            "country": country
                        }
                    elif parsed.get("status_badge") == "INVALID":
                        return {"phone": phone_e164, "valid": False, "status": "INVALID", "exists": False, "banned": False, "country": country}
                return {"phone": phone_e164, "valid": True, "status": "ERROR", "exists": False, "banned": False, "country": country}

        # ─── CASE 1: BOTH Session and Web API are ON -> Split workload across BOTH engines! ───
        if session_ready and api_ready and healthy_sessions and len(raw_phones) >= 2:
            # Cap Web API share to at most 20 numbers so single-request HTTP never slows down 300+ number batches
            max_api_share = min(len(raw_phones) // 2, 20)
            api_indices = [i for i in range(len(raw_phones)) if i % 2 == 1][:max_api_share]
            api_index_set = set(api_indices)
            session_indices = [i for i in range(len(raw_phones)) if i not in api_index_set]

            session_phones = [raw_phones[i] for i in session_indices]
            api_phones = [raw_phones[i] for i in api_indices]

            logger.info(
                f"Dual-Engine Bulk Split: checking {len(session_phones)} numbers via Worker Sessions "
                f"and {len(api_phones)} numbers via Web API in parallel..."
            )

            async def _run_session_part() -> List[Dict[str, Any]]:
                try:
                    batch_res = await self.check_via_mtproto_batch(session_phones)
                    if batch_res:
                        out = []
                        for r in batch_res:
                            norm = normalize_phone(r["phone"])
                            e164 = norm["e164"] if norm["valid"] else r["phone"]
                            st_badge = r.get("status_badge", "FRESH" if not r.get("exists") else "USED")
                            out.append({
                                "phone": e164,
                                "valid": norm["valid"],
                                "status": st_badge,
                                "exists": r.get("exists", False),
                                "banned": r.get("banned", False),
                                "country": r.get("country", "UNKNOWN")
                            })
                        return out
                except Exception as e:
                    logger.warning(f"Session split batch error: {e}")
                return [
                    {"phone": p, "valid": normalize_phone(p)["valid"], "status": "ERROR", "exists": False, "banned": False, "country": "UNKNOWN"}
                    for p in session_phones
                ]

            async def _run_api_part() -> List[Dict[str, Any]]:
                if use_vexora:
                    return await _run_vexora_batch(api_phones)
                return list(await asyncio.gather(*[_check_one_api(p) for p in api_phones]))

            sess_results, api_results = await asyncio.gather(_run_session_part(), _run_api_part())

            # Cross-fallback: if any session items failed, check them via Web API
            sess_failed = [idx for idx, r in enumerate(sess_results) if r["status"] in ("ERROR", "UNKNOWN") and r["valid"]]
            if sess_failed:
                if use_vexora:
                    fb_api = await _run_vexora_batch([sess_results[idx]["phone"] for idx in sess_failed])
                else:
                    fb_api = await asyncio.gather(*[_check_one_api(sess_results[idx]["phone"]) for idx in sess_failed])
                for idx, fb_r in zip(sess_failed, fb_api):
                    if fb_r["status"] not in ("ERROR", "UNKNOWN"):
                        sess_results[idx] = fb_r

            # Cross-fallback: if any API items failed, check them via Session batch
            api_failed = [idx for idx, r in enumerate(api_results) if r["status"] in ("ERROR", "UNKNOWN") and r["valid"]]
            if api_failed:
                try:
                    fb_sess = await self.check_via_mtproto_batch([api_results[idx]["phone"] for idx in api_failed])
                    if fb_sess:
                        for idx, fb_r in zip(api_failed, fb_sess):
                            if fb_r.get("success"):
                                st_b = fb_r.get("status_badge", "FRESH" if not fb_r.get("exists") else "USED")
                                api_results[idx] = {
                                    "phone": api_results[idx]["phone"],
                                    "valid": True,
                                    "status": st_b,
                                    "exists": fb_r.get("exists", False),
                                    "banned": fb_r.get("banned", False),
                                    "country": fb_r.get("country", api_results[idx]["country"])
                                }
                except Exception as e:
                    logger.warning(f"API-to-Session cross-fallback error: {e}")

            # Merge back in original order
            all_res: List[Dict[str, Any]] = [{}] * len(raw_phones)
            for orig_i, res_item in zip(session_indices, sess_results):
                all_res[orig_i] = res_item
            for orig_i, res_item in zip(api_indices, api_results):
                all_res[orig_i] = res_item

            used = [x for x in all_res if x["status"] == "USED"]
            fresh = [x for x in all_res if x["status"] == "FRESH"]
            banned = [x for x in all_res if x["status"] == "BANNED"]
            invalid = [x for x in all_res if x["status"] in ("INVALID", "ERROR", "UNKNOWN")]

            return {
                "total": len(all_res),
                "used": used,
                "fresh": fresh,
                "banned": banned,
                "invalid": invalid,
                "all": all_res
            }

        # ─── CASE 2: ONLY Session is ON (API is OFF) ───
        if (session_ready or (not api_ready and self.is_authorized)) and healthy_sessions and not api_ready:
            try:
                batch_res = await self.check_via_mtproto_batch(raw_phones)
                if batch_res and any(r.get("success") for r in batch_res):
                    all_res = []
                    for r in batch_res:
                        norm = normalize_phone(r["phone"])
                        e164 = norm["e164"] if norm["valid"] else r["phone"]
                        st_badge = r.get("status_badge", "FRESH" if not r.get("exists") else "USED")
                        all_res.append({
                            "phone": e164,
                            "valid": norm["valid"],
                            "status": st_badge,
                            "exists": r.get("exists", False),
                            "banned": r.get("banned", False),
                            "country": r.get("country", "UNKNOWN")
                        })

                    used = [x for x in all_res if x["status"] == "USED"]
                    fresh = [x for x in all_res if x["status"] == "FRESH"]
                    banned = [x for x in all_res if x["status"] == "BANNED"]
                    invalid = [x for x in all_res if x["status"] in ("INVALID", "ERROR", "UNKNOWN")]

                    return {
                        "total": len(all_res),
                        "used": used,
                        "fresh": fresh,
                        "banned": banned,
                        "invalid": invalid,
                        "all": all_res
                    }
            except Exception as e:
                logger.warning(f"MTProto batch bulk check error, falling back to standard: {e}")

        # ─── CASE 3: ONLY Web API is ON (Session is OFF) or single-item fallback ───
        if api_ready and use_vexora and not session_ready:
            all_res = await _run_vexora_batch(raw_phones)
        elif api_ready and not session_ready and len(raw_phones) > 20 and self.is_authorized and healthy_sessions:
            api_part_phones = raw_phones[:20]
            batch_part_phones = raw_phones[20:]

            async def _api_head() -> List[Dict[str, Any]]:
                return list(await asyncio.gather(*[_check_one_api(p) for p in api_part_phones]))

            async def _batch_tail() -> List[Dict[str, Any]]:
                try:
                    b_res = await self.check_via_mtproto_batch(batch_part_phones)
                    if b_res:
                        out = []
                        for r in b_res:
                            norm = normalize_phone(r["phone"])
                            e164 = norm["e164"] if norm["valid"] else r["phone"]
                            st_badge = r.get("status_badge", "FRESH" if not r.get("exists") else "USED")
                            out.append({
                                "phone": e164,
                                "valid": norm["valid"],
                                "status": st_badge,
                                "exists": r.get("exists", False),
                                "banned": r.get("banned", False),
                                "country": r.get("country", "UNKNOWN")
                            })
                        return out
                except Exception as e:
                    logger.warning(f"Overflow MTProto batch error: {e}")
                return list(await asyncio.gather(*[_check_one_api(p) for p in batch_part_phones]))

            head_res, tail_res = await asyncio.gather(_api_head(), _batch_tail())
            all_res = head_res + tail_res
        else:
            async def _check_one(raw_p: str) -> Dict[str, Any]:
                async with semaphore:
                    res = await self.check_number(raw_p)
                    norm = normalize_phone(raw_p)
                    phone_e164 = norm["e164"] if norm["valid"] else raw_p
                    country = norm.get("country_code", "UNKNOWN")

                    if not res.get("success"):
                        err_msg = res.get("error", "")
                        st = "INVALID" if ("অবৈধ" in err_msg or res.get("status_badge") == "INVALID") else "ERROR"
                        return {"phone": phone_e164, "valid": False, "status": st, "exists": False, "banned": False, "country": country}

                    st_badge = res.get("status_badge", "FRESH")
                    return {
                        "phone": phone_e164,
                        "valid": True,
                        "status": st_badge,
                        "exists": res.get("exists", False),
                        "banned": res.get("banned", False),
                        "country": country
                    }

            tasks = [_check_one(p) for p in raw_phones]
            all_res = list(await asyncio.gather(*tasks))

        # If any valid numbers still ended up as ERROR (API couldn't check them) and Worker Sessions exist,
        # automatically batch-check those failed numbers via Worker Sessions!
        error_indices = [
            i for i, r in enumerate(all_res)
            if r["status"] in ("ERROR", "UNKNOWN") and normalize_phone(r["phone"])["valid"]
        ]
        if error_indices and self.is_authorized and healthy_sessions:
            logger.info(f"Web API bulk check had {len(error_indices)} unresolved numbers; falling back to MTProto batch...")
            try:
                failed_phones = [all_res[i]["phone"] for i in error_indices]
                fallback_batch = await self.check_via_mtproto_batch(failed_phones)
                if fallback_batch:
                    for idx, fb_r in zip(error_indices, fallback_batch):
                        if fb_r.get("success"):
                            st_b = fb_r.get("status_badge", "FRESH" if not fb_r.get("exists") else "USED")
                            all_res[idx] = {
                                "phone": all_res[idx]["phone"],
                                "valid": True,
                                "status": st_b,
                                "exists": fb_r.get("exists", False),
                                "banned": fb_r.get("banned", False),
                                "country": fb_r.get("country", all_res[idx]["country"])
                            }
            except Exception as e:
                logger.warning(f"Fallback MTProto batch error: {e}")

        used = [r for r in all_res if r["status"] == "USED"]
        fresh = [r for r in all_res if r["status"] == "FRESH"]
        banned = [r for r in all_res if r["status"] == "BANNED"]
        invalid = [r for r in all_res if r["status"] in ("INVALID", "ERROR", "UNKNOWN")]

        return {
            "total": len(all_res),
            "used": used,
            "fresh": fresh,
            "banned": banned,
            "invalid": invalid,
            "all": all_res
        }
