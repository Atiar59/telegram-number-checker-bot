"""
Database Manager for Telegram Number Checker Bot
Uses SQLite to store user credits, subscriptions, history, and system settings.
"""

import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Tuple

DB_PATH = Path(__file__).resolve().parent / "bot_database.sqlite"


def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initializes SQLite database tables and enables WAL mode."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                credits INTEGER DEFAULT 0,
                total_checked INTEGER DEFAULT 0,
                plan TEXT DEFAULT 'free',
                plan_expires TIMESTAMP,
                is_banned INTEGER DEFAULT 0,
                output_format TEXT DEFAULT 'file',
                filter_mode TEXT DEFAULT 'all',
                has_claimed_trial INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Migration: ensure output_format, filter_mode, and has_claimed_trial exist for existing databases
        cursor.execute("PRAGMA table_info(users)")
        existing_cols = [r["name"] for r in cursor.fetchall()]
        if "output_format" not in existing_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN output_format TEXT DEFAULT 'file'")
        if "filter_mode" not in existing_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN filter_mode TEXT DEFAULT 'all'")
        if "has_claimed_trial" not in existing_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN has_claimed_trial INTEGER DEFAULT 0")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS check_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                phone TEXT,
                found INTEGER,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS packages (
                pkg_id TEXT PRIMARY KEY,
                name TEXT,
                credits INTEGER DEFAULT 0,
                plan_type TEXT DEFAULT 'credits',
                duration_days INTEGER DEFAULT 0,
                price_usdt REAL DEFAULT 1.0,
                price_bdt REAL DEFAULT 100.0,
                is_active INTEGER DEFAULT 1
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                user_id INTEGER,
                pkg_id TEXT,
                amount_usdt REAL,
                binance_txn_id TEXT,
                status TEXT DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS system_settings (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS bot_admins (
                user_id INTEGER PRIMARY KEY,
                added_by INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Seed default packages if empty
        cursor.execute("SELECT COUNT(*) as count FROM packages")
        if cursor.fetchone()["count"] == 0:
            default_pkgs = [
                ("starter", "🥉 Starter Package", 100, "credits", 0, 0.50, 50.0, 1),
                ("pro", "🥈 Pro Package", 500, "credits", 0, 2.00, 200.0, 1),
                ("business", "🥇 Business Package", 1500, "credits", 0, 5.00, 500.0, 1),
                ("vip_monthly", "👑 VIP Unlimited Monthly", 0, "unlimited", 30, 10.00, 1000.0, 1),
            ]
            cursor.executemany(
                """INSERT INTO packages (pkg_id, name, credits, plan_type, duration_days, price_usdt, price_bdt, is_active)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                default_pkgs
            )

        # Seed default settings if empty
        cursor.execute("SELECT COUNT(*) as count FROM system_settings")
        if cursor.fetchone()["count"] == 0:
            default_settings = [
                ("binance_pay_id", "559794449"),
                ("binance_pay_name", "Admin"),
                ("binance_api_key", ""),
                ("binance_secret_key", ""),
                ("auto_approve", "0"),
                ("free_trial_enabled", "1"),
                ("free_trial_credits", "5"),
                ("free_trial_days", "3"),
                ("maintenance_mode", "0")
            ]
            cursor.executemany(
                "INSERT OR IGNORE INTO system_settings (key, value) VALUES (?, ?)",
                default_settings
            )

        # Ensure trial keys and maintenance_mode exist in existing system_settings
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('free_trial_enabled', '1')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('free_trial_credits', '5')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('free_trial_days', '3')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('maintenance_mode', '0')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('provider_tnc_enabled', '1')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('provider_tnc_url', 'https://vexoraworldshop.com/')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('provider_api_key', 'tg_dev_test_key_12345')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('vexora_url_migrated_v1', '0')")
        cursor.execute("SELECT value FROM system_settings WHERE key = 'vexora_url_migrated_v1'")
        _migr_row = cursor.fetchone()
        if not _migr_row or _migr_row[0] != '1':
            cursor.execute("UPDATE system_settings SET value = 'https://vexoraworldshop.com/' WHERE key = 'provider_tnc_url' AND (value LIKE '%telegramnumberchecker.com%' OR value LIKE '%onrender.com%' OR value LIKE '%zelnum.com%' OR value = '')")
            cursor.execute("INSERT OR REPLACE INTO system_settings (key, value) VALUES ('vexora_url_migrated_v1', '1')")
        cursor.execute("UPDATE system_settings SET value = '1' WHERE key = 'provider_tnc_enabled'")
        cursor.execute("DELETE FROM system_settings WHERE key IN ('provider_tgval_enabled', 'provider_tgval_url', 'provider_tgval_api_key', 'api_routing_mode')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('session_check_enabled', '1')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('api_check_enabled', '1')")
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('engine_priority', 'split')")

        conn.commit()


def get_or_create_user(user_id: int, username: Optional[str] = None, first_name: Optional[str] = None) -> Dict[str, Any]:
    """Retrieves an existing user or creates a new one."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()

        if row:
            # Update username/first_name if changed
            cursor.execute(
                "UPDATE users SET username = ?, first_name = ? WHERE user_id = ?",
                (username or row["username"], first_name or row["first_name"], user_id)
            )
            conn.commit()
            return dict(row)

        # Create new user with 0 credits and has_claimed_trial = 0
        cursor.execute(
            """INSERT INTO users (user_id, username, first_name, credits, total_checked, plan, is_banned, has_claimed_trial)
               VALUES (?, ?, ?, 0, 0, 'free', 0, 0)""",
            (user_id, username, first_name)
        )
        conn.commit()

        cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        return dict(cursor.fetchone())


def get_user(user_id: int) -> Optional[Dict[str, Any]]:
    """Retrieves user by ID."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def has_access_or_credits(user_id: int, is_admin: bool = False) -> Dict[str, Any]:
    """
    Checks if the user has available credits or an active unlimited/VIP subscription.
    Admins always have unlimited access.
    """
    if is_admin:
        return {"allowed": True, "reason": "admin", "credits": 999999, "plan": "admin"}

    user = get_or_create_user(user_id)

    if user.get("is_banned"):
        return {"allowed": False, "reason": "banned", "credits": 0, "plan": "banned"}

    plan = user.get("plan", "free")
    plan_expires = user.get("plan_expires")

    # Check if user has an active unlimited/VIP plan
    if plan in ("vip", "unlimited"):
        if plan_expires:
            exp_date = datetime.fromisoformat(plan_expires) if isinstance(plan_expires, str) else plan_expires
            if datetime.utcnow() <= exp_date:
                return {"allowed": True, "reason": "subscription", "credits": user.get("credits", 0), "plan": plan, "expires": exp_date}
            else:
                # Plan expired, revert to free
                with get_connection() as conn:
                    conn.cursor().execute("UPDATE users SET plan = 'free', plan_expires = NULL WHERE user_id = ?", (user_id,))
                    conn.commit()
                plan = "free"
        else:
            # Lifetime unlimited
            return {"allowed": True, "reason": "lifetime", "credits": user.get("credits", 0), "plan": plan}

    # Check if trial has expired
    if plan == "trial" and plan_expires:
        exp_date = datetime.fromisoformat(plan_expires) if isinstance(plan_expires, str) else plan_expires
        if datetime.now() > exp_date:
            with get_connection() as conn:
                conn.cursor().execute("UPDATE users SET plan = 'free', credits = 0, plan_expires = NULL WHERE user_id = ?", (user_id,))
                conn.commit()
            return {"allowed": False, "reason": "trial_expired", "credits": 0, "plan": "free"}

    credits = user.get("credits", 0)
    if credits > 0:
        return {"allowed": True, "reason": "credits", "credits": credits, "plan": plan}

    return {"allowed": False, "reason": "no_credits", "credits": 0, "plan": plan}


def deduct_credit_and_log(user_id: int, phone: str, found: bool, is_admin: bool = False):
    """Deducts 1 credit from user (unless unlimited/admin) and records check log."""
    with get_connection() as conn:
        cursor = conn.cursor()
        # Log check
        cursor.execute(
            "INSERT INTO check_logs (user_id, phone, found) VALUES (?, ?, ?)",
            (user_id, phone, 1 if found else 0)
        )

        cursor.execute("SELECT plan FROM users WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        plan = row["plan"] if row else "free"

        # Deduct credit if on free plan and not admin
        if not is_admin and plan not in ("vip", "unlimited"):
            cursor.execute(
                "UPDATE users SET credits = MAX(0, credits - 1), total_checked = total_checked + 1 WHERE user_id = ?",
                (user_id,)
            )
        else:
            cursor.execute(
                "UPDATE users SET total_checked = total_checked + 1 WHERE user_id = ?",
                (user_id,)
            )
        conn.commit()


def deduct_bulk_credits_and_log(user_id: int, count: int, is_admin: bool = False):
    """Deducts bulk credits from user and increments total_checked."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT plan FROM users WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        plan = row["plan"] if row else "free"

        if not is_admin and plan not in ("vip", "unlimited"):
            cursor.execute(
                "UPDATE users SET credits = MAX(0, credits - ?), total_checked = total_checked + ? WHERE user_id = ?",
                (count, count, user_id)
            )
        else:
            cursor.execute(
                "UPDATE users SET total_checked = total_checked + ? WHERE user_id = ?",
                (count, user_id)
            )
        conn.commit()


def add_credits(user_id: int, amount: int) -> bool:
    """Adds credits to a user."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE users SET credits = credits + ? WHERE user_id = ?",
            (amount, user_id)
        )
        conn.commit()
        return cursor.rowcount > 0


def remove_credits(user_id: int, amount: int) -> bool:
    """Removes credits from a user."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE users SET credits = MAX(0, credits - ?) WHERE user_id = ?",
            (amount, user_id)
        )
        conn.commit()
        return cursor.rowcount > 0


def set_user_plan(user_id: int, plan: str, days: Optional[int] = None) -> bool:
    """Sets a subscription plan for a user (e.g. vip, unlimited, free)."""
    expires = None
    if days and days > 0:
        expires = (datetime.utcnow() + timedelta(days=days)).isoformat()

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE users SET plan = ?, plan_expires = ? WHERE user_id = ?",
            (plan, expires, user_id)
        )
        conn.commit()
        return cursor.rowcount > 0


def set_ban_status(user_id: int, is_banned: bool) -> bool:
    """Bans or unbans a user."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE users SET is_banned = ? WHERE user_id = ?",
            (1 if is_banned else 0, user_id)
        )
        conn.commit()
        return cursor.rowcount > 0


def get_all_user_ids() -> List[int]:
    """Returns all registered user IDs for broadcasting."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT user_id FROM users")
        return [row["user_id"] for row in cursor.fetchall()]


def get_stats() -> Dict[str, Any]:
    """Returns overview statistics for the admin dashboard."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) as total_users FROM users")
        total_users = cursor.fetchone()["total_users"]

        cursor.execute("SELECT COUNT(*) as total_checks FROM check_logs")
        total_checks = cursor.fetchone()["total_checks"]

        cursor.execute("SELECT COUNT(*) as active_subscribers FROM users WHERE plan IN ('vip', 'unlimited')")
        active_subscribers = cursor.fetchone()["active_subscribers"]

        cursor.execute("SELECT COUNT(*) as pending_orders FROM orders WHERE status = 'submitted'")
        pending_orders = cursor.fetchone()["pending_orders"]

        return {
            "total_users": total_users,
            "total_checks": total_checks,
            "active_subscribers": active_subscribers,
            "pending_orders": pending_orders
        }


# ─── Package Management Functions ─────────────────────────────────────────────

def get_all_packages(active_only: bool = True) -> List[Dict[str, Any]]:
    """Returns all packages from database."""
    with get_connection() as conn:
        cursor = conn.cursor()
        if active_only:
            cursor.execute("SELECT * FROM packages WHERE is_active = 1")
        else:
            cursor.execute("SELECT * FROM packages")
        return [dict(r) for r in cursor.fetchall()]


def get_package(pkg_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves a specific package by ID."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM packages WHERE pkg_id = ?", (pkg_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def update_package(pkg_id: str, price_usdt: Optional[float] = None, price_bdt: Optional[float] = None, credits: Optional[int] = None, days: Optional[int] = None) -> bool:
    """Updates package attributes."""
    updates = []
    params = []
    if price_usdt is not None:
        updates.append("price_usdt = ?")
        params.append(price_usdt)
    if price_bdt is not None:
        updates.append("price_bdt = ?")
        params.append(price_bdt)
    if credits is not None:
        updates.append("credits = ?")
        params.append(credits)
    if days is not None:
        updates.append("duration_days = ?")
        params.append(days)

    if not updates:
        return False

    params.append(pkg_id)
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(f"UPDATE packages SET {', '.join(updates)} WHERE pkg_id = ?", tuple(params))
        conn.commit()
        return cursor.rowcount > 0


# ─── Order & Binance Pay Functions ────────────────────────────────────────────

import random

def create_order(user_id: int, pkg_id: str) -> Optional[Dict[str, Any]]:
    """Creates a new pending order for a package with a unique Order ID."""
    pkg = get_package(pkg_id)
    if not pkg:
        return None

    # Generate unique Order ID e.g. ORD-74920
    order_id = f"ORD-{random.randint(10000, 99999)}"

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO orders (order_id, user_id, pkg_id, amount_usdt, status)
               VALUES (?, ?, ?, ?, 'pending')""",
            (order_id, user_id, pkg_id, pkg["price_usdt"])
        )
        conn.commit()

    return {
        "order_id": order_id,
        "user_id": user_id,
        "pkg_id": pkg_id,
        "package_name": pkg["name"],
        "credits": pkg["credits"],
        "plan_type": pkg["plan_type"],
        "duration_days": pkg["duration_days"],
        "amount_usdt": pkg["price_usdt"],
        "amount_bdt": pkg["price_bdt"],
        "status": "pending"
    }


def get_order(order_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves order by order_id."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,))
        row = cursor.fetchone()
        if not row:
            return None
        order = dict(row)
        pkg = get_package(order["pkg_id"])
        if pkg:
            order["package_name"] = pkg["name"]
            order["credits"] = pkg["credits"]
            order["plan_type"] = pkg["plan_type"]
            order["duration_days"] = pkg["duration_days"]
        return order


def submit_order_payment(order_id: str, binance_txn_id: str) -> bool:
    """Updates order status to submitted and records Binance transaction/order ID."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE orders SET binance_txn_id = ?, status = 'submitted' WHERE order_id = ?",
            (binance_txn_id, order_id)
        )
        conn.commit()
        return cursor.rowcount > 0


def approve_order(order_id: str) -> Optional[Dict[str, Any]]:
    """Approves order, activates credits or VIP plan, and updates status to approved."""
    order = get_order(order_id)
    if not order or order["status"] == "approved":
        return None

    pkg = get_package(order["pkg_id"])
    if not pkg:
        return None

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE orders SET status = 'approved' WHERE order_id = ?", (order_id,))
        conn.commit()

    user_id = order["user_id"]
    if pkg["plan_type"] == "credits":
        add_credits(user_id, pkg["credits"])
    elif pkg["plan_type"] == "unlimited":
        set_user_plan(user_id, "vip", pkg["duration_days"])

    order["status"] = "approved"
    return order


def is_txn_already_used(txn_id: str, current_order_id: str = "") -> bool:
    """Checks if a Binance transaction ID or order ID was already approved in another order."""
    clean = txn_id.strip().lower()
    if not clean:
        return False
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT order_id FROM orders WHERE LOWER(binance_txn_id) = ? AND status = 'approved' AND order_id != ?",
            (clean, current_order_id)
        )
        return bool(cursor.fetchone())


def reject_order(order_id: str) -> bool:
    """Rejects order."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE orders SET status = 'rejected' WHERE order_id = ?", (order_id,))
        conn.commit()
        return cursor.rowcount > 0


def get_setting(key: str, default: str = "") -> str:
    """Retrieves a configuration value from system_settings."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM system_settings WHERE key = ?", (key,))
        row = cursor.fetchone()
        return row["value"] if row and row["value"] is not None else default


def set_setting(key: str, value: str) -> bool:
    """Sets or updates a configuration value in system_settings."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO system_settings (key, value, updated_at)
               VALUES (?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP""",
            (key, value)
        )
        conn.commit()
        return cursor.rowcount > 0


def get_payment_settings() -> Dict[str, str]:
    """Retrieves all payment-related settings."""
    return {
        "binance_pay_id": get_setting("binance_pay_id", "559794449"),
        "binance_pay_name": get_setting("binance_pay_name", "Admin"),
        "binance_api_key": get_setting("binance_api_key", ""),
        "binance_secret_key": get_setting("binance_secret_key", ""),
        "auto_approve": get_setting("auto_approve", "0")
    }


def is_session_check_enabled() -> bool:
    """Checks whether MTProto worker session checking is enabled."""
    return get_setting("session_check_enabled", "1") == "1"


def set_session_check_enabled(enabled: bool) -> bool:
    """Enables or disables MTProto worker session checking."""
    return set_setting("session_check_enabled", "1" if enabled else "0")


def is_api_check_enabled() -> bool:
    """Checks whether Web API (https://telegramnumberchecker.com/#checker) checking is enabled."""
    return get_setting("api_check_enabled", "1") == "1"


def set_api_check_enabled(enabled: bool) -> bool:
    """Enables or disables Web API checking."""
    val = "1" if enabled else "0"
    set_setting("provider_tnc_enabled", val)
    return set_setting("api_check_enabled", val)


def get_engine_priority() -> str:
    """Gets engine mode when both Session and API are enabled ('split', 'session_first', or 'api_first')."""
    prio = get_setting("engine_priority", "split")
    return prio if prio in ("split", "session_first", "api_first") else "split"


def set_engine_priority(priority: str) -> bool:
    """Sets engine mode ('split', 'session_first', or 'api_first')."""
    if priority not in ("split", "session_first", "api_first"):
        priority = "split"
    return set_setting("engine_priority", priority)


def get_checker_engine_config() -> Dict[str, Any]:
    """Retrieves full engine configuration (Worker Sessions + Web API)."""
    api_on = is_api_check_enabled()
    return {
        "session_enabled": is_session_check_enabled(),
        "api_enabled": api_on,
        "priority": get_engine_priority(),
        "tnc_enabled": api_on,
        "tnc_url": get_setting("provider_tnc_url", "https://vexoraworldshop.com/"),
        "api_key": get_setting("provider_api_key", "")
    }


def get_api_providers_config() -> Dict[str, Any]:
    """Retrieves current active configuration for Web API."""
    api_on = is_api_check_enabled()
    return {
        "api_enabled": api_on,
        "session_enabled": is_session_check_enabled(),
        "priority": get_engine_priority(),
        "tnc_enabled": api_on,
        "tnc_url": get_setting("provider_tnc_url", "https://vexoraworldshop.com/"),
        "api_key": get_setting("provider_api_key", "")
    }


def set_api_provider_setting(key: str, value: str) -> bool:
    """Updates an API provider configuration key."""
    if key == "provider_tnc_enabled":
        set_setting("api_check_enabled", value)
    return set_setting(key, value)


def get_user_preferences(user_id: int) -> Dict[str, str]:
    """Retrieves user's output delivery format and filter preferences."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT output_format, filter_mode FROM users WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        if row:
            fmt = row["output_format"] or "file"
            flt = row["filter_mode"] or "all"
            return {"output_format": fmt, "filter_mode": flt}
        return {"output_format": "file", "filter_mode": "all"}


def set_user_output_format(user_id: int, output_format: str) -> bool:
    """Updates user's preferred output format ('file' or 'text')."""
    get_or_create_user(user_id)
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET output_format = ? WHERE user_id = ?", (output_format, user_id))
        conn.commit()
        return cursor.rowcount > 0


def set_user_filter_mode(user_id: int, filter_mode: str) -> bool:
    """Updates user's preferred filter mode ('all', 'registered', 'fresh', 'banned')."""
    get_or_create_user(user_id)
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET filter_mode = ? WHERE user_id = ?", (filter_mode, user_id))
        conn.commit()
        return cursor.rowcount > 0


def get_free_trial_settings() -> Dict[str, Any]:
    """Retrieves current Free Trial configuration."""
    enabled_str = get_setting("free_trial_enabled", "1")
    credits_str = get_setting("free_trial_credits", "5")
    days_str = get_setting("free_trial_days", "3")

    return {
        "enabled": enabled_str == "1",
        "credits": int(credits_str) if credits_str.isdigit() else 5,
        "days": int(days_str) if days_str.isdigit() else 3
    }


def set_free_trial_settings(enabled: Optional[bool] = None, credits: Optional[int] = None, days: Optional[int] = None):
    """Updates Free Trial configuration."""
    if enabled is not None:
        set_setting("free_trial_enabled", "1" if enabled else "0")
    if credits is not None:
        set_setting("free_trial_credits", str(max(1, int(credits))))
    if days is not None:
        set_setting("free_trial_days", str(max(1, int(days))))


def claim_free_trial(user_id: int) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Attempts to claim the free trial for a user.
    Enforces one-time claim, active trial setting, and assigns credits + expiry.
    """
    settings = get_free_trial_settings()
    if not settings["enabled"]:
        return False, "⚠️ Free Trial is currently disabled by Admin. Please check available plans with '💳 Buy Plan'.", {}

    user = get_or_create_user(user_id)
    if user.get("has_claimed_trial"):
        return False, "⚠️ You have already claimed your Free Trial! To continue checking, upgrade with '💳 Buy Plan'.", user

    trial_credits = settings["credits"]
    trial_days = settings["days"]
    expires_at = datetime.now() + timedelta(days=trial_days)

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """UPDATE users 
               SET credits = credits + ?,
                   has_claimed_trial = 1,
                   plan = 'trial',
                   plan_expires = ?
               WHERE user_id = ?""",
            (trial_credits, expires_at.strftime("%Y-%m-%d %H:%M:%S"), user_id)
        )
        conn.commit()

    updated_user = get_user(user_id) or {}
    return True, (
        f"🎉 **Free Trial Activated Successfully!**\n\n"
        f"• Free Balance: **+{trial_credits} Credits**\n"
        f"• Validity Duration: **{trial_days} Days**\n"
        f"• Expires On: `{expires_at.strftime('%Y-%m-%d %H:%M')}`\n\n"
        f"Use **`[ 🔍 Check Numbers ]`** to start verifying phone numbers!"
    ), updated_user


# ─── Dynamic Admin Management ───────────────────────────────────────────────

def get_dynamic_admins() -> List[int]:
    """Retrieves all dynamically added admin user IDs from database."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT user_id FROM bot_admins ORDER BY created_at ASC")
        return [row["user_id"] for row in cursor.fetchall()]


def add_admin(user_id: int, added_by: int) -> bool:
    """Adds a new dynamic admin."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT OR IGNORE INTO bot_admins (user_id, added_by) VALUES (?, ?)",
            (user_id, added_by)
        )
        conn.commit()
        return cursor.rowcount > 0


def remove_admin(user_id: int) -> bool:
    """Removes a dynamic admin."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM bot_admins WHERE user_id = ?", (user_id,))
        conn.commit()
        return cursor.rowcount > 0


def is_admin_id(user_id: int) -> bool:
    """Checks if user is configured in config.ADMIN_IDS or dynamically in bot_admins."""
    import config
    if user_id in config.ADMIN_IDS:
        return True
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM bot_admins WHERE user_id = ?", (user_id,))
        return cursor.fetchone() is not None


# ─── Maintenance Mode ───────────────────────────────────────────────────────

DEFAULT_MAINTENANCE_NOTICE = (
    "🛠️ **Bot Under Scheduled Maintenance**\n"
    "━━━━━━━━━━━━━━━━━━━━━━\n"
    "বট এই মুহূর্তে সাময়িকভাবে অফলাইনে আছে। বটের সিস্টেম ও সার্ভার আপডেটের কাজ চলছে।\n\n"
    "The bot is temporarily offline for scheduled system updates and maintenance.\n\n"
    "⏰ অনুগ্রহ করে কিছুক্ষণ পর আবার চেষ্টা করুন। ধৈর্য ধরার জন্য ধন্যবাদ!\n"
    "Please check back in a short while. Thank you for your patience!"
)


def is_maintenance_mode() -> bool:
    """Checks if maintenance mode is enabled."""
    return get_setting("maintenance_mode", "0") == "1"


def set_maintenance_mode(enabled: bool):
    """Sets maintenance mode ON or OFF."""
    set_setting("maintenance_mode", "1" if enabled else "0")


def get_maintenance_notice() -> str:
    """Returns current maintenance notice (custom if configured, otherwise default)."""
    notice = get_setting("maintenance_notice", "").strip()
    return notice if notice else DEFAULT_MAINTENANCE_NOTICE


def set_maintenance_notice(notice: str):
    """Sets a custom maintenance notice message."""
    set_setting("maintenance_notice", notice.strip())


def reset_maintenance_notice():
    """Resets maintenance notice to default."""
    set_setting("maintenance_notice", "")


# ─── Advanced Admin Tools ───────────────────────────────────────────────────

def export_users_data() -> str:
    """Exports full user list report as clean formatted text."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users ORDER BY created_at DESC")
        rows = cursor.fetchall()

    lines = [
        "=" * 115,
        "TELEGRAM NUMBER CHECKER BOT - USERS DATABASE EXPORT",
        f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f"Total Registered Users: {len(rows)}",
        "=" * 115,
        f"{'USER ID':<15} {'USERNAME':<20} {'PLAN':<10} {'CREDITS':<10} {'CHECKED':<10} {'EXPIRES':<22} {'JOINED':<22}",
        "-" * 115
    ]
    for r in rows:
        uid = str(r["user_id"])
        uname = f"@{r['username']}" if r["username"] else "None"
        plan = (r["plan"] or "free").upper()
        credits = str(r["credits"])
        checked = str(r["total_checked"])
        exp = str(r["plan_expires"])[:19] if r["plan_expires"] else "Never"
        joined = str(r["created_at"])[:19] if r["created_at"] else "N/A"
        lines.append(f"{uid:<15} {uname:<20} {plan:<10} {credits:<10} {checked:<10} {exp:<22} {joined:<22}")

    return "\n".join(lines)


def reset_user_trial(user_id: int) -> bool:
    """Resets trial claimed flag so a user can claim trial again."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET has_claimed_trial = 0 WHERE user_id = ?", (user_id,))
        conn.commit()
        return cursor.rowcount > 0


def clean_old_logs(days: int = 30) -> int:
    """Deletes check logs older than specified days, returns count of deleted rows."""
    cutoff = datetime.utcnow() - timedelta(days=days)
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM check_logs WHERE timestamp < ?", (cutoff.strftime("%Y-%m-%d %H:%M:%S"),))
        deleted = cursor.rowcount
        conn.commit()
        return deleted


def get_detailed_user_analytics() -> Dict[str, Any]:
    """Calculates granular segmentation of all bot users."""
    with get_connection() as conn:
        cursor = conn.cursor()

        # Total registered users
        cursor.execute("SELECT COUNT(*) as count FROM users")
        total_users = cursor.fetchone()["count"]

        # Active VIP / Unlimited subscription holders
        cursor.execute("SELECT COUNT(*) as count FROM users WHERE plan IN ('vip', 'unlimited')")
        vip_users = cursor.fetchone()["count"]

        # Active Free Trial users
        cursor.execute("SELECT COUNT(*) as count FROM users WHERE plan = 'trial'")
        trial_users = cursor.fetchone()["count"]

        # Credit holders (plan is 'free' but credits > 0)
        cursor.execute("SELECT COUNT(*) as count FROM users WHERE plan = 'free' AND credits > 0")
        credit_users = cursor.fetchone()["count"]

        # Non-subscribed / Normal users (plan is 'free' and credits == 0)
        cursor.execute("SELECT COUNT(*) as count FROM users WHERE plan = 'free' AND credits = 0")
        free_zero_users = cursor.fetchone()["count"]

        # Users who verified at least 1 number
        cursor.execute("SELECT COUNT(*) as count FROM users WHERE total_checked > 0")
        active_checkers = cursor.fetchone()["count"]

        # Users who only sent /start and never checked
        cursor.execute("SELECT COUNT(*) as count FROM users WHERE total_checked = 0")
        never_checked = cursor.fetchone()["count"]

        # Banned users
        cursor.execute("SELECT COUNT(*) as count FROM users WHERE is_banned = 1")
        banned_users = cursor.fetchone()["count"]

        total_paying = vip_users + credit_users

        return {
            "total_users": total_users,
            "vip_users": vip_users,
            "trial_users": trial_users,
            "credit_users": credit_users,
            "total_paying": total_paying,
            "free_zero_users": free_zero_users,
            "active_checkers": active_checkers,
            "never_checked": never_checked,
            "banned_users": banned_users
        }


def export_subscribed_users() -> str:
    """Exports list of active subscribers (VIP, Unlimited, and active Credit holders)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """SELECT * FROM users 
               WHERE plan IN ('vip', 'unlimited') OR credits > 0 OR plan = 'trial'
               ORDER BY plan DESC, credits DESC"""
        )
        rows = cursor.fetchall()

    lines = [
        "=" * 115,
        "TELEGRAM NUMBER CHECKER BOT - SUBSCRIBED & ACTIVE USERS EXPORT",
        f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f"Total Subscribed & Active Balance Users: {len(rows)}",
        "=" * 115,
        f"{'USER ID':<15} {'USERNAME':<20} {'PLAN':<10} {'CREDITS':<10} {'CHECKED':<10} {'EXPIRES':<22} {'JOINED':<22}",
        "-" * 115
    ]
    for r in rows:
        uid = str(r["user_id"])
        uname = f"@{r['username']}" if r["username"] else "None"
        plan = (r["plan"] or "free").upper()
        credits = str(r["credits"])
        checked = str(r["total_checked"])
        exp = str(r["plan_expires"])[:19] if r["plan_expires"] else "Never"
        joined = str(r["created_at"])[:19] if r["created_at"] else "N/A"
        lines.append(f"{uid:<15} {uname:<20} {plan:<10} {credits:<10} {checked:<10} {exp:<22} {joined:<22}")

    return "\n".join(lines)


# Initialize tables on load
init_db()
