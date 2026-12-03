"""
Telegram Number Checker Bot
Features:
- Free Web Provider API (telegramnumberchecker.com) + MTProto fallback
- Fast Concurrent Bulk Checking (1 to 200 numbers) & Document (.txt) Uploads
- Permanent Custom Reply Keyboard (English)
- Interactive Admin Panel with Buttons & Package Management (Edit Price/Credits)
- Automated Binance Pay Invoicing, Order ID Generation, and 1-Click Instant Approval
- SQLite Credit / Subscription / Dynamic Packages & Orders Management
"""

import sys
import os
import re
import io
import logging
import asyncio
from datetime import datetime
from typing import List, Dict, Tuple, Optional, Any
from telethon import TelegramClient, events, Button

# Ensure UTF-8 console output on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

import config
import database as db
import binance_pay
import emojis
from emojis import CustomMarkdownParser, get_country_flag, get_country_name
from checker import TelegramChecker, normalize_phone, test_tnc_connection
import vexora
import api_creator

# Logging setup
logging.basicConfig(
    format="%(asctime)s - [%(levelname)s] - %(name)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger("NumberCheckerBot")

# In-memory state tracking
admin_states: Dict[int, Tuple[str, Optional[str]]] = {}
user_states: Dict[int, Tuple[str, str]] = {}  # user_id -> (state_name, order_id)

# Global checker reference
global_checker: Optional[TelegramChecker] = None


def get_main_keyboard(user_id: Optional[int] = None, is_admin: bool = False):
    """
    Returns permanent reply keyboard buttons dynamically tailored for:
    1. Admin -> Full access (Check Numbers, Profile, Output Settings, Help, Admin Panel)
    2. Active User (credits > 0 or active subscription) -> (Check Numbers, Profile, Output Settings, Help) [Buy Plan is HIDDEN]
    3. New User (has not claimed free trial, credits <= 0) -> (Free Trial, Buy Plan, Help) [Check Numbers is LOCKED]
    4. Expired User (has claimed trial, credits <= 0) -> (Buy Plan, Profile, Help) [Check Numbers is LOCKED]
    """
    if is_admin:
        return [
            [Button.text("🔍 Check Numbers", resize=True)],
            [Button.text("📊 My Profile", resize=True), Button.text("⚙️ Output Settings", resize=True)],
            [Button.text("📖 Help & Guide", resize=True), Button.text("👑 Admin Panel", resize=True)]
        ]

    if user_id is None:
        return [
            [Button.text("🔍 Check Numbers", resize=True)],
            [Button.text("🎁 Free Trial", resize=True), Button.text("💳 Buy Plan", resize=True)],
            [Button.text("📊 My Profile", resize=True), Button.text("⚙️ Output Settings", resize=True)],
            [Button.text("📖 Help & Guide", resize=True)]
        ]

    user_data = db.get_or_create_user(user_id)
    access = db.has_access_or_credits(user_id, is_admin=False)
    has_claimed = bool(user_data.get("has_claimed_trial"))

    # State 1: Active subscriber (credits > 0 or VIP/unlimited active)
    # Buy Plan is intentionally hidden from main keyboard so active users are not disturbed
    if access.get("allowed"):
        return [
            [Button.text("🔍 Check Numbers", resize=True)],
            [Button.text("📊 My Profile", resize=True), Button.text("⚙️ Output Settings", resize=True)],
            [Button.text("📖 Help & Guide", resize=True)]
        ]

    # State 2: New user (never claimed trial & 0 credits)
    # Checking options are locked until trial claimed or plan purchased
    if not has_claimed:
        trial_settings = db.get_free_trial_settings()
        if trial_settings.get("enabled"):
            return [
                [Button.text("🎁 Free Trial", resize=True), Button.text("💳 Buy Plan", resize=True)],
                [Button.text("📖 Help & Guide", resize=True)]
            ]
        else:
            return [
                [Button.text("💳 Buy Plan", resize=True)],
                [Button.text("📊 My Profile", resize=True), Button.text("📖 Help & Guide", resize=True)]
            ]

    # State 3: Expired user (claimed trial / subscription ended, 0 credits left)
    # Checking buttons disappear, only Buy Plan & Profile remain
    return [
        [Button.text("💳 Buy Plan", resize=True)],
        [Button.text("📊 My Profile", resize=True), Button.text("📖 Help & Guide", resize=True)]
    ]


def get_admin_inline_keyboard():
    """Returns interactive inline buttons for Admin Dashboard."""
    maint_mode = db.is_maintenance_mode()
    maint_btn_txt = "🛠️ Maint: 🟢 ON" if maint_mode else "🛠️ Maint: 🔴 OFF"
    return [
        [Button.inline("➕ Add Credits", data=b"admin_add_credits"), Button.inline("➖ Remove Credits", data=b"admin_rem_credits")],
        [Button.inline("⭐ Set VIP / Plan", data=b"admin_set_plan"), Button.inline("👤 User Details", data=b"admin_user_info")],
        [Button.inline("📱 Worker Sessions", data=b"admin_manage_sessions"), Button.inline("🔑 Login Code (OTP)", data=b"admin_otp_menu")],
        [Button.inline("🔐 2FA Password Reset", data=b"admin_2fa_menu"), Button.inline("📦 Manage Packages", data=b"admin_manage_pkgs")],
        [Button.inline("🌐 API Management", data=b"admin_manage_api"), Button.inline("⚙️ Check Engines", data=b"admin_manage_engine")],
        [Button.inline("🛠️ Create API Link & Token", data=b"admin_api_creator")],
        [Button.inline("💳 Payment Gateway", data=b"admin_manage_pay"), Button.inline("🎁 Trial Settings", data=b"admin_manage_trial")],
        [Button.inline("🛠️ Maintenance", data=b"admin_manage_maint"), Button.inline("👥 Manage Admins", data=b"admin_manage_admins")],
        [Button.inline("📊 User Analytics", data=b"admin_user_analytics"), Button.inline("📥 Export Users", data=b"admin_export_users")],
        [Button.inline("📢 Broadcast", data=b"admin_broadcast"), Button.inline("🔄 Reset Trial", data=b"admin_reset_trial_prompt")],
        [Button.inline("🧹 Clean Logs", data=b"admin_clean_logs"), Button.inline("🚫 Ban / Unban", data=b"admin_ban_user")],
        [Button.inline("🔄 Refresh Dashboard", data=b"admin_refresh")],
        [Button.inline("❌ Close Menu", data=b"admin_close")]
    ]


async def get_session_management_view(checker: TelegramChecker) -> Tuple[str, List[List[Button]]]:
    """Generates the Worker Sessions dashboard text and inline buttons with safe pagination."""
    sessions_info = await checker.get_sessions_info() if checker else []
    active_count = checker.total_sessions if checker else 0
    total_found = len(sessions_info)

    sess_enabled = db.is_session_check_enabled()
    sess_status_badge = "🟢 চালু (ON)" if sess_enabled else "🔴 বন্ধ (OFF)"

    session_lines = []
    delete_buttons = []
    quick_otp_buttons = []
    display_limit = 8
    for s in sessions_info[:display_limit]:
        s_name = s["name"]
        status_badge = s["status"]
        full_n = s["full_n" if "full_n" in s else "full_name"]
        phone = s["phone"]
        session_lines.append(f"• **{s_name}**: `{phone}` ({full_n}) — {status_badge}")
        delete_buttons.append(Button.inline(f"🗑️ {s_name[:12]}", data=f"admin_del_s_{s_name}".encode()))
        if s.get("is_online"):
            label_ph = phone if phone != "N/A" else s_name[:12]
            quick_otp_buttons.append(Button.inline(f"📩 OTP: {label_ph}", data=f"admin_get_otp_{s_name}".encode()))

    if total_found > display_limit:
        session_lines.append(f"• *... and {total_found - display_limit} more accounts active in pool.*")

    sess_text = "\n".join(session_lines) if session_lines else "• *No worker sessions configured yet.*"
    toggle_sess_txt = "🔴 Turn Session Check OFF" if sess_enabled else "🟢 Turn Session Check ON"

    text = (
        f"📱 {emojis.EMOJI_TG} **Telegram Worker Sessions (MTProto Pool)**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔘 **Session Checking Mode:** {sess_status_badge}\n"
        f"⚡ **Active Worker Clients:** `{active_count}` / `{total_found}`\n\n"
        f"📋 **Configured Worker Sessions:**\n"
        f"{sess_text}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔑 {emojis.EMOJI_LOCK} **Login Code (OTP) & 2FA Tools:**\n"
        f"• **OTP Retrieval:** View official {emojis.EMOJI_TG} Telegram login codes to log back into your phone.\n"
        "• **2FA Password Reset:** Start 7-day security reset for accounts with forgotten 2FA passwords!\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 **সেশন কন্ট্রোল নির্দেশিকা:**\n"
        "• **Session Check ON:** নম্বর যাচাইয়ের জন্য সেশন ব্যবহার করা হবে।\n"
        "• **Session Check OFF:** সেশন চেকিং বন্ধ থাকবে (API দিয়ে চেক করার সময় সেশন ব্যবহার হবে না)।"
    )

    buttons = [
        [
            Button.inline(toggle_sess_txt, data=b"admin_toggle_session_check"),
            Button.inline("⚙️ Engine Control", data=b"admin_manage_engine")
        ],
        [
            Button.inline("🔑 Get Login Code (OTP)", data=b"admin_otp_menu"),
            Button.inline("🔐 2FA Password Reset", data=b"admin_2fa_menu")
        ],
        [
            Button.inline("📥 Upload Sessions ZIP (.zip)", data=b"admin_upload_zip_guide"),
            Button.inline("➕ In-Bot Login", data=b"admin_add_session")
        ],
        [
            Button.inline("🔄 Reload / Refresh", data=b"admin_reload_sessions"),
            Button.inline("🗑️ Delete All Workers", data=b"admin_del_all_sessions")
        ]
    ]

    # Quick 1-click OTP buttons if pool has active sessions (up to 6)
    if quick_otp_buttons and len(quick_otp_buttons) <= 6:
        for i in range(0, len(quick_otp_buttons), 2):
            buttons.append(quick_otp_buttons[i:i+2])

    buttons.append([Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")])
    return text, buttons


async def get_otp_menu_view(checker: TelegramChecker, page: int = 0) -> Tuple[str, List[List[Button]]]:
    """Generates the Telegram Login Code (OTP) retrieval menu with pagination."""
    sessions_info = await checker.get_sessions_info() if checker else []
    active_sessions = [s for s in sessions_info if s.get("is_online")]
    total = len(active_sessions)
    page_size = 6
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))

    start_idx = page * page_size
    page_items = active_sessions[start_idx : start_idx + page_size]

    text = (
        "🔐 **Telegram Login Verification Code (OTP) Dashboard**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🟢 **Active Sessions Available:** `{total}`\n"
        f"📄 **Page:** `{page + 1}` / `{total_pages}`\n\n"
        "📱 **How to Log into Your Phone:**\n"
        "1. Open the Telegram app on your phone and enter your worker number.\n"
        "2. When Telegram says *'We sent code to your other device'*, click that session below.\n"
        "3. The bot reads the official message from Telegram (777000) and gives you the code!\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "👇 **Click an account below to view its login code:**"
    )

    buttons = []
    row = []
    for s in page_items:
        s_name = s["name"]
        full_n = s.get("full_name") or "Unnamed"
        ph = s["phone"] if s["phone"] != "N/A" else s_name
        label = f"📩 {ph} ({full_n[:8]})"
        row.append(Button.inline(label, data=f"admin_get_otp_{s_name}".encode()))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    # Pagination navigation
    nav_row = []
    if page > 0:
        nav_row.append(Button.inline("⬅️ Previous", data=f"admin_otp_page_{page - 1}".encode()))
    if page < total_pages - 1:
        nav_row.append(Button.inline("Next ➡️", data=f"admin_otp_page_{page + 1}".encode()))
    if nav_row:
        buttons.append(nav_row)

    buttons.append([
        Button.inline("🔍 Search by Phone Number", data=b"admin_otp_by_phone"),
        Button.inline("🔄 Refresh List", data=b"admin_otp_menu")
    ])
    buttons.append([
        Button.inline("📱 Back to Worker Sessions", data=b"admin_manage_sessions")
    ])

    return text, buttons


def format_otp_card(res: dict, identifier: str) -> Tuple[str, List[List[Button]]]:
    """Formats the OTP result into a clean, tap-to-copy card."""
    if not res.get("success"):
        text = (
            "⚠️ **Could Not Retrieve Login Code**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎯 **Target:** `{identifier}`\n"
            f"❌ **Error:** {res.get('error', 'Unknown error')}\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "💡 Ensure the account is connected and authorized in the worker pool."
        )
        buttons = [
            [Button.inline("🔄 Try Again", data=f"admin_get_otp_{identifier}".encode())],
            [Button.inline("🔙 Back to OTP List", data=b"admin_otp_menu")]
        ]
        return text, buttons

    phone = res.get("phone", "N/A")
    name = res.get("name", "Unnamed")
    sess_name = res.get("session_name", identifier)
    date_str = res.get("date", "Recently")
    code = res.get("code")

    if not res.get("found") or not code or code == "N/A":
        raw_msg = res.get("raw_text") or res.get("message") or "No login code messages found."
        text = (
            f"⏳ {emojis.EMOJI_TG} **No Login Code Received Yet**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 {emojis.EMOJI_PHONE} **Phone Number:** `{phone}`\n"
            f"👤 **Account:** `{name}`\n"
            f"📁 {emojis.EMOJI_DRIVE} **Session:** `{sess_name}`\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"ℹ️ Telegram {emojis.EMOJI_TG} has not delivered a new login code to this account yet.\n\n"
            "👉 **Steps to log in on your phone:**\n"
            f"1. Open Telegram app on your phone and enter `{phone}`.\n"
            "2. Telegram will send the login code to this active session.\n"
            "3. Tap the **🔄 Refresh Code** button below!\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"💬 {emojis.EMOJI_MSG} **Latest Message:**\n_{raw_msg[:250]}_"
        )
        buttons = [
            [Button.inline("🔄 Refresh Code", data=f"admin_get_otp_{sess_name}".encode())],
            [Button.inline("🔙 Back to OTP List", data=b"admin_otp_menu")]
        ]
        return text, buttons

    raw_text = res.get("raw_text", "")
    preview = raw_text.replace("\n", " ").strip()
    if len(preview) > 180:
        preview = preview[:180] + "..."

    text = (
        f"🎉 {emojis.EMOJI_TG} **Telegram Login Verification Code (OTP)**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📱 {emojis.EMOJI_PHONE} **Phone Number:** `{phone}`\n"
        f"👤 **Account Name:** `{name}`\n"
        f"📁 {emojis.EMOJI_DRIVE} **Worker Session:** `{sess_name}`\n"
        f"🕒 **Code Time:** `{date_str}`\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔑 {emojis.EMOJI_LOCK} **YOUR LOGIN CODE:**\n\n"
        f"👉  `{code}`  👈\n\n"
        "*(Tap on the code number above to copy it instantly)*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📩 {emojis.EMOJI_MSG} **Full Message from Telegram (777000):**\n"
        f"_{preview}_\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 *If you requested another new code, wait 3 seconds and tap Refresh:*"
    )

    buttons = [
        [Button.inline("🔄 Refresh Code", data=f"admin_get_otp_{sess_name}".encode())],
        [Button.inline("🔙 Back to OTP List", data=b"admin_otp_menu"), Button.inline("📱 Sessions", data=b"admin_manage_sessions")]
    ]
    return text, buttons


async def get_2fa_management_view(checker: TelegramChecker, page: int = 0) -> Tuple[str, List[List[Button]]]:
    """Generates the 2FA Password Reset dashboard with status badges and pagination."""
    sessions_2fa = await checker.get_all_sessions_2fa_info() if checker else []
    total = len(sessions_2fa)
    has_pwd_count = sum(1 for s in sessions_2fa if s.get("has_password"))
    pending_count = sum(1 for s in sessions_2fa if s.get("pending_reset"))
    clean_count = sum(1 for s in sessions_2fa if not s.get("has_password"))

    page_size = 6
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))

    start_idx = page * page_size
    page_items = sessions_2fa[start_idx : start_idx + page_size]

    text = (
        "🔐 **Telegram 2FA Password Reset (সেশন পাসওয়ার্ড রিসেট)**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚡ **Total Worker Sessions:** `{total}`\n"
        f"🔒 **With 2FA Password:** `{has_pwd_count}` accounts\n"
        f"⏳ **Pending 7-Day Reset:** `{pending_count}` accounts\n"
        f"🔓 **Clean (No Password):** `{clean_count}` accounts\n"
        f"📄 **Page:** `{page + 1}` / `{total_pages}`\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 **কিভাবে পাসওয়ার্ড রিসেট কাজ করে?**\n"
        "• আপনি যদি কোনো একাউন্টের টু-স্টেপ পাসওয়ার্ড ভুলে যান, এখান থেকে রিসেট রিকোয়েস্ট পাঠাতে পারবেন।\n"
        "• টেলিগ্রাম অফিসিয়াল **৭ দিনের সিকিউরিটি কাউন্টডাউন** শুরু করবে।\n"
        "• **৭ দিন পূর্ণ হওয়ার পর** পুরোনো পাসওয়ার্ডটি স্বয়ংক্রিয়ভাবে মুছে যাবে এবং আপনি নতুন পাসওয়ার্ড সেট করতে পারবেন!\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "👇 **নিচে যেকোনো অ্যাকাউন্টে ক্লিক করে রিসেট করুন:**"
    )

    buttons = []
    row = []
    for s in page_items:
        s_name = s["name"]
        ph = s["phone"] if s["phone"] != "N/A" else s_name
        if s.get("pending_reset"):
            days = s.get("days_left") or "7d"
            lbl = f"⏳ {ph} ({days})"
        elif s.get("has_password"):
            lbl = f"🔒 Reset: {ph}"
        else:
            lbl = f"🔓 Clean: {ph}"
        row.append(Button.inline(lbl, data=f"admin_2fa_card_{s_name}".encode()))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    # Pagination navigation
    nav_row = []
    if page > 0:
        nav_row.append(Button.inline("⬅️ Previous", data=f"admin_2fa_page_{page - 1}".encode()))
    if page < total_pages - 1:
        nav_row.append(Button.inline("Next ➡️", data=f"admin_2fa_page_{page + 1}".encode()))
    if nav_row:
        buttons.append(nav_row)

    # Bulk Reset & Search Options
    buttons.append([
        Button.inline("⚡ Reset ALL 2FA Accounts", data=b"admin_2fa_bulk_confirm"),
        Button.inline("🔍 Search by Phone", data=b"admin_2fa_by_phone")
    ])
    buttons.append([
        Button.inline("🔄 Refresh Status", data=b"admin_2fa_menu"),
        Button.inline("📱 Back to Sessions", data=b"admin_manage_sessions")
    ])

    return text, buttons


def format_2fa_single_card(status: dict, identifier: str) -> Tuple[str, List[List[Button]]]:
    """Formats the single session 2FA status card and available action buttons."""
    if not status.get("success"):
        text = (
            "⚠️ **2FA Status Check Failed**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎯 **Target:** `{identifier}`\n"
            f"❌ **Error:** {status.get('error', 'Unknown error')}\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "💡 Ensure the account is connected and authorized in the worker pool."
        )
        buttons = [
            [Button.inline("🔄 Try Again", data=f"admin_2fa_card_{identifier}".encode())],
            [Button.inline("🔙 Back to 2FA Menu", data=b"admin_2fa_menu")]
        ]
        return text, buttons

    phone = status.get("phone", "N/A")
    name = status.get("name", "Unnamed")
    sess_name = status.get("session_name", identifier)
    has_pwd = status.get("has_password", False)
    pending = status.get("pending_reset", False)
    until_date = status.get("pending_reset_date")
    days_left = status.get("days_left", "7 days")

    buttons = []

    if pending:
        # Reset is currently in progress!
        text = (
            f"⏳ {emojis.EMOJI_LOCK} **2FA Password Reset In Progress!**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 {emojis.EMOJI_PHONE} **Phone Number:** `{phone}`\n"
            f"👤 **Account:** `{name}`\n"
            f"📁 {emojis.EMOJI_DRIVE} **Session:** `{sess_name}`\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 **Reset Date:** `{until_date}`\n"
            f"⏱️ **Remaining Time:** `{days_left}`\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "ℹ️ টেলিগ্রামের ৭ দিনের সিকিউরিটি কাউন্টডাউন চলছে।\n"
            "এই সময়সীমা শেষ হওয়ার পর আপনি যেকোনো সময় নতুন পাসওয়ার্ড সেট করতে পারবেন!\n\n"
            "*(আপনি চাইলে নিচে থাকা বাটন দিয়ে রিকোয়েস্ট বাতিলও করতে পারেন)*"
        )
        buttons.append([Button.inline("❌ Cancel Pending Reset Request", data=f"admin_2fa_cancel_{sess_name}".encode())])
    elif has_pwd:
        # 2FA password exists, not yet requested
        text = (
            f"🔒 {emojis.EMOJI_LOCK} **2-Step Verification (2FA) Active**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 {emojis.EMOJI_PHONE} **Phone Number:** `{phone}`\n"
            f"👤 **Account:** `{name}`\n"
            f"📁 {emojis.EMOJI_DRIVE} **Session:** `{sess_name}`\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "🛡️ **Status:** এই অ্যাকাউন্টে টু-স্টেপ পাসওয়ার্ড সক্রিয় আছে।\n\n"
            "💡 **পাসওয়ার্ড ভুলে গেছেন?**\n"
            "নিচের **'⚡ Start 7-Day Password Reset'** বাটনে ক্লিক করলে টেলিগ্রাম ৭ দিনের কাউন্টডাউন শুরু করবে। ৭ দিন পর পুরোনো পাসওয়ার্ড স্বয়ংক্রিয়ভাবে মুছে যাবে এবং আপনি নতুন পাসওয়ার্ড সেট করতে পারবেন!"
        )
        buttons.append([Button.inline("⚡ Start 7-Day Password Reset (রিসেট শুরু করুন)", data=f"admin_2fa_do_reset_{sess_name}".encode())])
    else:
        # No 2FA password on this account
        text = (
            f"🔓 {emojis.EMOJI_LOCK} **No 2FA Password on this Account**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 {emojis.EMOJI_PHONE} **Phone Number:** `{phone}`\n"
            f"👤 **Account:** `{name}`\n"
            f"📁 {emojis.EMOJI_DRIVE} **Session:** `{sess_name}`\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "✅ **Status:** এই অ্যাকাউন্টে কোনো টু-স্টেপ পাসওয়ার্ড নেই (সম্পূর্ণ ক্লিন)।\n"
            "এটির জন্য কোনো পাসওয়ার্ড রিসেট করার প্রয়োজন নেই।"
        )

    buttons.append([
        Button.inline("🔄 Refresh Status", data=f"admin_2fa_card_{sess_name}".encode()),
        Button.inline("🔙 Back to 2FA Menu", data=b"admin_2fa_menu")
    ])
    return text, buttons


def get_api_management_view() -> Tuple[str, List[List[Button]]]:
    """Generates the Vexora Web API Management dashboard text and inline buttons."""
    cfg = db.get_api_providers_config()
    api_on = cfg.get("api_enabled", True)
    tnc_url = cfg.get("tnc_url", "https://vexoraworldshop.com/")
    accounts = vexora.get_vexora_accounts()
    active_accs = [a for a in accounts if a.get("status") == "active" and int(a.get("available") or 0) > 0]
    pending_accs = [a for a in accounts if a.get("status") == "pending"]
    total_avail = sum(int(a.get("available") or 0) for a in active_accs)

    if not accounts:
        acc_preview = "⚠️ *কোনো Vexora ID & Password যোগ করা হয়নি। নিচের '➕ Add ID & Password' বাটনে চাপ দিয়ে যোগ করুন।*\n"
    else:
        lines = []
        for idx, a in enumerate(accounts[:20], 1):
            st = a.get("status")
            avail = a.get("available") or 0
            if st == "active":
                badge = f"🟢 Active (`{avail}` left)"
            elif st == "pending":
                badge = "⏳ Pending Approval"
            elif st == "exhausted":
                badge = "🔋 Limit Full (0 left)"
            else:
                badge = "❌ Error"
            lines.append(f"{idx}. `{a.get('identifier')}` — {badge}")
        if len(accounts) > 20:
            lines.append(f"*...এবং আরও {len(accounts) - 20}টি অ্যাকাউন্ট পুলে আছে।*")
        acc_preview = "\n".join(lines)

    api_badge = "🟢 Active (ON)" if api_on else "🔴 Inactive (OFF)"

    text = (
        f"🌐 {emojis.EMOJI_META} **Vexora Web API Management**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔘 **Web API Status:** {api_badge}\n"
        f"🔗 **API Link:** `{tnc_url}`\n"
        f"👤 **Total Accounts:** `{len(accounts)}` (🟢 Active: `{len(active_accs)}` | ⏳ Pending: `{len(pending_accs)}`)\n"
        f"🔢 **Total Checks Available:** `{total_avail:,}` checks\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "📋 **Logged-in Accounts Pool:**\n"
        f"{acc_preview}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 *কার্যপদ্ধতি:*\n"
        "• একাধিক `ID:Password` যোগ করলে বট স্বয়ংক্রিয়ভাবে সব অ্যাকাউন্ট লগইন ও রোটেশন করে চেক করবে।\n"
        "• কোনো অ্যাকাউন্ট `Pending Approval` দেখালে Vexora অ্যাপে `More > Website login` এ Approve করে **🔄 Refresh / Approve** বাটনে চাপ দিন।"
    )

    toggle_api_text = "🔴 Turn Web API OFF" if api_on else "🟢 Turn Web API ON"

    buttons = [
        [Button.inline("➕ Add ID & Password", data=b"api_vexora_add"), Button.inline("🔄 Refresh / Approve", data=b"api_vexora_refresh")],
        [Button.inline("📋 Manage Accounts", data=b"api_vexora_list"), Button.inline("🧪 Test Vexora API", data=b"api_test_tnc")],
        [Button.inline("🛠️ Create API Link & Token", data=b"admin_api_creator")],
        [Button.inline("🔗 Edit API URL", data=b"api_set_tnc_url"), Button.inline(toggle_api_text, data=b"admin_toggle_api_master")],
        [Button.inline("⚙️ Engine Control", data=b"admin_manage_engine"), Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")]
    ]
    return text, buttons


def get_api_creator_view() -> Tuple[str, List[List[Button]]]:
    """Generates the Custom API Link & Token Creator view."""
    tokens = api_creator.get_created_api_tokens()
    accounts = vexora.get_vexora_accounts()
    active_vex = sum(1 for a in accounts if a.get("status") == "active" and int(a.get("available") or 0) > 0)

    buttons: List[List[Button]] = [
        [Button.inline("➕ Generate New API Token", data=b"apicreator_new"), Button.inline("⚡ 1-Click Quick Create", data=b"apicreator_quick")],
        [Button.inline("🔄 Sync Vexora to Render", data=b"apicreator_sync")]
    ]

    if not tokens:
        list_text = "⚠️ *এখনো কোনো API Token তৈরি করা হয়নি। উপরের '➕ Generate New API Token' বাটনে চাপ দিন!*\n"
    else:
        lines = []
        for idx, t in enumerate(tokens[:8], 1):
            k = t.get("api_key", "")
            kp = f"{k[:12]}...{k[-6:]}" if len(k) > 20 else k
            lines.append(f"{idx}. **{t.get('name')}** (`{t.get('client_id')}`) — `{kp}`")
        list_text = "\n".join(lines)
        for idx, t in enumerate(tokens[:6]):
            buttons.append([Button.inline(f"🔑 View & Copy #{idx + 1}: {t.get('name')}", data=f"apicreator_view_{idx}".encode())])

    text = (
        "🛠️ **Custom API Link & Token Creator (Render Hosted)**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "অন্য যেকোনো বট বা ওয়েবসাইটে নাম্বার চেক করার জন্য এখান থেকে **API Link** ও **API Token** তৈরি করুন!\n\n"
        f"🔗 **Single Check API:**\n`{api_creator.RENDER_API_BASE_URL}/api/v1/check`\n"
        f"🔗 **Bulk Check API:**\n`{api_creator.RENDER_API_BASE_URL}/api/v1/check/bulk`\n"
        f"⚡ **Render Vexora Pool:** `{active_vex}` Active Accounts\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔑 **Created API Tokens ({len(tokens)}):**\n"
        f"{list_text}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 *অন্য বটে ব্যবহার করতে:* API Link + Header এ `X-API-Key: <TOKEN>` (অথবা `Authorization: Bearer <TOKEN>`) দিলেই কাজ করবে!"
    )

    buttons.append([Button.inline("🌐 API Management", data=b"admin_manage_api"), Button.inline("🔙 Admin Menu", data=b"admin_refresh")])
    return text, buttons


def get_api_token_detail_view(idx: int) -> Tuple[str, List[List[Button]]]:
    """Displays full API URLs and Token for easy copying."""
    tokens = api_creator.get_created_api_tokens()
    if idx < 0 or idx >= len(tokens):
        return get_api_creator_view()
    t = tokens[idx]
    text = (
        "🔑 **API Link & Token Ready to Use!**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🏷️ **Client / Bot Name:** **{t.get('name')}**\n"
        f"🆔 **Client ID:** `{t.get('client_id')}`\n\n"
        f"🔗 **Single Number Endpoint (POST):**\n`{t.get('endpoint_single')}`\n\n"
        f"🔗 **Bulk Check Endpoint (POST):**\n`{t.get('endpoint_bulk')}`\n\n"
        f"🔑 **API Token (Tap to Copy):**\n`{t.get('api_key')}`\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "📌 **Header Format:**\n"
        f"`X-API-Key: {t.get('api_key')}`\n\n"
        "📦 **Request JSON (Single):**\n"
        '`{"phone": "+8801712345678"}`\n\n'
        "📦 **Request JSON (Bulk):**\n"
        '`{"phone_numbers": ["+8801712345678", "+37455884461"], "async_processing": false}`\n'
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 *Response:* `REGISTERED` (অলরেডি রেজিস্টার্ড) | `NOT_REGISTERED` (নন-রেজিস্টার্ড) | `BANNED` | `INVALID`"
    )
    buttons = [
        [Button.inline("🧪 Test Token Live on Render", data=f"apicreator_test_{idx}".encode())],
        [Button.inline("🗑️ Revoke & Delete Token", data=f"apicreator_del_{idx}".encode()), Button.inline("🔙 Back to Tokens", data=b"admin_api_creator")]
    ]
    return text, buttons


def get_vexora_accounts_list_view(page: int = 0) -> Tuple[str, List[List[Button]]]:
    """Generates paginated Vexora accounts manager view."""
    accounts = vexora.get_vexora_accounts()
    page_size = 6
    total_pages = max(1, (len(accounts) + page_size - 1) // page_size)
    cur_page = max(0, min(page, total_pages - 1))
    sliced = accounts[cur_page * page_size : (cur_page + 1) * page_size]

    text = (
        "📋 **Vexora Accounts Pool (Manage & Delete)**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 **Total Accounts:** `{len(accounts)}` | 📄 **Page:** `{cur_page + 1}/{total_pages}`\n\n"
    )
    buttons: List[List[Button]] = []
    if not accounts:
        text += "⚠️ কোনো অ্যাকাউন্ট যোগ করা হয়নি।"
    else:
        for i, a in enumerate(sliced):
            g_idx = cur_page * page_size + i
            st = a.get("status")
            st_icon = "🟢" if st == "active" else ("⏳" if st == "pending" else ("🔋" if st == "exhausted" else "❌"))
            fname = a.get("first_name", "")
            name_str = f" ({fname})" if fname and fname != a.get("identifier") else ""
            text += (
                f"{g_idx + 1}. {st_icon} `{a.get('identifier')}`{name_str}\n"
                f"   └ Left: `{a.get('available', 0)}` / `{a.get('daily_cap', 1000)}` | Used: `{a.get('used_today', 0)}`\n"
            )
            if a.get("last_error") and st != "active":
                text += f"   └ Note: _{a.get('last_error')}_\n"
            buttons.append([Button.inline(f"🗑️ Remove #{g_idx + 1}: {a.get('identifier')} ({st_icon} {a.get('available', 0)})", data=f"api_vexora_del_{g_idx}".encode())])

    nav_row = []
    if cur_page > 0:
        nav_row.append(Button.inline("⬅️ Prev", data=f"api_vexora_page_{cur_page - 1}".encode()))
    if cur_page < total_pages - 1:
        nav_row.append(Button.inline("Next ➡️", data=f"api_vexora_page_{cur_page + 1}".encode()))
    if nav_row:
        buttons.append(nav_row)

    buttons.append([Button.inline("➕ Add More Accounts", data=b"api_vexora_add"), Button.inline("🔄 Refresh All", data=b"api_vexora_refresh")])
    if accounts:
        buttons.append([Button.inline("🗑️ Delete All Accounts", data=b"api_vexora_del_all")])
    buttons.append([Button.inline("🌐 Back to API Management", data=b"admin_manage_api")])
    return text, buttons


def format_vexora_import_report(result: Dict[str, Any]) -> Tuple[str, List[List[Button]]]:
    msg = "🔐 **Vexora Accounts Pool Update**\n━━━━━━━━━━━━━━━━━━━━━━\n"
    if result.get("addedActive"):
        msg += f"✅ **Logged In & Active ({len(result['addedActive'])}):**\n"
        for a in result["addedActive"][:15]:
            msg += f"• `{a['identifier']}` — 🟢 Left: **{int(a.get('available') or 0):,}**\n"
        if len(result["addedActive"]) > 15:
            msg += f"• _...and {len(result['addedActive']) - 15} more active accounts._\n"
        msg += "\n"
    if result.get("addedPending"):
        msg += f"⏳ **Pending Device Approval ({len(result['addedPending'])}):**\n"
        for a in result["addedPending"][:15]:
            msg += f"• `{a['identifier']}` — Approve in Vexora (`More > Website login`)\n"
        msg += "\n👉 আপনার Vexora অ্যাপে Approve করে নিচের **🔄 Refresh / Approve Logins** বাটনে চাপ দিন।\n\n"
    if result.get("failed"):
        msg += f"❌ **Failed ({len(result['failed'])}):**\n"
        for f in result["failed"][:10]:
            msg += f"• `{f['identifier']}` — _{f['reason']}_\n"
        msg += "\n"
    msg += f"📊 **Total Vexora Accounts in Pool:** `{result.get('totalCount', 0)}`"

    buttons = []
    if result.get("addedPending"):
        buttons.append([Button.inline("🔄 Refresh / Approve Logins", data=b"api_vexora_refresh")])
    buttons.append([Button.inline("🌐 Back to API Management", data=b"admin_manage_api")])
    return msg, buttons


def get_engine_management_view(checker: TelegramChecker) -> Tuple[str, List[List[Button]]]:
    """Generates the Check Engine control dashboard text and inline buttons."""
    sess_on = db.is_session_check_enabled()
    api_on = db.is_api_check_enabled()
    active_s = checker.total_sessions if checker else 0
    cfg = db.get_api_providers_config()
    tnc_url = cfg.get("tnc_url", "https://telegram-number-checker-api.onrender.com/api/v1/check")

    sess_badge = "🟢 চালু (ON)" if sess_on else "🔴 বন্ধ (OFF)"
    api_badge = "🟢 চালু (ON)" if api_on else "🔴 বন্ধ (OFF)"

    if sess_on and api_on:
        active_mode_str = "⚡ Dual Split Mode (সেশন + Web API দুইটাতেই ভাগ করে চেক করবে)"
    elif sess_on and not api_on:
        active_mode_str = "📱 Session Only Mode (শুধুমাত্র সেশন দিয়ে চেক করবে)"
    elif api_on and not sess_on:
        active_mode_str = "🌐 Web API Only Mode (শুধুমাত্র Web API দিয়ে চেক করবে)"
    else:
        active_mode_str = "⚠️ উভয় ইঞ্জিন বন্ধ (OFF)"

    text = (
        f"⚙️ {emojis.EMOJI_TG} **Telegram Number Checker — Engine Control**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🎯 **বর্তমান মোড:** `{active_mode_str}`\n\n"
        f"📱 {emojis.EMOJI_TG} **১. Worker Sessions (MTProto Pool):** {sess_badge}\n"
        f"   • Active Workers: `{active_s}` accounts\n\n"
        f"🌐 {emojis.EMOJI_META} **২. Web API Engine:** {api_badge}\n"
        f"   • Endpoint: `{tnc_url}`\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 **কার্যপ্রণালী (Rules):**\n"
        "• **শুধুমাত্র API ON:** Web API লিংকের থ্রুতে চেক করবে।\n"
        "• **শুধুমাত্র Session ON:** আপনার কানেক্টেড সেশনগুলোর থ্রুতে চেক করবে।\n"
        "• **দুইটাই ON (Both ON):** সেশন এবং API লিংক—দুইটাতেই ভাগ করে দ্রুত চেক করবে!"
    )

    toggle_sess_btn = "🔴 Turn Session OFF" if sess_on else "🟢 Turn Session ON"
    toggle_api_btn = "🔴 Turn Web API OFF" if api_on else "🟢 Turn Web API ON"

    buttons = [
        [Button.inline(toggle_sess_btn, data=b"engine_toggle_session"), Button.inline(toggle_api_btn, data=b"engine_toggle_api")],
        [Button.inline("📱 Worker Sessions Pool", data=b"admin_manage_sessions"), Button.inline("🌐 API Settings", data=b"admin_manage_api")],
        [Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")]
    ]
    return text, buttons



def get_maintenance_management_view():
    """Generates the Maintenance Mode settings dashboard text and inline buttons."""
    maint_mode = db.is_maintenance_mode()
    status_txt = "🟢 Active (Bot Offline for Users)" if maint_mode else "🔴 Inactive (Normal Operation)"
    notice = db.get_maintenance_notice()

    text = (
        "🛠️ **Maintenance Mode Management**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔘 **Current Status:** {status_txt}\n\n"
        "📝 **Active Maintenance Notice Preview:**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{notice}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 When Maintenance Mode is active, all regular users are blocked from sending checks or commands and will see this notice.\n"
        "👑 *Admins always retain full access.*"
    )
    toggle_btn = "🔴 Turn Maintenance OFF" if maint_mode else "🟢 Turn Maintenance ON"
    buttons = [
        [Button.inline(toggle_btn, data=b"admin_toggle_maint")],
        [Button.inline("✏️ Set Custom Notice", data=b"admin_set_maint_notice_prompt"), Button.inline("🔄 Reset to Default", data=b"admin_reset_maint_notice")],
        [Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")]
    ]
    return text, buttons


def get_user_analytics_view():
    """Generates user segmentation & subscription report text and inline buttons."""
    an = db.get_detailed_user_analytics()
    text = (
        "📊 **Detailed User & Subscription Analytics**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 **Total Registered Users:** `{an['total_users']}`\n\n"
        "💎 **Subscribed & Paying Users:**\n"
        f"• 👑 **Active VIP / Unlimited:** `{an['vip_users']}` users\n"
        f"• 💳 **Active Credit Holders:** `{an['credit_users']}` users\n"
        f"• 🎁 **Active Free Trial Users:** `{an['trial_users']}` users\n"
        f"↳ **Total Active Balance / Paid:** `{an['total_paying']}` users\n\n"
        "👤 **Normal / Free / Non-Subscribed Users:**\n"
        f"• 🆓 **Zero Balance Users:** `{an['free_zero_users']}` users\n"
        f"• 💤 **Started Bot But Never Checked:** `{an['never_checked']}` users\n"
        f"• ⚡ **Has Checked Numbers:** `{an['active_checkers']}` users\n\n"
        f"🚫 **Suspended / Banned Users:** `{an['banned_users']}` users\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Click below to export active subscribers or refresh data:"
    )
    buttons = [
        [Button.inline("📥 Export Subscribed Users (.txt)", data=b"admin_export_subscribers")],
        [Button.inline("🔄 Refresh Analytics", data=b"admin_user_analytics")],
        [Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")]
    ]
    return text, buttons


def get_admin_management_view():
    """Generates the Admin Management dashboard text and inline buttons."""
    master_admins = config.ADMIN_IDS
    dynamic_admins = db.get_dynamic_admins()
    
    master_txt = ", ".join([f"`{a}`" for a in master_admins]) if master_admins else "None"
    if dynamic_admins:
        dyn_txt = "\n".join([f"• `{a}`" for a in dynamic_admins])
    else:
        dyn_txt = "• *No additional admins added yet.*"

    text = (
        "👥 **Administrator Role Management**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👑 **Master Owner ID(s):** {master_txt}\n"
        "*(Configured in .env / system config, permanent)*\n\n"
        f"🛡️ **Promoted Admins ({len(dynamic_admins)}):**\n"
        f"{dyn_txt}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Promoted admins receive full administrative permissions.\n"
        "Select an option below to manage admins:"
    )
    buttons = [
        [Button.inline("➕ Add New Admin", data=b"admin_add_admin_prompt"), Button.inline("➖ Remove Admin", data=b"admin_rem_admin_prompt")],
        [Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")]
    ]
    return text, buttons


def get_trial_management_view():
    """Generates the Free Trial settings dashboard text and inline buttons."""
    settings = db.get_free_trial_settings()
    status_txt = "🟢 Active (Enabled for new users)" if settings["enabled"] else "🔴 Inactive (Disabled)"
    credits = settings["credits"]
    days = settings["days"]

    text = (
        "🎁 **Free Trial System Configuration**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔘 **Trial Status:** {status_txt}\n"
        f"🔢 **Free Check Credits:** `{credits} Checks`\n"
        f"⏱️ **Trial Validity Duration:** `{days} Days`\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Click an option below to update trial settings:"
    )
    toggle_btn = "🔴 Turn Trial OFF" if settings["enabled"] else "🟢 Turn Trial ON"
    buttons = [
        [Button.inline(toggle_btn, data=b"trial_toggle")],
        [Button.inline("✏️ Set Trial Credits", data=b"trial_set_credits"), Button.inline("⏱️ Set Trial Days", data=b"trial_set_days")],
        [Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")]
    ]
    return text, buttons


def get_payment_management_view():
    """Generates the Payment Gateway settings dashboard text and inline buttons."""
    settings = db.get_payment_settings()
    pay_id = settings.get("binance_pay_id") or "Not Configured"
    pay_name = settings.get("binance_pay_name") or "Not Set"
    api_key = settings.get("binance_api_key") or ""
    secret_key = settings.get("binance_secret_key") or ""
    auto_app = settings.get("auto_approve", "0")

    masked_api = f"`{api_key[:6]}...{api_key[-4:]}`" if len(api_key) >= 10 else ("`Configured`" if api_key else "❌ Not Set")
    masked_sec = f"`{secret_key[:4]}...{secret_key[-4:]}`" if len(secret_key) >= 8 else ("`Configured`" if secret_key else "❌ Not Set")
    auto_status = "🟢 Enabled (Instant Auto-Activation)" if auto_app == "1" else "🔴 Disabled (Manual Admin Approval)"

    text = (
        f"💳 {emojis.EMOJI_BINANCE} **Binance Payment & API Gateway Management**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{emojis.EMOJI_BINANCE} **Binance Pay ID:** `{pay_id}`\n"
        f"👤 **Payee Name:** `{pay_name}`\n"
        f"🔑 **Binance API Key:** {masked_api}\n"
        f"{emojis.EMOJI_LOCK} **Binance Secret Key:** {masked_sec}\n"
        f"🤖 **Auto-Approve / API Verify:** {auto_status}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Click any option below to configure settings or test connection:"
    )
    toggle_label = "🔴 Turn Auto-Approve OFF" if auto_app == "1" else "🟢 Turn Auto-Approve ON"
    buttons = [
        [Button.inline("📱 Set Binance Pay ID", data=b"pay_set_id"), Button.inline("👤 Set Payee Name", data=b"pay_set_name")],
        [Button.inline("🔑 Set Binance API Key", data=b"pay_set_api_key"), Button.inline("🔐 Set Secret Key", data=b"pay_set_secret_key")],
        [Button.inline(toggle_label, data=b"pay_toggle_auto")],
        [Button.inline("🧪 Test Binance API Connection", data=b"pay_test_api")],
        [Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")]
    ]
    return text, buttons


def get_output_settings_view(user_id: int):
    """Generates the Output & Delivery settings text and interactive buttons."""
    prefs = db.get_user_preferences(user_id)
    fmt = prefs.get("output_format", "file")
    flt = prefs.get("filter_mode", "all")

    fmt_label = "📁 .TXT File Only" if fmt == "file" else "💬 In-Chat Text Message"

    flt_map = {
        "all": "🌐 All Numbers (Complete List)",
        "registered": "✅ Registered Only (USED)",
        "fresh": "✦ Fresh Only (FRESH)",
        "banned": "🚫 Banned Only (BANNED)"
    }
    flt_label = flt_map.get(flt, "🌐 All Numbers")

    # Format button indicators
    btn_file = f"{'✓ ' if fmt == 'file' else ''}📁 .TXT File"
    btn_text = f"{'✓ ' if fmt == 'text' else ''}💬 Text Message"

    # Filter button indicators
    btn_all = f"{'✓ ' if flt == 'all' else ''}🌐 All Numbers"
    btn_used = f"{'✓ ' if flt == 'registered' else ''}✅ Registered Only"
    btn_fresh = f"{'✓ ' if flt == 'fresh' else ''}✦ Fresh Only"
    btn_banned = f"{'✓ ' if flt == 'banned' else ''}🚫 Banned Only"

    text = (
        "⚙️ **Output & Delivery Preferences**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📄 **Current Format:** `{fmt_label}`\n"
        f"🎯 **Active Filter:** `{flt_label}`\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 **Customize how bulk check results are delivered:**\n\n"
        "• **📁 .TXT File:** Results are delivered as a clean `.txt` file download. Chat message only shows total/valid counts.\n"
        "• **💬 Text Message:** Filtered numbers are printed directly into the chat message.\n\n"
        "• **Filters:** Choose whether to export All numbers, or filter only Registered, Fresh, or Banned numbers.\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "👇 *Tap a button below to update your preference:* "
    )

    buttons = [
        [Button.inline(btn_file, data=b"out_fmt_file"), Button.inline(btn_text, data=b"out_fmt_text")],
        [Button.inline(btn_all, data=b"out_flt_all"), Button.inline(btn_used, data=b"out_flt_used")],
        [Button.inline(btn_fresh, data=b"out_flt_fresh"), Button.inline(btn_banned, data=b"out_flt_banned")],
        [Button.inline("❌ Close Menu", data=b"out_close")]
    ]
    return text, buttons


def extract_phone_numbers(text: str) -> List[str]:
    """
    Extracts all valid-length phone number tokens from text or files.
    Accurately supports:
    - Single numbers with internal spaces/dashes (e.g. "+1 (202) 555-0143", "01712-345678")
    - Multiple numbers separated by newlines, commas, semicolons, tabs, or spaces
    """
    norm_single = normalize_phone(text)
    if norm_single["valid"] and "\n" not in text and "\r" not in text and "," not in text and ";" not in text:
        if text.count("+") <= 1 and len(text.split()) <= 4:
            return [norm_single["e164"]]

    raw_tokens = re.split(r"[\r\n,;\t]+", text)
    phones = []
    for token in raw_tokens:
        token = token.strip()
        if not token:
            continue
        space_parts = token.split()
        if len(space_parts) > 1:
            joined_digits = re.sub(r"[^\d+]", "", token)
            joined_norm = normalize_phone(joined_digits)
            all_parts_long = all(len(re.sub(r"[^\d+]", "", p)) >= 8 for p in space_parts)
            has_multiple_plus = token.count("+") > 1

            if has_multiple_plus or all_parts_long:
                for p in space_parts:
                    p_digits = re.sub(r"[^\d+]", "", p)
                    if len(p_digits) >= 8:
                        phones.append(p_digits)
            else:
                if joined_norm["valid"]:
                    phones.append(joined_norm["e164"])
                elif len(joined_digits) >= 8:
                    phones.append(joined_digits)
        else:
            digits = re.sub(r"[^\d+]", "", token)
            if len(digits) >= 8:
                phones.append(digits)
    return phones


def format_single_result_message(res: dict, remaining_credits: int, plan: str) -> str:
    """Formats single number check result in clean English with custom premium emojis."""
    phone = res.get("phone", "Unknown")
    country = res.get("country") or "Unknown"
    flag_emoji = get_country_flag(country)
    country_name = get_country_name(country)
    country_display = f"{flag_emoji} `{country}` ({country_name})" if country != "Unknown" else f"🌐 `{country}`"

    if not res.get("success"):
        return (
            "⚠️ **Verification Failed!**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{emojis.EMOJI_PHONE} **Phone Number:** `{phone}`\n"
            f"❌ **Error:** {res.get('error', 'Unknown error')}\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "💡 Please provide a valid number with country code (e.g., `+8801712345678`)."
        )

    credit_info = "♾️ Unlimited (VIP)" if plan in ("vip", "unlimited", "admin") else f"{remaining_credits} Credits"

    if res.get("banned"):
        return (
            f"🔍 {emojis.EMOJI_TG} **Telegram Number Check Result**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{emojis.EMOJI_PHONE} **Phone Number:** `{phone}`\n"
            f"🌐 **Country:** {country_display}\n"
            "🚫 **Status:** **BANNED BY TELEGRAM**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "🚨 **Alert:** This phone number has been permanently banned or suspended by Telegram authorities.\n"
            "• You cannot log in or register a new account with this number.\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{emojis.EMOJI_CARD} **Remaining Balance:** {credit_info}\n"
        )
    elif not res.get("exists"):
        return (
            f"🔍 {emojis.EMOJI_TG} **Telegram Number Check Result**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{emojis.EMOJI_PHONE} **Phone Number:** `{phone}`\n"
            f"🌐 **Country:** {country_display}\n"
            "✦ **Status:** **NON-REGISTERED (FRESH / VALID)**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "ℹ️ **Details:**\n"
            "• No Telegram account is currently registered on this number (নন-রেজিস্টার্ড)।\n"
            "• The number is 100% clean and available for new account registration.\n"
            "• No ban detected.\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{emojis.EMOJI_CARD} **Remaining Balance:** {credit_info}\n"
        )
    else:
        full_name = res.get("full_name", "Not Set")
        username = res.get("username", "None")
        user_id = res.get("user_id", "N/A")
        status = res.get("tg_status") or res.get("status", "Unknown")
        is_premium = "Yes ⭐ (Premium)" if res.get("is_premium") else "No (Standard)"
        is_verified = "✅ Yes (Verified)" if res.get("is_verified") else "No"
        is_bot = f"{emojis.EMOJI_BOT} Yes (Bot)" if res.get("is_bot") else "👤 User Account"
        is_scam = "⚠️ Flagged as Scam" if res.get("is_scam") else None
        is_fake = "⚠️ Flagged as Fake" if res.get("is_fake") else None

        warning_line = ""
        if is_scam or is_fake:
            warning_line = f"\n🚨 **Warning:** {is_scam or is_fake}\n"

        return (
            f"🔍 {emojis.EMOJI_TG} **Telegram Number Check Result**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{emojis.EMOJI_PHONE} **Phone Number:** `{phone}`\n"
            f"🌐 **Country:** {country_display}\n"
            f"✅ **Status:** **ALREADY REGISTERED ON TELEGRAM (SESSION)**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 **Name:** {full_name}\n"
            f"🆔 {emojis.EMOJI_TG} **Telegram ID:** `{user_id}`\n"
            f"🔗 **Username:** {username}\n"
            f"⭐ **Premium:** {is_premium}\n"
            f"🕒 **Status:**\n    └ {status}\n"
            f"🛡️ **Verified:** {is_verified}\n"
            f"🏷️ **Account Type:** {is_bot}\n"
            f"{warning_line}"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{emojis.EMOJI_CARD} **Remaining Balance:** {credit_info}\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 *This number already has an active {emojis.EMOJI_TG} Telegram account (অলরেডি রেজিস্টার্ড)।*"
        )

format_result_message = format_single_result_message


def format_bulk_summary_message(bulk_res: dict, remaining_credits: int, plan: str, filter_mode: str = "all") -> str:
    """Formats bulk checking summary in English with active filter indication."""
    credit_info = "♾️ Unlimited (VIP)" if plan in ("vip", "unlimited", "admin") else f"{remaining_credits} Credits"
    total = bulk_res["total"]
    used = bulk_res["used"]
    fresh = bulk_res["fresh"]
    banned = bulk_res["banned"]
    invalid = bulk_res["invalid"]

    flt_map = {
        "all": "🌐 All Numbers",
        "registered": f"✅ Registered Only ({len(used)} numbers)",
        "fresh": f"✦ Fresh Only ({len(fresh)} numbers)",
        "banned": f"🚫 Banned Only ({len(banned)} numbers)"
    }
    flt_text = flt_map.get(filter_mode, "🌐 All Numbers")

    text = (
        f"📊 {emojis.EMOJI_TG} **Bulk Number Check Report**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔢 **Total Numbers Checked:** `{total}`\n"
        f"✦ **Non-Registered (Valid / Fresh):** `{len(fresh)}`\n"
        f"🔐 **Already Registered (Session):** `{len(used)}`\n"
        f"🚫 **Banned by Telegram:** `{len(banned)}`\n"
        f"⚠️ **Invalid / Flood:** `{len(invalid)}`\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🎯 **Output Filter:** `{flt_text}`\n"
        f"💳 {emojis.EMOJI_CARD} **Remaining Balance:** {credit_info}\n"
    )
    return text


def build_bulk_file_content(bulk_res: dict, filter_mode: str = "all") -> str:
    """Generates a clean downloadable text report tailored to the user's filter."""
    used = bulk_res.get("used", [])
    fresh = bulk_res.get("fresh", [])
    banned = bulk_res.get("banned", [])
    invalid = bulk_res.get("invalid", [])

    if filter_mode == "registered":
        return "\n".join(x["phone"] for x in used)
    if filter_mode == "fresh":
        return "\n".join(x["phone"] for x in fresh)
    if filter_mode == "banned":
        return "\n".join(x["phone"] for x in banned)

    # "all": clean grouped sections with count headers and plain numbers only
    lines = []
    if fresh:
        lines.append(f"--- FRESH ({len(fresh)}) ---")
        lines.extend(x["phone"] for x in fresh)
        lines.append("")

    if used:
        lines.append(f"--- REGISTERED ({len(used)}) ---")
        lines.extend(x["phone"] for x in used)
        lines.append("")

    if invalid:
        lines.append(f"--- INVALID / FLOOD ({len(invalid)}) ---")
        lines.extend(x["phone"] for x in invalid)
        lines.append("")

    if banned:
        lines.append(f"--- BANNED ({len(banned)}) ---")
        lines.extend(x["phone"] for x in banned)
        lines.append("")

    return "\n".join(lines).strip()


# ─── Event Handlers ───────────────────────────────────────────────────────────

async def _safe_edit(event, text: str, buttons=None) -> None:
    """Edits a callback message safely, ignoring MessageNotModifiedError."""
    try:
        if buttons is not None:
            await event.edit(text, buttons=buttons)
        else:
            await event.edit(text)
    except Exception as e:
        if "not modified" not in str(e).lower():
            raise


def setup_handlers(bot_client: TelegramClient, checker: TelegramChecker):
    """Registers all Telegram bot event handlers."""
    global global_checker
    global_checker = checker

    async def _notify_all_admins(msg_text: str) -> None:
        all_admins = list(dict.fromkeys(list(config.ADMIN_IDS) + db.get_dynamic_admins()))
        for aid in all_admins:
            try:
                await bot_client.send_message(aid, msg_text)
            except Exception as ne:
                logger.warning(f"Failed notifying admin {aid}: {ne}")

    vexora.set_admin_notifier(_notify_all_admins)

    # ─── Public Commands ──────────────────────────────────────────────────────

    @bot_client.on(events.NewMessage(pattern=r"^/start"))
    async def start_handler(event):
        sender = await event.get_sender()
        user_id = event.sender_id
        username = getattr(sender, "username", None)
        first_name = getattr(sender, "first_name", "") or ""
        is_admin = config.is_admin(user_id)
        logger.info(f"Start command received from user_id={user_id} (@{username}, {first_name})")

        if db.is_maintenance_mode() and not is_admin:
            await event.respond(db.get_maintenance_notice())
            return

        user_data = db.get_or_create_user(user_id, username, first_name)
        credits = user_data.get("credits", 0)
        plan = user_data.get("plan", "free")
        has_claimed = bool(user_data.get("has_claimed_trial"))

        keyboard = get_main_keyboard(user_id, is_admin=is_admin)
        access = db.has_access_or_credits(user_id, is_admin=is_admin)

        if is_admin:
            welcome_text = (
                f"👑 **Welcome, Administrator {first_name}!**\n\n"
                f"⚡ {emojis.EMOJI_TG} **Telegram Number Checker Bot — Master Control**\n"
                "You have full administrative privileges and unrestricted access:\n"
                "• Verify phone numbers without limits (1 to 2,000+ at once)\n"
                "• Full access to Admin Control Panel & Role Management\n\n"
                "🏷️ **Current Plan:** `👑 ADMIN`\n"
                f"{emojis.EMOJI_CARD} **Available Balance:** `♾️ Unlimited`\n\n"
                "👇 **Use the menu buttons below to get started:**"
            )
            await event.respond(welcome_text, buttons=keyboard)
        elif access.get("allowed"):
            # Active Subscriber (credits > 0 or active subscription)
            exp_text = ""
            if plan in ("vip", "unlimited") and user_data.get("plan_expires"):
                exp_text = f"\n⏳ **Plan Expires:** `{str(user_data['plan_expires'])[:10]}`"
            welcome_text = (
                f"👋 **Welcome back, {first_name}!**\n\n"
                f"⚡ {emojis.EMOJI_TG} **Telegram Number Checker Bot**\n"
                "Your subscription is active and all features are unlocked.\n\n"
                f"🏷️ **Current Plan:** `{plan.upper()}`\n"
                f"{emojis.EMOJI_CARD} **Available Balance:** `{credits}` Checks{exp_text}\n\n"
                "👇 Tap **`🔍 Check Numbers`** below to start verifying numbers!"
            )
            await event.respond(welcome_text, buttons=keyboard)
        elif not has_claimed:
            # New User (0 credits, has not claimed trial yet)
            trial_cfg = db.get_free_trial_settings()
            welcome_text = (
                f"👋 **Welcome, {first_name}!**\n\n"
                f"⚡ {emojis.EMOJI_TG} **Telegram Number Checker Bot**\n"
                "Verify Telegram numbers at ultra-high speed (USED, FRESH, BANNED).\n\n"
                "🚀 **Account Activation Required:**\n"
                "Number checking is currently locked. Claim your **Free Trial** or **Buy a Plan** to unlock full access!\n\n"
                f"{emojis.EMOJI_CARD} **Current Balance:** `0 Credits` (Locked)\n\n"
                "👇 **Choose an option below to unlock:**"
            )
            await event.respond(welcome_text, buttons=keyboard)
            quick_buttons = []
            if trial_cfg.get("enabled"):
                quick_buttons.append([Button.inline(f"🎁 Claim Free Trial ({trial_cfg.get('credits', 10)} Checks)", data=b"claim_trial_btn")])
            quick_buttons.append([Button.inline("💳 View & Buy Plans", data=b"show_packages_menu")])
            await event.respond("⚡ **Quick Activation:**", buttons=quick_buttons)
        else:
            # Expired User (has claimed trial, 0 credits left)
            welcome_text = (
                f"⚠️ **Welcome back, {first_name}!**\n\n"
                "Your check credits have expired (Balance: **0 Credits**).\n\n"
                "💡 To continue verifying Telegram numbers, please select a subscription plan below."
            )
            await event.respond(welcome_text, buttons=keyboard)
            await event.respond(
                "👇 **Renew Subscription:**",
                buttons=[[Button.inline(f"💳 {emojis.EMOJI_BINANCE} View & Buy Plans (Binance Pay)", data=b"show_packages_menu")]]
            )

    @bot_client.on(events.NewMessage(pattern=r"^/help$"))
    async def help_command(event):
        if db.is_maintenance_mode() and not config.is_admin(event.sender_id):
            await event.respond(db.get_maintenance_notice())
            return
        await _show_help(event)

    @bot_client.on(events.NewMessage(pattern=r"^/(?:myplan|profile)$"))
    async def myplan_command(event):
        if db.is_maintenance_mode() and not config.is_admin(event.sender_id):
            await event.respond(db.get_maintenance_notice())
            return
        await _show_myplan(event)

    @bot_client.on(events.NewMessage(pattern=r"^/cancel$"))
    async def cancel_command(event):
        user_id = event.sender_id
        cleared = False
        if user_id in admin_states:
            del admin_states[user_id]
            cleared = True
        if user_id in user_states:
            del user_states[user_id]
            cleared = True

        if cleared:
            await event.respond("❌ Action cancelled. Returned to normal menu.")
        else:
            await event.respond("No active action to cancel.")

    @bot_client.on(events.NewMessage(pattern=r"^/(?:otp|code)(?:\s+(.+))?$"))
    async def otp_command_handler(event):
        user_id = event.sender_id
        is_admin = config.is_admin(user_id)
        if not is_admin:
            await event.respond("⛔ This feature is restricted to administrators.")
            return

        param = event.pattern_match.group(1)
        if param and param.strip():
            target = param.strip()
            status_msg = await event.respond(f"⏳ **Searching Worker Account & Fetching OTP:** `{target}`\nPlease wait...")
            res = await global_checker.get_session_login_code(target)
            card_text, card_buttons = format_otp_card(res, target)
            await status_msg.edit(card_text, buttons=card_buttons)
        else:
            text, buttons = await get_otp_menu_view(global_checker, page=0)
            await event.respond(text, buttons=buttons)

    @bot_client.on(events.NewMessage(pattern=r"^/(?:reset2fa|2fa)(?:\s+(.+))?$"))
    async def reset2fa_command_handler(event):
        user_id = event.sender_id
        is_admin = config.is_admin(user_id)
        if not is_admin:
            await event.respond("⛔ This feature is restricted to administrators.")
            return

        param = event.pattern_match.group(1)
        if param and param.strip():
            target = param.strip()
            status_msg = await event.respond(f"⏳ **Checking 2FA Status:** `{target}`\nPlease wait...")
            res = await global_checker.get_session_2fa_status(target)
            card_text, card_buttons = format_2fa_single_card(res, target)
            await status_msg.edit(card_text, buttons=card_buttons)
        else:
            status_msg = await event.respond("⏳ **Loading 2FA Status for all worker accounts...**")
            text, buttons = await get_2fa_management_view(global_checker, page=0)
            await status_msg.edit(text, buttons=buttons)

    # ─── Permanent Keyboard Button Handlers ────────────────────────────────────

    @bot_client.on(events.NewMessage(func=lambda e: e.is_private and e.text in (
        "🔍 Check Numbers", "🔍 Check Number", "🔍 নম্বর চেক", "🔍 নাম্বার চেক",
        "🔍 Single Check", "🔍 একক নম্বর চেক",
        "📋 Bulk Check", "📋 বাল্ক নম্বর চেক",
        "🎁 Free Trial", "🎁 ফ্রি ট্রায়াল",
        "💳 Buy Plan", "💳 প্ল্যান কিনুন",
        "💳 Buy Credits", "💳 ক্রেডিট কিনুন",
        "📊 My Profile", "📊 আমার প্রোফাইল",
        "⚙️ Output Settings", "⚙️ আউটপুট সেটিংস", "⚙️ Output Mode",
        "📖 Help & Guide", "📖 ব্যবহারের নিয়ম",
        "👑 Admin Panel", "👑 অ্যাডমিন প্যানেল"
    )))
    async def keyboard_button_handler(event):
        text = event.text.strip()
        user_id = event.sender_id
        is_admin = config.is_admin(user_id)
        logger.info(f"Keyboard menu button: '{text}' clicked by user_id={user_id}")

        if user_id in admin_states:
            del admin_states[user_id]

        if db.is_maintenance_mode() and not is_admin:
            await event.respond(db.get_maintenance_notice())
            return

        if text in (
            "🔍 Check Numbers", "🔍 Check Number", "🔍 নম্বর চেক", "🔍 নাম্বার চেক",
            "🔍 Single Check", "🔍 একক নম্বর চেক", "📋 Bulk Check", "📋 বাল্ক নম্বর চেক"
        ):
            access = db.has_access_or_credits(user_id, is_admin=is_admin)
            if not access.get("allowed"):
                await _show_no_credit_warning(event)
                return

            await event.respond(
                "🔍 **Telegram Number Checker**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "You can check a single number or thousands of numbers at once!\n\n"
                "👉 **1. Single Check:** Send any phone number (e.g. `+8801712345678`).\n"
                "👉 **2. Bulk Check:** Send multiple numbers in a message (one per line or comma separated).\n"
                "👉 **3. File Upload:** Upload a `.txt` file containing hundreds or thousands of numbers (e.g. 500, 1000, 2000+)!\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "⚡ Send your phone number(s) or upload a `.txt` file now:"
            )

        elif text in ("🎁 Free Trial", "🎁 ফ্রি ট্রায়াল"):
            await _handle_claim_free_trial(event)

        elif text in ("💳 Buy Plan", "💳 প্ল্যান কিনুন", "💳 Buy Credits", "💳 ক্রেডিট কিনুন"):
            await _show_buy_plans(event)

        elif text in ("📊 My Profile", "📊 আমার প্রোফাইল"):
            await _show_myplan(event)

        elif text in ("⚙️ Output Settings", "⚙️ আউটপুট সেটিংস", "⚙️ Output Mode"):
            await _show_output_settings(event)

        elif text in ("📖 Help & Guide", "📖 ব্যবহারের নিয়ম"):
            await _show_help(event)

        elif text in ("👑 Admin Panel", "👑 অ্যাডমিন প্যানেল"):
            if is_admin:
                await _show_admin_panel(event)
            else:
                await event.respond("⛔ This area is restricted to administrators.")

    # ─── Interactive Callbacks (Admin & Binance Pay) ───────────────────────────

    @bot_client.on(events.CallbackQuery)
    async def callback_handler(event):
        data = event.data
        user_id = event.sender_id
        is_admin = config.is_admin(user_id)

        if not is_admin and db.is_maintenance_mode():
            await event.answer("⚠️ Bot is currently offline for scheduled maintenance.", alert=True)
            return

        # 1. Admin Actions
        if data == b"admin_refresh":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            stats = db.get_stats()
            active_s = global_checker.total_sessions if global_checker else 0
            maint_mode = db.is_maintenance_mode()
            maint_txt = "🟢 Active (Users Blocked)" if maint_mode else "🔴 Inactive (Normal Operation)"
            sess_status = "🟢 ON" if db.is_session_check_enabled() else "🔴 OFF"
            api_status = "🟢 ON" if db.is_api_check_enabled() else "🔴 OFF"
            text = (
                "👑 **Admin Control Panel (Live Dashboard)**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"👥 **Total Registered Users:** `{stats['total_users']}`\n"
                f"🔢 **Total Verifications:** `{stats['total_checks']}`\n"
                f"⭐ **Active VIP Subscribers:** `{stats['active_subscribers']}`\n"
                f"⏳ **Pending Binance Orders:** `{stats.get('pending_orders', 0)}`\n"
                f"⚡ **MTProto Sessions Pool:** `{active_s}`\n"
                f"⚙️ **Check Engines:** 📱 Session: {sess_status} | 🌐 API: {api_status}\n"
                f"🛠️ **Maintenance Mode:** {maint_txt}\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "👇 **Select an action below to manage:**"
            )
            await event.edit(text, buttons=get_admin_inline_keyboard())
            await event.answer("Stats refreshed! 🔄")

        elif data == b"admin_manage_pkgs":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            pkgs = db.get_all_packages(active_only=False)
            text = (
                "📦 **Package & Pricing Management**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "Click a button below to edit price or credits for any package:\n\n"
            )
            buttons = []
            for p in pkgs:
                pkg_title = f"{p['name']} (${p['price_usdt']})"
                buttons.append([
                    Button.inline(f"✏️ Price: {p['pkg_id']}", data=f"pkg_edit_price_{p['pkg_id']}".encode()),
                    Button.inline(f"✏️ Value: {p['pkg_id']}", data=f"pkg_edit_val_{p['pkg_id']}".encode())
                ])
            buttons.append([Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")])
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data.startswith(b"pkg_edit_price_"):
            if not is_admin:
                return
            pkg_id = data.decode().replace("pkg_edit_price_", "")
            pkg = db.get_package(pkg_id)
            admin_states[user_id] = ("edit_pkg_price", pkg_id)
            await event.respond(
                f"✏️ **Edit Price for {pkg['name']}**\n\n"
                f"Current Price: **${pkg['price_usdt']} USDT** / **{pkg['price_bdt']} BDT**\n\n"
                "Please reply with the new price in USDT (and optional BDT):\n"
                "Example: `1.50` OR `1.50 150`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data.startswith(b"pkg_edit_val_"):
            if not is_admin:
                return
            pkg_id = data.decode().replace("pkg_edit_val_", "")
            pkg = db.get_package(pkg_id)
            admin_states[user_id] = ("edit_pkg_val", pkg_id)
            label = "Credits" if pkg["plan_type"] == "credits" else "Days"
            curr_val = pkg["credits"] if pkg["plan_type"] == "credits" else pkg["duration_days"]
            await event.respond(
                f"✏️ **Edit {label} for {pkg['name']}**\n\n"
                f"Current Value: **{curr_val} {label}**\n\n"
                f"Please reply with the new number of {label}:\n"
                f"Example: `200`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_manage_pay":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = get_payment_management_view()
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data == b"pay_toggle_auto":
            if not is_admin:
                return
            curr = db.get_setting("auto_approve", "0")
            new_val = "0" if curr == "1" else "1"
            db.set_setting("auto_approve", new_val)
            text, buttons = get_payment_management_view()
            await event.edit(text, buttons=buttons)
            status_txt = "ON" if new_val == "1" else "OFF"
            await event.answer(f"Auto-Approve toggled {status_txt}!")

        elif data == b"pay_set_id":
            if not is_admin:
                return
            admin_states[user_id] = ("pay_set_id", None)
            curr = db.get_setting("binance_pay_id", config.BINANCE_PAY_ID)
            await event.respond(
                "📱 **Set Binance Pay ID**\n\n"
                f"Current Pay ID: `{curr}`\n\n"
                "Please reply with your new numeric Binance Pay ID:\n"
                "Example: `559794449`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"pay_set_name":
            if not is_admin:
                return
            admin_states[user_id] = ("pay_set_name", None)
            curr = db.get_setting("binance_pay_name", config.BINANCE_PAY_NAME)
            await event.respond(
                "👤 **Set Payee Name**\n\n"
                f"Current Name: `{curr}`\n\n"
                "Please reply with your Payee Name (displayed on invoices):\n"
                "Example: `Fast TG Checker`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"pay_set_api_key":
            if not is_admin:
                return
            admin_states[user_id] = ("pay_set_api_key", None)
            await event.respond(
                "🔑 **Set Binance API Key**\n\n"
                "Please reply with your Binance API Key:\n"
                "*(Obtained from Binance App -> Profile -> API Management)*\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"pay_set_secret_key":
            if not is_admin:
                return
            admin_states[user_id] = ("pay_set_secret_key", None)
            await event.respond(
                "🔐 **Set Binance Secret Key**\n\n"
                "Please reply with your Binance API Secret Key:\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"pay_test_api":
            if not is_admin:
                return
            settings = db.get_payment_settings()
            api_k = settings.get("binance_api_key")
            sec_k = settings.get("binance_secret_key")
            if not api_k or not sec_k:
                await event.answer("⚠️ API Key or Secret Key is not configured yet!", alert=True)
                return
            await event.answer("Testing Binance API connection... ⏳")
            ok, msg = await binance_pay.test_binance_credentials(api_k, sec_k)
            if ok:
                await event.respond(f"✅ **Binance API Test Passed!**\n\n{msg}")
            else:
                await event.respond(f"❌ **Binance API Test Failed!**\n\n{msg}")

        elif data == b"admin_manage_sessions":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = await get_session_management_view(global_checker)
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data == b"admin_otp_menu":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = await get_otp_menu_view(global_checker, page=0)
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data.startswith(b"admin_otp_page_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            page_num = int(data.decode().replace("admin_otp_page_", ""))
            text, buttons = await get_otp_menu_view(global_checker, page=page_num)
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data.startswith(b"admin_get_otp_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            s_name = data.decode().replace("admin_get_otp_", "")
            await event.answer("Fetching Telegram login code... ⏳")
            res = await global_checker.get_session_login_code(s_name)
            card_text, card_buttons = format_otp_card(res, s_name)
            await event.edit(card_text, buttons=card_buttons)

        elif data == b"admin_otp_by_phone":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_otp_phone", None)
            await event.respond(
                "🔍 **Get Login Code by Phone Number**\n\n"
                "Please reply with the phone number of the worker account (with country code):\n\n"
                "Examples:\n"
                "• `+263784436572`\n"
                "• `+243974531471`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_2fa_menu":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Loading 2FA status... ⏳")
            text, buttons = await get_2fa_management_view(global_checker, page=0)
            await event.edit(text, buttons=buttons)

        elif data.startswith(b"admin_2fa_page_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            page_num = int(data.decode().replace("admin_2fa_page_", ""))
            text, buttons = await get_2fa_management_view(global_checker, page=page_num)
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data.startswith(b"admin_2fa_card_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            s_name = data.decode().replace("admin_2fa_card_", "")
            await event.answer("Checking account 2FA... ⏳")
            res = await global_checker.get_session_2fa_status(s_name)
            card_text, card_buttons = format_2fa_single_card(res, s_name)
            await event.edit(card_text, buttons=card_buttons)

        elif data.startswith(b"admin_2fa_do_reset_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            s_name = data.decode().replace("admin_2fa_do_reset_", "")
            await event.answer("Starting 7-day reset countdown... ⏳")
            res = await global_checker.reset_session_2fa_password(s_name)
            if res.get("status") in ("requested", "already_pending"):
                await event.respond(
                    f"🎉 **2FA Reset Countdown Started for `{res.get('phone', s_name)}`!**\n"
                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"📅 **Reset Date:** `{res.get('until_date')}`\n"
                    f"⏱️ **Time Left:** `{res.get('days_left', '7 days')}`\n"
                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                    "✅ টেলিগ্রামের ৭ দিনের সিকিউরিটি কাউন্টডাউন শুরু হয়েছে!\n"
                    "৭ দিন শেষ হলে পুরোনো পাসওয়ার্ড ডিলিট হয়ে যাবে এবং আপনি নতুন পাসওয়ার্ড সেট করতে পারবেন।",
                    buttons=[[Button.inline("🔙 Back to 2FA Menu", data=b"admin_2fa_menu")]]
                )
            elif res.get("status") == "completed":
                await event.respond(
                    f"🎉 **2FA Password Completely Wiped for `{res.get('phone', s_name)}`!**\n\n"
                    "পুরোনো পাসওয়ার্ড সফলভাবে মুছে ফেলা হয়েছে। আপনি এখন নতুন পাসওয়ার্ড সেট করতে পারবেন!",
                    buttons=[[Button.inline("🔙 Back to 2FA Menu", data=b"admin_2fa_menu")]]
                )
            elif res.get("status") == "no_password":
                await event.respond(
                    f"ℹ️ `{res.get('phone', s_name)}` অ্যাকাউন্টে কোনো ২FA পাসওয়ার্ড নেই (সম্পূর্ণ ক্লিন)।",
                    buttons=[[Button.inline("🔙 Back to 2FA Menu", data=b"admin_2fa_menu")]]
                )
            else:
                await event.respond(
                    f"⚠️ **Reset Request Notice:** `{res.get('error', res.get('message', 'Unknown error'))}`",
                    buttons=[[Button.inline("🔙 Back to 2FA Menu", data=b"admin_2fa_menu")]]
                )

            res_status = await global_checker.get_session_2fa_status(s_name)
            card_text, card_buttons = format_2fa_single_card(res_status, s_name)
            await event.edit(card_text, buttons=card_buttons)

        elif data.startswith(b"admin_2fa_cancel_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            s_name = data.decode().replace("admin_2fa_cancel_", "")
            await event.answer("Cancelling reset request... ⏳")
            c_res = await global_checker.cancel_session_2fa_reset(s_name)
            if c_res.get("success"):
                await event.respond(f"✅ Reset request cancelled for `{s_name}`.")
            else:
                await event.respond(f"❌ Failed to cancel: `{c_res.get('error')}`")
            res_status = await global_checker.get_session_2fa_status(s_name)
            card_text, card_buttons = format_2fa_single_card(res_status, s_name)
            await event.edit(card_text, buttons=card_buttons)

        elif data == b"admin_2fa_bulk_confirm":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.edit(
                "⚠️ **Confirm Bulk 2FA Password Reset**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "আপনি কি আপনার পুলের যে সকল অ্যাকাউন্টে ২FA পাসওয়ার্ড সক্রিয় আছে, তাদের সবগুলোর জন্য টেলিগ্রামের **৭ দিনের পাসওয়ার্ড রিসেট কাউন্টডাউন** শুরু করতে চান?\n\n"
                "• টেলিগ্রাম অফিসিয়াল ৭ দিনের সিকিউরিটি কাউন্টডাউন শুরু করবে।\n"
                "• ৭ দিন শেষ হওয়ার পর সবগুলোর পুরোনো পাসওয়ার্ড মুছে যাবে এবং নতুন পাসওয়ার্ড সেট করা যাবে।",
                buttons=[
                    [Button.inline("🚀 Yes, Reset All 2FA Accounts Now", data=b"admin_2fa_bulk_exec")],
                    [Button.inline("❌ Cancel", data=b"admin_2fa_menu")]
                ]
            )
            await event.answer()

        elif data == b"admin_2fa_bulk_exec":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Processing bulk 2FA reset... ⏳")
            status_msg = await event.respond("⏳ **Processing Bulk 2FA Reset in Parallel...**\nPlease wait a few seconds...")
            res = await global_checker.reset_bulk_2fa_passwords()
            await status_msg.edit(
                "🚀 **Bulk 2FA Reset Report**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"👥 **Total Accounts Processed:** `{res['total_processed']}`\n"
                f"🟢 **7-Day Countdown Started:** `{res['requested_count']}` accounts\n"
                f"⏳ **Already in Countdown:** `{res['already_pending_count']}` accounts\n"
                f"🎉 **Instantly Wiped:** `{res['completed_count']}` accounts\n"
                f"🔓 **No Password (Clean):** `{res['no_password_count']}` accounts\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "✅ Selected accounts are now on their 7-day security cooldown!",
                buttons=[
                    [Button.inline("📱 View 2FA Dashboard", data=b"admin_2fa_menu")],
                    [Button.inline("🔙 Back to Sessions", data=b"admin_manage_sessions")]
                ]
            )

        elif data == b"admin_2fa_by_phone":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_2fa_phone", None)
            await event.respond(
                "🔍 **Check / Reset 2FA by Phone Number**\n\n"
                "Please reply with the phone number of the worker account (with country code):\n\n"
                "Examples:\n"
                "• `+263784436572`\n"
                "• `+243974531471`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_add_session":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("session_login_phone", None)
            await event.respond(
                "📱 **Add Telegram Worker Session**\n\n"
                "Please reply with the phone number of the Telegram account you want to use as a worker (including country code):\n\n"
                "Examples:\n"
                "• `+8801712345678`\n"
                "• `+12025550123`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_reload_sessions":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Reloading sessions... ⏳")
            count = await global_checker.reload_sessions()
            text, buttons = await get_session_management_view(global_checker)
            await event.edit(text, buttons=buttons)
            await event.respond(f"✅ **Sessions Reloaded!** Active Workers: `{count}`")

        elif data.startswith(b"admin_del_s_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            s_name = data.decode().replace("admin_del_s_", "")
            await event.answer(f"Deleting {s_name}... ⏳")
            ok = await global_checker.delete_session(s_name)
            text, buttons = await get_session_management_view(global_checker)
            await event.edit(text, buttons=buttons)
            if ok:
                await event.respond(f"🗑️ Session `{s_name}` has been deleted.")
            else:
                await event.respond(f"⚠️ Session `{s_name}` not found or already removed.")

        elif data == b"admin_upload_zip_guide":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.respond(
                "📦 **Upload Worker Sessions in Bulk (.zip)**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "⚡ **Supercharge Your Checking Speed!**\n"
                "You can upload 50, 100, 200 or more Telegram `.session` files in a single `.zip` file.\n\n"
                "👉 **How to Upload:**\n"
                "1. Put all your Telethon `.session` files into a `.zip` archive on your phone or PC.\n"
                "2. Send the `.zip` file as a document in this chat right now.\n"
                "3. The bot will automatically extract, connect, verify, and add all active accounts to the checking pool!\n\n"
                "*(You can simply attach and send your `.zip` file right now)*",
                buttons=[[Button.inline("🔙 Back to Worker Sessions", data=b"admin_manage_sessions")]]
            )
            await event.answer()

        elif data == b"admin_del_all_sessions":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.edit(
                "⚠️ **Delete All Worker Sessions?**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "Are you sure you want to delete **ALL** worker session files from the bot?\n"
                "This will clear the current pool. (You can re-upload your ZIP anytime).",
                buttons=[
                    [Button.inline("🚨 Yes, Delete All Sessions", data=b"admin_confirm_del_all")],
                    [Button.inline("❌ Cancel", data=b"admin_manage_sessions")]
                ]
            )
            await event.answer()

        elif data == b"admin_confirm_del_all":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Deleting all sessions... ⏳")
            deleted_count = await global_checker.delete_all_sessions()
            text, buttons = await get_session_management_view(global_checker)
            await event.edit(text, buttons=buttons)
            await event.respond(f"🗑️ Deleted `{deleted_count}` worker session file(s). Pool reset to 0.")

        elif data == b"btn_check_numbers":
            await event.respond(
                "🔍 **Telegram Number Checker**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "You can check a single number or thousands of numbers at once!\n\n"
                "👉 **1. Single Check:** Send any phone number (e.g. `+8801712345678`).\n"
                "👉 **2. Bulk Check:** Send multiple numbers in a message (one per line or comma separated).\n"
                "👉 **3. File Upload:** Upload a `.txt` file containing hundreds or thousands of numbers (e.g. 500, 1000, 2000+)!\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "⚡ Send your phone number(s) or upload a `.txt` file now:"
            )
            await event.answer()

        elif data == b"admin_manage_engine":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = get_engine_management_view(global_checker)
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data in (b"engine_toggle_session", b"admin_toggle_session_check"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            new_state = not db.is_session_check_enabled()
            db.set_session_check_enabled(new_state)
            if not new_state:
                # When Session is turned OFF, ensure Web API is active
                db.set_api_check_enabled(True)
            state_str = "চালু (ENABLED)" if new_state else "বন্ধ (DISABLED) — Web API Active"
            if data == b"admin_toggle_session_check":
                text, buttons = await get_session_management_view(global_checker)
            else:
                text, buttons = get_engine_management_view(global_checker)
            await event.edit(text, buttons=buttons)
            await event.answer(f"Session Check {state_str}!", alert=True)

        elif data in (b"engine_toggle_api", b"admin_toggle_api_master", b"api_toggle_tnc"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            new_state = not db.is_api_check_enabled()
            db.set_api_check_enabled(new_state)
            if not new_state:
                # When Web API is turned OFF, automatically ensure Session Check is ON
                db.set_session_check_enabled(True)
            state_str = "চালু (ENABLED)" if new_state else "বন্ধ (DISABLED) — Session Active"
            if data in (b"admin_toggle_api_master", b"api_toggle_tnc"):
                text, buttons = get_api_management_view()
            else:
                text, buttons = get_engine_management_view(global_checker)
            await event.edit(text, buttons=buttons)
            await event.answer(f"Web API {state_str}!", alert=True)

        elif data == b"admin_manage_api":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = get_api_management_view()
            await _safe_edit(event, text, buttons=buttons)
            await event.answer()

        elif data == b"api_vexora_add":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_vexora_accounts", None)
            await event.respond(
                "🔐 **Add Vexora World Shop Accounts (ID & Password)**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "আপনি একসাথে **১টি বা অনেকগুলো (Bulk)** Vexora আইডি ও পাসওয়ার্ড পাঠাতে পারেন!\n\n"
                "📋 **সাপোর্টেড ফরম্যাট (যেকোনো একটি):**\n"
                "• `1234567890:ABCD-EFGH-IJKL`\n"
                "• `1234567890 ABCD-EFGH-IJKL`\n"
                "• `1234567890|ABCD-EFGH-IJKL`\n"
                "• অথবা `.txt` ফাইলে অনেকগুলো লাইনে লিখে আপলোড করুন!\n\n"
                "💡 প্রতিটি অ্যাকাউন্টে প্রতিদিন **১,০০০টি করে ফ্রি চেক** থাকে — বট সবগুলো অ্যাকাউন্ট দিয়ে স্বয়ংক্রিয়ভাবে লগইন ও রোটেশন করে চেক করবে।\n\n"
                "*(বাতিল করতে `/cancel` পাঠান)*"
            )
            await event.answer()

        elif data == b"api_vexora_refresh":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Refreshing all Vexora accounts & checking approvals... ⏳")
            updated = await vexora.refresh_all_vexora_accounts()
            asyncio.create_task(api_creator.sync_vexora_accounts_to_render())
            active = [a for a in updated if a.get("status") == "active" and int(a.get("available") or 0) > 0]
            pending = [a for a in updated if a.get("status") == "pending"]
            total_avail = sum(int(a.get("available") or 0) for a in active)
            text, buttons = get_api_management_view()
            await _safe_edit(event, text, buttons=buttons)
            await event.respond(
                "🔄 **Vexora Accounts Refreshed!**\n"
                f"• 🟢 Active Accounts: `{len(active)}` / `{len(updated)}`\n"
                f"• ⏳ Pending Approval: `{len(pending)}`\n"
                f"• 🔢 Total Checks Available: `{total_avail:,}`"
            )

        elif data == b"admin_api_creator":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = get_api_creator_view()
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data == b"apicreator_new":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_new_api_token_name", None)
            await event.respond(
                "🛠️ **Create New API Link & Token**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "আপনি কোন বট বা ক্লায়েন্টের জন্য এই API Token তৈরি করছেন, তার একটি নাম লিখুন (যেমন: `My Checker Bot` বা `Client 1`):\n\n"
                "*(অথবা বাতিল করতে `/cancel` লিখুন)*"
            )
            await event.answer()

        elif data == b"apicreator_quick":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Generating new API Link & Token... ⚡")
            cnt = len(api_creator.get_created_api_tokens()) + 1
            await api_creator.create_and_save_api_token(f"Bot Client #{cnt}")
            text, buttons = get_api_token_detail_view(0)
            await event.edit(text, buttons=buttons)

        elif data == b"apicreator_sync":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Syncing Vexora accounts to Render... ⏳")
            s_res = await api_creator.sync_vexora_accounts_to_render()
            if s_res.get("ok"):
                await event.respond(
                    f"✅ **Vexora Accounts Synced to Render!**\n• Synced Accounts: `{s_res.get('syncedCount')}`\n• Render API is ready with your latest Vexora pool!"
                )
            else:
                await event.respond(
                    f"⚠️ **Sync Notice:** `{s_res.get('error') or 'Render may still be waking up.'}`\nPlease try again in 30 seconds."
                )

        elif data.startswith(b"apicreator_view_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            idx = int(data.decode().replace("apicreator_view_", ""))
            text, buttons = get_api_token_detail_view(idx)
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data.startswith(b"apicreator_test_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            idx = int(data.decode().replace("apicreator_test_", ""))
            tokens = api_creator.get_created_api_tokens()
            if idx < 0 or idx >= len(tokens):
                await event.answer("Token not found.", alert=True)
                return
            await event.answer("Testing token live on Render... ⏳")
            ok, msg = await api_creator.test_created_token_live(tokens[idx]["api_key"])
            await event.respond(msg)

        elif data.startswith(b"apicreator_del_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            idx = int(data.decode().replace("apicreator_del_", ""))
            removed = await api_creator.revoke_and_delete_api_token(idx)
            if removed:
                await event.answer(f"Revoked & deleted {removed['name']}!", alert=True)
            else:
                await event.answer("Token not found.")
            text, buttons = get_api_creator_view()
            await event.edit(text, buttons=buttons)

        elif data == b"api_vexora_list" or data.startswith(b"api_vexora_page_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            page = int(data.decode().replace("api_vexora_page_", "")) if data.startswith(b"api_vexora_page_") else 0
            text, buttons = get_vexora_accounts_list_view(page)
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data == b"api_vexora_del_all":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            vexora.clear_all_vexora_accounts()
            await event.answer("All Vexora accounts removed!", alert=True)
            text, buttons = get_vexora_accounts_list_view(0)
            await event.edit(text, buttons=buttons)

        elif data.startswith(b"api_vexora_del_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            idx = int(data.decode().replace("api_vexora_del_", ""))
            accounts = vexora.get_vexora_accounts()
            if 0 <= idx < len(accounts):
                removed = accounts[idx]
                vexora.remove_vexora_account(removed.get("identifier", ""))
                await event.answer(f"Removed {removed.get('identifier')}!")
            else:
                await event.answer("Account not found.")
            text, buttons = get_vexora_accounts_list_view(0)
            await event.edit(text, buttons=buttons)

        elif data == b"api_set_tnc_url":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_tnc_url", None)
            cfg = db.get_api_providers_config()
            curr_u = cfg.get("tnc_url") or "https://vexoraworldshop.com/"
            await event.respond(
                "🔗 **Set Web API Link**\n\n"
                f"Current Link: `{curr_u}`\n\n"
                "Please reply with the Web API link:\n"
                "Default: `https://vexoraworldshop.com/`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"api_set_key":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_api_key", None)
            cfg = db.get_api_providers_config()
            curr_k = cfg.get("api_key") or "tg_dev_test_key_12345"
            await event.respond(
                "🔑 **Set Web API Key**\n\n"
                f"Current Key: `{curr_k}`\n\n"
                "Please reply with the new API Key (`X-API-Key`):\n"
                "Default: `tg_dev_test_key_12345`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"api_test_tnc":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Testing Web API connection... ⏳")
            cfg = db.get_api_providers_config()
            ok, msg = await test_tnc_connection(cfg.get("tnc_url"), cfg.get("api_key"))
            if ok:
                await event.respond(f"✅ **Web API Connection Test Passed!**\n\n{msg}")
            else:
                await event.respond(f"❌ **Web API Connection Test Failed!**\n\n{msg}")

        elif data == b"admin_manage_trial":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = get_trial_management_view()
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data == b"trial_toggle":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            curr = db.get_free_trial_settings()
            new_state = not curr["enabled"]
            db.set_free_trial_settings(enabled=new_state)
            text, buttons = get_trial_management_view()
            await event.edit(text, buttons=buttons)
            status_word = "enabled" if new_state else "disabled"
            await event.answer(f"Free trial {status_word}!")

        elif data == b"trial_set_credits":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("trial_set_credits", None)
            await event.respond(
                "✏️ **Set Free Trial Check Credits**\n\n"
                "Please reply with the number of free check credits to grant new users (e.g. `5`, `10`, `25`):\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"trial_set_days":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("trial_set_days", None)
            await event.respond(
                "⏱️ **Set Free Trial Validity Days**\n\n"
                "Please reply with the validity period in days (e.g. `1`, `3`, `7`):\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_add_credits":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_add_credit", None)
            await event.respond(
                "➕ **Add User Credits**\n\n"
                "Please reply with `<user_id> <amount>`\n\n"
                "Example:\n`5597944494 100`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_rem_credits":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_rem_credit", None)
            await event.respond(
                "➖ **Remove User Credits**\n\n"
                "Please reply with `<user_id> <amount>`\n\n"
                "Example:\n`5597944494 20`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_set_plan":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_set_plan", None)
            await event.respond(
                "⭐ **Set User Subscription Plan**\n\n"
                "Please reply with `<user_id> <plan> [days]`\n\n"
                "Plans available: `vip`, `unlimited`, `free`\n"
                "Examples:\n"
                "• `5597944494 vip 30` (30 Days VIP)\n"
                "• `5597944494 unlimited` (Lifetime Unlimited)\n"
                "• `5597944494 free` (Revert to Free)\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_user_info":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_user_info", None)
            await event.respond(
                "👤 **Check User Information**\n\n"
                "Please reply with the User ID:\n\n"
                "Example: `5597944494`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_broadcast":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_broadcast", None)
            await event.respond(
                "📢 **Broadcast Announcement**\n\n"
                "Please send the message you want to broadcast to ALL bot users.\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_ban_user":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_ban_toggle", None)
            await event.respond(
                "🚫 **Ban or Unban User**\n\n"
                "Please reply with:\n"
                "`ban <user_id>` OR `unban <user_id>`\n\n"
                "Example:\n`ban 123456789`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_manage_admins":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = get_admin_management_view()
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data == b"admin_add_admin_prompt":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_add_admin", None)
            await event.respond(
                "➕ **Add New Administrator**\n\n"
                "Please reply with the Telegram User ID of the user you want to grant Admin access:\n\n"
                "Example: `123456789`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_rem_admin_prompt":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_rem_admin", None)
            await event.respond(
                "➖ **Remove Administrator**\n\n"
                "Please reply with the Telegram User ID of the promoted admin you want to demote:\n\n"
                "Example: `123456789`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_manage_maint":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = get_maintenance_management_view()
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data == b"admin_toggle_maint":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            new_mode = not db.is_maintenance_mode()
            db.set_maintenance_mode(new_mode)
            text, buttons = get_maintenance_management_view()
            await event.edit(text, buttons=buttons)
            msg = "Maintenance mode ENABLED!" if new_mode else "Maintenance mode DISABLED!"
            await event.answer(msg, alert=True)

        elif data == b"admin_set_maint_notice_prompt":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_maint_notice", None)
            await event.respond(
                "✏️ **Set Custom Maintenance Notice**\n\n"
                "Please reply with the notice text you want regular users to see when the bot is under maintenance.\n"
                "You can type in Bengali, English, or any custom announcement.\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_reset_maint_notice":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            db.reset_maintenance_notice()
            text, buttons = get_maintenance_management_view()
            await event.edit(text, buttons=buttons)
            await event.answer("Notice reset to default! 🔄", alert=True)

        elif data == b"admin_user_analytics":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            text, buttons = get_user_analytics_view()
            await event.edit(text, buttons=buttons)
            await event.answer()

        elif data == b"admin_export_subscribers":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Exporting subscribed users... ⏳")
            sub_report = db.export_subscribed_users()
            export_file = config.BASE_DIR / "subscribed_users.txt"
            export_file.write_text(sub_report, encoding="utf-8")
            await bot_client.send_file(
                event.chat_id,
                str(export_file),
                caption="💎 **Subscribed & Active Users Export**\n\nAll VIP and balance-holding users exported.",
                buttons=[[Button.inline("🔙 Back to Analytics", data=b"admin_user_analytics")]]
            )

        elif data == b"admin_export_users":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            await event.answer("Generating user report... ⏳")
            report_text = db.export_users_data()
            export_file = config.BASE_DIR / "users_database.txt"
            export_file.write_text(report_text, encoding="utf-8")
            await bot_client.send_file(
                event.chat_id,
                str(export_file),
                caption="📥 **Users Database Export**\n\nFull user accounts and subscription balances exported successfully.",
                buttons=[[Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")]]
            )

        elif data == b"admin_clean_logs":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            deleted = db.clean_old_logs(days=30)
            await event.answer(f"🧹 Cleaned {deleted} old check logs!", alert=True)

        elif data == b"admin_reset_trial_prompt":
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            admin_states[user_id] = ("waiting_for_reset_trial", None)
            await event.respond(
                "🔄 **Reset User Free Trial**\n\n"
                "Please reply with the Telegram User ID of the user whose Free Trial you want to reset:\n\n"
                "Example: `5597944494`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data == b"admin_close":
            await event.delete()
            await event.answer("Menu closed.")

        elif data == b"show_packages_menu":
            await _show_buy_plans(event)
            await event.answer()

        elif data == b"claim_trial_btn":
            await _handle_claim_free_trial(event)
            await event.answer()

        # 2. User Package Selection & Order Creation
        elif data.startswith(b"buy_pkg_"):
            pkg_id = data.decode().replace("buy_pkg_", "")
            order = db.create_order(user_id, pkg_id)
            if not order:
                await event.respond("❌ Package not found or unavailable.")
                await event.answer()
                return

            pay_settings = db.get_payment_settings()
            active_pay_id = pay_settings.get("binance_pay_id") or config.BINANCE_PAY_ID
            active_pay_name = pay_settings.get("binance_pay_name") or config.BINANCE_PAY_NAME

            invoice_text = (
                f"🧾 {emojis.EMOJI_BINANCE} **Binance Pay Invoice & Order Details**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📦 **Selected Package:** {order['package_name']}\n"
                f"💰 {emojis.EMOJI_USDT} **Total Due:** **{order['amount_usdt']:.2f} USDT** (or {order['amount_bdt']:.0f} BDT)\n"
                f"🆔 **Your Order ID:** `{order['order_id']}`\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{emojis.EMOJI_BINANCE} **Binance Pay ID:** `{active_pay_id}`\n"
                f"👤 **Payee Name:** {active_pay_name}\n"
                f"📝 **Payment Note / Remark:** `{order['order_id']}`\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "📌 **Payment Instructions:**\n"
                f"1. Open {emojis.EMOJI_BINANCE} **Binance App** ➔ Tap **Pay** ➔ **Send**.\n"
                f"2. Enter Pay ID: `{active_pay_id}` and Amount: `{order['amount_usdt']:.2f} USDT`.\n"
                f"3. In the **Note/Remark** field, paste your Order ID: `{order['order_id']}`.\n"
                "4. After completing payment, click the **Submit Payment ID** button below!\n"
                "━━━━━━━━━━━━━━━━━━━━━━"
            )
            buttons = [
                [Button.inline("📥 Submit Binance Order ID / TxID", data=f"submit_pay_{order['order_id']}".encode())],
                [Button.inline("❌ Cancel Order", data=f"cancel_order_{order['order_id']}".encode())]
            ]
            await event.respond(invoice_text, buttons=buttons)
            await event.answer("Order created!")

        # 3. User Payment Submission
        elif data.startswith(b"submit_pay_"):
            order_id = data.decode().replace("submit_pay_", "")
            user_states[user_id] = ("submit_txn", order_id)
            await event.respond(
                f"📥 **Submit Binance Proof for Order `{order_id}`**\n\n"
                "Please reply with your **Binance Order ID / Transaction ID**:\n"
                "Example: `284928194829`\n\n"
                "*(Send `/cancel` to abort)*"
            )
            await event.answer()

        elif data.startswith(b"cancel_order_"):
            order_id = data.decode().replace("cancel_order_", "")
            db.reject_order(order_id)
            await event.edit(f"❌ Order `{order_id}` has been cancelled.")
            await event.answer("Order cancelled.")

        # 4. Admin 1-Click Order Approval / Rejection
        elif data.startswith(b"approve_ord_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            order_id = data.decode().replace("approve_ord_", "")
            approved = db.approve_order(order_id)
            if approved:
                await event.edit(f"✅ **Order `{order_id}` Approved & Activated by Admin!**")
                # Notify User and unlock reply keyboard
                try:
                    target_uid = approved["user_id"]
                    await bot_client.send_message(
                        target_uid,
                        f"🎉 **Payment Verified & Activated!**\n\n"
                        f"Your Order `{order_id}` for **{approved['package_name']}** has been confirmed!\n"
                        f"Your account balance has been updated.\n"
                        "All number checking features are now unlocked below.",
                        buttons=get_main_keyboard(target_uid, is_admin=False)
                    )
                except Exception:
                    pass
                await event.answer("Order approved & user activated! 🎉")
            else:
                await event.answer("Order already processed or not found.", alert=True)

        elif data.startswith(b"reject_ord_"):
            if not is_admin:
                await event.answer("Access denied.", alert=True)
                return
            order_id = data.decode().replace("reject_ord_", "")
            db.reject_order(order_id)
            await event.edit(f"❌ **Order `{order_id}` Rejected by Admin.**")
            await event.answer("Order rejected.")

        # 5. Output Format & Filter Preferences
        elif data == b"show_output_settings":
            text, buttons = get_output_settings_view(user_id)
            await event.respond(text, buttons=buttons)
            await event.answer()

        elif data == b"out_fmt_file":
            db.set_user_output_format(user_id, "file")
            text, buttons = get_output_settings_view(user_id)
            await event.edit(text, buttons=buttons)
            await event.answer("Output format set to .TXT File 📁")

        elif data == b"out_fmt_text":
            db.set_user_output_format(user_id, "text")
            text, buttons = get_output_settings_view(user_id)
            await event.edit(text, buttons=buttons)
            await event.answer("Output format set to Text Message 💬")

        elif data == b"out_flt_all":
            db.set_user_filter_mode(user_id, "all")
            text, buttons = get_output_settings_view(user_id)
            await event.edit(text, buttons=buttons)
            await event.answer("Filter set to All Numbers 🌐")

        elif data == b"out_flt_used":
            db.set_user_filter_mode(user_id, "registered")
            text, buttons = get_output_settings_view(user_id)
            await event.edit(text, buttons=buttons)
            await event.answer("Filter set to Registered Only ✅")

        elif data == b"out_flt_fresh":
            db.set_user_filter_mode(user_id, "fresh")
            text, buttons = get_output_settings_view(user_id)
            await event.edit(text, buttons=buttons)
            await event.answer("Filter set to Fresh Only ✦")

        elif data == b"out_flt_banned":
            db.set_user_filter_mode(user_id, "banned")
            text, buttons = get_output_settings_view(user_id)
            await event.edit(text, buttons=buttons)
            await event.answer("Filter set to Banned Only 🚫")

        elif data == b"out_close":
            await event.delete()
            await event.answer("Menu closed.")

    # ─── File Upload (Document) Bulk Check & Sessions ZIP Upload ──────────────

    @bot_client.on(events.NewMessage(func=lambda e: e.is_private and e.message.file and getattr(e.message.file, 'name', None)))
    async def file_upload_handler(event):
        user_id = event.sender_id
        is_admin = config.is_admin(user_id)
        if db.is_maintenance_mode() and not is_admin:
            await event.respond(db.get_maintenance_notice())
            return

        file_name = getattr(event.message.file, 'name', '') or 'unnamed_file'
        lower_name = file_name.lower()

        # 1. ZIP Archive for Worker Sessions Bulk Upload (100 - 200 accounts)
        if lower_name.endswith(".zip"):
            if not is_admin:
                await event.respond("⚠️ Only bot administrators can upload worker session ZIP archives.")
                return

            status_msg = await event.respond(
                f"📥 **Downloading ZIP Archive:** `{file_name}`\n"
                "⏳ Downloading file, please wait..."
            )
            try:
                content_bytes = await event.download_media(bytes)
                await status_msg.edit(
                    f"📦 **Processing ZIP Archive:** `{file_name}`\n"
                    "⏳ Extracting and validating Telethon `.session` files in parallel, please wait..."
                )
                res = await global_checker.import_sessions_from_zip(content_bytes)

                if res.get("success"):
                    sample_txt = ", ".join([f"`{s}`" for s in res.get("sample_extracted", [])])
                    await status_msg.edit(
                        "🎉 **Worker Sessions Successfully Imported!**\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"📦 **Archive Name:** `{file_name}`\n"
                        f"📁 **Sessions Extracted:** `{res['extracted_count']}` files\n"
                        f"🟢 **Active & Authorized Workers:** `{res['active_now']}` accounts\n"
                        f"⚡ **Total Pool Size:** `{res['total_configured']}` sessions\n"
                        f"📋 **Sample Extracted:** {sample_txt}\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        "🚀 **High-Speed MTProto Engine Ready!**\n"
                        f"Your bot will now automatically rotate across `{res['active_now']}` worker accounts for maximum speed and zero rate limits!",
                        buttons=[
                            [Button.inline("📱 View Worker Sessions", data=b"admin_manage_sessions")],
                            [Button.inline("🔍 Check Numbers Now", data=b"btn_check_numbers")]
                        ]
                    )
                else:
                    await status_msg.edit(f"❌ **Import Failed:** {res.get('error', 'Unknown error')}")
            except Exception as e:
                logger.exception(f"Error handling ZIP upload: {e}")
                await status_msg.edit(f"❌ **Error processing ZIP archive:** `{str(e)}`")
            return

        # 2. Single .session File Upload
        elif lower_name.endswith(".session"):
            if not is_admin:
                await event.respond("⚠️ Only bot administrators can upload worker session files.")
                return

            status_msg = await event.respond(f"📥 **Saving Worker Session:** `{file_name}`\n⏳ Verifying with Telegram...")
            try:
                content_bytes = await event.download_media(bytes)
                res = await global_checker.import_single_session_file(file_name, content_bytes)
                await status_msg.edit(
                    f"✅ **Worker Session Added!**\n"
                    f"• File: `{res['session_name']}`\n"
                    f"• Active Workers Ready: `{res['active_now']}` / `{res['total_configured']}`",
                    buttons=[[Button.inline("📱 View Worker Sessions", data=b"admin_manage_sessions")]]
                )
            except Exception as e:
                await status_msg.edit(f"❌ **Error saving session:** `{str(e)}`")
            return

        # 3. Text / CSV / Log File Upload for Bulk Number Checking (or Vexora Credentials Import)
        elif lower_name.endswith((".txt", ".csv", ".log")):
            if is_admin and admin_states.get(user_id, (None, None))[0] == "waiting_for_vexora_accounts":
                admin_states.pop(user_id, None)
                status_msg = await event.respond("⏳ **Logging into Vexora World Shop accounts from file...**\nPlease wait...")
                try:
                    content_bytes = await event.download_media(bytes)
                    text = content_bytes.decode("utf-8", errors="ignore")
                    res = await vexora.add_multiple_vexora_accounts(text)
                    msg, btns = format_vexora_import_report(res)
                    await status_msg.edit(msg, buttons=btns)
                except Exception as e:
                    await status_msg.edit(f"❌ Error importing accounts: {e}")
                return

            status_msg = await event.respond("📥 Reading uploaded numbers file, please wait...")
            try:
                content_bytes = await event.download_media(bytes)
                text = content_bytes.decode("utf-8", errors="ignore")
                phones = extract_phone_numbers(text)
                logger.info(f"File upload from user_id={user_id}: {file_name}, bytes={len(content_bytes)}, extracted={len(phones)}, sample={phones[:5]}")

                if not phones:
                    await status_msg.edit("⚠️ No valid phone numbers found in the file.")
                    return

                await status_msg.delete()
                await _process_bulk_check(event, phones, global_checker)
            except Exception as e:
                await status_msg.edit(f"❌ Error processing file: {e}")
            return

        # 4. Other unsupported file types
        else:
            await event.respond(
                "ℹ️ **Unsupported File Format**\n\n"
                "• To check phone numbers: upload a `.txt` or `.csv` file.\n"
                "• To add worker sessions (Admin): upload a `.zip` archive containing `.session` files or a single `.session` file."
            )

    # ─── General Text Messages & State Machine ─────────────────────────────────

    @bot_client.on(events.NewMessage(func=lambda e: e.is_private and not e.text.startswith('/') and e.text not in (
        "🔍 Check Numbers", "🔍 Check Number", "🔍 নম্বর চেক", "🔍 নাম্বার চেক",
        "🔍 Single Check", "🔍 একক নম্বর চেক",
        "📋 Bulk Check", "📋 বাল্ক নম্বর চেক",
        "🎁 Free Trial", "🎁 ফ্রি ট্রায়াল",
        "💳 Buy Plan", "💳 প্ল্যান কিনুন",
        "💳 Buy Credits", "💳 ক্রেডিট কিনুন",
        "📊 My Profile", "📊 আমার প্রোফাইল",
        "⚙️ Output Settings", "⚙️ আউটপুট সেটিংস", "⚙️ Output Mode",
        "📖 Help & Guide", "📖 ব্যবহারের নিয়ম",
        "👑 Admin Panel", "👑 অ্যাডমিন প্যানেল"
    )))
    async def direct_message_handler(event):
        user_id = event.sender_id
        text = event.text.strip()
        is_admin = config.is_admin(user_id)

        if db.is_maintenance_mode() and not is_admin:
            await event.respond(db.get_maintenance_notice())
            return

        # 1. Check if user is submitting a Binance TxID / Order ID
        if user_id in user_states:
            st, order_id = user_states.pop(user_id)
            if text.lower() in ("/cancel", "cancel"):
                await event.respond("❌ Payment submission cancelled.")
                return

            if st == "submit_txn":
                txn_id = text.strip()
                if len(txn_id) < 5:
                    await event.respond(
                        "⚠️ **Invalid Transaction ID**\n\n"
                        "The Transaction ID you entered is too short or invalid.\n"
                        "Please provide a valid Binance Transaction ID or Order ID.",
                        buttons=[
                            [Button.inline("🔄 Try Submitting Again", data=f"submit_pay_{order_id}".encode())],
                            [Button.inline("❌ Cancel Order", data=f"cancel_order_{order_id}".encode())]
                        ]
                    )
                    return

                order = db.get_order(order_id)
                if not order:
                    await event.respond("❌ Could not locate this order. It may have expired or been cancelled.")
                    return

                # Check if this transaction ID was already approved in another order
                if db.is_txn_already_used(txn_id, current_order_id=order_id):
                    await event.respond(
                        "⚠️ **Duplicate Transaction ID**\n\n"
                        f"The Transaction ID `{txn_id}` has already been redeemed for an active order.\n"
                        "Each payment can only be redeemed once.",
                        buttons=[
                            [Button.inline("🔄 Submit Different ID", data=f"submit_pay_{order_id}".encode())],
                            [Button.inline("❌ Cancel Order", data=f"cancel_order_{order_id}".encode())]
                        ]
                    )
                    return

                sender = await event.get_sender()
                uname = f"@{sender.username}" if getattr(sender, "username", None) else "No Username"
                expected_amt = float(order.get("amount_usdt", 0.0))

                # Check Payment Settings & API configuration
                p_settings = db.get_payment_settings()
                api_k = p_settings.get("binance_api_key", "").strip()
                sec_k = p_settings.get("binance_secret_key", "").strip()

                # Case A: Binance API credentials are configured -> STRICT VERIFICATION
                if api_k and sec_k:
                    api_ok, api_msg = await binance_pay.verify_binance_payment(api_k, sec_k, txn_id, order_id, expected_amt)

                    if not api_ok:
                        # REJECT: DO NOT APPROVE!
                        logger.warning(f"Binance payment rejected for Order {order_id}, TxID {txn_id}: {api_msg}")
                        fail_msg = (
                            "❌ **Payment Verification Failed**\n"
                            "━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"🔍 **Reason:** {api_msg}\n\n"
                            f"🆔 **Order ID:** `{order_id}`\n"
                            f"🧾 **Submitted ID:** `{txn_id}`\n"
                            f"💰 **Expected Amount:** `{expected_amt:.2f} USDT`\n\n"
                            "⚠️ **Troubleshooting Tips:**\n"
                            "• Make sure you sent the payment to our official Binance Pay ID.\n"
                            "• Make sure the transaction is marked **Completed / Success** on Binance.\n"
                            "• Copy and paste the exact **Transaction ID** or **Order ID** from Binance Pay history.\n"
                            "• If you just completed the payment, wait 1-2 minutes and try again.\n"
                            "━━━━━━━━━━━━━━━━━━━━━━"
                        )
                        buttons = [
                            [Button.inline("🔄 Try Submitting Again", data=f"submit_pay_{order_id}".encode())],
                            [Button.inline("❌ Cancel Order", data=f"cancel_order_{order_id}".encode())]
                        ]
                        if config.ADMIN_IDS:
                            buttons.append([Button.url("💬 Contact Support", f"tg://user?id={config.ADMIN_IDS[0]}")])
                        await event.respond(fail_msg, buttons=buttons)
                        return

                    # Payment is confirmed on Binance API!
                    db.submit_order_payment(order_id, txn_id)
                    approved = db.approve_order(order_id)
                    if approved:
                        await event.respond(
                            "🎉 **Payment Verified & Activated Automatically!**\n"
                            "━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"📦 **Package:** {approved['package_name']}\n"
                            f"🆔 **Order ID:** `{order_id}`\n"
                            f"🧾 **TxID:** `{txn_id}`\n"
                            f"⚡ **Status:** {api_msg}\n"
                            "━━━━━━━━━━━━━━━━━━━━━━\n"
                            "✅ Your account balance / subscription has been updated instantly!\n"
                            "All checking features are now unlocked below.",
                            buttons=get_main_keyboard(user_id, is_admin=False)
                        )
                        # Notify Admin of auto-activation
                        for a_id in config.ADMIN_IDS:
                            try:
                                await bot_client.send_message(
                                    a_id,
                                    f"⚡ **[AUTO-ACTIVATED] Binance Order Verified!**\n"
                                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                                    f"👤 **Customer:** `{user_id}` ({uname})\n"
                                    f"📦 **Package:** {order.get('package_name', 'Unknown')}\n"
                                    f"💰 **Amount:** {expected_amt:.2f} USDT\n"
                                    f"🆔 **Order ID:** `{order_id}`\n"
                                    f"🧾 **TxID:** `{txn_id}`\n"
                                    f"✅ **Binance API:** {api_msg}\n"
                                    "━━━━━━━━━━━━━━━━━━━━━━"
                                )
                            except Exception:
                                pass
                        return

                # Case B: Binance API credentials are NOT configured -> Manual Admin Review
                db.submit_order_payment(order_id, txn_id)
                await event.respond(
                    "✅ **Payment Details Submitted!**\n\n"
                    f"Order ID: `{order_id}`\n"
                    f"Binance Proof: `{txn_id}`\n\n"
                    "⏳ Your payment details have been forwarded to the Admin for manual review. "
                    "Your package will be activated shortly!"
                )
                admin_alert = (
                    "🔔 **NEW BINANCE PAYMENT SUBMITTED (Manual Review)**\n"
                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"👤 **Customer:** `{user_id}` ({uname})\n"
                    f"📦 **Package:** {order.get('package_name', 'Unknown')}\n"
                    f"💰 **Amount:** {expected_amt:.2f} USDT\n"
                    f"🆔 **Order ID:** `{order_id}`\n"
                    f"🧾 **Binance TxID / Order ID:** `{txn_id}`\n"
                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                    "Click below to approve and automatically credit the user:"
                )
                admin_buttons = [
                    [
                        Button.inline("✅ Approve & Activate", data=f"approve_ord_{order_id}".encode()),
                        Button.inline("❌ Reject", data=f"reject_ord_{order_id}".encode())
                    ]
                ]
                for a_id in config.ADMIN_IDS:
                    try:
                        await bot_client.send_message(a_id, admin_alert, buttons=admin_buttons)
                    except Exception as e:
                        logger.warning(f"Could not alert admin {a_id}: {e}")
                return

        # 2. Check if admin is in interactive state
        if user_id in admin_states and is_admin:
            st, extra = admin_states.pop(user_id)

            if text.lower() in ("/cancel", "cancel"):
                if isinstance(extra, dict) and "client" in extra:
                    try:
                        await extra["client"].disconnect()
                    except Exception:
                        pass
                await event.respond("❌ Action cancelled.")
                return

            if st == "edit_pkg_price":
                pkg_id = extra
                parts = text.split()
                try:
                    p_usdt = float(parts[0])
                    p_bdt = float(parts[1]) if len(parts) >= 2 else p_usdt * 120.0
                    if db.update_package(pkg_id, price_usdt=p_usdt, price_bdt=p_bdt):
                        await event.respond(f"✅ Price updated! `{pkg_id}` is now **${p_usdt:.2f} USDT** ({p_bdt:.0f} BDT).")
                    else:
                        await event.respond("❌ Failed to update price.")
                except Exception:
                    await event.respond("⚠️ Invalid price format. Example: `2.50` OR `2.50 300`")
                return

            elif st == "edit_pkg_val":
                pkg_id = extra
                try:
                    val = int(text)
                    pkg = db.get_package(pkg_id)
                    if pkg["plan_type"] == "credits":
                        db.update_package(pkg_id, credits=val)
                        await event.respond(f"✅ Credits updated! `{pkg_id}` now provides **{val} Credits**.")
                    else:
                        db.update_package(pkg_id, days=val)
                        await event.respond(f"✅ Duration updated! `{pkg_id}` now lasts **{val} Days**.")
                except Exception:
                    await event.respond("⚠️ Please send a valid number.")
                return

            elif st == "waiting_for_add_credit":
                parts = text.split()
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    t_id, amt = int(parts[0]), int(parts[1])
                    db.get_or_create_user(t_id)
                    if db.add_credits(t_id, amt):
                        await event.respond(f"✅ Successfully added **+{amt}** credits to User `{t_id}`!")
                        try:
                            t_admin = config.is_admin(t_id)
                            await bot_client.send_message(
                                t_id,
                                f"🎉 **Good News!**\nAdmin added **+{amt}** credits to your account!\nAll checking features are now unlocked.",
                                buttons=get_main_keyboard(t_id, is_admin=t_admin)
                            )
                        except Exception:
                            pass
                    else:
                        await event.respond("❌ Failed to add credits.")
                else:
                    await event.respond("⚠️ Invalid format. Example: `5597944494 100`")
                return

            elif st == "waiting_for_rem_credit":
                parts = text.split()
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    t_id, amt = int(parts[0]), int(parts[1])
                    if db.remove_credits(t_id, amt):
                        await event.respond(f"✅ Successfully deducted **-{amt}** credits from User `{t_id}`.")
                        try:
                            t_admin = config.is_admin(t_id)
                            await bot_client.send_message(
                                t_id,
                                f"ℹ️ **Credits Updated:** Admin deducted **-{amt}** credits from your balance.",
                                buttons=get_main_keyboard(t_id, is_admin=t_admin)
                            )
                        except Exception:
                            pass
                    else:
                        await event.respond("❌ Failed to deduct credits.")
                else:
                    await event.respond("⚠️ Invalid format. Example: `5597944494 20`")
                return

            elif st == "waiting_for_set_plan":
                parts = text.split()
                if len(parts) >= 2 and parts[0].isdigit():
                    t_id = int(parts[0])
                    plan = parts[1].lower()
                    days = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else None
                    db.get_or_create_user(t_id)
                    if db.set_user_plan(t_id, plan, days):
                        day_str = f" for {days} days" if days else " (Lifetime)"
                        await event.respond(f"✅ User `{t_id}` plan set to **{plan.upper()}**{day_str}!")
                        try:
                            t_admin = config.is_admin(t_id)
                            await bot_client.send_message(
                                t_id,
                                f"🌟 **Subscription Updated!**\nYour account has been upgraded to **{plan.upper()}**{day_str}!\nAll checking features are now unlocked.",
                                buttons=get_main_keyboard(t_id, is_admin=t_admin)
                            )
                        except Exception:
                            pass
                    else:
                        await event.respond("❌ Failed to set plan.")
                else:
                    await event.respond("⚠️ Invalid format. Example: `5597944494 vip 30`")
                return

            elif st == "waiting_for_user_info":
                if text.isdigit():
                    t_id = int(text)
                    u = db.get_user(t_id)
                    if u:
                        info = (
                            f"👤 **User Information: `{t_id}`**\n"
                            f"• Name: {u.get('first_name') or 'None'}\n"
                            f"• Username: @{u.get('username') or 'None'}\n"
                            f"• Plan: `{u.get('plan').upper()}`\n"
                            f"• Credits: `{u.get('credits')}`\n"
                            f"• Total Checks: `{u.get('total_checked')}`\n"
                            f"• Banned: {'Yes 🚫' if u.get('is_banned') else 'No ✅'}\n"
                            f"• Expires: `{u.get('plan_expires') or 'N/A'}`"
                        )
                        await event.respond(info)
                    else:
                        await event.respond(f"❌ User ID `{t_id}` not found in database.")
                else:
                    await event.respond("⚠️ Please send a numeric User ID.")
                return

            elif st == "waiting_for_broadcast":
                user_ids = db.get_all_user_ids()
                status_msg = await event.respond(f"📢 Broadcasting to `{len(user_ids)}` users...")
                success_count = 0
                for uid in user_ids:
                    try:
                        await bot_client.send_message(uid, f"📢 **Announcement:**\n\n{text}")
                        success_count += 1
                        await asyncio.sleep(0.05)
                    except Exception:
                        pass
                await status_msg.edit(f"✅ Broadcast finished! Delivered to `{success_count} / {len(user_ids)}` users.")
                return

            elif st == "waiting_for_ban_toggle":
                parts = text.split()
                if len(parts) == 2 and parts[1].isdigit():
                    action = parts[0].lower()
                    t_id = int(parts[1])
                    if action == "ban":
                        db.set_ban_status(t_id, True)
                        await event.respond(f"🚫 User `{t_id}` has been banned.")
                    elif action == "unban":
                        db.set_ban_status(t_id, False)
                        await event.respond(f"✅ User `{t_id}` has been unbanned.")
                    else:
                        await event.respond("⚠️ Invalid action. Use `ban <user_id>` or `unban <user_id>`.")
                else:
                    await event.respond("⚠️ Format: `ban 123456789` or `unban 123456789`")
                return

            elif st == "pay_set_id":
                cleaned_id = text.strip()
                db.set_setting("binance_pay_id", cleaned_id)
                await event.respond(
                    f"✅ **Binance Pay ID Updated!**\n\n"
                    f"New Pay ID: `{cleaned_id}`\n\n"
                    "All future user invoices will now display this Pay ID.",
                    buttons=[[Button.inline("⚙️ Back to Payment Settings", data=b"admin_manage_pay")]]
                )
                return

            elif st == "pay_set_name":
                cleaned_name = text.strip()
                db.set_setting("binance_pay_name", cleaned_name)
                await event.respond(
                    f"✅ **Payee Name Updated!**\n\n"
                    f"New Payee Name: `{cleaned_name}`",
                    buttons=[[Button.inline("⚙️ Back to Payment Settings", data=b"admin_manage_pay")]]
                )
                return

            elif st == "pay_set_api_key":
                cleaned_key = text.strip()
                db.set_setting("binance_api_key", cleaned_key)
                await event.respond(
                    "✅ **Binance API Key Saved!**\n\n"
                    f"Key: `{cleaned_key[:6]}...{cleaned_key[-4:]}`\n\n"
                    "💡 *Remember to also configure your Secret Key if you haven't yet.*",
                    buttons=[[Button.inline("⚙️ Back to Payment Settings", data=b"admin_manage_pay")]]
                )
                return

            elif st == "pay_set_secret_key":
                cleaned_sec = text.strip()
                db.set_setting("binance_secret_key", cleaned_sec)
                await event.respond(
                    "✅ **Binance Secret Key Saved!**\n\n"
                    "Your Secret Key has been securely updated.\n"
                    "You can test the connection now using the **Test Connection** button.",
                    buttons=[
                        [Button.inline("🧪 Test Binance API Connection", data=b"pay_test_api")],
                        [Button.inline("⚙️ Back to Payment Settings", data=b"admin_manage_pay")]
                    ]
                )
                return

            elif st == "trial_set_credits":
                try:
                    c_val = int(text.strip())
                    if c_val <= 0:
                        raise ValueError
                    db.set_free_trial_settings(credits=c_val)
                    await event.respond(
                        f"✅ **Free Trial Credits Updated!**\n\nNew users will now receive **{c_val} credits** upon claiming trial.",
                        buttons=[[Button.inline("🎁 Back to Trial Settings", data=b"admin_manage_trial")]]
                    )
                except ValueError:
                    await event.respond("⚠️ Invalid number. Please send a positive integer (e.g., `5`, `10`, `25`).")
                return

            elif st == "trial_set_days":
                try:
                    d_val = int(text.strip())
                    if d_val <= 0:
                        raise ValueError
                    db.set_free_trial_settings(days=d_val)
                    await event.respond(
                        f"✅ **Free Trial Duration Updated!**\n\nFree Trial will now remain valid for **{d_val} days**.",
                        buttons=[[Button.inline("🎁 Back to Trial Settings", data=b"admin_manage_trial")]]
                    )
                except ValueError:
                    await event.respond("⚠️ Invalid number. Please send a positive integer (e.g., `1`, `3`, `7`).")
                return

            elif st == "waiting_for_add_admin":
                try:
                    target_id = int(text.strip())
                    if db.is_admin_id(target_id):
                        await event.respond(f"ℹ️ User `{target_id}` is already an administrator.")
                        return
                    if db.add_admin(target_id, added_by=user_id):
                        await event.respond(
                            f"🎉 **Administrator Added Successfully!**\n\n"
                            f"User ID `{target_id}` now has full Admin access.",
                            buttons=[[Button.inline("👥 Manage Admins", data=b"admin_manage_admins")]]
                        )
                        try:
                            await bot_client.send_message(
                                target_id,
                                "👑 **Congratulations!**\nYou have been granted Administrator privileges in the bot. Use `/start` to access the Admin Panel."
                            )
                        except Exception:
                            pass
                    else:
                        await event.respond("❌ Failed to add administrator.")
                except ValueError:
                    await event.respond("⚠️ Invalid User ID. Please provide a numeric Telegram User ID (e.g. `123456789`).")
                return

            elif st == "waiting_for_rem_admin":
                try:
                    target_id = int(text.strip())
                    if target_id in config.ADMIN_IDS:
                        await event.respond("🛡️ **Cannot Remove Master Admin!**\nThis Admin ID is configured in system environment variables and cannot be demoted.")
                        return
                    if db.remove_admin(target_id):
                        await event.respond(
                            f"✅ **Administrator Removed!**\n\nUser ID `{target_id}` has been demoted from Admin.",
                            buttons=[[Button.inline("👥 Manage Admins", data=b"admin_manage_admins")]]
                        )
                        try:
                            await bot_client.send_message(
                                target_id,
                                "ℹ️ Your Administrator privileges have been revoked by the Master Admin."
                            )
                        except Exception:
                            pass
                    else:
                        await event.respond("⚠️ User ID is not currently in the dynamic admin list.")
                except ValueError:
                    await event.respond("⚠️ Invalid User ID. Please provide a numeric Telegram User ID (e.g. `123456789`).")
                return

            elif st == "waiting_for_reset_trial":
                try:
                    target_id = int(text.strip())
                    target_user = db.get_user(target_id)
                    if not target_user:
                        await event.respond(f"⚠️ User ID `{target_id}` was not found in the database.")
                        return
                    if db.reset_user_trial(target_id):
                        await event.respond(
                            f"✅ **Free Trial Eligibility Reset!**\n\nUser `{target_id}` can now claim the Free Trial again.",
                            buttons=[[Button.inline("🔙 Back to Admin Menu", data=b"admin_refresh")]]
                        )
                    else:
                        await event.respond("❌ Failed to reset trial for this user.")
                except ValueError:
                    await event.respond("⚠️ Invalid User ID. Please provide a numeric Telegram User ID (e.g. `123456789`).")
                return

            elif st == "waiting_for_maint_notice":
                new_notice = text.strip()
                db.set_maintenance_notice(new_notice)
                await event.respond(
                    "✅ **Custom Maintenance Notice Saved!**\n\n"
                    "Users will now see this notice whenever Maintenance Mode is active.",
                    buttons=[[Button.inline("🛠️ Back to Maintenance Settings", data=b"admin_manage_maint")]]
                )
                return

            elif st == "waiting_for_vexora_accounts":
                status_msg = await event.respond("⏳ **Logging into Vexora World Shop accounts...**\nPlease wait a moment...")
                res = await vexora.add_multiple_vexora_accounts(text)
                asyncio.create_task(api_creator.sync_vexora_accounts_to_render())
                msg, btns = format_vexora_import_report(res)
                await status_msg.edit(msg, buttons=btns)
                return

            elif st == "waiting_for_new_api_token_name":
                clean_name = text.strip() or "External Bot"
                await api_creator.create_and_save_api_token(clean_name)
                msg, btns = get_api_token_detail_view(0)
                await event.respond(msg, buttons=btns)
                return

            elif st == "waiting_for_tnc_url":
                cleaned_u = text.strip()
                db.set_api_provider_setting("provider_tnc_url", cleaned_u)
                await event.respond(
                    f"✅ **Web API Link Updated!**\n\n`{cleaned_u}`",
                    buttons=[[Button.inline("🌐 Back to API Management", data=b"admin_manage_api")]]
                )
                return

            elif st == "waiting_for_api_key":
                cleaned_k = text.strip()
                db.set_api_provider_setting("provider_api_key", cleaned_k)
                await event.respond(
                    f"✅ **Web API Key Updated!**\n\n`{cleaned_k}`",
                    buttons=[[Button.inline("🌐 Back to API Management", data=b"admin_manage_api")]]
                )
                return

            elif st == "session_login_phone":
                raw_p = text.strip().replace(" ", "").replace("-", "")
                norm = normalize_phone(raw_p)
                if not norm["valid"]:
                    await event.respond("⚠️ Invalid phone number. Please enter a valid number with country code (e.g. `+8801712345678` or `+12025550123`).")
                    return

                phone_to_send = norm["e164"]
                config.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
                sess_filename = f"worker_{int(datetime.utcnow().timestamp())}"
                sess_path = config.SESSIONS_DIR / sess_filename

                status_msg = await event.respond(f"⏳ Connecting to Telegram and requesting verification code for `{phone_to_send}`...")
                temp_client = TelegramClient(str(sess_path), config.API_ID, config.API_HASH)
                try:
                    await temp_client.connect()
                    sent_req = await temp_client.send_code_request(phone_to_send)
                    admin_states[user_id] = (
                        "session_login_code",
                        {
                            "client": temp_client,
                            "phone": phone_to_send,
                            "hash": sent_req.phone_code_hash,
                            "session_name": sess_filename,
                            "session_path": sess_path
                        }
                    )
                    await status_msg.edit(
                        "📩 **Verification Code Sent!**\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"Telegram has sent a login verification code to `{phone_to_send}` (via Telegram app or SMS).\n\n"
                        "👉 **Please reply with the code:**\n"
                        "💡 *Tip: Telegram sometimes blocks codes in bot chats. If sending normal digits fails, you can send with spaces like `1 2 3 4 5` or `code 12345`.*\n\n"
                        "*(Send `/cancel` to abort)*"
                    )
                except Exception as e:
                    try:
                        await temp_client.disconnect()
                    except Exception:
                        pass
                    if sess_path.with_suffix(".session").exists():
                        try:
                            sess_path.with_suffix(".session").unlink()
                        except Exception:
                            pass
                    await status_msg.edit(f"❌ **Failed to request code for `{phone_to_send}`:**\n`{str(e)}`")
                return

            elif st == "session_login_code":
                data = extra
                if not data or "client" not in data:
                    await event.respond("⚠️ Session login context expired. Please start over from Admin Panel -> Worker Sessions.")
                    return

                cleaned_code = re.sub(r"[^\d]", "", text)
                if not cleaned_code:
                    admin_states[user_id] = ("session_login_code", data)
                    await event.respond("⚠️ No digits detected. Please reply with the numeric login code (e.g. `1 2 3 4 5` or `12345`).")
                    return

                client = data["client"]
                phone = data["phone"]
                phone_hash = data["hash"]

                status_msg = await event.respond("⏳ Verifying code and logging in...")
                try:
                    await client.sign_in(phone=phone, code=cleaned_code, phone_code_hash=phone_hash)
                    me = await client.get_me()
                    await client.disconnect()

                    count = await global_checker.reload_sessions()
                    await status_msg.edit(
                        "🎉 **Worker Session Logged In Successfully!**\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"👤 **Account:** {me.first_name} {me.last_name or ''}\n"
                        f"📱 **Phone:** `+{me.phone}`\n"
                        f"🆔 **Telegram ID:** `{me.id}`\n"
                        f"⚡ **Total Active Worker Sessions:** `{count}`\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        "🚀 This account is now actively checking numbers at high speed with 0 third-party costs!",
                        buttons=[[Button.inline("📱 Manage Worker Sessions", data=b"admin_manage_sessions")]]
                    )
                except errors.SessionPasswordNeededError:
                    admin_states[user_id] = ("session_login_2fa", data)
                    await status_msg.edit(
                        "🔒 **Two-Step Verification (2FA) Active!**\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        "This account has a Cloud Password (2FA) enabled.\n\n"
                        "👉 **Please reply with your 2FA Password:**\n\n"
                        "*(Send `/cancel` to abort)*"
                    )
                except (errors.PhoneCodeInvalidError, errors.PhoneCodeExpiredError) as e:
                    admin_states[user_id] = ("session_login_code", data)
                    await status_msg.edit(
                        f"❌ **Invalid or Expired Code!**\n\n"
                        f"Telegram rejected the code `{cleaned_code}`. Please check your Telegram app and send the correct code again:\n\n"
                        "*(Send `/cancel` to abort)*"
                    )
                except Exception as e:
                    try:
                        await client.disconnect()
                    except Exception:
                        pass
                    sess_path = data.get("session_path")
                    if sess_path and sess_path.with_suffix(".session").exists():
                        try:
                            sess_path.with_suffix(".session").unlink()
                        except Exception:
                            pass
                    await status_msg.edit(f"❌ **Login failed:** `{str(e)}`")
                return

            elif st == "session_login_2fa":
                data = extra
                if not data or "client" not in data:
                    await event.respond("⚠️ Session login context expired. Please start over from Admin Panel -> Worker Sessions.")
                    return

                client = data["client"]
                pwd = text.strip()

                status_msg = await event.respond("⏳ Verifying 2FA password...")
                try:
                    await client.sign_in(password=pwd)
                    me = await client.get_me()
                    await client.disconnect()

                    count = await global_checker.reload_sessions()
                    await status_msg.edit(
                        "🎉 **Worker Session Logged In Successfully!**\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"👤 **Account:** {me.first_name} {me.last_name or ''}\n"
                        f"📱 **Phone:** `+{me.phone}`\n"
                        f"🆔 **Telegram ID:** `{me.id}`\n"
                        f"⚡ **Total Active Worker Sessions:** `{count}`\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        "🚀 This account is now actively checking numbers at high speed with 0 third-party costs!",
                        buttons=[[Button.inline("📱 Manage Worker Sessions", data=b"admin_manage_sessions")]]
                    )
                except Exception as e:
                    try:
                        await client.disconnect()
                    except Exception:
                        pass
                    sess_path = data.get("session_path")
                    if sess_path and sess_path.with_suffix(".session").exists():
                        try:
                            sess_path.with_suffix(".session").unlink()
                        except Exception:
                            pass
                    await status_msg.edit(f"❌ **2FA Verification Failed:** `{str(e)}`\nPlease verify password and try again from Worker Sessions menu.")
                return

            elif st == "waiting_for_otp_phone":
                cleaned_target = text.strip()
                status_msg = await event.respond(f"⏳ **Searching Worker Account & Fetching OTP:** `{cleaned_target}`\nPlease wait...")
                res = await global_checker.get_session_login_code(cleaned_target)
                card_text, card_buttons = format_otp_card(res, cleaned_target)
                await status_msg.edit(card_text, buttons=card_buttons)
                return

            elif st == "waiting_for_2fa_phone":
                cleaned_target = text.strip()
                status_msg = await event.respond(f"⏳ **Checking 2FA status for `{cleaned_target}`...**")
                res = await global_checker.get_session_2fa_status(cleaned_target)
                card_text, card_buttons = format_2fa_single_card(res, cleaned_target)
                await status_msg.edit(card_text, buttons=card_buttons)
                return

        # 3. Normal phone number verification
        phones = extract_phone_numbers(text)
        logger.info(f"Direct message from user_id={user_id}: text_len={len(text)}, phones_extracted={len(phones)}, sample={phones[:5]}")
        if not phones:
            await event.respond("ℹ️ Please enter a valid phone number (e.g., `+8801712345678`) or tap a menu button below.")
            return

        if len(phones) == 1:
            await _process_single_check(event, phones[0], global_checker)
        else:
            await _process_bulk_check(event, phones, global_checker)


# ─── Core Verification Processors ─────────────────────────────────────────────

async def _process_single_check(event, raw_phone: str, checker: TelegramChecker):
    user_id = event.sender_id
    is_admin = config.is_admin(user_id)

    if db.is_maintenance_mode() and not is_admin:
        await event.respond(db.get_maintenance_notice())
        return

    access = db.has_access_or_credits(user_id, is_admin)
    if not access["allowed"]:
        if access["reason"] == "banned":
            await event.respond("🚫 Your account is suspended.")
            return
        await _show_no_credit_warning(event)
        return

    status_msg = await event.respond(f"⏳ **Verifying:** `{raw_phone}`\nPlease wait...")

    result = await checker.check_number(raw_phone)

    if result.get("success"):
        db.deduct_credit_and_log(user_id, result.get("phone", raw_phone), result.get("exists", False), is_admin)

    user = db.get_user(user_id) or {}
    rem_credits = user.get("credits", 0)
    plan = "admin" if is_admin else user.get("plan", "free")

    msg_text = format_single_result_message(result, rem_credits, plan)
    buttons = []
    if result.get("exists") and result.get("username"):
        raw_user = str(result["username"]).strip().lstrip("@")
        if re.match(r"^[A-Za-z0-9_]{4,32}$", raw_user) and raw_user.lower() != "none":
            buttons.append([Button.url("🔗 Open Telegram Profile", f"https://t.me/{raw_user}")])

    try:
        await status_msg.edit(msg_text, buttons=buttons if buttons else None)
    except Exception:
        await status_msg.edit(msg_text)

    if not is_admin and plan not in ("vip", "unlimited") and rem_credits <= 0:
        await event.respond(
            "⚠️ **You have used all your credits!** (Balance: 0)\n"
            "Checking features are now locked until renewed. Please choose a subscription plan below.",
            buttons=get_main_keyboard(user_id, is_admin=False)
        )
        await event.respond(
            "👇 **Renew Subscription:**",
            buttons=[[Button.inline("💳 View & Buy Plans (Binance Pay)", data=b"show_packages_menu")]]
        )


async def _process_bulk_check(event, phones: List[str], checker: TelegramChecker):
    user_id = event.sender_id
    is_admin = config.is_admin(user_id)

    if db.is_maintenance_mode() and not is_admin:
        await event.respond(db.get_maintenance_notice())
        return

    if len(phones) > 2000:
        await event.respond("⚠️ Maximum batch size is 2000 numbers per request. Checking the first 2000 numbers.")
        phones = phones[:2000]

    count = len(phones)
    access = db.has_access_or_credits(user_id, is_admin)

    if not access["allowed"]:
        if access["reason"] == "banned":
            await event.respond("🚫 Your account is suspended.")
            return
        await _show_no_credit_warning(event)
        return

    if not is_admin and access.get("plan") not in ("vip", "unlimited"):
        avail_credits = access.get("credits", 0)
        if avail_credits < count:
            await event.respond(
                f"⚠️ **Insufficient Credits!**\n"
                f"You submitted `{count}` numbers, but your balance has `{avail_credits}` credits.\n\n"
                f"💡 Tap '💳 Buy Credits' to purchase more."
            )
            return

    status_msg = await event.respond(f"⚡ **Bulk Checking Started:** `{count}` numbers...\n⏳ Verifying at super-fast speed, please wait...")

    bulk_res = await checker.check_bulk_numbers(phones, concurrency=50)

    db.deduct_bulk_credits_and_log(user_id, count, is_admin)

    user = db.get_user(user_id) or {}
    rem_credits = user.get("credits", 0)
    plan = "admin" if is_admin else user.get("plan", "free")

    # Retrieve User Preferences
    prefs = db.get_user_preferences(user_id)
    out_format = prefs.get("output_format", "file")
    filter_mode = prefs.get("filter_mode", "all")

    summary_text = format_bulk_summary_message(bulk_res, rem_credits, plan, filter_mode)

    if bulk_res.get("error"):
        summary_text += f"\n⚠️ **API Notice:** {bulk_res['error']}\n"

    sections = []
    if filter_mode == "registered":
        target_items = bulk_res.get("used", [])
        flt_title = f"Already Registered / Session ({len(target_items)})"
        if target_items:
            sections.append((f"🔐 **Already Registered / Session ({len(target_items)}):**", target_items))
    elif filter_mode == "fresh":
        target_items = bulk_res.get("fresh", [])
        flt_title = f"Non-Registered / Fresh ({len(target_items)})"
        if target_items:
            sections.append((f"✦ **Non-Registered / Fresh ({len(target_items)}):**", target_items))
    elif filter_mode == "banned":
        target_items = bulk_res.get("banned", [])
        flt_title = f"Banned Numbers ({len(target_items)})"
        if target_items:
            sections.append((f"🚫 **Banned Numbers ({len(target_items)}):**", target_items))
    else:  # "all"
        fresh_list = bulk_res.get("fresh", [])
        used_list = bulk_res.get("used", [])
        invalid_list = bulk_res.get("invalid", [])
        banned_list = bulk_res.get("banned", [])
        target_items = fresh_list + used_list + invalid_list + banned_list
        flt_title = f"All Verified Numbers ({len(target_items)})"
        if fresh_list:
            sections.append((f"✦ **Non-Registered / Fresh ({len(fresh_list)}):**", fresh_list))
        if used_list:
            sections.append((f"🔐 **Already Registered / Session ({len(used_list)}):**", used_list))
        if invalid_list:
            sections.append((f"⚠️ **Invalid / Flood ({len(invalid_list)}):**", invalid_list))
        if banned_list:
            sections.append((f"🚫 **Banned Numbers ({len(banned_list)}):**", banned_list))

    # For batches <= 30 numbers or when text output is chosen, show grouped sections directly in chat
    if count <= 30 or out_format == "text":
        if not target_items:
            full_msg = summary_text + f"\nℹ️ *No numbers found for: {flt_title}.*"
            await status_msg.edit(full_msg)
        else:
            blocks = [f"{title}\n" + "\n".join(f"`{it['phone']}`" for it in items) for title, items in sections]
            grouped_text = "\n" + "\n\n".join(blocks)
            full_msg = summary_text + grouped_text
            if len(full_msg) <= 3900:
                await status_msg.edit(full_msg)
            else:
                await status_msg.edit(summary_text + f"\n📋 **{flt_title} নিচে আলাদা আলাদা সেকশনে পাঠানো হলো:**")
                for title, items in sections:
                    chunk = f"{title}\n"
                    for item in items:
                        line_str = f"`{item['phone']}`\n"
                        if len(chunk) + len(line_str) > 3500:
                            await event.respond(chunk)
                            chunk = ""
                        chunk += line_str
                    if chunk:
                        await event.respond(chunk)

        # If user explicitly preferred file delivery, also provide the downloadable report file
        if out_format == "file" and count > 1:
            report_content = build_bulk_file_content(bulk_res, filter_mode)
            if report_content:
                file_bytes = io.BytesIO(report_content.encode("utf-8"))
                file_bytes.name = f"{filter_mode}_numbers_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
                await event.respond(f"📁 **Download Report File ({flt_title}):**", file=file_bytes)

    else:
        # File Mode for large bulk (> 30 numbers): Delivery as .txt file, chat displays summary
        report_content = build_bulk_file_content(bulk_res, filter_mode)
        if not report_content:
            summary_text += f"\nℹ️ *No numbers found for: {flt_title}.*"
            await status_msg.edit(summary_text)
        else:
            summary_text += f"\n📁 *{flt_title} are attached in the .txt file below.*"
            file_bytes = io.BytesIO(report_content.encode("utf-8"))
            file_bytes.name = f"{filter_mode}_numbers_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"

            await status_msg.edit(summary_text)
            await event.respond(f"📁 **Download File ({flt_title}):**", file=file_bytes)

    if not is_admin and plan not in ("vip", "unlimited") and rem_credits <= 0:
        await event.respond(
            "⚠️ **You have used all your credits!** (Balance: 0)\n"
            "Checking features are now locked until renewed. Please choose a subscription plan below.",
            buttons=get_main_keyboard(user_id, is_admin=False)
        )
        await event.respond(
            "👇 **Renew Subscription:**",
            buttons=[[Button.inline("💳 View & Buy Plans (Binance Pay)", data=b"show_packages_menu")]]
        )


# ─── UI Helper Displays ───────────────────────────────────────────────────────

async def _show_output_settings(event):
    """Displays user's output and delivery settings menu."""
    user_id = event.sender_id
    text, buttons = get_output_settings_view(user_id)
    await event.respond(text, buttons=buttons)


async def _show_help(event):
    help_text = (
        "📖 **User Guide & Instructions:**\n\n"
        "1️⃣ **Check Numbers:**\n"
        "Tap **`🔍 Check Numbers`** and send a phone number (e.g. `+8801712345678`), multiple numbers at once, or upload a `.txt` file containing up to 2,000+ numbers!\n\n"
        "2️⃣ **Output & Delivery Settings:**\n"
        "Tap **`⚙️ Output Settings`** to customize whether results arrive as a `.TXT File` or `Text Message`, and filter by Registered, Fresh, or Banned accounts.\n\n"
        "3️⃣ **Status Meanings:**\n"
        f"• **USED:** Actively registered {emojis.EMOJI_TG} Telegram account.\n"
        "• **FRESH:** Clean number, not registered on Telegram.\n"
        "• **BANNED:** Permanently banned or restricted by Telegram."
    )
    await event.respond(help_text)


async def _show_myplan(event):
    user_id = event.sender_id
    user = db.get_user(user_id) or db.get_or_create_user(user_id)
    is_admin = config.is_admin(user_id)

    plan = "👑 ADMIN" if is_admin else user.get("plan", "free").upper()
    credits = "♾️ Unlimited" if is_admin or user.get("plan") in ("vip", "unlimited") else f"{user.get('credits', 0)} Credits"
    total_checked = user.get("total_checked", 0)
    expires = user.get("plan_expires")
    exp_text = f"\n⏳ **Expires On:** `{expires[:10]}`" if expires else ""

    prefs = db.get_user_preferences(user_id)
    fmt_txt = f"{emojis.EMOJI_DRIVE} .TXT File" if prefs.get("output_format") == "file" else f"{emojis.EMOJI_MSG} Text Message"
    flt_map = {
        "all": f"{emojis.EMOJI_META} All Numbers",
        "registered": f"{emojis.EMOJI_TG} Registered Only",
        "fresh": "✦ Fresh Only",
        "banned": "🚫 Banned Only"
    }
    flt_txt = flt_map.get(prefs.get("filter_mode"), f"{emojis.EMOJI_META} All Numbers")

    text = (
        f"📊 {emojis.EMOJI_TG} **Account Profile & Subscription**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 {emojis.EMOJI_TG} **User ID:** `{user_id}`\n"
        f"🏷️ **Current Plan:** **{plan}**{exp_text}\n"
        f"{emojis.EMOJI_CARD} **Available Credits:** **{credits}**\n"
        f"🔢 **Total Numbers Checked:** `{total_checked}`\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📄 **Delivery Format:** {fmt_txt}\n"
        f"🎯 **Output Filter:** {flt_txt}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 Upgrade your plan or customize delivery settings below:"
    )
    buttons = [
        [Button.inline("⚙️ Customize Output Settings", data=b"show_output_settings")]
    ]
    if not is_admin:
        buttons.append([Button.inline(f"💳 {emojis.EMOJI_BINANCE} Buy Plan with Binance Pay", data=b"show_packages_menu")])
    await event.respond(text, buttons=buttons)


async def _handle_claim_free_trial(event):
    """Handles user request to claim the one-time Free Trial."""
    user_id = event.sender_id
    success, msg, _ = db.claim_free_trial(user_id)
    if success:
        await event.respond(
            msg + "\n\n🎉 **All checking features are now unlocked below!**\nTap **`🔍 Check Numbers`** to begin checking.",
            buttons=get_main_keyboard(user_id, is_admin=False)
        )
    else:
        buttons = [
            [Button.inline("💳 View & Buy Plans", data=b"show_packages_menu")]
        ]
        await event.respond(msg, buttons=buttons)


async def _show_buy_plans(event):
    """Displays dynamic packages from database with 1-click Binance Pay purchase buttons."""
    pkgs = db.get_all_packages(active_only=True)
    text = (
        f"💎 {emojis.EMOJI_BINANCE} **Subscription & Credit Packages (Binance Pay)**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Select a package below to pay securely with Binance Pay:\n\n"
    )

    buttons = []
    for p in pkgs:
        val_str = f"{p['credits']} Checks" if p["plan_type"] == "credits" else f"{p['duration_days']} Days Unlimited"
        text += f"• **{p['name']}**: {val_str} — **${p['price_usdt']:.2f} {emojis.EMOJI_USDT} USDT**\n"
        buttons.append([Button.inline(f"💎 Buy {p['name']} (${p['price_usdt']:.2f})", data=f"buy_pkg_{p['pkg_id']}".encode())])

    text += (
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "⚡ Automated delivery upon payment confirmation!"
    )
    contact_admin = f"tg://user?id={config.ADMIN_IDS[0]}" if config.ADMIN_IDS else "https://t.me/Fast_TG_Checkerbot"
    buttons.append([Button.url("💬 Contact Admin Directly", contact_admin)])

    await event.respond(text, buttons=buttons)

_show_buy_credits = _show_buy_plans


async def _show_no_credit_warning(event):
    user_id = event.sender_id
    is_admin = config.is_admin(user_id)
    user_data = db.get_or_create_user(user_id)
    has_claimed = bool(user_data.get("has_claimed_trial"))
    keyboard = get_main_keyboard(user_id, is_admin=is_admin)

    if not has_claimed:
        trial_cfg = db.get_free_trial_settings()
        text = (
            f"🔒 {emojis.EMOJI_LOCK} **Checking Features Locked**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"You need credits to check {emojis.EMOJI_TG} Telegram numbers.\n\n"
            f"🎁 Claim your **Free Trial** or {emojis.EMOJI_CARD} **Buy a Plan** below to unlock all checking features!"
        )
        quick_btns = []
        if trial_cfg.get("enabled"):
            quick_btns.append([Button.inline(f"🎁 Claim Free Trial ({trial_cfg.get('credits', 10)} Checks)", data=b"claim_trial_btn")])
        quick_btns.append([Button.inline("💳 View & Buy Plans", data=b"show_packages_menu")])
    else:
        text = (
            f"⚠️ {emojis.EMOJI_CARD} **You Have Run Out of Credits!**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 Your balance is **0 Credits**. To continue checking phone numbers, please purchase credits or get an Unlimited VIP plan via {emojis.EMOJI_BINANCE} Binance Pay.\n\n"
            "Click below to choose a package:"
        )
        quick_btns = [
            [Button.inline("💳 Buy Plan with Binance Pay", data=b"show_packages_menu")]
        ]

    await event.respond(text, buttons=keyboard)
    await event.respond("⚡ **Available Actions:**", buttons=quick_btns)


async def _show_admin_panel(event):
    """Displays Admin dashboard with live stats and interactive control buttons."""
    stats = db.get_stats()
    active_s = global_checker.total_sessions if global_checker else 0
    maint_mode = db.is_maintenance_mode()
    maint_txt = "🟢 Active (Users Blocked)" if maint_mode else "🔴 Inactive (Normal Operation)"
    sess_status = "🟢 ON" if db.is_session_check_enabled() else "🔴 OFF"
    api_status = "🟢 ON" if db.is_api_check_enabled() else "🔴 OFF"
    text = (
        f"👑 {emojis.EMOJI_TG} **Admin Control Panel (Live Dashboard)**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 **Total Registered Users:** `{stats['total_users']}`\n"
        f"🔢 **Total Verifications:** `{stats['total_checks']}`\n"
        f"⭐ **Active VIP Subscribers:** `{stats['active_subscribers']}`\n"
        f"⏳ {emojis.EMOJI_BINANCE} **Pending Binance Orders:** `{stats.get('pending_orders', 0)}`\n"
        f"⚡ {emojis.EMOJI_TG} **MTProto Sessions Pool:** `{active_s}`\n"
        f"⚙️ **Check Engines:** 📱 Session: {sess_status} | 🌐 {emojis.EMOJI_META} API: {api_status}\n"
        f"🛠️ **Maintenance Mode:** {maint_txt}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "👇 **Click any button below to manage users, packages, or settings:**"
    )
    await event.respond(text, buttons=get_admin_inline_keyboard())


# ─── Main Startup ─────────────────────────────────────────────────────────────

async def _start_health_server(port: int):
    """Lightweight HTTP /health responder for cloud platforms (e.g. Render Web Service)."""
    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            await asyncio.wait_for(reader.read(1024), timeout=5.0)
            body = b'{"status":"ok","service":"telegram-number-checker-bot"}'
            resp = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                + f"Content-Length: {len(body)}\r\n".encode("ascii")
                + b"Connection: close\r\n\r\n"
                + body
            )
            writer.write(resp)
            await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    server = await asyncio.start_server(handle_client, "0.0.0.0", port)
    logger.info(f"🌐 Health HTTP server listening on 0.0.0.0:{port}")
    return server


async def _vexora_session_monitor_loop() -> None:
    """Periodically checks Vexora sessions and auto-relogins / notifies admins on expiration."""
    await asyncio.sleep(300)
    while True:
        try:
            if vexora.get_vexora_accounts():
                await vexora.refresh_all_vexora_accounts()
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning(f"Vexora session monitor error: {e}")
        await asyncio.sleep(900)


async def main():
    print("=" * 60, flush=True)
    print("🚀 Telegram Number Checker Bot Starting...", flush=True)
    print("=" * 60, flush=True)

    if not config.validate_config(require_bot=True, require_worker=False):
        sys.exit(1)

    health_server = None
    port_raw = os.getenv("PORT", "").strip()
    if port_raw.isdigit() and int(port_raw) > 0:
        health_server = await _start_health_server(int(port_raw))

    checker = TelegramChecker()
    await checker.start()

    print("Starting Telegram Bot Interface...", flush=True)

    # Reset any stale webhook or buffered updates on Telegram Bot API
    try:
        import urllib.request
        del_url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/deleteWebhook?drop_pending_updates=False"
        with urllib.request.urlopen(urllib.request.Request(del_url), timeout=5) as r:
            pass
    except Exception as we:
        logger.debug(f"Webhook reset: {we}")

    bot_client = TelegramClient(config.BOT_SESSION_NAME, config.API_ID, config.API_HASH)
    bot_client.parse_mode = CustomMarkdownParser
    await bot_client.start(bot_token=config.BOT_TOKEN)
    setup_handlers(bot_client, checker)
    monitor_task = asyncio.create_task(_vexora_session_monitor_loop())
    bot_me = await bot_client.get_me()
    print(f"✅ Bot Online & Ready: @{bot_me.username}", flush=True)
    if config.ADMIN_IDS:
        print(f"👑 Configured Admin IDs: {config.ADMIN_IDS}", flush=True)
    print("Bot is listening for messages (Press Ctrl+C to stop).", flush=True)
    print("=" * 60, flush=True)

    try:
        await bot_client.run_until_disconnected()
    finally:
        monitor_task.cancel()
        if health_server is not None:
            health_server.close()
            await health_server.wait_closed()
        await checker.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nBot stopped.")
    except Exception as e:
        logger.exception(f"Fatal error: {e}")
