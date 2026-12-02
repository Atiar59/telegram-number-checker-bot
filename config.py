"""
Configuration Manager for Telegram Number Checker Bot
Loads and validates settings from .env file.
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Base Directory
BASE_DIR = Path(__file__).resolve().parent

# Ensure UTF-8 console output on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Load environment variables
ENV_FILE = BASE_DIR / ".env"
load_dotenv(ENV_FILE)

# Telegram MTProto API Credentials (my.telegram.org)
API_ID_RAW = os.getenv("API_ID", "").strip()
API_ID = int(API_ID_RAW) if API_ID_RAW.isdigit() else 0
API_HASH = os.getenv("API_HASH", "").strip()

# Telegram Bot Token (@BotFather)
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

# Default Country Code (for formatting local numbers like 017...)
DEFAULT_COUNTRY = os.getenv("DEFAULT_COUNTRY", "BD").strip().upper()

# Session Configurations
USER_SESSION_NAME = os.getenv("USER_SESSION_NAME", "user_session").strip()
BOT_SESSION_NAME = os.getenv("BOT_SESSION_NAME", "bot_session").strip()
USER_STRING_SESSION = os.getenv("USER_STRING_SESSION", "").strip()
SESSIONS_DIR = BASE_DIR / "sessions"
os.makedirs(SESSIONS_DIR, exist_ok=True)

# Admin IDs (comma-separated list of numeric Telegram user IDs, e.g. 12345678,87654321)
ADMIN_IDS_RAW = os.getenv("ADMIN_IDS", "").strip()
ADMIN_IDS = [int(x.strip()) for x in ADMIN_IDS_RAW.split(",") if x.strip().isdigit()]

# Default Free Trial Credits for new users
DEFAULT_FREE_CREDITS = int(os.getenv("DEFAULT_FREE_CREDITS", "5").strip())

# Binance Pay Settings
BINANCE_PAY_ID = os.getenv("BINANCE_PAY_ID", "").strip()
BINANCE_PAY_NAME = os.getenv("BINANCE_PAY_NAME", "Admin").strip()
BINANCE_PAY_API_KEY = os.getenv("BINANCE_PAY_API_KEY", "").strip()
BINANCE_PAY_SECRET_KEY = os.getenv("BINANCE_PAY_SECRET_KEY", "").strip()

def is_admin(user_id: int) -> bool:
    """Checks if a given user_id is an admin (config or dynamically added)."""
    if user_id in ADMIN_IDS:
        return True
    try:
        import database
        return database.is_admin_id(user_id)
    except Exception:
        return False

def validate_config(require_bot: bool = True, require_worker: bool = True):
    """
    Validates essential environment variables.
    Exits with informative error if configuration is incomplete.
    """
    errors = []

    if not API_ID or API_ID == 0:
        errors.append("❌ API_ID পাওয়া যায়নি বা সঠিক নয়! my.telegram.org থেকে API_ID সংগ্রহ করে .env ফাইলে বসান।")
    
    if not API_HASH:
        errors.append("❌ API_HASH পাওয়া যায়নি! my.telegram.org থেকে API_HASH সংগ্রহ করে .env ফাইলে বসান।")

    if require_bot and not BOT_TOKEN:
        errors.append("❌ BOT_TOKEN পাওয়া যায়নি! @BotFather থেকে বটের টোকেন নিয়ে .env ফাইলে যোগ করুন।")

    if errors:
        print("\n" + "="*60)
        print("⚠️ কনফিগারেশন ত্রুটি (Configuration Error):")
        print("="*60)
        for err in errors:
            print(err)
        print("\nঅনুগ্রহ করে .env ফাইলটি সঠিকভাবে পূরণ করুন। উদাহরণ দেখতে .env.example চেক করুন।")
        print("="*60 + "\n")
        return False

    return True
