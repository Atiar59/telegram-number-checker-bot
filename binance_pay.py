"""
Binance Pay API Integration & Verification Helper
Supports HMAC-SHA256 signed queries to Binance Pay SAPI endpoints
to automatically verify customer payment transactions.
"""

import time
import hmac
import hashlib
import urllib.parse
import logging
from typing import Tuple, Dict, Any, Optional
import aiohttp

logger = logging.getLogger("BinancePay")

BINANCE_API_BASE = "https://api.binance.com"
BINANCE_PAY_TRANSACTIONS_PATH = "/sapi/v1/pay/transactions"


def create_signature(query_string: str, secret_key: str) -> str:
    """Generates HMAC-SHA256 signature for Binance API requests."""
    return hmac.new(
        secret_key.encode("utf-8"),
        query_string.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()


async def test_binance_credentials(api_key: str, secret_key: str) -> Tuple[bool, str]:
    """Tests if the provided Binance API credentials are valid."""
    if not api_key or not secret_key:
        return False, "API Key or Secret Key is missing."

    params = {
        "timestamp": int(time.time() * 1000),
        "recvWindow": 10000,
        "limit": 5
    }
    query_string = urllib.parse.urlencode(params)
    signature = create_signature(query_string, secret_key)
    url = f"{BINANCE_API_BASE}{BINANCE_PAY_TRANSACTIONS_PATH}?{query_string}&signature={signature}"
    headers = {
        "X-MBX-APIKEY": api_key,
        "User-Agent": "TelegramNumberCheckerBot/1.0"
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, timeout=10) as resp:
                data = await resp.json()
                if resp.status == 200 and data.get("code") in ("000000", 0, None) and data.get("success", True):
                    return True, "Binance API credentials verified successfully!"
                else:
                    err_msg = data.get("errorMessage") or data.get("msg") or str(data)
                    return False, f"Binance API returned error: {err_msg}"
    except Exception as e:
        logger.warning(f"Error connecting to Binance API: {e}")
        return False, f"Connection error: {str(e)}"


async def verify_binance_payment(
    api_key: str,
    secret_key: str,
    submitted_txn_id: str,
    order_id: str,
    expected_amount_usdt: float
) -> Tuple[bool, str]:
    """
    Queries Binance Pay transaction history to verify if the payment was received.
    Matches transaction by submitted TxID, Order ID, or note.
    """
    if not api_key or not secret_key:
        return False, "Binance API Key and Secret are not configured."

    clean_sub = submitted_txn_id.strip()
    if len(clean_sub) < 5:
        return False, "Submitted Transaction ID is too short or invalid. Please check your Binance Transaction ID."

    params = {
        "timestamp": int(time.time() * 1000),
        "recvWindow": 20000,
        "limit": 50
    }
    query_string = urllib.parse.urlencode(params)
    signature = create_signature(query_string, secret_key)
    url = f"{BINANCE_API_BASE}{BINANCE_PAY_TRANSACTIONS_PATH}?{query_string}&signature={signature}"
    headers = {
        "X-MBX-APIKEY": api_key,
        "User-Agent": "TelegramNumberCheckerBot/1.0"
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, timeout=12) as resp:
                if resp.status != 200:
                    data = await resp.json()
                    err = data.get("errorMessage") or data.get("msg") or f"HTTP {resp.status}"
                    return False, f"Binance API Error: {err}"

                res_json = await resp.json()
                transactions = res_json.get("data", [])

                clean_sub_lower = clean_sub.lower()
                clean_ord = order_id.strip().upper()

                for tx in transactions:
                    tx_id = str(tx.get("transactionId", "")).strip().lower()
                    o_id = str(tx.get("orderId", "")).strip().lower()
                    note = str(tx.get("note", "") or tx.get("remark", "")).strip().upper()
                    currency = str(tx.get("currency", "")).upper()
                    status = str(tx.get("orderStatus") or tx.get("status") or "").strip().upper()
                    try:
                        amount = float(tx.get("amount", 0))
                    except Exception:
                        amount = 0.0

                    # Exact match on submitted transactionId or orderId, OR match on order remark note
                    is_id_match = bool(clean_sub_lower and (clean_sub_lower == tx_id or clean_sub_lower == o_id))
                    is_ord_match = bool(clean_ord and (clean_ord == o_id.upper() or (len(clean_ord) >= 5 and clean_ord in note)))

                    if is_id_match or is_ord_match:
                        # If a status field is explicitly returned, verify it is completed
                        if status and status not in ("SUCCESS", "PAID", "CONFIRMED", "COMPLETED"):
                            return False, f"Transaction found on Binance, but status is '{status}' (not completed)."

                        # Ensure it is an incoming received transaction (amount > 0)
                        if amount <= 0:
                            return False, f"Transaction found, but amount ({amount:.2f}) is an outgoing transfer, not received payment."

                        # Verify amount covers expected package price (allow 0.05 margin for network dust/rounding)
                        if expected_amount_usdt > 0 and amount < (expected_amount_usdt - 0.05):
                            return False, f"Transaction amount ({amount:.2f} {currency}) is less than package price ({expected_amount_usdt:.2f} USDT)."

                        matched_id = tx.get("orderId") or tx.get("transactionId") or clean_sub
                        return True, f"Verified on Binance! Received {amount:.2f} {currency} (ID: {matched_id})."

                return False, "Transaction ID not found in recent Binance Pay history. Please check the ID or wait 1-2 minutes."

    except Exception as e:
        logger.error(f"Error querying Binance Pay API: {e}")
        return False, f"Network or API verification error: {str(e)}"
