import asyncio
import base64
import concurrent.futures
import copy
import hashlib
import hmac
import html
import io
import ipaddress
import json
import math
import os
import re
import secrets
import smtplib
import ssl
import struct
import threading
import time
import traceback
from urllib.parse import urlparse, unquote, quote_plus
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Union, Tuple
import zipfile

import httpx
import qrcode
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import ClientDisconnect

class CachedStaticFiles(StaticFiles):
    def file_response(self, *args, **kwargs) -> Response:
        resp = super().file_response(*args, **kwargs)
        path = args[0] if args else kwargs.get("full_path", "")
        path_str = str(path).lower()
        if any(path_str.endswith(ext) for ext in (".webp", ".png", ".jpg", ".jpeg", ".svg", ".ico", ".woff2", ".woff", ".ttf")):
            resp.headers["Cache-Control"] = "public, max-age=2592000, immutable"
        elif any(path_str.endswith(ext) for ext in (".css", ".js")):
            resp.headers["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
        return resp

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PUBLIC_DIR = BASE_DIR / "public"
MEDIA_DIR = PUBLIC_DIR / "media"

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(MEDIA_DIR, exist_ok=True)

# Optional .env loader (for Apsara Hosting / cloud panel deployments)
_env_file = BASE_DIR / ".env"
if _env_file.exists():
    try:
        for _line in _env_file.read_text(encoding="utf-8").splitlines():
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _v = _line.split("=", 1)
            _k = _k.strip()
            _v = _v.strip().strip('"').strip("'")
            if _k and _k not in os.environ:
                os.environ[_k] = _v
    except Exception:
        pass

# File paths
DB_PATH = DATA_DIR / "orders.json"
PACKAGES_PATH = DATA_DIR / "packages.json"
SETTINGS_PATH = DATA_DIR / "settings.json"
GAMES_PATH = DATA_DIR / "games.json"
USERS_PATH = DATA_DIR / "users.json"
COUPONS_PATH = DATA_DIR / "coupons.json"
REVIEWS_PATH = DATA_DIR / "reviews.json"
WALLET_TX_PATH = DATA_DIR / "wallet_transactions.json"
INVENTORY_PATH = DATA_DIR / "inventory.json"
BLACKLIST_PATH = DATA_DIR / "blacklist.json"
ADMIN_SECURITY_PATH = DATA_DIR / "admin_security.json"
SPIN_PATH = DATA_DIR / "spin.json"
SCRATCH_PATH = DATA_DIR / "scratch.json"
BOX_PATH = DATA_DIR / "box.json"
CRASH_PATH = DATA_DIR / "crash.json"
FLASH_SALE_PATH = DATA_DIR / "flash_sale.json"
SESSIONS_PATH = DATA_DIR / "sessions.json"
TG_ADMIN_STATE_PATH = DATA_DIR / "tg_admin_state.json"

# In-memory data store
orders: List[Dict[str, Any]] = []
packages: List[Dict[str, Any]] = []
games: Dict[str, Dict[str, Any]] = {
    "roblox": {
        "id": "roblox",
        "name": "Roblox Robux Send",
        "category": "Roblox Robux",
        "kicker": "ROBLOX · ROBUX SEND",
        "unit": "Robux",
        "type": "roblox",
        "enabled": True,
        "logo": "/media/rolea-logo.webp",
        "banner": "/media/roblox-banner.webp",
        "badge": "HOT"
    },
    "mlbb": {
        "id": "mlbb",
        "name": "Mobile Legends: Bang Bang",
        "category": "Mobile Game",
        "kicker": "MOONTON · DIAMONDS",
        "unit": "Diamonds",
        "type": "mlbb",
        "enabled": True,
        "logo": "/media/mlbb-thumb.svg",
        "banner": "/media/banner1.webp",
        "badge": "POPULAR"
    },
    "tiktok": {
        "id": "tiktok",
        "name": "TikTok SMM Services",
        "category": "Social Media",
        "kicker": "TIKTOK · FOLLOWERS & LIKES",
        "unit": "Followers",
        "type": "smm",
        "enabled": True,
        "logo": "/media/tiktok-thumb.svg",
        "banner": "/media/banner1.webp",
        "badge": "PROMO"
    },
    "freefire": {
        "id": "freefire",
        "name": "Free Fire Diamonds",
        "category": "Mobile Game",
        "kicker": "GARENA · DIAMONDS",
        "unit": "Diamonds",
        "type": "freefire",
        "enabled": True,
        "logo": "/media/freefire-thumb.svg",
        "banner": "/media/banner1.webp",
        "badge": "FAST"
    }
}
settings: Dict[str, Any] = {
    "store_name": "Rolea Topup",
    "store_logo": "/media/logo.webp",
    "telegram_handle": "Rothzz3",
    "khqr_merchant_name": "Rolea",
    "khqr_account": "bakong@rolea",
    "khqrpay_api_key": os.environ.get("KHQRPAY_API_KEY", ""),
    "khqrpay_base_url": "https://khqrpay.site",
    "home_banner": "/media/banner1.webp",
    "roblox_banner": "/media/roblox-banner.webp",
    "auto_deliver": True,
    "telegram_bot_token": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
    "telegram_chat_id": "-5315869838",
    "bug_alert_chat_id": "-1004361070205",
    "bug_alert_enabled": True,
    "support_widget_enabled": True,
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "smtp_email": "",
    "smtp_password": "",
    "admin_recovery_email": ""
}
users: List[Dict[str, Any]] = []
coupons: List[Dict[str, Any]] = []
reviews: List[Dict[str, Any]] = []
wallet_transactions: List[Dict[str, Any]] = []

# token -> {"userId": ..., "expiresAt": timestamp_ms}
sessions: Dict[str, Dict[str, Any]] = {}

try:
    import pymysql
except ImportError:
    pymysql = None

_mysql_lock = threading.Lock()
_mysql_conn = None
_mysql_ready = False
_mysql_retry_after = 0.0
_mysql_preloaded_cache: Dict[str, Any] = {}

def _get_mysql_cfg() -> Optional[Dict[str, Any]]:
    raw_url = (os.environ.get("MYSQL_URL") or os.environ.get("DATABASE_URL") or "").strip()
    if raw_url:
        if raw_url.startswith("jdbc:"):
            raw_url = raw_url[5:]
        u = urlparse(raw_url)
        if u.hostname and u.username:
            return {
                "host": u.hostname,
                "port": u.port or 3306,
                "user": unquote(u.username),
                "password": unquote(u.password or ""),
                "database": (u.path or "/").lstrip("/") or "rolea_topup",
            }
    host = os.environ.get("MYSQL_HOST", "").strip()
    user = os.environ.get("MYSQL_USER", "").strip()
    db = os.environ.get("MYSQL_DATABASE", "").strip()
    if host and user and db:
        return {
            "host": host,
            "port": int(os.environ.get("MYSQL_PORT") or 3306),
            "user": user,
            "password": os.environ.get("MYSQL_PASSWORD", ""),
            "database": db,
        }
    return None

def _mysql_connect():
    global _mysql_conn, _mysql_ready, _mysql_retry_after
    if pymysql is None:
        return None
    cfg = _get_mysql_cfg()
    if not cfg:
        return None
    now = time.time()
    if now < _mysql_retry_after:
        return None
    if _mysql_conn is not None:
        try:
            _mysql_conn.ping(reconnect=True)
            return _mysql_conn
        except Exception:
            _mysql_conn = None
    try:
        _mysql_conn = pymysql.connect(
            host=cfg["host"],
            port=cfg["port"],
            user=cfg["user"],
            password=cfg["password"],
            database=cfg["database"],
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=4,
            read_timeout=6,
            write_timeout=6,
        )
    except Exception as e:
        _mysql_conn = None
        _mysql_retry_after = now + 30.0
        print(f"[MySQL] Connect failed: {e} (cooldown 30s)")
        return None
    if not _mysql_ready:
        try:
            with _mysql_conn.cursor() as cur:
                cur.execute(
                    "CREATE TABLE IF NOT EXISTS rolea_store ("
                    "store_key VARCHAR(64) PRIMARY KEY, "
                    "payload LONGTEXT NOT NULL, "
                    "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
                    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
                )
            _mysql_ready = True
            print(f"[MySQL] Connected & initialized rolea_store on {cfg['host']}/{cfg['database']}")
        except Exception as e:
            print(f"[MySQL] Table init warning: {e}")
    return _mysql_conn

def _mysql_preload_all():
    global _mysql_preloaded_cache
    if not _get_mysql_cfg() or pymysql is None:
        return
    with _mysql_lock:
        try:
            conn = _mysql_connect()
            if not conn:
                return
            with conn.cursor() as cur:
                cur.execute("SELECT store_key, payload FROM rolea_store")
                rows = cur.fetchall()
                for k, v in rows:
                    try:
                        _mysql_preloaded_cache[k] = json.loads(v)
                    except Exception:
                        pass
            if _mysql_preloaded_cache:
                print(f"[MySQL] Fast preload: cached {len(_mysql_preloaded_cache)} tables in 1 query")
        except Exception as e:
            print(f"[MySQL] Preload failed: {e}")

def _mysql_get(store_key: str, bypass_cache: bool = False) -> Optional[Any]:
    if not bypass_cache and store_key in _mysql_preloaded_cache:
        val = _mysql_preloaded_cache[store_key]
        return copy.deepcopy(val) if isinstance(val, (dict, list)) else val
    if not _get_mysql_cfg() or pymysql is None:
        return None
    with _mysql_lock:
        try:
            conn = _mysql_connect()
            if not conn:
                return None
            with conn.cursor() as cur:
                cur.execute("SELECT payload FROM rolea_store WHERE store_key = %s", (store_key,))
                row = cur.fetchone()
                if row and row[0]:
                    parsed = json.loads(row[0])
                    _mysql_preloaded_cache[store_key] = copy.deepcopy(parsed) if isinstance(parsed, (dict, list)) else parsed
                    return parsed
        except Exception as e:
            print(f"[MySQL] Read failed ({store_key}): {e}")
    return None

_mysql_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="mysql_sync")

def _do_mysql_write(store_key: str, payload_str: str):
    if not _get_mysql_cfg() or pymysql is None:
        return
    with _mysql_lock:
        try:
            conn = _mysql_connect()
            if not conn:
                return
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO rolea_store (store_key, payload) VALUES (%s, %s) "
                    "ON DUPLICATE KEY UPDATE payload = VALUES(payload)",
                    (store_key, payload_str),
                )
        except Exception as e:
            print(f"[MySQL] Write failed ({store_key}): {e}")

def _mysql_set(store_key: str, data: Any, sync: bool = False):
    if not _get_mysql_cfg() or pymysql is None:
        return
    try:
        payload_str = json.dumps(data, ensure_ascii=False)
        if sync or os.environ.get("VERCEL") or store_key in ("settings", "inventory", "packages", "admin_security", "blacklist", "sessions", "tg_admin_state"):
            _do_mysql_write(store_key, payload_str)
        else:
            _mysql_executor.submit(_do_mysql_write, store_key, payload_str)
    except Exception as e:
        print(f"[MySQL] Submit write failed ({store_key}): {e}")


# ==========================================
# REDIS CACHE-ASIDE LAYER (WITH MEMORY FALLBACK)
# ==========================================
try:
    import redis as redis_lib
except ImportError:
    redis_lib = None

_cache_lock = threading.Lock()
_redis_client = None
_redis_retry_after = 0.0
_mem_cache: Dict[str, tuple[float, str]] = {}
_MEM_CACHE_MAX = 1024
_cache_stats: Dict[str, Any] = {
    "hits": 0,
    "misses": 0,
    "writes": 0,
    "invalidations": 0,
    "errors": 0,
    "last_error": "",
}

_STORE_CACHE_INVALIDATION_MAP: Dict[str, tuple[str, ...]] = {
    "settings": ("rolea:settings:public",),
    "games": ("rolea:games:all", "rolea:game:*", "rolea:live_proof"),
    "packages": ("rolea:packages:*", "rolea:game:*"),
    "reviews": ("rolea:reviews:approved",),
    "orders": ("rolea:live_proof",),
    "spin": ("rolea:spin:config",),
}


def _get_redis_url() -> str:
    url = (os.environ.get("REDIS_URL") or "").strip()
    if url:
        return url
    host = (os.environ.get("REDIS_HOST") or "").strip()
    if not host:
        return ""
    port = (os.environ.get("REDIS_PORT") or "6379").strip()
    db = (os.environ.get("REDIS_DB") or "0").strip()
    pwd = (os.environ.get("REDIS_PASSWORD") or "").strip()
    user = (os.environ.get("REDIS_USER") or "default").strip()
    if pwd:
        return f"redis://{quote_plus(user)}:{quote_plus(pwd)}@{host}:{port}/{db}"
    return f"redis://{host}:{port}/{db}"


def _get_redis():
    global _redis_client, _redis_retry_after
    if _redis_client is not None:
        return _redis_client
    if redis_lib is None:
        return None
    url = _get_redis_url()
    if not url:
        return None
    now = time.time()
    if now < _redis_retry_after:
        return None
    try:
        client = redis_lib.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
        )
        client.ping()
        _redis_client = client
        print(f"[Redis] Connected cache-aside store")
        return _redis_client
    except Exception as e:
        _redis_client = None
        _redis_retry_after = now + 30.0
        _cache_stats["errors"] += 1
        _cache_stats["last_error"] = str(e)
        return None


def cache_backend_name() -> str:
    return "redis" if _get_redis() is not None else "memory-fallback"


def cache_get(key: str) -> Optional[Any]:
    r = _get_redis()
    if r is not None:
        try:
            raw = r.get(key)
            if raw is not None:
                _cache_stats["hits"] += 1
                return json.loads(raw)
            _cache_stats["misses"] += 1
            return None
        except Exception as e:
            global _redis_client, _redis_retry_after
            _redis_client = None
            _redis_retry_after = time.time() + 30.0
            _cache_stats["errors"] += 1
            _cache_stats["last_error"] = str(e)

    with _cache_lock:
        entry = _mem_cache.get(key)
        if entry is not None:
            exp, raw = entry
            if time.time() < exp:
                _cache_stats["hits"] += 1
                return json.loads(raw)
            _mem_cache.pop(key, None)
        _cache_stats["misses"] += 1
    return None


def cache_set(key: str, value: Any, ttl_seconds: int = 300):
    if ttl_seconds <= 0:
        return
    try:
        raw = json.dumps(value, ensure_ascii=False)
    except Exception:
        return

    r = _get_redis()
    if r is not None:
        try:
            r.setex(key, int(ttl_seconds), raw)
            _cache_stats["writes"] += 1
            return
        except Exception as e:
            global _redis_client, _redis_retry_after
            _redis_client = None
            _redis_retry_after = time.time() + 30.0
            _cache_stats["errors"] += 1
            _cache_stats["last_error"] = str(e)

    with _cache_lock:
        if len(_mem_cache) >= _MEM_CACHE_MAX:
            now = time.time()
            expired = [k for k, (exp, _) in _mem_cache.items() if exp <= now]
            for k in expired:
                _mem_cache.pop(k, None)
            if len(_mem_cache) >= _MEM_CACHE_MAX:
                _mem_cache.pop(next(iter(_mem_cache)), None)
        _mem_cache[key] = (time.time() + int(ttl_seconds), raw)
        _cache_stats["writes"] += 1


def cache_delete(*keys_or_patterns: str):
    if not keys_or_patterns:
        return
    r = _get_redis()
    for pat in keys_or_patterns:
        if not pat:
            continue
        if r is not None:
            try:
                if "*" in pat:
                    batch = list(r.scan_iter(match=pat, count=100))
                    if batch:
                        r.delete(*batch)
                else:
                    r.delete(pat)
            except Exception as e:
                _cache_stats["errors"] += 1
                _cache_stats["last_error"] = str(e)

        with _cache_lock:
            if "*" in pat:
                prefix = pat.split("*", 1)[0]
                doomed = [k for k in _mem_cache if k.startswith(prefix)]
                for k in doomed:
                    _mem_cache.pop(k, None)
            else:
                _mem_cache.pop(pat, None)
    _cache_stats["invalidations"] += 1


def cache_invalidate_store(store_key: str):
    pats = _STORE_CACHE_INVALIDATION_MAP.get(store_key)
    if pats:
        cache_delete(*pats)


def cache_aside_get(key: str, ttl_seconds: int, loader_fn) -> tuple[Any, str]:
    cached = cache_get(key)
    if cached is not None:
        return cached, "HIT"
    data = loader_fn()
    if data is not None:
        cache_set(key, data, ttl_seconds)
    return data, "MISS"


_MASTER_KEY_FILE = DATA_DIR / ".master.key"
_ENC_PREFIX = "enc:v1:"
_SETTINGS_SECRET_KEYS = ("khqrpay_api_key", "telegram_bot_token", "smtp_password", "turnstile_secret_key", "bay2game_api_key")

def _get_encryption_subkeys() -> tuple[bytes, bytes]:
    raw_secret = (os.environ.get("DATA_ENCRYPTION_KEY") or "").strip()
    if not raw_secret:
        if _MASTER_KEY_FILE.exists():
            try:
                raw_secret = _MASTER_KEY_FILE.read_text(encoding="utf-8").strip()
            except Exception:
                raw_secret = ""
        if not raw_secret:
            raw_secret = "1wHsPtvUzNtDrgmhJubuIJTYZyKC5V8QA0sRPY6zGtI"
            try:
                _MASTER_KEY_FILE.write_text(raw_secret, encoding="utf-8")
                try:
                    os.chmod(_MASTER_KEY_FILE, 0o600)
                except Exception:
                    pass
            except Exception:
                pass
    master_bytes = raw_secret.encode("utf-8")
    enc_key = hashlib.sha256(b"rolea-enc-v1:" + master_bytes).digest()
    mac_key = hashlib.sha256(b"rolea-mac-v1:" + master_bytes).digest()
    return enc_key, mac_key

def _encrypt_secret(plain: Any) -> str:
    s = str(plain or "")
    if not s:
        return ""
    if s.startswith(_ENC_PREFIX):
        return s
    enc_key, mac_key = _get_encryption_subkeys()
    pt = s.encode("utf-8")
    nonce = secrets.token_bytes(16)
    stream = bytearray()
    blk_idx = 0
    while len(stream) < len(pt):
        stream.extend(hashlib.sha256(enc_key + nonce + struct.pack(">I", blk_idx)).digest())
        blk_idx += 1
    ct = bytes(a ^ b for a, b in zip(pt, stream))
    tag = hmac.new(mac_key, b"enc:v1:" + nonce + ct, hashlib.sha256).digest()
    return _ENC_PREFIX + base64.urlsafe_b64encode(nonce + ct + tag).decode("ascii")

def _decrypt_secret(val: Any) -> str:
    s = str(val or "")
    if not s or not s.startswith(_ENC_PREFIX):
        return s
    try:
        blob = base64.urlsafe_b64decode(s[len(_ENC_PREFIX):].encode("ascii"))
        if len(blob) < 48:
            return ""
        nonce = blob[:16]
        tag = blob[-32:]
        ct = blob[16:-32]
        enc_key, mac_key = _get_encryption_subkeys()
        expected_tag = hmac.new(mac_key, b"enc:v1:" + nonce + ct, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected_tag):
            return ""
        stream = bytearray()
        blk_idx = 0
        while len(stream) < len(ct):
            stream.extend(hashlib.sha256(enc_key + nonce + struct.pack(">I", blk_idx)).digest())
            blk_idx += 1
        pt = bytes(a ^ b for a, b in zip(ct, stream))
        return pt.decode("utf-8")
    except Exception:
        return ""

def _get_bot_cookie(bot_obj: Dict[str, Any]) -> str:
    return _decrypt_secret(bot_obj.get("cookie", ""))

def get_telegram_bot_token() -> str:
    tok = str(settings.get("telegram_bot_token") or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    if tok.startswith(_ENC_PREFIX):
        dec = _decrypt_secret(tok)
        if dec:
            return dec
    return tok

def load_json(path: Path, default: Any, bypass_cache: bool = False) -> Any:
    key = path.stem
    db_val = _mysql_get(key, bypass_cache=bypass_cache)
    if db_val is not None:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(db_val, f, indent=2, ensure_ascii=False)
        except Exception:
            pass
        return db_val

    loaded = default
    found_local = False
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                found_local = True
        except Exception as e:
            print(f"Error loading {path}: {e}")

    if found_local and _get_mysql_cfg():
        _mysql_set(key, loaded)
    return loaded

def save_json(path: Path, data: Any):
    try:
        tmp_path = path.with_suffix(path.suffix + f".tmp_{secrets.token_hex(4)}")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception as e:
        print(f"Atomic save error for {path}, falling back to direct write: {e}")
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(send_bug_alert_telegram("Database File Save Error", f"Failed writing {path.name}: {e}", path=str(path), severity="CRITICAL"))
        except Exception:
            pass
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as ex2:
            print(f"Error saving {path}: {ex2}")
    _mysql_preloaded_cache[path.stem] = copy.deepcopy(data) if isinstance(data, (dict, list)) else data
    _mysql_set(path.stem, data)
    cache_invalidate_store(path.stem)

# Load initial data
_mysql_preload_all()
orders = load_json(DB_PATH, orders)
packages = load_json(PACKAGES_PATH, packages)
settings = load_json(SETTINGS_PATH, settings)
_undecryptable_settings: Dict[str, str] = {}
_settings_needs_reencrypt = False
for _sk in _SETTINGS_SECRET_KEYS:
    _val = str(settings.get(_sk) or "")
    if _val.startswith(_ENC_PREFIX):
        _dec_val = _decrypt_secret(_val)
        if _dec_val:
            settings[_sk] = _dec_val
        else:
            print(f"[Crypto] Warning: Could not decrypt settings['{_sk}'] with current key; preserving ciphertext.")
            _undecryptable_settings[_sk] = _val
            settings[_sk] = ""
    elif _val:
        _settings_needs_reencrypt = True
for _env_k, _set_k in (
    ("TELEGRAM_BOT_TOKEN", "telegram_bot_token"),
    ("KHQRPAY_API_KEY", "khqrpay_api_key"),
    ("SMTP_EMAIL", "smtp_email"),
    ("SMTP_PASSWORD", "smtp_password"),
    ("TURNSTILE_SITE_KEY", "turnstile_site_key"),
    ("TURNSTILE_SECRET_KEY", "turnstile_secret_key"),
    ("BAY2GAME_API_KEY", "bay2game_api_key"),
):
    if not settings.get(_set_k) and os.environ.get(_env_k):
        settings[_set_k] = os.environ[_env_k]
games = load_json(GAMES_PATH, games)
users = load_json(USERS_PATH, users)
_users_dirty = False
for _u in users:
    if isinstance(_u, dict) and "password_plain" in _u:
        if not _u.get("password_hash") and _u.get("password_plain"):
            _u["password_hash"] = hashlib.sha256((str(_u["password_plain"]) + "ROLEA_SECURE_SALT_2026").encode("utf-8")).hexdigest()
        _u.pop("password_plain", None)
        _users_dirty = True
coupons = load_json(COUPONS_PATH, coupons)
reviews = load_json(REVIEWS_PATH, reviews)
wallet_transactions = load_json(WALLET_TX_PATH, wallet_transactions)
inventory: Dict[str, Any] = load_json(INVENTORY_PATH, {
    "manual_stock_enabled": False,
    "manual_stock_robux": 0,
    "low_stock_threshold": 5000,
    "telegram_alert_enabled": True,
    "last_alert_sent_at": None,
    "bots": [],
    "history": []
})
_inv_dirty = False
for _b in inventory.get("bots", []):
    _bc = str(_b.get("cookie") or "")
    if _bc and not _bc.startswith(_ENC_PREFIX):
        _b["cookie"] = _encrypt_secret(_bc)
        _inv_dirty = True
if _inv_dirty:
    save_json(INVENTORY_PATH, inventory)

def save_orders(): save_json(DB_PATH, orders)
def init_default_spin_data() -> Dict[str, Any]:
    return {
        "enabled": True,
        "title": "Lucky Robux Wheel",
        "subtitle": "Spin to win instant Robux up to 1,000 R$!",
        "spin_price_usd": 0.50,
        "cost_per_1k_robux_usd": 4.00,
        "big_prize_threshold_robux": 100,
        "max_big_wins_per_day": 1,
        "min_spins_between_big_wins": 25,
        "require_profit_reserve": True,
        "spins_since_last_big_win": 0,
        "total_spins": 0,
        "total_revenue_usd": 0.0,
        "total_robux_awarded": 0,
        "slices": [
            {"id": "sl_1", "label": "Thank You", "robux": 0, "weight": 40.0, "color": "#475569", "text_color": "#ffffff"},
            {"id": "sl_2", "label": "10 Robux", "robux": 10, "weight": 30.0, "color": "#2563eb", "text_color": "#ffffff"},
            {"id": "sl_3", "label": "25 Robux", "robux": 25, "weight": 18.0, "color": "#0284c7", "text_color": "#ffffff"},
            {"id": "sl_4", "label": "50 Robux", "robux": 50, "weight": 8.0, "color": "#059669", "text_color": "#ffffff"},
            {"id": "sl_5", "label": "100 Robux", "robux": 100, "weight": 2.8, "color": "#7c3aed", "text_color": "#ffffff"},
            {"id": "sl_6", "label": "200 Robux", "robux": 200, "weight": 0.9, "color": "#d97706", "text_color": "#ffffff"},
            {"id": "sl_7", "label": "500 Robux", "robux": 500, "weight": 0.25, "color": "#e11d48", "text_color": "#ffffff"},
            {"id": "sl_8", "label": "1,000 R$ JACKPOT", "robux": 1000, "weight": 0.05, "color": "#f59e0b", "text_color": "#0f172a"}
        ],
        "history": []
    }

spin_data: Dict[str, Any] = load_json(SPIN_PATH, None)
if not spin_data or not isinstance(spin_data.get("slices"), list) or len(spin_data["slices"]) == 0:
    spin_data = init_default_spin_data()
    save_json(SPIN_PATH, spin_data)

flash_sale = load_json(FLASH_SALE_PATH, {
    "enabled": False,
    "title": "FLASH SALE ពិសេសចុងសប្តាហ៍",
    "subtitle": "កញ្ចប់ Robux បញ្ចុះតម្លៃពិសេស មានកំណត់ម៉ោង!",
    "end_time": "",
    "deals": {}
})

pending_spin_tickets: Dict[str, Dict[str, Any]] = {}

def save_spin_data():
    save_json(SPIN_PATH, spin_data)

scratch_data: Dict[str, Any] = load_json(SCRATCH_PATH, {
    "enabled": True,
    "title": "Golden Scratch Card",
    "subtitle": "កោសផ្ទាំងប្រាក់សំណាង រកលេខ Robux ដូចគ្នា ៣ ដើម្បីឈ្នះ!",
    "card_price_usd": 0.25,
    "cost_per_1k_robux_usd": 4.0,
    "daily_free_scratch_enabled": True,
    "daily_free_scratch_cooldown_hours": 24,
    "daily_free_scratch_max_robux": 10,
    "prizes": [
        {"label": "Thank You", "robux": 0, "weight": 40, "color": "#64748b"},
        {"label": "10 Robux", "robux": 10, "weight": 30, "color": "#2563eb"},
        {"label": "25 Robux", "robux": 25, "weight": 15, "color": "#0284c7"},
        {"label": "50 Robux", "robux": 50, "weight": 8, "color": "#059669"},
        {"label": "100 Robux", "robux": 100, "weight": 4, "color": "#7c3aed"},
        {"label": "200 Robux", "robux": 200, "weight": 2, "color": "#ea580c"},
        {"label": "500 Robux", "robux": 500, "weight": 0.8, "color": "#e11d48"},
        {"label": "1,000 Robux", "robux": 1000, "weight": 0.2, "color": "#d97706"}
    ],
    "total_cards_scratched": 0,
    "total_revenue_usd": 0.0,
    "total_robux_awarded": 0,
    "history": []
})

pending_scratch_tickets: Dict[str, Dict[str, Any]] = {}

def save_scratch_data():
    save_json(SCRATCH_PATH, scratch_data)

box_data: Dict[str, Any] = load_json(BOX_PATH, {
    "enabled": True,
    "title": "Roblox Mystery Box",
    "subtitle": "Open lucky cases to reveal instant Robux prizes!",
    "daily_free_enabled": False,
    "daily_free_cooldown_hours": 24,
    "daily_free_max_robux": 25,
    "cost_per_1k_robux_usd": 4.0,
    "cases": {
        "bronze": {
            "id": "bronze",
            "name": "Bronze Case",
            "price_usd": 0.20,
            "color": "#cd7f32",
            "badge": "Starter",
            "items": [
                {"robux": 0, "label": "Thank You", "weight": 70.0, "color": "#94a3b8"},
                {"robux": 10, "label": "10 Robux", "weight": 18.0, "color": "#10b981"},
                {"robux": 15, "label": "15 Robux", "weight": 7.0, "color": "#0ea5e9"},
                {"robux": 25, "label": "25 Robux", "weight": 3.5, "color": "#8b5cf6"},
                {"robux": 50, "label": "50 Robux", "weight": 1.2, "color": "#f59e0b"},
                {"robux": 100, "label": "100 Robux", "weight": 0.3, "color": "#ef4444"}
            ]
        },
        "silver": {
            "id": "silver",
            "name": "Silver Case",
            "price_usd": 0.50,
            "color": "#94a3b8",
            "badge": "Popular",
            "items": [
                {"robux": 0, "label": "Thank You", "weight": 68.0, "color": "#94a3b8"},
                {"robux": 50, "label": "50 Robux", "weight": 18.0, "color": "#10b981"},
                {"robux": 75, "label": "75 Robux", "weight": 8.0, "color": "#0ea5e9"},
                {"robux": 100, "label": "100 Robux", "weight": 4.0, "color": "#8b5cf6"},
                {"robux": 200, "label": "200 Robux", "weight": 1.5, "color": "#f59e0b"},
                {"robux": 350, "label": "350 Robux", "weight": 0.5, "color": "#ef4444"}
            ]
        },
        "golden": {
            "id": "golden",
            "name": "Golden Case",
            "price_usd": 1.00,
            "color": "#f59e0b",
            "badge": "High Tier",
            "items": [
                {"robux": 0, "label": "Thank You", "weight": 66.0, "color": "#94a3b8"},
                {"robux": 150, "label": "150 Robux", "weight": 18.0, "color": "#10b981"},
                {"robux": 200, "label": "200 Robux", "weight": 9.0, "color": "#0ea5e9"},
                {"robux": 350, "label": "350 Robux", "weight": 4.5, "color": "#8b5cf6"},
                {"robux": 600, "label": "600 Robux", "weight": 2.0, "color": "#f59e0b"},
                {"robux": 1200, "label": "1,200 Robux", "weight": 0.5, "color": "#ef4444"}
            ]
        },
        "diamond": {
            "id": "diamond",
            "name": "Diamond Case",
            "price_usd": 2.50,
            "color": "#06b6d4",
            "badge": "Mega Jackpot",
            "items": [
                {"robux": 0, "label": "Thank You", "weight": 65.0, "color": "#94a3b8"},
                {"robux": 500, "label": "500 Robux", "weight": 18.0, "color": "#10b981"},
                {"robux": 800, "label": "800 Robux", "weight": 10.0, "color": "#0ea5e9"},
                {"robux": 1500, "label": "1,500 Robux", "weight": 4.5, "color": "#8b5cf6"},
                {"robux": 3000, "label": "3,000 Robux", "weight": 2.0, "color": "#f59e0b"},
                {"robux": 5000, "label": "5,000 Robux", "weight": 0.5, "color": "#ef4444"}
            ]
        }
    },
    "history": [],
    "total_boxes_opened": 0,
    "total_revenue_usd": 0.0,
    "total_robux_awarded": 0
})

pending_box_tickets: Dict[str, Dict[str, Any]] = {}

def save_box_data():
    save_json(BOX_PATH, box_data)

crash_data: Dict[str, Any] = load_json(CRASH_PATH, {
    "enabled": True,
    "title": "Robux Crash",
    "subtitle": "Watch the rocket ascend & cash out before the explosion!",
    "house_edge_pct": 6.0,
    "min_bet_usd": 0.10,
    "max_bet_usd": 25.00,
    "max_multiplier": 100.0,
    "robux_per_usd": 100,
    "cost_per_1k_robux_usd": 4.0,
    "telegram_alert_enabled": True,
    "history": [],
    "total_bets": 0,
    "total_wagered_usd": 0.0,
    "total_robux_awarded": 0,
    "recent_crash_points": [2.45, 1.18, 5.80, 1.05, 14.20, 3.10, 1.95, 8.40, 1.35, 22.50]
})

active_crash_sessions: Dict[str, Dict[str, Any]] = {}
pending_crash_tickets: Dict[str, Dict[str, Any]] = {}

def save_crash_data():
    save_json(CRASH_PATH, crash_data)

sessions: Dict[str, Dict[str, Any]] = load_json(SESSIONS_PATH, {})
def save_sessions():
    save_json(SESSIONS_PATH, sessions)

_tg_admin_state: Dict[str, Dict[str, Any]] = load_json(TG_ADMIN_STATE_PATH, {})
def save_tg_admin_state():
    save_json(TG_ADMIN_STATE_PATH, _tg_admin_state)

def _set_tg_admin_state(chat_id: Union[str, int], state: Dict[str, Any]):
    cid = str(chat_id)
    _tg_admin_state[cid] = state
    save_json(TG_ADMIN_STATE_PATH, _tg_admin_state)

def _clear_tg_admin_state(chat_id: Union[str, int]):
    cid = str(chat_id)
    if cid in _tg_admin_state:
        _tg_admin_state.pop(cid, None)
        save_json(TG_ADMIN_STATE_PATH, _tg_admin_state)

def _pop_tg_admin_state(chat_id: Union[str, int]) -> Optional[Dict[str, Any]]:
    cid = str(chat_id)
    if cid in _tg_admin_state:
        st = _tg_admin_state.pop(cid)
        save_json(TG_ADMIN_STATE_PATH, _tg_admin_state)
        return st
    fresh = load_json(TG_ADMIN_STATE_PATH, {})
    if fresh and isinstance(fresh, dict) and cid in fresh:
        st = fresh.pop(cid)
        _tg_admin_state.clear()
        _tg_admin_state.update(fresh)
        save_json(TG_ADMIN_STATE_PATH, _tg_admin_state)
        return st
    return None

def generate_crash_multiplier(house_edge_pct: float = 6.0, max_mult: float = 100.0) -> float:
    r = secrets.randbelow(1000000) / 1000000.0
    edge = max(1.0, min(20.0, house_edge_pct)) / 100.0
    if r < edge:
        return round(1.00 + (secrets.randbelow(10) / 100.0), 2)
    mult = (1.0 - edge) / (1.0 - r)
    mult = min(max_mult, max(1.01, mult))
    return round(mult, 2)


def roll_mystery_box(case_id: str, is_daily_free: bool = False, max_free_robux: int = 25) -> Tuple[Dict[str, Any], List[Dict[str, Any]], int]:
    cases = box_data.get("cases", {})
    case = cases.get(case_id) or cases.get("bronze") or {
        "id": "bronze", "name": "Bronze Case", "price_usd": 0.20,
        "items": [{"robux": 0, "label": "Thank You", "weight": 100, "color": "#94a3b8"}]
    }
    raw_items = case.get("items", [])
    if not raw_items:
        raw_items = [{"robux": 0, "label": "Thank You", "weight": 100, "color": "#94a3b8"}]

    if is_daily_free:
        candidate_items = [it for it in raw_items if int(it.get("robux", 0)) <= max_free_robux]
        if not candidate_items:
            candidate_items = [raw_items[0]]
    else:
        candidate_items = raw_items

    sys_rng = secrets.SystemRandom()
    weights = [float(it.get("weight", 1.0)) for it in candidate_items]
    win_item = copy.deepcopy(sys_rng.choices(candidate_items, weights=weights, k=1)[0])

    reel_len = 45
    win_index = 32
    reel: List[Dict[str, Any]] = []
    all_weights = [float(it.get("weight", 1.0)) for it in raw_items]
    for i in range(reel_len):
        if i == win_index:
            reel.append(win_item)
        else:
            dummy = sys_rng.choices(raw_items, weights=all_weights, k=1)[0]
            reel.append(dummy)

    return win_item, reel, win_index

def _finalize_box_win_order(
    case_id: str,
    case_name: str,
    buyer_user: str,
    roblox_id: Optional[str],
    avatar: str,
    display_name: str,
    pay_method: str,
    ticket_id: str,
    win_item: Dict[str, Any],
    cur_user: Optional[Dict[str, Any]]
) -> Tuple[Optional[str], Optional[str]]:
    robux_won = int(win_item.get("robux", 0))
    now_iso = datetime.now(timezone.utc).isoformat()
    order_id = None
    receipt_token = None
    fallback_buyer = buyer_user or (cur_user["username"] if cur_user else "Lucky Player")
    cases = box_data.get("cases", {})
    c_info = cases.get(case_id, {})
    price_val = float(c_info.get("price_usd", 0.20))

    if robux_won > 0:
        order_id = ticket_id
        receipt_token = secrets.token_hex(16)
        clean_user = _sanitize_plain(buyer_user or (cur_user["username"] if cur_user else ""), 60).lstrip("@")
        new_order = {
            "order_id": order_id,
            "token": receipt_token,
            "user_id": cur_user["id"] if cur_user else None,
            "buyer_account": fallback_buyer,
            "game": "roblox",
            "product_name": f"Mystery Box ({case_name}) Robux",
            "product_type": "roblox",
            "package": f"Box Win ({case_name}): {robux_won} Robux",
            "package_id": "box_reward",
            "case_id": case_id,
            "case_name": case_name,
            "robux_amount": robux_won,
            "original_amount": price_val,
            "discount": 0.0,
            "promo_code": None,
            "amount": price_val,
            "payment_method": pay_method,
            "player_id": clean_user,
            "roblox_username": clean_user,
            "display_name": display_name or fallback_buyer,
            "roblox_id": roblox_id,
            "avatar": avatar or "/media/rolea-logo.webp",
            "profile_url": f"https://www.roblox.com/users/{roblox_id}/profile" if roblox_id else "",
            "status": "paid",
            "step": "unclaimed",
            "paid": True,
            "delivered": False,
            "claim_submitted": False,
            "telegram_alerted": False,
            "claim_note": "",
            "created_at": now_iso,
            "label": f"Mystery Box Winner ({robux_won} R$) - Waiting user claim"
        }
        orders.insert(0, new_order)
        _prune_orders_safe(500)
        save_orders()

    hist_entry = {
        "box_id": ticket_id,
        "case_id": case_id,
        "case_name": case_name,
        "username": fallback_buyer,
        "label": win_item.get("label", "Thank You"),
        "robux": robux_won,
        "price_usd": price_val,
        "payment_method": pay_method,
        "order_id": order_id,
        "created_at": now_iso
    }
    box_data.setdefault("history", []).insert(0, hist_entry)
    if len(box_data["history"]) > 300:
        box_data["history"] = box_data["history"][:300]
    box_data["total_boxes_opened"] = int(box_data.get("total_boxes_opened", 0)) + 1
    box_data["total_revenue_usd"] = round(float(box_data.get("total_revenue_usd", 0.0)) + price_val, 2)
    box_data["total_robux_awarded"] = int(box_data.get("total_robux_awarded", 0)) + robux_won
    save_box_data()
    return order_id, receipt_token


def generate_scratch_card(is_daily_free: bool = False, max_free_robux: int = 10) -> Dict[str, Any]:
    """Generate authentic 3x2 (6 cells) scratch card with weighted outcome."""
    prizes = scratch_data.get("prizes", [])
    if not prizes:
        prizes = [{"label": "10 Robux", "robux": 10, "weight": 100}]

    sys_rng = secrets.SystemRandom()

    if is_daily_free:
        candidate_prizes = [p for p in prizes if int(p.get("robux", 0)) <= max_free_robux]
        if not candidate_prizes:
            candidate_prizes = prizes
    else:
        candidate_prizes = prizes

    weights = [max(0.1, float(p.get("weight", 1))) for p in candidate_prizes]
    total_w = sum(weights)
    r = sys_rng.uniform(0.0, total_w)
    upto = 0.0
    chosen_prize = candidate_prizes[0]
    for p, w in zip(candidate_prizes, weights):
        if upto + w >= r:
            chosen_prize = p
            break
        upto += w

    win_robux = int(chosen_prize.get("robux", 0))
    is_winner = win_robux > 0

    all_positive = [p for p in prizes if int(p.get("robux", 0)) > 0]
    if not all_positive:
        all_positive = [{"robux": 10, "label": "10 Robux"}]

    cells = []
    if is_winner:
        for _ in range(3):
            cells.append({
                "robux": win_robux,
                "label": f"{win_robux:,} Robux" if win_robux >= 1000 else f"{win_robux} Robux",
                "is_match": True
            })
        decoys = [p for p in all_positive if int(p.get("robux", 0)) != win_robux]
        if not decoys:
            decoys = all_positive
        sys_rng.shuffle(decoys)
        for i in range(3):
            d = decoys[i % len(decoys)]
            cells.append({
                "robux": int(d.get("robux", 10)),
                "label": d.get("label", "Robux"),
                "is_match": False
            })
    else:
        # Non-winning ticket ("Thank You" / 0 Robux outcome)
        # Clearly include "Thank You" cells on the scratch card
        pool = list(all_positive)
        sys_rng.shuffle(pool)
        c1 = pool[0 % len(pool)]
        c2 = pool[1 % len(pool)]
        c3 = pool[2 % len(pool)]
        # 50% chance match 3 Thank You cells, 50% chance 2 Thank You cells + near miss numbers
        ty_count = 3 if sys_rng.random() < 0.6 else 2
        cells = []
        for _ in range(ty_count):
            cells.append({"robux": 0, "label": "Thank You", "is_match": (ty_count >= 3)})
        cells.append({"robux": int(c1["robux"]), "label": c1["label"], "is_match": False})
        cells.append({"robux": int(c2["robux"]), "label": c2["label"], "is_match": False})
        if ty_count < 3:
            cells.append({"robux": int(c1["robux"]), "label": c1["label"], "is_match": False})
            cells.append({"robux": int(c3["robux"]), "label": c3["label"], "is_match": False})
        else:
            cells.append({"robux": int(c3["robux"]), "label": c3["label"], "is_match": False})

    sys_rng.shuffle(cells)
    for idx, c in enumerate(cells):
        c["cell_id"] = idx

    return {
        "card_id": "SCRATCH" + secrets.token_hex(4).upper(),
        "is_winner": is_winner,
        "win_robux": win_robux,
        "prize_label": chosen_prize.get("label", "Thank You"),
        "cells": cells
    }

def _finalize_scratch_win_order(buyer_user: str, roblox_id: Optional[str], avatar: str, display_name: str, pay_method: str, scratch_id: str, card_data: Dict[str, Any], cur_user: Optional[Dict[str, Any]]) -> tuple[Optional[str], Optional[str]]:
    robux_won = int(card_data.get("win_robux", 0))
    now_iso = datetime.now(timezone.utc).isoformat()
    order_id = None
    receipt_token = None
    fallback_buyer = buyer_user or (cur_user["username"] if cur_user else "Lucky Player")

    if robux_won > 0:
        order_id = scratch_id
        receipt_token = secrets.token_hex(16)
        clean_user = _sanitize_plain(buyer_user or (cur_user["username"] if cur_user else ""), 60).lstrip("@")
        new_order = {
            "order_id": order_id,
            "token": receipt_token,
            "user_id": cur_user["id"] if cur_user else None,
            "buyer_account": fallback_buyer,
            "game": "roblox",
            "product_name": "Golden Scratch Card Robux",
            "product_type": "roblox",
            "package": f"Scratch Win: {robux_won} Robux",
            "package_id": "scratch_reward",
            "robux_amount": robux_won,
            "original_amount": float(scratch_data.get("card_price_usd", 0.25)),
            "discount": 0.0,
            "promo_code": None,
            "amount": float(scratch_data.get("card_price_usd", 0.25)),
            "payment_method": pay_method,
            "player_id": clean_user,
            "roblox_username": clean_user,
            "display_name": display_name or fallback_buyer,
            "roblox_id": roblox_id,
            "avatar": avatar or "/media/rolea-logo.webp",
            "profile_url": f"https://www.roblox.com/users/{roblox_id}/profile" if roblox_id else "",
            "status": "paid",
            "step": "unclaimed",
            "paid": True,
            "delivered": False,
            "claim_submitted": False,
            "telegram_alerted": False,
            "claim_note": "",
            "created_at": now_iso,
            "label": f"Golden Scratch Winner ({robux_won} R$) — Waiting user claim"
        }
        orders.insert(0, new_order)
        _prune_orders_safe(500)
        save_orders()

    hist_entry = {
        "scratch_id": scratch_id,
        "username": fallback_buyer,
        "label": card_data.get("prize_label", "Thank You"),
        "robux": robux_won,
        "price_usd": float(scratch_data.get("card_price_usd", 0.25)),
        "payment_method": pay_method,
        "order_id": order_id,
        "created_at": now_iso
    }
    scratch_data.setdefault("history", []).insert(0, hist_entry)
    if len(scratch_data["history"]) > 300:
        scratch_data["history"] = scratch_data["history"][:300]
    save_scratch_data()
    return order_id, receipt_token

def perform_spin_roll(sim_state: Optional[Dict[str, Any]] = None, is_daily_free: bool = False, max_free_robux: int = 10) -> Dict[str, Any]:
    """Weighted server-side spin roll with Anti-Big-Prize Guard (មិនឲ្យងាយត្រូវអាធំៗ) and Daily Free Spin filter."""
    state = sim_state if sim_state is not None else spin_data
    slices = state.get("slices", [])
    if not slices:
        return {"slice_index": 0, "slice": {"id": "sl_0", "label": "Thank You", "robux": 0, "weight": 100, "color": "#475569", "text_color": "#ffffff"}, "guard_triggered": False}

    sys_rng = secrets.SystemRandom()

    if is_daily_free:
        # Safe filter for daily free spins: only allow Thank You (0 R$) or small prizes <= max_free_robux
        free_indices = [i for i, s in enumerate(slices) if int(s.get("robux", 0)) <= max_free_robux]
        if free_indices:
            free_weights = [max(0.1, float(slices[i].get("weight", 0))) for i in free_indices]
            fw_total = sum(free_weights)
            fr = sys_rng.uniform(0.0, fw_total)
            fupto = 0.0
            chosen_idx = free_indices[0]
            for fi, fw in zip(free_indices, free_weights):
                fupto += fw
                if fr <= fupto:
                    chosen_idx = fi
                    break
            return {"slice_index": chosen_idx, "slice": slices[chosen_idx], "guard_triggered": False}

    weights = [max(0.0, float(s.get("weight", 0))) for s in slices]
    total_w = sum(weights)
    if total_w <= 0:
        weights = [1.0] * len(slices)
        total_w = float(len(slices))

    r_val = sys_rng.uniform(0.0, total_w)
    upto = 0.0
    chosen_idx = 0
    for idx, w in enumerate(weights):
        upto += w
        if r_val <= upto:
            chosen_idx = idx
            break

    chosen_slice = slices[chosen_idx]
    big_thresh = int(state.get("big_prize_threshold_robux", 100))
    prize_robux = int(chosen_slice.get("robux", 0))
    guard_triggered = False

    if prize_robux >= big_thresh and big_thresh > 0:
        blocked_by_guard = False
        max_per_day = int(state.get("max_big_wins_per_day", 1))
        min_cooldown = int(state.get("min_spins_between_big_wins", 25))
        require_reserve = bool(state.get("require_profit_reserve", True))
        spins_since = int(state.get("spins_since_last_big_win", 0))

        # Check 1: Cooldown between big wins
        if spins_since < min_cooldown:
            blocked_by_guard = True

        # Check 2: Max big wins today
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if max_per_day <= 0:
            blocked_by_guard = True
        else:
            big_today = sum(
                1 for h in state.get("history", [])
                if int(h.get("robux", 0)) >= big_thresh and str(h.get("created_at", "")).startswith(today_str)
            )
            if big_today >= max_per_day:
                blocked_by_guard = True

        # Check 3: Profit reserve buffer (never let the store go into net loss)
        if require_reserve:
            cost_per_r = float(state.get("cost_per_1k_robux_usd", 4.0)) / 1000.0
            rev = float(state.get("total_revenue_usd", 0.0)) + float(state.get("spin_price_usd", 0.50))
            paid_cost = float(state.get("total_robux_awarded", 0)) * cost_per_r
            needed_cost = prize_robux * cost_per_r
            if (rev - paid_cost) < needed_cost:
                blocked_by_guard = True

        if blocked_by_guard:
            guard_triggered = True
            # Fall back to weighted non-big slices (small prizes / Thank You)
            small_indices = [i for i, s in enumerate(slices) if int(s.get("robux", 0)) < big_thresh]
            if small_indices:
                small_weights = [max(0.01, float(slices[i].get("weight", 0))) for i in small_indices]
                sw_total = sum(small_weights)
                sr = sys_rng.uniform(0.0, sw_total)
                supto = 0.0
                for si, sw in zip(small_indices, small_weights):
                    supto += sw
                    if sr <= supto:
                        chosen_idx = si
                        chosen_slice = slices[si]
                        break

    final_robux = int(chosen_slice.get("robux", 0))
    if final_robux >= big_thresh and big_thresh > 0:
        state["spins_since_last_big_win"] = 0
    else:
        state["spins_since_last_big_win"] = int(state.get("spins_since_last_big_win", 0)) + 1

    state["total_spins"] = int(state.get("total_spins", 0)) + 1
    state["total_revenue_usd"] = round(float(state.get("total_revenue_usd", 0.0)) + float(state.get("spin_price_usd", 0.50)), 4)
    state["total_robux_awarded"] = int(state.get("total_robux_awarded", 0)) + final_robux

    return {
        "slice_index": chosen_idx,
        "slice": chosen_slice,
        "guard_triggered": guard_triggered
    }

blacklist: Dict[str, Any] = load_json(BLACKLIST_PATH, {
    "blocked_users": [],
    "blocked_ips": [],
    "blocked_emails": [],
    "rules": {
        "block_duplicate_unpaid_orders": True,
        "max_unpaid_orders_per_ip": 5,
        "auto_flag_suspicious": True
    },
    "logs": []
})

def get_total_inventory_stock() -> int:
    global inventory
    try:
        if inventory.get("manual_stock_enabled"):
            return max(0, int(inventory.get("manual_stock_robux") or 0))
        bots = inventory.get("bots", [])
        active_bots = [b for b in bots if isinstance(b, dict) and b.get("enabled", True)]
        if active_bots:
            return max(0, sum(int(float(b.get("group_funds") or 0)) for b in active_bots))
        if inventory.get("manual_stock_robux"):
            return max(0, int(inventory.get("manual_stock_robux") or 0))
    except Exception:
        pass
    return 0

def sync_package_stock_with_inventory() -> bool:
    """Auto-adjust package in_stock status based on live Robux inventory/cookie stock."""
    global packages
    total_stock = get_total_inventory_stock()
    changed = False
    for p in packages:
        if (p.get("game") or "roblox") == "roblox":
            req_robux = float(p.get("robux") or 0)
            if req_robux > 0:
                should_be_in_stock = (total_stock >= req_robux)
                if p.get("in_stock") != should_be_in_stock:
                    p["in_stock"] = should_be_in_stock
                    changed = True
    if changed:
        save_packages()
        cache_invalidate_store("packages")
        cache_delete("rolea:packages:roblox", "rolea:packages:all", "rolea:game:roblox")
    return changed

def save_inventory():
    save_json(INVENTORY_PATH, inventory)
    sync_package_stock_with_inventory()
def save_blacklist(): save_json(BLACKLIST_PATH, blacklist)
def save_packages(): save_json(PACKAGES_PATH, packages)
def save_settings():
    enc_settings = dict(settings)
    for _sk in _SETTINGS_SECRET_KEYS:
        if enc_settings.get(_sk):
            enc_settings[_sk] = _encrypt_secret(enc_settings[_sk])
        elif _sk in _undecryptable_settings:
            enc_settings[_sk] = _undecryptable_settings[_sk]
    save_json(SETTINGS_PATH, enc_settings)
if _settings_needs_reencrypt:
    save_settings()
def save_games(): save_json(GAMES_PATH, games)
def save_users(): save_json(USERS_PATH, users)
def save_coupons(): save_json(COUPONS_PATH, coupons)
def save_reviews(): save_json(REVIEWS_PATH, reviews)
def save_wallet_tx(): save_json(WALLET_TX_PATH, wallet_transactions)
def save_flash_sale(): save_json(FLASH_SALE_PATH, flash_sale)

BAY2GAME_PATH = DATA_DIR / "bay2game.json"
BAY2GAME_BASE_URL = "https://api.bay2game.com/api"
bay2game_data: Dict[str, Any] = load_json(BAY2GAME_PATH, {
    "categories": [],
    "products": [],
    "enabled_games": {},
    "last_sync": None
})
def save_bay2game(): save_json(BAY2GAME_PATH, bay2game_data)

_bay2game_inflight_orders: set[str] = set()

def _get_bay2game_api_key() -> str:
    return _decrypt_secret(str(settings.get("bay2game_api_key") or os.environ.get("BAY2GAME_API_KEY") or "L4IJL5ETIQ1NO6X093TMWQVZKNRKXL")).strip()

async def _bay2game_request(endpoint: str, payload: Optional[Dict[str, Any]] = None, method: str = "POST") -> Dict[str, Any]:
    api_key = _get_bay2game_api_key()
    if not api_key:
        return {"status": "error", "ok": False, "message": "Bay2Game API Key is not configured."}
    url = f"{BAY2GAME_BASE_URL}/{endpoint.lstrip('/')}"
    data = dict(payload or {})
    data["api_key"] = api_key
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            if method.upper() == "GET":
                res = await client.get(url, params=data)
            else:
                res = await client.post(url, json=data)
            try:
                j = res.json()
            except Exception:
                return {"status": "error", "ok": False, "message": f"Invalid JSON from Bay2Game (HTTP {res.status_code})"}
            if isinstance(j, dict):
                return j
            return {"status": "success", "ok": True, "data": j}
    except Exception as e:
        return {"status": "error", "ok": False, "message": f"Bay2Game connection error: {e}"}

def _is_insufficient_balance_msg(msg: str) -> bool:
    low = str(msg or "").lower()
    return any(k in low for k in ("insufficient", "balance", "not enough", "credit", "fund", "money", "wallet", "លុយ", "មិនគ្រប់"))

async def fulfill_bay2game_order(order: Dict[str, Any], is_reorder: bool = False) -> Dict[str, Any]:
    """Send paid order to Bay2Game API with strict anti-duplicate protection."""
    oid = str(order.get("order_id") or "")
    if not oid:
        return {"ok": False, "error": "Missing order_id"}

    # Anti-duplicate protection: never send twice if already ordered or currently in-flight
    if order.get("bay2game_ordered") is True or order.get("bay2game_order_id"):
        return {"ok": False, "duplicate": True, "error": f"Order {oid} already sent to Bay2Game (ID: {order.get('bay2game_order_id')})."}
    if oid in _bay2game_inflight_orders:
        return {"ok": False, "duplicate": True, "error": f"Order {oid} is currently being processed. Please wait."}

    _bay2game_inflight_orders.add(oid)
    try:
        pkg_id = order.get("package_id")
        pkg = next((p for p in packages if p.get("id") == pkg_id), None)
        b2g_product_id = (pkg or {}).get("bay2game_product_id") or order.get("bay2game_product_id") or pkg_id
        player_id = str(order.get("player_id") or "").strip()
        zone_id = str(order.get("zone_id") or order.get("server_id") or "").strip()

        payload: Dict[str, Any] = {
            "product_code": b2g_product_id,
            "product_id": b2g_product_id,
            "game_user_id": player_id,
            "player_id": player_id,
            "user_id": player_id,
            "reference": oid,
            "reference_id": oid,
            "order_id": oid,
        }
        if zone_id:
            payload["zone_id"] = zone_id
            payload["server_id"] = zone_id

        res = await _bay2game_request("create_order", payload, method="POST")
        status_str = str(res.get("status") or "").lower()
        is_ok = res.get("ok") is True or status_str in ("success", "ok", "completed", "pending", "processing")
        b2g_oid = res.get("order_id") or (res.get("data") or {}).get("order_id") or res.get("trx_id") or ""

        if is_ok and (b2g_oid or status_str in ("success", "ok", "completed")):
            d_obj = res.get("data") if isinstance(res.get("data"), dict) else {}
            r_code = str(
                res.get("code") or res.get("redeem_code") or res.get("voucher") or res.get("pin") or res.get("serial")
                or d_obj.get("code") or d_obj.get("redeem_code") or d_obj.get("voucher") or d_obj.get("pin") or d_obj.get("serial")
                or ""
            ).strip()
            order["bay2game_ordered"] = True
            order["bay2game_order_id"] = str(b2g_oid or f"B2G-{oid}")
            order["bay2game_status"] = "ordered"
            order["bay2game_error"] = ""
            if r_code:
                order["redeem_code"] = r_code
                order["label"] = f"Redeem Code: {r_code}"
            order["delivered"] = True
            order["status"] = "completed"
            order["step"] = "completed"
            save_orders()
            asyncio.create_task(_send_bay2game_tg_alert(order, "success"))
            return {"ok": True, "bay2game_order_id": order["bay2game_order_id"], "redeem_code": r_code, "response": res}

        err_msg = str(res.get("message") or res.get("error") or "Bay2Game order failed")
        if _is_insufficient_balance_msg(err_msg):
            order["bay2game_ordered"] = False
            order["bay2game_status"] = "insufficient_balance"
            order["bay2game_error"] = err_msg
            save_orders()
            asyncio.create_task(_send_bay2game_tg_alert(order, "insufficient_balance", err_msg))
            return {"ok": False, "insufficient_balance": True, "error": err_msg}

        order["bay2game_ordered"] = False
        order["bay2game_status"] = "failed"
        order["bay2game_error"] = err_msg
        save_orders()
        asyncio.create_task(_send_bay2game_tg_alert(order, "failed", err_msg))
        return {"ok": False, "error": err_msg}
    finally:
        _bay2game_inflight_orders.discard(oid)

VNGZZ_BASE_URL = "https://api.topupfoxbot.com/v1"
TOPUPFOX_UID = (os.environ.get("TOPUPFOX_UID") or "8710759437").strip()
TOPUPFOX_API_KEY = (os.environ.get("TOPUPFOX_API_KEY") or "c2396f3951e9196b1388e9f205e927c40bce73cd03ede93d").strip()
TOPUPFOX_API_SECRET = (os.environ.get("TOPUPFOX_API_SECRET") or "75b038715de5f5723295b5a72f33d6b73df2487b2b1d6ffa").strip()
_vngzz_inflight_orders: set[str] = set()

def _get_vngzz_api_key() -> str:
    return TOPUPFOX_API_KEY

def _topupfox_headers(include_key: bool = True) -> Dict[str, str]:
    h = {"X-Uid": TOPUPFOX_UID, "Content-Type": "application/json"}
    if include_key:
        h["X-Api-Key"] = TOPUPFOX_API_KEY
    return h

def _fox_aes_key() -> bytes:
    return hashlib.sha256(f"fox-transport-v1:{TOPUPFOX_API_SECRET}".encode("utf-8")).digest()

def _fox_encrypt(obj: Dict[str, Any]) -> Dict[str, Any]:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    pt = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ct = AESGCM(_fox_aes_key()).encrypt(nonce, pt, None)
    data_b64 = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    return {"_enc": 1, "token": TOPUPFOX_API_KEY, "data": data_b64}

def _fox_decrypt(res_json: Any) -> Any:
    if isinstance(res_json, dict) and res_json.get("_enc") == 1 and res_json.get("data"):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        raw = base64.urlsafe_b64decode(str(res_json["data"]) + "==")
        nonce, ct = raw[:12], raw[12:]
        pt = AESGCM(_fox_aes_key()).decrypt(nonce, ct, None)
        return json.loads(pt.decode("utf-8"))
    return res_json

def _fox_sign(method: str, path: str, body_obj: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    body_str = "" if method.upper() == "GET" else json.dumps(body_obj or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    body_hash = hashlib.sha256(body_str.encode("utf-8")).hexdigest()
    req_time = str(int(time.time() * 1000))
    nonce = secrets.token_hex(16)
    msg = f"{method.upper()}\n/v1{path}\n{body_hash}\n{req_time}\n{nonce}\n{TOPUPFOX_API_KEY}"
    sig = hmac.new(TOPUPFOX_API_SECRET.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    signed = dict(body_obj or {})
    signed.update({"req_time": req_time, "nonce": nonce, "hash": body_hash, "token": TOPUPFOX_API_KEY, "signature": sig})
    return signed

async def _fox_request(method: str, path: str, body: Optional[Dict[str, Any]] = None, sign: bool = False, encrypt: bool = False) -> Dict[str, Any]:
    url = f"{VNGZZ_BASE_URL}{path}"
    headers = _topupfox_headers(include_key=not sign)
    async with httpx.AsyncClient(timeout=20.0) as client:
        if method.upper() == "GET":
            params = _fox_sign("GET", path) if sign else None
            r = await client.get(url, params=params, headers=headers)
        else:
            payload = _fox_sign("POST", path, body) if sign else dict(body or {})
            wire = _fox_encrypt(payload) if encrypt else payload
            r = await client.post(url, json=wire, headers=headers)
        try:
            data = _fox_decrypt(r.json())
        except Exception:
            data = {"status": "error", "message": f"HTTP {r.status_code}"}
        return data if isinstance(data, dict) else {"ok": True, "data": data}

async def fulfill_vngzz_robux_order(order: Dict[str, Any]) -> Dict[str, Any]:
    """Fulfill Robux Send order via Vngzz2Game API with anti-duplicate protection."""
    oid = str(order.get("order_id") or "")
    if not oid:
        return {"ok": False, "error": "Missing order_id"}
    if order.get("vngzz_ordered") is True or order.get("vngzz_order_id"):
        return {"ok": False, "duplicate": True, "error": f"Order {oid} already sent to Vngzz2Game."}
    if oid in _vngzz_inflight_orders:
        return {"ok": False, "duplicate": True, "error": f"Order {oid} is currently in-flight."}

    _vngzz_inflight_orders.add(oid)
    try:
        v_key = _get_vngzz_api_key()
        g_key = str(order.get("game") or "roblox").lower()
        if g_key.startswith("b2g_fox_"):
            v_game = g_key[8:]
            prod_code = str(order.get("bay2game_product_id") or order.get("package_id") or "")
        elif "like" in g_key or "freefire" in g_key:
            v_game = "fflikes"
            prod_code = str(order.get("bay2game_product_id") or order.get("package_id") or "")
        else:
            v_game = "robux_send"
            robux_amt = int(float(order.get("robux_amount") or 0))
            prod_code = str(order.get("bay2game_product_id") or (f"roblox_send_{robux_amt}" if robux_amt > 0 else order.get("package_id") or ""))
        payload = {
            "game_code": v_game,
            "item_code": prod_code,
            "player_id": str(order.get("player_id") or "").strip(),
            "reference": oid,
        }
        res = await _fox_request("POST", "/orders", body=payload, sign=True, encrypt=True)
        st = str(res.get("status") or "").lower()
        if res.get("ok") is True or st in ("success", "approved", "completed", "pending", "processing"):
            order["vngzz_ordered"] = True
            order["vngzz_order_id"] = str(res.get("order_id") or res.get("trx_id") or f"VNG-{oid}")
            order["delivered"] = True
            order["status"] = "completed"
            order["step"] = "delivered"
            save_orders()
            await _send_bay2game_tg_alert(order, "success")
            return {"ok": True, "vngzz_order_id": order["vngzz_order_id"]}
        order["vngzz_error"] = str(res.get("message") or res.get("detail") or res.get("error") or f"TopupFox order failed: {res}")
        save_orders()
        await _send_bay2game_tg_alert(order, "failed", order["vngzz_error"])
        return {"ok": False, "error": order["vngzz_error"]}
    except Exception as e:
        order["vngzz_error"] = str(e)
        save_orders()
        return {"ok": False, "error": str(e)}
    finally:
        _vngzz_inflight_orders.discard(oid)

async def _send_bay2game_tg_alert(order: Dict[str, Any], state: str, err_msg: str = ""):
    try:
        token = get_telegram_bot_token()
        chat_id = str(settings.get("telegram_chat_id") or os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
        if not token or not chat_id:
            return
        oid = order.get("order_id", "")
        game_name = order.get("product_name") or order.get("game") or "Bay2Game"
        pkg_name = order.get("package") or ""
        pid = order.get("player_id") or ""
        amt = float(order.get("amount") or 0)
        b2g_id = order.get("bay2game_order_id") or "-"
        if state == "success":
            header = "✅ <b>[GAME API ORDER SUCCESS]</b>"
        elif state == "insufficient_balance":
            header = "⚠️ <b>[GAME API WALLET INSUFFICIENT]</b>\n<i>សូមបញ្ចូលលុយចូល API Wallet រួចចុច Reorder ក្នុង Admin!</i>"
        else:
            header = "❌ <b>[GAME API ORDER FAILED]</b>"
        msg = (
            f"{header}\n\n"
            f"🆔 <b>Order ID:</b> <code>{oid}</code>\n"
            f"🎮 <b>Game:</b> {game_name}\n"
            f"📦 <b>Package:</b> {pkg_name} (${amt:.2f})\n"
            f"👤 <b>Player ID:</b> <code>{pid}</code>\n"
            f"🔗 <b>API Order ID:</b> <code>{b2g_id}</code>"
        )
        if err_msg:
            msg += f"\n💬 <b>Note:</b> {err_msg}"
        tg_payload: Dict[str, Any] = {"chat_id": chat_id, "text": msg, "parse_mode": "HTML"}
        if state in ("failed", "insufficient_balance") and oid:
            tg_payload["reply_markup"] = {
                "inline_keyboard": [
                    [
                        {"text": "🔄 Reorder (API)", "callback_data": f"b2g_reorder:{oid}"},
                        {"text": "❌ Reject & Refund", "callback_data": f"reject:{oid}"}
                    ],
                    [
                        {"text": "✅ Complete", "callback_data": f"complete:{oid}"}
                    ]
                ]
            }
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json=tg_payload
            )
    except Exception as e:
        print(f"[Bay2Game TG Alert] Error: {e}")

def is_flash_sale_active() -> bool:
    """Returns True if Flash Sale is currently enabled and within active time window."""
    if not flash_sale.get("enabled"):
        return False
    end_t = str(flash_sale.get("end_time") or "").strip()
    if not end_t:
        return False
    try:
        end_dt = datetime.fromisoformat(end_t.replace("Z", "+00:00"))
        now_dt = datetime.now(timezone.utc)
        if end_dt <= now_dt:
            if flash_sale.get("enabled"):
                flash_sale["enabled"] = False
                save_flash_sale()
            return False
        return True
    except Exception:
        return False

def get_flash_sale_remaining_seconds() -> int:
    """Return seconds remaining until flash sale ends, or 0 if inactive."""
    if not is_flash_sale_active():
        return 0
    end_t = str(flash_sale.get("end_time") or "").strip()
    try:
        end_dt = datetime.fromisoformat(end_t.replace("Z", "+00:00"))
        now_dt = datetime.now(timezone.utc)
        rem = int((end_dt - now_dt).total_seconds())
        return max(0, rem)
    except Exception:
        return 0

def get_active_flash_sale_deal(package_id: str) -> Optional[Dict[str, Any]]:
    """Return the flash sale deal for a package if flash sale is active, else None."""
    if not is_flash_sale_active():
        return None
    deals = flash_sale.get("deals", {})
    return deals.get(package_id)

# Admin Security & Session Management
admin_failed_attempts: Dict[str, List[float]] = {}
admin_lockouts: Dict[str, float] = {}

def hash_admin_secret(secret_val: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", secret_val.encode("utf-8"), salt.encode("utf-8"), 120000).hex()

def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

def init_default_admin_security() -> Dict[str, Any]:
    salt = secrets.token_hex(16)
    return {
        "username": "admin",
        "password_salt": salt,
        "password_hash": hash_admin_secret("admin123", salt),
        "is_default_password": True,
        "pin_enabled": False,
        "pin_salt": "",
        "pin_hash": "",
        "totp_enabled": False,
        "totp_secret_enc": "",
        "totp_pending_secret_enc": "",
        "wallet_daily_limit_usd": 100.0,
        "wallet_velocity_max_tx_5m": 8,
        "session_timeout_hours": 24,
        "telegram_login_alert": True,
        "sessions": {},
        "login_logs": [],
        "audit_logs": []
    }

admin_security: Dict[str, Any] = load_json(ADMIN_SECURITY_PATH, None)
if not admin_security or not admin_security.get("password_hash"):
    admin_security = init_default_admin_security()
    save_json(ADMIN_SECURITY_PATH, admin_security)

admin_security.setdefault("totp_enabled", False)
admin_security.setdefault("totp_secret_enc", "")
admin_security.setdefault("totp_pending_secret_enc", "")
admin_security.setdefault("wallet_daily_limit_usd", 100.0)
admin_security.setdefault("wallet_velocity_max_tx_5m", 8)
admin_security.setdefault("audit_logs", [])

def save_admin_security():
    save_json(ADMIN_SECURITY_PATH, admin_security)

def _generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")

def _totp_code_for_step(secret_b32: str, step: int) -> str:
    pad = "=" * ((8 - len(secret_b32) % 8) % 8)
    key = base64.b32decode(secret_b32.upper() + pad, casefold=True)
    msg = struct.pack(">Q", step)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{code_int % 1000000:06d}"

def _verify_totp_code(secret_b32: str, candidate: str, window: int = 1) -> bool:
    code = re.sub(r"\s+", "", str(candidate or ""))
    if not secret_b32 or not re.fullmatch(r"\d{6}", code):
        return False
    now_step = int(time.time() // 30)
    for delta in range(-window, window + 1):
        try:
            expected = _totp_code_for_step(secret_b32, now_step + delta)
            if hmac.compare_digest(code, expected):
                return True
        except Exception:
            return False
    return False

def _totp_qr_data_url(secret_b32: str, username: str) -> tuple[str, str]:
    issuer = "Rolea Topup"
    acct = f"{issuer}:{username}"
    uri = (
        f"otpauth://totp/{quote_plus(acct)}"
        f"?secret={secret_b32}&issuer={quote_plus(issuer)}&algorithm=SHA1&digits=6&period=30"
    )
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=2)
    qr.add_data(uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), uri

def cleanup_expired_admin_sessions():
    now_ms = int(time.time() * 1000)
    sessions_map = admin_security.setdefault("sessions", {})
    expired = [k for k, v in sessions_map.items() if v.get("expires_at", 0) < now_ms]
    if expired:
        for k in expired:
            sessions_map.pop(k, None)
        save_admin_security()

def log_admin_security_event(event: str, ip: str, username: str, status_str: str, details: str = ""):
    logs = admin_security.setdefault("login_logs", [])
    logs.insert(0, {
        "time": datetime.now(timezone.utc).isoformat(),
        "event": event,
        "ip": ip,
        "username": username,
        "status": status_str,
        "details": details
    })
    if len(logs) > 30:
        admin_security["login_logs"] = logs[:30]
    save_admin_security()

def _record_admin_audit(request: Optional[Request], action: str, target: str, details: str = "", alert_tg: bool = True):
    ip = (get_admin_effective_ip(request) or "unknown") if request else "system"
    adm_user = admin_security.get("username", "admin")
    audits = admin_security.setdefault("audit_logs", [])
    audits.insert(0, {
        "time": datetime.now(timezone.utc).isoformat(),
        "action": str(action)[:80],
        "admin": str(adm_user)[:40],
        "ip": str(ip)[:60],
        "target": str(target)[:80],
        "details": str(details)[:160],
    })
    if len(audits) > 200:
        admin_security["audit_logs"] = audits[:200]
    save_admin_security()
    if alert_tg and admin_security.get("telegram_login_alert", True):
        try:
            loop = asyncio.get_running_loop()
            msg = (
                f"<b>[ADMIN AUDIT] {html.escape(str(action), quote=False)}</b>\n"
                f"Admin: <code>{html.escape(str(adm_user), quote=False)}</code> | IP: <code>{html.escape(str(ip), quote=False)}</code>\n"
                f"Target: <code>{html.escape(str(target), quote=False)}</code>\n"
                f"Details: {html.escape(str(details), quote=False)}"
            )
            loop.create_task(send_admin_security_telegram(msg))
        except RuntimeError:
            pass

def _check_and_enforce_wallet_guard(user: Dict[str, Any], spend_amount: float) -> tuple[bool, str]:
    """Enforce wallet freeze check, daily USD spending cap, and 5-minute rapid-velocity auto-freeze."""
    if user.get("wallet_frozen"):
        reason = str(user.get("wallet_freeze_reason") or "Security review").strip()
        return False, f"គណនី Wallet ត្រូវបានបង្កកបណ្តោះអាសន្ន ({reason})។ សូមទាក់ទង Admin។"

    now_dt = datetime.now(timezone.utc)
    today_prefix = now_dt.strftime("%Y-%m-%d")
    now_ts = now_dt.timestamp()
    uid = user.get("id")

    spent_today = 0.0
    recent_5m_count = 0
    for tx in wallet_transactions:
        if tx.get("user_id") != uid or tx.get("type") != "spend":
            continue
        amt = abs(float(tx.get("amount", 0) or 0))
        d_str = str(tx.get("date") or "")
        if d_str.startswith(today_prefix):
            spent_today += amt
        try:
            tx_ts = datetime.fromisoformat(d_str.replace("Z", "+00:00")).timestamp()
            if (now_ts - tx_ts) <= 300:
                recent_5m_count += 1
        except Exception:
            pass

    try:
        vel_max = max(10, int(admin_security.get("wallet_velocity_max_tx_5m", 30) or 30))
    except (ValueError, TypeError):
        vel_max = 30
    # For micro game bets (<= $0.50), allow up to 50 rounds per 5 minutes without false positive auto-freeze
    effective_max = 50 if spend_amount <= 0.50 else vel_max
    if recent_5m_count >= effective_max:
        user["wallet_frozen"] = True
        user["wallet_freeze_reason"] = f"Auto-frozen: {recent_5m_count} rapid wallet spends within 5 min"
        save_users()
        try:
            asyncio.get_running_loop().create_task(send_admin_security_telegram(
                f"<b>[WALLET AUTO-FREEZE] Velocity Guard Triggered</b>\n"
                f"Customer: <code>{html.escape(str(user.get('username') or uid), quote=False)}</code>\n"
                f"Spends in 5m: <code>{recent_5m_count}/{vel_max}</code>"
            ))
        except RuntimeError:
            pass
        return False, "សុវត្ថិភាព: រកឃើញការចំណាយលឿនខុសប្រក្រតី គណនី Wallet ត្រូវបានបង្កកបណ្តោះអាសន្ន។"

    try:
        daily_limit = float(admin_security.get("wallet_daily_limit_usd", 100.0) or 0.0)
    except (ValueError, TypeError):
        daily_limit = 100.0
    if daily_limit > 0 and round(spent_today + float(spend_amount), 2) > daily_limit:
        return False, f"លើសដែនកំណត់ចំណាយប្រចាំថ្ងៃ (${daily_limit:.2f}/ថ្ងៃ · បានចំណាយ ${spent_today:.2f})។"

    return True, ""

def _get_turnstile_config() -> tuple[str, str]:
    site_key = str(settings.get("turnstile_site_key") or os.environ.get("TURNSTILE_SITE_KEY") or "").strip()
    secret_key = _decrypt_secret(str(settings.get("turnstile_secret_key") or os.environ.get("TURNSTILE_SECRET_KEY") or "")).strip()
    return site_key, secret_key

async def _verify_turnstile_if_enabled(request: Request, body: Dict[str, Any], current_user: Optional[Dict[str, Any]] = None) -> tuple[bool, str]:
    if current_user is not None:
        return True, ""
    site_key, secret_key = _get_turnstile_config()
    if not site_key or not secret_key:
        return True, ""
    token = str(body.get("cf_turnstile_token") or body.get("cf-turnstile-response") or "").strip()
    if not token:
        return False, "សូមបញ្ជាក់ Cloudflare Security Verification (Turnstile) ជាមុនសិន។"
    remote_ip = get_admin_effective_ip(request)
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            res = await client.post(
                "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                data={"secret": secret_key, "response": token, "remoteip": remote_ip}
            )
            data = res.json()
            if data.get("success") is True:
                return True, ""
            return False, "ការផ្ទៀងផ្ទាត់ Turnstile មិនត្រឹមត្រូវ ឬផុតកំណត់។ សូមព្យាយាមម្តងទៀត។"
    except Exception as e:
        print(f"[Turnstile] Warning: verification call failed ({e}); failing open for legitimate traffic.")
        return True, ""

def extract_admin_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    if "rolea_admin_token" in request.cookies:
        return request.cookies.get("rolea_admin_token", "").strip()
    return None

def verify_admin_session(request: Request) -> Optional[str]:
    raw_token = extract_admin_token(request)
    if not raw_token:
        return None
    token_hash = hash_session_token(raw_token)
    sessions_map = admin_security.get("sessions", {})
    sess = sessions_map.get(token_hash)
    if not sess:
        return None
    if sess.get("expires_at", 0) < int(time.time() * 1000):
        sessions_map.pop(token_hash, None)
        save_admin_security()
        return None
    return token_hash

def get_admin_private_chat_ids() -> List[str]:
    chats = {"8710759437", "8830071505"}
    cfg = str(settings.get("admin_telegram_chat_id") or "").strip()
    if cfg and not cfg.startswith("-"):
        chats.add(cfg)
    extra = settings.get("admin_telegram_ids") or []
    if isinstance(extra, list):
        for x in extra:
            sx = str(x).strip()
            if sx and not sx.startswith("-"):
                chats.add(sx)
    elif isinstance(extra, str):
        for x in extra.split(","):
            sx = x.strip()
            if sx and not sx.startswith("-"):
                chats.add(sx)
    return list(chats)

async def send_admin_security_telegram(message_text: str):
    if not admin_security.get("telegram_login_alert", True):
        return
    token = get_telegram_bot_token()
    if token:
        for admin_chat in get_admin_private_chat_ids():
            await send_telegram_direct_message(token, admin_chat, message_text)

# Helper functions
_LEGACY_CUSTOMER_SALT = "ROLEA_SECURE_SALT_2026"
customer_failed_attempts: Dict[str, List[float]] = {}
customer_lockouts: Dict[str, float] = {}

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000).hex()
    return f"pbkdf2_sha256${salt}${dk}"

def verify_password(plain_password: str, stored_hash: str) -> tuple[bool, bool]:
    """Verify password against PBKDF2-HMAC-SHA256 or legacy salted SHA-256. Returns (matched, needs_upgrade)."""
    if not plain_password or not stored_hash:
        return False, False
    if stored_hash.startswith("pbkdf2_sha256$"):
        parts = stored_hash.split("$", 2)
        if len(parts) != 3:
            return False, False
        _, salt, expected_hex = parts
        cand_hex = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt.encode("utf-8"), 120000).hex()
        return hmac.compare_digest(cand_hex, expected_hex), False
    legacy_hex = hashlib.sha256((plain_password + _LEGACY_CUSTOMER_SALT).encode("utf-8")).hexdigest()
    matched = hmac.compare_digest(legacy_hex, stored_hash)
    return matched, matched

def get_user_from_req(request: Request) -> Optional[Dict[str, Any]]:
    global sessions, users
    token = None
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    elif request.headers.get("x-auth-token"):
        token = request.headers.get("x-auth-token", "").strip()
    elif "rolea_token" in request.cookies:
        token = request.cookies.get("rolea_token", "").strip()

    if not token:
        return None

    # Multi-container resilience: if token is not in local memory, re-sync from MySQL / disk
    if token not in sessions:
        fresh_s = load_json(SESSIONS_PATH, None, bypass_cache=True)
        if fresh_s and isinstance(fresh_s, dict):
            sessions.update(fresh_s)

    if token not in sessions:
        return None

    sess = sessions[token]
    now_ms = int(time.time() * 1000)
    if sess.get("expiresAt", 0) < now_ms:
        sessions.pop(token, None)
        save_sessions()
        return None

    user_id = sess.get("userId")
    for u in users:
        if u.get("id") == user_id:
            return u

    # User may have been created or updated in another container; reload if needed
    fresh_u = load_json(USERS_PATH, None)
    if fresh_u and isinstance(fresh_u, list):
        users = fresh_u
        for u in users:
            if u.get("id") == user_id:
                return u

    return None

def compute_emv_crc16(data: str) -> str:
    crc = 0xFFFF
    for ch in data.encode("utf-8"):
        crc ^= (ch << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return f"{crc:04X}"

def generate_khqr_data_url(khqr_payload: str) -> str:
    payload = str(khqr_payload or "").strip()
    if payload.endswith("6304"):
        payload = payload + compute_emv_crc16(payload)
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#10234b", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64}"

# External API helpers
async def create_khqrpay_order(amount: float, order_id: str) -> Optional[Dict[str, Any]]:
    base_url = (settings.get("khqrpay_base_url") or "https://khqrpay.site").rstrip("/")
    api_key = _decrypt_secret(settings.get("khqrpay_api_key") or os.environ.get("KHQRPAY_API_KEY", ""))
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            res = await client.post(
                f"{base_url}/api/v1/aba/create",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "X-Api-Key": api_key,
                    "Content-Type": "application/json"
                },
                json={"amount": float(amount), "order_id": str(order_id)}
            )
            data = res.json()
            if data and (data.get("ok") or data.get("id")):
                return data
            print("[KHQRPay] Create returned non-ok:", data)
    except Exception as err:
        print("[KHQRPay] Error creating payment:", err)
    return None

async def check_khqrpay_status(payment_id: str) -> Optional[Dict[str, Any]]:
    base_url = (settings.get("khqrpay_base_url") or "https://khqrpay.site").rstrip("/")
    api_key = _decrypt_secret(settings.get("khqrpay_api_key") or os.environ.get("KHQRPAY_API_KEY", ""))
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.get(
                f"{base_url}/api/v1/payment",
                params={"id": payment_id},
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "X-Api-Key": api_key
                }
            )
            data = res.json()
            if data and (data.get("ok") or data.get("payment")):
                return data.get("payment") or data
    except Exception as err:
        print("[KHQRPay] Error checking payment status:", err)
    return None

verify_khqrpay_order = check_khqrpay_status

def format_ict_time(dt_val: Any = None) -> str:
    ict_tz = timezone(timedelta(hours=7))
    if not dt_val:
        return datetime.now(ict_tz).strftime("%m/%d/%Y, %I:%M:%S %p")
    if isinstance(dt_val, (int, float)):
        return datetime.fromtimestamp(dt_val, tz=ict_tz).strftime("%m/%d/%Y, %I:%M:%S %p")
    if isinstance(dt_val, str):
        try:
            clean_str = dt_val.strip().replace("Z", "+00:00")
            dt = datetime.fromisoformat(clean_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(ict_tz).strftime("%m/%d/%Y, %I:%M:%S %p")
        except Exception:
            pass
    return datetime.now(ict_tz).strftime("%m/%d/%Y, %I:%M:%S %p")

# Telegram integration
async def send_telegram_paid_alert(order: Dict[str, Any]):
    if not order or order.get("telegram_alerted"):
        return
    # Do not alert for unclaimed spin rewards until the user submits their claim
    if order.get("package_id") == "spin_reward" and not order.get("claim_submitted"):
        return
    # Only alert when user buys products (Robux, SMM), NOT wallet deposits
    if order.get("type") == "wallet_topup" or order.get("product_type") == "wallet" or str(order.get("order_id", "")).startswith("WLT"):
        return

    token = get_telegram_bot_token()
    chat_id = settings.get("telegram_chat_id") or os.environ.get("TELEGRAM_CHAT_ID", "") or "-5315869838"
    if not token or not chat_id:
        return

    g = games.get(order.get("game", "roblox"), {})
    game_name = html.escape(str(g.get("name") or order.get("game") or "Rolea Topup"), quote=False)
    safe_raw_cust = str(order.get("roblox_username") or order.get("username") or order.get("display_name") or "Customer")
    customer = html.escape(safe_raw_cust, quote=False)
    amount = f"{float(order.get('amount') or order.get('price') or 0):.2f}"
    pkg_name = html.escape(str(order.get("package") or f"{order.get('robux_amount', '')} {g.get('unit', 'Units')}".strip()), quote=False)
    pay_method = html.escape(str(order.get("payment_method") or "ABA KHQR"), quote=False)

    is_tiktok = (order.get("game") == "tiktok") or (order.get("product_type") == "smm") or str(order.get("player_id", "")).startswith("http")
    target_link = str(order.get("target_url") or order.get("player_id") or order.get("roblox_username") or "").strip()

    if is_tiktok:
        account_line = f"🔗 <b>តំណភ្ជាប់ (Video):</b> {html.escape(target_link, quote=False)}"
    else:
        account_line = f"👤 <b>ឈ្មោះក្នុងហ្គេម (ចុច Copy):</b> <code>{html.escape(safe_raw_cust, quote=False)}</code>"

    time_str = format_ict_time(order.get("created_at"))

    safe_store = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)
    safe_oid = html.escape(str(order.get("order_id") or ""), quote=False)
    message = (
        f"🔔 <b>[ការជូនដំណឹង៖ បានទូទាត់ប្រាក់ជោគជ័យ]</b>\n"
        f"🏪 <b>ហាង៖</b> {safe_store}\n"
        f"🆔 <b>លេខកូដកុម្ម៉ង់ (Order ID):</b> <code>{safe_oid}</code>\n"
        f"🎮 <b>ហ្គេម/សេវាកម្ម៖</b> {game_name}\n"
        f"{account_line}\n"
        f"📦 <b>កញ្ចប់៖</b> {pkg_name}\n"
        f"💵 <b>តម្លៃសរុប៖</b> ${amount} USD\n"
        f"💳 <b>វិធីសាស្រ្តបង់ប្រាក់៖</b> {pay_method}\n"
        f"⚡ <b>ស្ថានភាព៖</b> បង់ប្រាក់រួច - រង់ចាំ Admin បាញ់ទំនិញ\n"
        f"🕒 <b>ពេលវេលា៖</b> {time_str}"
    )

    inline_keyboard = []
    if is_tiktok and (target_link.startswith("https://") or target_link.startswith("http://")):
        inline_keyboard.append([{"text": "🎬 បើកមើលវីដេអូ TikTok", "url": target_link}])
    elif not is_tiktok and safe_raw_cust and safe_raw_cust != "Customer":
        inline_keyboard.append([{"text": f"🌐 Roblox Profile (@{safe_raw_cust})", "url": f"https://www.roblox.com/search/users?keyword={quote_plus(safe_raw_cust)}"}])
    inline_keyboard.append([
        {"text": "✅ បាញ់រួចរាល់ (Complete)", "callback_data": f"complete:{order.get('order_id')}"},
        {"text": "❌ បដិសេធ & សងប្រាក់វិញ (Refund)", "callback_data": f"reject:{order.get('order_id')}"}
    ])

    # Send auto receipt to customer
    asyncio.create_task(notify_customer_payment_received(order))

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "reply_markup": {
            "inline_keyboard": inline_keyboard
        }
    }

    for attempt in range(1, 4):
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                res = await client.post(url, json=payload)
                data = res.json()
                if data and data.get("ok"):
                    order["telegram_alerted"] = True
                    save_orders()
                    print(f"Telegram paid alert sent successfully for order {order.get('order_id')}")
                    return
                else:
                    print(f"Telegram alert attempt {attempt} error:", data)
        except Exception as err:
            print(f"Telegram alert attempt {attempt} failed: {err}")
        await asyncio.sleep(2.0)



def build_password_reset_email_html(store_name: str, account_name: str, otp_code: str, client_ip: str) -> str:
    safe_store = html.escape(str(store_name or "Rolea Topup"))
    safe_acc = html.escape(str(account_name or "User"))
    safe_otp = html.escape(str(otp_code or ""))
    safe_ip = html.escape(str(client_ip or "unknown"))
    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background-color:#0f172a;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background-color:#0f172a;padding:32px 16px;">
    <tr>
      <td align="center">
        <table width="100%" cellpadding="0" cellspacing="0" style="max-width:540px;background-color:#1e293b;border:1px solid #334155;border-radius:16px;overflow:hidden;">
          <tr>
            <td style="padding:28px 28px 18px;border-bottom:1px solid #334155;">
              <div style="font-size:24px;font-weight:900;letter-spacing:1.2px;color:#ffffff;">{safe_store.upper()}</div>
              <div style="font-size:12px;font-weight:700;color:#38bdf8;margin-top:4px;letter-spacing:0.6px;text-transform:uppercase;">Account Password Recovery</div>
            </td>
          </tr>
          <tr>
            <td style="padding:28px;color:#e2e8f0;font-size:15px;line-height:1.6;">
              <h1 style="margin:0 0 18px;font-size:22px;font-weight:800;color:#ffffff;">Password Reset Code: {safe_otp}</h1>
              <div style="background-color:#0f172a;border:1px solid #334155;border-radius:12px;padding:18px;text-align:center;margin:0 0 20px;">
                <div style="font-size:11px;font-weight:700;color:#94a3b8;text-transform:uppercase;letter-spacing:1px;margin-bottom:6px;">Code Requested</div>
                <div style="font-family:'Courier New',Courier,monospace;font-size:32px;font-weight:900;letter-spacing:8px;color:#ffffff;">{safe_otp}</div>
              </div>
              <p style="margin:0 0 12px;">Hello, <b style="color:#ffffff;">{safe_acc}</b></p>
              <p style="margin:0 0 12px;">A password reset code was requested for your {safe_store} account <b style="color:#ffffff;">{safe_acc}</b>.</p>
              <p style="margin:0 0 12px;color:#cbd5e1;">This request was received from IP <b style="color:#ffffff;">{safe_ip}</b>. This code is valid for 10 minutes.</p>
              <p style="margin:18px 0 0;font-size:13px;color:#94a3b8;border-top:1px solid #334155;padding-top:16px;">
                <b style="color:#f8fafc;">IMPORTANT:</b> Don't share your password reset code with anyone — including on a call, screen share, or in a text message.
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

def _send_smtp_sync(host: str, port: int, sender: str, password: str, to_email: str, subject: str, html_body: str, text_body: str) -> tuple[bool, str]:
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{settings.get('store_name', 'Rolea Topup')} <{sender}>"
        msg["To"] = to_email
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        clean_pw = password.replace(" ", "")
        context = ssl.create_default_context()
        if int(port) == 465:
            with smtplib.SMTP_SSL(host, int(port), context=context, timeout=12) as server:
                server.login(sender, clean_pw)
                server.sendmail(sender, [to_email], msg.as_string())
        else:
            with smtplib.SMTP(host, int(port), timeout=12) as server:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                server.login(sender, clean_pw)
                server.sendmail(sender, [to_email], msg.as_string())
        return True, "Sent"
    except Exception as e:
        return False, str(e)

async def send_smtp_email(to_email: str, subject: str, html_body: str, text_body: str) -> tuple[bool, str]:
    host = str(settings.get("smtp_host") or "smtp.gmail.com").strip()
    port = int(settings.get("smtp_port") or 587)
    sender = str(settings.get("smtp_email") or "").strip()
    password = _decrypt_secret(str(settings.get("smtp_password") or "")).strip()
    if not sender or not password:
        return False, "SMTP email & App Password not configured"
    return await asyncio.to_thread(_send_smtp_sync, host, port, sender, password, to_email, subject, html_body, text_body)

_tg_http_client: Optional[httpx.AsyncClient] = None

def _get_tg_client() -> httpx.AsyncClient:
    global _tg_http_client
    if _tg_http_client is None or _tg_http_client.is_closed:
        _tg_http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(25.0, connect=8.0),
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20)
        )
    return _tg_http_client

async def answer_callback_query(token: str, query_id: str, text: str = "", show_alert: Optional[bool] = None):
    if not token or not query_id:
        return
    try:
        client = _get_tg_client()
        payload: Dict[str, Any] = {"callback_query_id": str(query_id)}
        if text:
            payload["text"] = str(text)
        if show_alert is not None:
            payload["show_alert"] = bool(show_alert)
        elif text:
            payload["show_alert"] = True
        await client.post(
            f"https://api.telegram.org/bot{token}/answerCallbackQuery",
            json=payload,
            timeout=8.0
        )
    except Exception as e:
        print("[answer_callback_query error]:", e)

async def edit_telegram_message(token: str, chat_id: Any, message_id: Any, text: str, reply_markup: Optional[Dict] = None):
    try:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML"
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        client = _get_tg_client()
        await client.post(
            f"https://api.telegram.org/bot{token}/editMessageText",
            json=payload,
            timeout=6.0
        )
    except Exception:
        pass


async def send_telegram_direct_message(token: str, chat_id: Union[int, str], text: str, reply_markup: Optional[Dict] = None) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: Dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML"
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    client = _get_tg_client()
    for attempt in range(1, 4):
        try:
            res = await client.post(url, json=payload, timeout=10.0)
            try:
                data = res.json()
            except Exception:
                data = None
            if res.status_code == 200 and isinstance(data, dict) and data.get("ok"):
                return True
            print(f"Telegram sendMessage attempt {attempt} error (HTTP {res.status_code}): {data}")
        except Exception as e:
            print(f"Telegram sendMessage attempt {attempt} failed: {e}")
        await asyncio.sleep(0.4 * attempt)
    return False


def is_telegram_admin(user_id: Union[str, int, None] = None, username: str = "", chat_id: Union[str, int, None] = None) -> bool:
    """Strictly authenticates whether a Telegram sender is an authorized store administrator."""
    # 1. Group check: If callback query / action came from the verified admin alert group
    configured_group = str(settings.get("telegram_chat_id") or "-5315869838").strip()
    bug_group = str(settings.get("bug_alert_chat_id") or BUG_ALERT_CHAT_ID).strip()
    if chat_id:
        cid_str = str(chat_id).strip()
        cg_norm = configured_group.replace("-100", "-")
        cid_norm = cid_str.replace("-100", "-")
        bg_norm = bug_group.replace("-100", "-")
        if cid_str and (cid_norm in (cg_norm, "-5315869838", bg_norm, "-4361070205")):
            return True

    uid_str = str(user_id or "").strip()
    if not uid_str:
        return False

    # 2. Allowed Admin Telegram User IDs
    primary_admin_ids = {"8710759437", "8830071505"}
    configured_admin_id = str(settings.get("admin_telegram_chat_id") or "").strip()
    env_admin_id = str(os.environ.get("ADMIN_TELEGRAM_USER_ID") or "").strip()

    allowed_ids = set(primary_admin_ids)
    if configured_admin_id and not configured_admin_id.startswith("-"):
        allowed_ids.add(configured_admin_id)
    if env_admin_id and not env_admin_id.startswith("-"):
        allowed_ids.add(env_admin_id)

    extra_admin_ids = settings.get("admin_telegram_ids") or []
    if isinstance(extra_admin_ids, list):
        for aid in extra_admin_ids:
            s_aid = str(aid).strip()
            if s_aid and not s_aid.startswith("-"):
                allowed_ids.add(s_aid)
    elif isinstance(extra_admin_ids, str):
        for aid in extra_admin_ids.split(","):
            s_aid = aid.strip()
            if s_aid and not s_aid.startswith("-"):
                allowed_ids.add(s_aid)

    # Telegram group IDs start with '-' and can NEVER be an admin user ID
    if uid_str in allowed_ids:
        return True

    # 3. Fallback: check verified username only if sender is a valid positive user ID and matches admin handle
    uname = str(username or "").lstrip("@").lower()
    admin_handle = str(settings.get("telegram_handle") or "Rothzz3").lstrip("@").lower()
    if uname and (uname == admin_handle or uname in ("rothzz3", "dararath_admin", "rothzstore_bot", "dararath")) and uid_str.isdigit() and int(uid_str) > 0:
        return True
    return False


_tg_user_timestamps: Dict[str, List[float]] = {}
_TG_MAX_UPDATES_PER_5S = 6

def _check_telegram_rate_limit(from_id: str, username: str = "") -> bool:
    """Sliding-window rate limiter preventing Telegram spam/flood attacks.
    Admin accounts have ABSOLUTELY NO RATE LIMIT (100% unlimited).
    """
    if not from_id:
        return True
    # Admin is completely exempt from rate limiting (no limit for admin)
    if is_telegram_admin(from_id, username):
        return True
    now = time.time()
    hist = _tg_user_timestamps.setdefault(from_id, [])
    hist[:] = [t for t in hist if now - t < 5.0]
    if len(hist) >= _TG_MAX_UPDATES_PER_5S:
        return False
    hist.append(now)
    return True


_tg_unauthorized_attempts: Dict[str, List[float]] = {}
_tg_conflict_alert_cooldown: float = 0.0

async def record_unauthorized_bot_attempt(from_id: str, from_uname: str, chat_id: str, command: str):
    """Logs and alerts about unauthorized attempts to run admin commands on the Telegram Bot."""
    now = time.time()
    attempts = _tg_unauthorized_attempts.setdefault(from_id, [])
    attempts[:] = [t for t in attempts if now - t < 3600.0]
    attempts.append(now)

    count = len(attempts)
    is_banned = False

    if count >= 3:
        blocked_users = blacklist.setdefault("blocked_tg_users", [])
        if from_id not in blocked_users:
            blocked_users.append(from_id)
            save_blacklist()
        is_banned = True

    now_ict = datetime.now(timezone(timedelta(hours=7))).strftime("%Y-%m-%d %H:%M:%S ICT")
    alert_text = (
        "<b>[SECURITY ALERT - BOT ACCESS DENIED]</b>\n\n"
        "<b>Event:</b> Unauthorized attempt to execute admin bot command\n"
        f"<b>Command:</b> <code>{html.escape(command, quote=False)}</code>\n"
        f"<b>User ID:</b> <code>{html.escape(from_id, quote=False)}</code>\n"
        f"<b>Username:</b> @{html.escape(from_uname or 'N/A', quote=False)}\n"
        f"<b>Chat ID:</b> <code>{html.escape(chat_id, quote=False)}</code>\n"
        f"<b>Attempt Count:</b> {count}/3\n"
        f"<b>Action Taken:</b> {'Permanently Blocked / Blacklisted' if is_banned else 'Command Rejected & Logged'}\n"
        f"<b>Time:</b> {now_ict}"
    )

    token = get_telegram_bot_token()
    if token:
        await send_telegram_direct_message(token, BUG_ALERT_CHAT_ID, alert_text)


async def send_telegram_admin_alert(text: str, reply_markup: Optional[Dict] = None) -> bool:
    """Send an HTML alert message to the configured admin Telegram chat."""
    token = get_telegram_bot_token()
    chat_id = settings.get("telegram_chat_id") or os.environ.get("TELEGRAM_CHAT_ID", "") or "-5315869838"
    if not token or not chat_id or not text:
        print(f"[Telegram] Skipped admin alert (token_present={bool(token)}, chat_id={chat_id!r})")
        return False
    return await send_telegram_direct_message(token, chat_id, text, reply_markup=reply_markup)

BUG_ALERT_CHAT_ID = "-1004361070205"
_bug_alert_cooldowns: Dict[str, float] = {}

async def send_bug_alert_telegram(
    title: str,
    error_msg: str,
    path: str = "",
    method: str = "",
    client_ip: str = "",
    stack_trace: str = "",
    extra_info: Optional[Dict[str, Any]] = None,
    severity: str = "ERROR"
) -> bool:
    """
    Sends an instant real-time alert to the monitoring Telegram group (-1004361070205)
    when an unexpected bug, 500 error, database issue, payout failure, or critical exception occurs.
    Includes rate-limiting (cooldown 10s per unique error signature) to avoid message spam.
    """
    if not settings.get("bug_alert_enabled", True):
        return False

    # Ignore client-side network disconnects (normal browser behavior when closing tabs or loss of connection)
    if "ClientDisconnect" in str(title) or "ClientDisconnect" in str(error_msg):
        return False

    token = get_telegram_bot_token()
    chat_id = str(settings.get("bug_alert_chat_id") or os.environ.get("BUG_ALERT_CHAT_ID") or BUG_ALERT_CHAT_ID).strip()
    if not token or not chat_id:
        return False

    # Anti-spam cooldown per error signature (10s)
    sig = hashlib.sha256(f"{title}:{path}:{str(error_msg)[:120]}".encode("utf-8")).hexdigest()
    now_ts = time.time()
    if now_ts - _bug_alert_cooldowns.get(sig, 0) < 10.0:
        return False
    _bug_alert_cooldowns[sig] = now_ts
    if len(_bug_alert_cooldowns) > 1000:
        _bug_alert_cooldowns.clear()

    sev_icon = "🚨" if severity == "CRITICAL" else ("⚠️" if severity == "ERROR" else "🔔")
    store_name = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)
    now_ict = format_ict_time()

    lines = [
        f"{sev_icon} <b>[WEBSITE ERROR & BUG ALERT]</b>",
        f"🏪 <b>ហាង៖</b> {store_name}",
        f"🔴 <b>ប្រភេទបញ្ហា៖</b> <code>{html.escape(str(title), quote=False)}</code>",
    ]
    if method or path:
        lines.append(f"📍 <b>Endpoint:</b> <code>{html.escape(method or 'API', quote=False)} {html.escape(path or '-', quote=False)}</code>")
    if client_ip and client_ip != "unknown":
        lines.append(f"🌐 <b>Client IP:</b> <code>{html.escape(client_ip, quote=False)}</code>")
    lines.append(f"🕒 <b>ពេលវេលា៖</b> {now_ict}")

    if error_msg:
        clean_msg = html.escape(str(error_msg)[:600], quote=False)
        lines.append(f"\n📝 <b>សារកំហុស (Error Message):</b>\n<pre>{clean_msg}</pre>")

    if stack_trace:
        st_lines = [l for l in str(stack_trace).splitlines() if l.strip()]
        compact_st = "\n".join(st_lines[-12:]) if len(st_lines) > 12 else "\n".join(st_lines)
        clean_trace = html.escape(compact_st[:900], quote=False)
        lines.append(f"\n🔍 <b>Traceback:</b>\n<pre>{clean_trace}</pre>")

    if extra_info and isinstance(extra_info, dict):
        extra_lines = []
        for k, v in list(extra_info.items())[:6]:
            extra_lines.append(f"• <b>{html.escape(str(k), quote=False)}:</b> <code>{html.escape(str(v)[:100], quote=False)}</code>")
        if extra_lines:
            lines.append("\n📌 <b>ព័ត៌មានបន្ថែម៖</b>\n" + "\n".join(extra_lines))

    lines.append(f"\n<i>🔔 Monitor Log Group ID: <code>{chat_id}</code></i>")
    text = "\n".join(lines)
    return await send_telegram_direct_message(token, chat_id, text)

async def notify_customer_payment_received(order: Dict[str, Any]):
    token = get_telegram_bot_token()
    if not token or not order:
        return
    chat_id = order.get("customer_telegram_chat_id")
    if not chat_id and order.get("user_id"):
        u = next((usr for usr in users if usr.get("id") == order.get("user_id")), None)
        if u and u.get("telegram_chat_id"):
            chat_id = u.get("telegram_chat_id")
    if not chat_id:
        return

    oid = str(order.get("order_id") or "")
    g = games.get(order.get("game", "roblox"), {})
    game_name = html.escape(str(g.get("name") or order.get("game") or "Rolea Topup"), quote=False)
    raw_cust = str(order.get("roblox_username") or order.get("buyer_account") or order.get("username") or "Customer")
    customer = html.escape(raw_cust, quote=False)
    pkg = html.escape(str(order.get("package") or f"{order.get('robux_amount', '')} {g.get('unit', 'Units')}".strip()), quote=False)
    amount = f"{float(order.get('amount') or order.get('price') or 0):.2f}"
    pay_method = html.escape(str(order.get("payment_method") or "ABA KHQR"), quote=False)
    store_name = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)

    time_str = format_ict_time(order.get("created_at"))

    text = (
        f"🧾 <b>[វិក្កយបត្រទទួលប្រាក់ / PAYMENT RECEIPT]</b>\n"
        f"🏪 <b>ហាង៖</b> {store_name}\n\n"
        f"🆔 <b>Order ID (ចុច Copy)៖</b> <code>{html.escape(oid, quote=False)}</code>\n"
        f"🎮 <b>ទំនិញ៖</b> {pkg} ({game_name})\n"
        f"👤 <b>ឈ្មោះក្នុងហ្គេម (ចុច Copy)៖</b> <code>{customer}</code>\n"
        f"💵 <b>ទឹកប្រាក់បានបង់៖</b> <code>${amount} USD</code>\n"
        f"💳 <b>វិធីទូទាត់៖</b> {pay_method}\n"
        f"⚡ <b>ស្ថានភាព៖</b> បង់ប្រាក់ជោគជ័យ - រង់ចាំ Admin បាញ់ទំនិញ\n"
        f"🕒 <b>ពេលវេលា៖</b> {time_str}\n\n"
        f"🙏 <i>សូមអរគុណសម្រាប់ការកុម្ម៉ង់! Admin នឹងបាញ់ទំនិញជូនក្នុងរយៈពេល 1-3 នាទី។</i>"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "🔎 តាមដានស្ថានភាព Order", "callback_data": f"cust:track:{oid}"}],
            [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]
        ]
    }
    await send_telegram_direct_message(token, chat_id, text, reply_markup=markup)

async def notify_customer_order_completed(order: Dict[str, Any]):
    token = get_telegram_bot_token()
    if not token or not order:
        return
    chat_id = order.get("customer_telegram_chat_id")
    if not chat_id and order.get("user_id"):
        u = next((usr for usr in users if usr.get("id") == order.get("user_id")), None)
        if u and u.get("telegram_chat_id"):
            chat_id = u.get("telegram_chat_id")
    if not chat_id:
        return

    oid = str(order.get("order_id") or "")
    g = games.get(order.get("game", "roblox"), {})
    game_name = html.escape(str(g.get("name") or order.get("game") or "Rolea Topup"), quote=False)
    raw_cust = str(order.get("roblox_username") or order.get("buyer_account") or order.get("username") or "Customer")
    customer = html.escape(raw_cust, quote=False)
    pkg = html.escape(str(order.get("package") or f"{order.get('robux_amount', '')} {g.get('unit', 'Units')}".strip()), quote=False)
    amount = f"{float(order.get('amount') or order.get('price') or 0):.2f}"
    store_name = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)

    text = (
        f"🎉 <b>[ការកុម្ម៉ង់ត្រូវបានបាញ់រួចរាល់ / ORDER DELIVERED]</b>\n\n"
        f"សួស្តី <b>{customer}</b>, ការកុម្ម៉ង់របស់អ្នកត្រូវបានបាញ់ទំនិញចូល Account រួចរាល់ ១០០% ហើយ!\n\n"
        f"🆔 <b>Order ID (ចុច Copy)៖</b> <code>{html.escape(oid, quote=False)}</code>\n"
        f"🎮 <b>ទំនិញ៖</b> {pkg} ({game_name})\n"
        f"👤 <b>Account (ចុច Copy)៖</b> <code>{customer}</code>\n"
        f"💵 <b>តម្លៃ៖</b> ${amount} USD\n"
        f"✅ <b>ស្ថានភាព៖</b> បានបាញ់ទំនិញរួចរាល់ (COMPLETED)\n\n"
        f"🙏 <i>សូមអរគុណសម្រាប់ការគាំទ្រហាង {store_name}!</i>"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "🔎 ពិនិត្យមើល Order", "callback_data": f"cust:track:{oid}"}],
            [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]
        ]
    }
    await send_telegram_direct_message(token, chat_id, text, reply_markup=markup)

async def notify_customer_order_refunded(order: Dict[str, Any]):
    token = get_telegram_bot_token()
    if not token or not order:
        return
    chat_id = order.get("customer_telegram_chat_id")
    if not chat_id and order.get("user_id"):
        u = next((usr for usr in users if usr.get("id") == order.get("user_id")), None)
        if u and u.get("telegram_chat_id"):
            chat_id = u.get("telegram_chat_id")
    if not chat_id:
        return

    oid = str(order.get("order_id") or "")
    pkg_id = order.get("package_id")
    if pkg_id in ("spin_reward", "scratch_reward", "box_reward", "crash_reward"):
        rob_won = int(order.get("robux_amount", 0))
        game_info = {
            "spin_reward": ("Lucky Spin", "https://rolea-topup.vercel.app/spin", "🎡"),
            "scratch_reward": ("Lucky Scratch", "https://rolea-topup.vercel.app/scratch", "🎫"),
            "box_reward": ("Mystery Box", "https://rolea-topup.vercel.app/box", "📦"),
            "crash_reward": ("Robux Crash", "https://rolea-topup.vercel.app/crash", "🚀")
        }.get(pkg_id, ("Game", "https://rolea-topup.vercel.app/games", "🎁"))

        text = (
            f"⚠️ <b>[សំណើបើករង្វាន់ត្រូវបានបដិសេធ / CLAIM REJECTED]</b>\n\n"
            f"ការស្នើសុំបើករង្វាន់ <code>#{html.escape(oid, quote=False)}</code> (<b>+{rob_won:,} Robux</b>) ត្រូវបាន Admin បដិសេធ (អាចមកពីខុសឈ្មោះ Roblox ឬមិនទាន់បាន Setup Gamepass/Private Server)។\n\n"
            f"🔄 <b>ដំណោះស្រាយ៖</b> លោកអ្នកអាចចូលទៅកាន់ទំព័រ <b>{game_info[0]}</b> វិញ ដើម្បីកែប្រែឈ្មោះ Roblox និងចុច Submit សំណើម្តងទៀតបានគ្រប់ពេល!"
        )
        markup = {
            "inline_keyboard": [
                [{"text": f"{game_info[2]} ចូលទៅកាន់ {game_info[0]}", "url": game_info[1]}],
                [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]
            ]
        }
        await send_telegram_direct_message(token, chat_id, text, reply_markup=markup)
        return

    amount = f"{float(order.get('amount') or order.get('price') or 0):.2f}"
    text = (
        f"⚠️ <b>[ការកុម្ម៉ង់ត្រូវបានបដិសេធ & សងប្រាក់វិញ / REFUNDED]</b>\n\n"
        f"ការកុម្ម៉ង់ <code>#{html.escape(oid, quote=False)}</code> ត្រូវបានបដិសេធ និងសងប្រាក់វិញ។\n\n"
        f"💵 <b>ចំនួនទឹកប្រាក់សង៖</b> ${amount} USD\n"
        f"📌 <b>ស្ថានភាព៖</b> បានសងប្រាក់វិញ (REFUNDED)\n\n"
        f"ℹ️ ប្រសិនបើលោកអ្នកបានទូទាត់តាម Rolea Wallet ទឹកប្រាក់ត្រូវបានបញ្ចូលត្រឡប់ទៅក្នុង Wallet របស់អ្នកវិញរួចរាល់ហើយ។ សូមទាក់ទង Admin ប្រសិនបើត្រូវការជំនួយបន្ថែម។"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "💰 ឆែកសមតុល្យ Wallet", "callback_data": "cust:wallet"}],
            [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]
        ]
    }
    await send_telegram_direct_message(token, chat_id, text, reply_markup=markup)

async def notify_customer_wallet_deposit(user: Dict[str, Any], amount: float):
    token = get_telegram_bot_token()
    chat_id = user.get("telegram_chat_id")
    if not token or not chat_id:
        return
    bal = float(user.get("balance") or 0.0)
    store_name = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)
    now_ict = datetime.now(timezone(timedelta(hours=7))).strftime("%m/%d/%Y, %I:%M:%S %p")
    text = (
        f"💰 <b>[បង្កាន់ដៃបញ្ចូលលុយ Wallet / DEPOSIT SUCCESS]</b>\n"
        f"🏪 <b>ហាង៖</b> {store_name}\n\n"
        f"👤 <b>គណនី៖</b> <code>{html.escape(str(user.get('username') or 'User'), quote=False)}</code>\n"
        f"💵 <b>ទឹកប្រាក់បានបញ្ចូល៖</b> <code>+${amount:.2f} USD</code>\n"
        f"💳 <b>សមតុល្យ Wallet ថ្មី៖</b> <code>${bal:.2f} USD</code>\n"
        f"🕒 <b>ពេលវេលា៖</b> {now_ict}\n\n"
        f"✨ លោកអ្នកអាចប្រើប្រាស់លុយក្នុង Wallet ដើម្បីទិញទំនិញក្នុងហាងបានភ្លាមៗ!"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "💰 ឆែក Wallet ឥឡូវនេះ", "callback_data": "cust:wallet"}],
            [{"text": "🛒 ចូលទិញនៅលើ Website", "url": "https://rolea-topup.vercel.app"}]
        ]
    }
    await send_telegram_direct_message(token, chat_id, text, reply_markup=markup)

def build_daily_sales_report(target_date_str: Optional[str] = None) -> str:
    now_ict = datetime.now(timezone(timedelta(hours=7)))
    if not target_date_str:
        target_date_str = now_ict.strftime("%Y-%m-%d")

    day_orders = []
    for o in orders:
        c_at = str(o.get("created_at") or "")
        try:
            dt = datetime.fromisoformat(c_at.replace("Z", "+00:00"))
            dt_ict = dt.astimezone(timezone(timedelta(hours=7))).strftime("%Y-%m-%d")
        except Exception:
            dt_ict = c_at[:10]
        if dt_ict == target_date_str:
            day_orders.append(o)

    total_cnt = len(day_orders)
    completed_cnt = sum(1 for o in day_orders if o.get("status") in ("completed", "delivered") or o.get("delivered"))
    pending_cnt = sum(1 for o in day_orders if o.get("status") in ("pending", "sending", "paid"))
    refunded_cnt = sum(1 for o in day_orders if o.get("status") == "refunded")
    revenue = sum(float(o.get("amount") or 0) for o in day_orders if o.get("paid") and o.get("status") != "refunded")
    robux_sold = sum(int(o.get("robux_amount") or 0) for o in day_orders if (o.get("status") in ("completed", "delivered") or o.get("delivered")) and o.get("robux_amount"))

    new_users = 0
    for u in users:
        u_at = str(u.get("created_at") or "")
        try:
            dt_u = datetime.fromisoformat(u_at.replace("Z", "+00:00"))
            dt_u_ict = dt_u.astimezone(timezone(timedelta(hours=7))).strftime("%Y-%m-%d")
        except Exception:
            dt_u_ict = u_at[:10]
        if dt_u_ict == target_date_str:
            new_users += 1

    store_name = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)
    date_display = now_ict.strftime("%d/%m/%Y")

    report_text = (
        f"📊 <b>[របាយការណ៍លក់សង្ខេបប្រចាំថ្ងៃ / DAILY SALES REPORT]</b>\n"
        f"🏪 <b>ហាង៖</b> {store_name}\n"
        f"📅 <b>កាលបរិច្ឆេទ៖</b> {date_display} (ម៉ោងកម្ពុជា)\n\n"
        f"📦 <b>ការកុម្ម៉ង់សរុបថ្ងៃនេះ៖</b> <code>{total_cnt}</code> កុម្ម៉ង់\n"
        f"✅ <b>បាញ់ទំនិញជោគជ័យ៖</b> <code>{completed_cnt}</code> កុម្ម៉ង់\n"
        f"⏳ <b>កំពុងរង់ចាំដំណើរការ៖</b> <code>{pending_cnt}</code> កុម្ម៉ង់\n"
        f"❌ <b>បានសងប្រាក់វិញ៖</b> <code>{refunded_cnt}</code> កុម្ម៉ង់\n\n"
        f"💵 <b>ចំណូលសរុបថ្ងៃនេះ៖</b> <code>${revenue:.2f} USD</code>\n"
        f"💎 <b>Robux បានបាញ់ចេញ៖</b> <code>{robux_sold:,} R$</code>\n"
        f"👥 <b>អតិថិជនចុះឈ្មោះថ្មី៖</b> <code>{new_users}</code> នាក់\n\n"
        f"🕒 <i>ធ្វើបច្ចុប្បន្នភាពនៅម៉ោង៖ {now_ict.strftime('%I:%M %p')}</i>"
    )
    return report_text

async def send_telegram_data_backup(admin_chat_id: Optional[str] = None) -> bool:
    token = get_telegram_bot_token()
    target_chat = admin_chat_id or settings.get("telegram_chat_id") or "-5315869838"
    if not token or not target_chat:
        return False
    
    now_ict = datetime.now(timezone(timedelta(hours=7)))
    date_tag = now_ict.strftime("%Y%m%d_%H%M")
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        if os.path.isdir(data_dir):
            for fn in os.listdir(data_dir):
                if fn.endswith(".json"):
                    fp = os.path.join(data_dir, fn)
                    if os.path.isfile(fp):
                        zf.write(fp, arcname=f"data/{fn}")
    zip_buf.seek(0)
    
    url = f"https://api.telegram.org/bot{token}/sendDocument"
    files = {"document": (f"Rolea_Backup_{date_tag}.zip", zip_buf.getvalue(), "application/zip")}
    data = {
        "chat_id": target_chat,
        "caption": f"💾 <b>ទិន្នន័យ Backup ហាង ({now_ict.strftime('%d/%m/%Y %I:%M %p')})</b>\n\n✅ ឯកសារសុវត្ថិភាព Database រួមមាន Orders, Users, Wallet, Settings & Spin Data។",
        "parse_mode": "HTML"
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(url, data=data, files=files)
            res = r.json()
            return bool(res and res.get("ok"))
    except Exception as e:
        print("[Telegram Backup Error]", e)
        return False

def _build_tg_order_track_card(order: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
    oid = str(order.get("order_id") or "")
    raw_c = str(order.get("roblox_username") or order.get("buyer_account") or order.get("username") or "Customer")
    cust = html.escape(raw_c, quote=False)
    g = games.get(order.get("game", "roblox"), {})
    game_name = html.escape(str(g.get("name") or order.get("game") or "Rolea Topup"), quote=False)
    pkg = html.escape(str(order.get("package") or "Robux"), quote=False)
    amt = float(order.get("amount") or 0)
    st_raw = str(order.get("status") or "pending").lower()
    
    if st_raw in ("completed", "delivered") or order.get("delivered"):
        st_badge = "✅ បានបាញ់ទំនិញរួចរាល់ (COMPLETED)"
        st_desc = "🎉 ទំនិញត្រូវបានបញ្ជូនចូល Account របស់អ្នករួចរាល់ហើយ! សូមចូលទៅពិនិត្យមើលក្នុង Game។"
    elif st_raw in ("pending", "sending", "paid"):
        st_badge = "⏳ កំពុងរង់ចាំដំណើរការ (IN PROGRESS)"
        st_desc = "⚡ Admin បានទទួលការទូទាត់របស់អ្នកហើយ និងកំពុងរៀបចំបាញ់ទំនិញជូនក្នុងរយៈពេលខ្លី។"
    elif st_raw == "refunded":
        st_badge = "❌ បានសងប្រាក់វិញ (REFUNDED)"
        st_desc = "⚠️ ការកុម្ម៉ង់នេះត្រូវបានបដិសេធ និងសងប្រាក់ត្រឡប់ទៅវិញរួចរាល់។"
    else:
        st_badge = f"📌 {st_raw.upper()}"
        st_desc = "សូមរង់ចាំការត្រួតពិនិត្យពី Admin។"

    time_str = format_ict_time(order.get("created_at"))

    text = (
        f"🔎 <b>ព័ត៌មានលម្អិតអំពីការកុម្ម៉ង់ (Order Tracking)</b>\n\n"
        f"🆔 <b>Order ID (ចុច Copy)៖</b> <code>{html.escape(oid, quote=False)}</code>\n"
        f"🎮 <b>ទំនិញ៖</b> {pkg} ({game_name})\n"
        f"👤 <b>ឈ្មោះក្នុងហ្គេម (ចុច Copy)៖</b> <code>{cust}</code>\n"
        f"💵 <b>តម្លៃ៖</b> ${amt:.2f} USD\n"
        f"⚡ <b>ស្ថានភាព៖</b> {st_badge}\n"
        f"🕒 <b>កាលបរិច្ឆេទ៖</b> {time_str}\n\n"
        f"ℹ️ {st_desc}"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "🔄 Refresh ស្ថានភាព", "callback_data": f"cust:track:{oid}"}],
            [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]
        ]
    }
    return text, markup

def _build_tg_cust_home(chat_id: str) -> tuple[str, Dict[str, Any]]:
    store_name = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)
    u = next((x for x in users if str(x.get("telegram_chat_id")) == str(chat_id)), None)
    greet_name = f" <b>@{u['username']}</b>" if (u and u.get("username")) else ""
    
    text = (
        f"👋 <b>សួស្តី{greet_name}! សូមស្វាគមន៍មកកាន់ {store_name} Bot</b>\n\n"
        f"👇 <b>សូមចុចលើប៊ូតុងខាងក្រោមដើម្បីជ្រើសរើស៖</b>"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "🔎 តាមដាន Order (Track Order)", "callback_data": "cust:track"}],
            [
                {"text": "💰 ឆែកសមតុល្យ Wallet", "callback_data": "cust:wallet"},
                {"text": "🏷️ តារាងតម្លៃ Robux", "callback_data": "cust:prices"}
            ],
            [
                {"text": "🌐 ចូលទៅកាន់គេហទំព័រ", "url": "https://rolea-topup.vercel.app"},
                {"text": "📞 ទាក់ទង Admin", "callback_data": "cust:contact"}
            ]
        ]
    }
    return text, markup

_tg_cust_state: Dict[str, Dict[str, Any]] = {}

async def handle_telegram_customer_callback(query: Dict[str, Any], token: str, data: str):
    query_id = query.get("id")
    msg = query.get("message", {})
    chat_id = str(msg.get("chat", {}).get("id") or query.get("from", {}).get("id"))
    msg_id = msg.get("message_id")
    parts = data.split(":")
    sub = parts[1] if len(parts) > 1 else "home"
    store_name = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)

    if sub == "home":
        _tg_cust_state.pop(chat_id, None)
        text, markup = _build_tg_cust_home(chat_id)
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub == "track":
        _tg_cust_state.pop(chat_id, None)
        oid_arg = parts[2] if len(parts) > 2 else ""
        if oid_arg:
            target_order = next((o for o in orders if o.get("order_id") == oid_arg or o.get("order_id") == f"ORD-{oid_arg}"), None)
            if not target_order:
                await answer_callback_query(token, query_id, "រកមិនឃើញ Order នេះទេ។")
                return
            await answer_callback_query(token, query_id, "")
            card_text, card_markup = _build_tg_order_track_card(target_order)
            if msg_id:
                await edit_telegram_message(token, chat_id, msg_id, card_text, card_markup)
            return

        cust_orders = [o for o in orders if str(o.get("customer_telegram_chat_id")) == chat_id or (o.get("user_id") and any(u.get("id") == o.get("user_id") and str(u.get("telegram_chat_id")) == chat_id for u in users))][:5]
        
        rows = []
        if cust_orders:
            for o in cust_orders:
                oid = str(o.get("order_id") or "")
                pkg = str(o.get("package") or "Robux")
                st = str(o.get("status") or "pending").upper()
                st_icon = "✅" if st in ("COMPLETED", "DELIVERED") else ("⏳" if st in ("PENDING", "SENDING", "PAID") else "❌")
                rows.append([{"text": f"{st_icon} #{oid[:8]} — {pkg} [{st}]", "callback_data": f"cust:track:{oid}"}])

        rows.append([{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}])
        
        _tg_cust_state[chat_id] = {"mode": "track"}
        prompt_text = (
            f"🔎 <b>តាមដានស្ថានភាពការកុម្ម៉ង់ (Order Tracking)</b>\n\n"
            + (f"👇 <i>សូមជ្រើសរើស Order ខាងក្រោម ឬ Reply សារនេះដោយបញ្ជូន <b>Order ID</b> (ឧ. <code>ORD-...</code>):</i>" if cust_orders else "👇 <i>សូម Reply សារនេះដោយបញ្ជូន <b>Order ID</b> របស់អ្នក (ឧ. <code>ORD-123456</code>):</i>")
        )
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, prompt_text, {"inline_keyboard": rows})
        else:
            await send_telegram_direct_message(token, chat_id, prompt_text, {"inline_keyboard": rows})

    elif sub == "wallet":
        _tg_cust_state.pop(chat_id, None)
        u = next((x for x in users if str(x.get("telegram_chat_id")) == chat_id), None)
        if u:
            uid = str(u.get("id") or "")
            raw_uname = str(u.get("username") or "User")
            bal = float(u.get("balance") or 0.0)
            frozen = bool(u.get("wallet_frozen"))
            st_wal = "❄️ បានបង្កក (FROZEN)" if frozen else "🟢 សកម្ម (ACTIVE)"
            text = (
                f"💰 <b>ព័ត៌មានសមតុល្យ Rolea Wallet</b>\n\n"
                f"👤 <b>ឈ្មោះគណនី (ចុច Copy)៖</b> <code>{html.escape(raw_uname, quote=False)}</code>\n"
                f"🆔 <b>User ID (ចុច Copy)៖</b> <code>{html.escape(uid, quote=False)}</code>\n"
                f"💵 <b>សមតុល្យបច្ចុប្បន្ន៖</b> <code>${bal:.2f} USD</code>\n"
                f"📌 <b>ស្ថានភាព Wallet៖</b> {st_wal}\n\n"
                f"✨ លោកអ្នកអាចប្រើប្រាស់សមតុល្យនេះដើម្បីទិញទំនិញក្នុងហាងបានភ្លាមៗ!"
            )
            markup = {
                "inline_keyboard": [
                    [{"text": "➕ ចូល Website ដើម្បីបញ្ចូលលុយ", "url": "https://rolea-topup.vercel.app/my-account"}],
                    [{"text": "🔄 Refresh", "callback_data": "cust:wallet"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]
                ]
            }
        else:
            _tg_cust_state[chat_id] = {"mode": "link_uid"}
            text = (
                f"💰 <b>គណនី Wallet មិនទាន់បានភ្ជាប់នៅឡើយទេ</b>\n\n"
                f"Telegram របស់អ្នកមិនទាន់ភ្ជាប់ជាមួយ Account លើ Website ទេ។\n\n"
                f"👇 <b>របៀបភ្ជាប់ដើម្បីឆែក Wallet៖</b>\n"
                f"1. ចូលទៅ Website ត្រង់ទំព័រ <b>My Account</b> រួចចុច Link Telegram ឬ\n"
                f"2. <b>Reply សារនេះដោយបញ្ជូន User ID</b> របស់អ្នក (ឧ. <code>usr_...</code>) ឬ Username ដើម្បីភ្ជាប់ភ្លាមៗ!"
            )
            markup = {
                "inline_keyboard": [
                    [{"text": "🌐 ចូលទៅកាន់ My Account", "url": "https://rolea-topup.vercel.app/my-account"}],
                    [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]
                ]
            }
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub == "prices":
        _tg_cust_state.pop(chat_id, None)
        active_pkgs = [p for p in packages if p.get("game") == "roblox" or not p.get("game")][:8]
        lines = [f"🏷️ <b>តារាងតម្លៃកញ្ចប់ Robux ហាង {store_name}</b>\n"]
        for p in active_pkgs:
            p_name = html.escape(str(p.get("name") or "Robux Package"), quote=False)
            p_price = float(p.get("price") or 0)
            in_stk = "🟢 មានស្តុក" if p.get("in_stock", True) else "⛔ អស់ស្តុក"
            lines.append(f"• <b>{p_name}</b> — <code>${p_price:.2f} USD</code> [{in_stk}]")
        
        lines.append("\n⚡ <i>បាញ់លឿន រហ័ស និងមានសុវត្ថិភាពខ្ពស់ ១០០%</i>")
        markup = {
            "inline_keyboard": [
                [{"text": "🛒 ចូលទិញលើ Website ឥឡូវនេះ", "url": "https://rolea-topup.vercel.app"}],
                [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]
            ]
        }
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, "\n".join(lines), markup)

    elif sub == "contact":
        _tg_cust_state.pop(chat_id, None)
        adm_handle = str(settings.get("telegram_handle") or "Rothzz3").lstrip("@")
        text = (
            f"📞 <b>ផ្នែកបម្រើអតិថិជន (Customer Support)</b>\n\n"
            f"ប្រសិនបើលោកអ្នកមានចម្ងល់ ឬត្រូវការជំនួយទាក់ទងនឹងការកុម្ម៉ង់ សូមទាក់ទង Admin៖\n"
            f"👤 <b>Telegram Admin:</b> @{adm_handle}\n"
            f"🕒 <b>ម៉ោងបម្រើសេវា៖</b> 8:00 AM - 11:30 PM (រាល់ថ្ងៃ)"
        )
        markup = {
            "inline_keyboard": [
                [{"text": "💬 ឆាតទៅកាន់ Admin ផ្ទាល់", "url": f"https://t.me/{adm_handle}"}],
                [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]
            ]
        }
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

def _build_tg_stock_card(status_note: str = "") -> tuple[str, Dict[str, Any]]:
    global inventory, packages
    bots = inventory.get("bots", [])
    total_stock = get_total_inventory_stock()

    rbx_pkgs = [p for p in packages if (p.get("game") or "roblox") == "roblox" and p.get("ok", 1)]
    in_cnt = sum(1 for p in rbx_pkgs if total_stock >= float(p.get("robux") or 0) and float(p.get("robux") or 0) > 0 and p.get("in_stock", True))
    out_cnt = len(rbx_pkgs) - in_cnt

    bot_lines = []
    inline_rows = []

    for idx, b in enumerate(bots):
        bid = str(b.get("id") or f"bot_{idx+1}")
        bname = b.get("name") or f"Bot {chr(65 + idx)}"
        buname = b.get("roblox_username") or "Unassigned"
        funds = int(float(b.get("group_funds") or 0))
        is_on = bool(b.get("enabled", True))
        st_icon = "🟢" if is_on else "⛔"
        st_text = "បើកដំណើរការ (ON)" if is_on else "បានបិទ (OFF)"

        bot_lines.append(f"{st_icon} <b>{bname}</b> (@{buname}): <code>{funds:,} R$</code> — {st_text}")
        tog_label = "⛔ បិទ" if is_on else "✅ បើក"
        inline_rows.append([
            {"text": f"{st_icon} {bname} • {funds:,} R$", "callback_data": f"adm:bot_view:{bid}"},
            {"text": tog_label, "callback_data": f"adm:bot_tog:{bid}"}
        ])

    bots_summary = "\n".join(bot_lines) if bot_lines else "<i>មិនទាន់មាន Bot Cookie នៅក្នុងប្រព័ន្ធនៅឡើយទេ។</i>"
    active_cnt = sum(1 for b in bots if b.get("enabled", True))
    off_cnt = len(bots) - active_cnt

    text = (
        f"📦 <b>[គ្រប់គ្រង ROBLOX BOT & MULTI-COOKIE POOL]</b>\n\n"
        + (f"🔔 {status_note}\n\n" if status_note else "")
        + f"⚡ <b>ស្តុកសរុបដំណើរការក្នុងហាង៖</b> <code>{total_stock:,} R$</code>\n"
        f"📊 <b>Bot សរុប៖</b> {len(bots)} គណនី (🟢 បើក: {active_cnt} | ⛔ បិទ: {off_cnt})\n\n"
        f"📋 <b>បញ្ជី Bot & Cookie ក្នុងប្រព័ន្ធ៖</b>\n"
        f"{bots_summary}\n\n"
        f"📦 <b>ស្ថានភាពកញ្ចប់ Robux ក្នុងហាង៖</b>\n"
        f"• មានស្តុក (In Stock)៖ <b>{in_cnt} កញ្ចប់</b> | អស់ស្តុក៖ <b>{out_cnt} កញ្ចប់</b>\n\n"
        f"👇 <i>សូមចុចលើ Bot នីមួយៗដើម្បី បិទ/បើក (ON/OFF) ឬបន្ថែម Bot ថ្មី៖</i>"
    )

    inline_rows.append([
        {"text": "➕ បន្ថែម Cookie ថ្មី (Add Bot)", "callback_data": "adm:bot_add"},
        {"text": "🔄 Sync Balance គ្រប់ Bot", "callback_data": "adm:bot_sync"}
    ])
    inline_rows.append([{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}])

    return text, {"inline_keyboard": inline_rows}

def _find_tg_bot(bid: str) -> Optional[Dict[str, Any]]:
    global inventory
    bots = inventory.get("bots", [])
    if not bid:
        return None
    for idx, b in enumerate(bots):
        if str(b.get("id")) == str(bid) or f"bot_{idx+1}" == str(bid) or str(idx) == str(bid):
            return b
        if str(b.get("roblox_username") or "").lower() == str(bid).lower():
            return b
        if str(b.get("roblox_user_id") or "") == str(bid):
            return b
        if str(b.get("name") or "").lower() == str(bid).lower():
            return b
    return None

def _build_tg_bot_view(bot_id: str, status_note: str = "") -> tuple[str, Dict[str, Any]]:
    b = _find_tg_bot(bot_id)
    if not b:
        return "❌ រកមិនឃើញ Bot នេះទេ។", {"inline_keyboard": [[{"text": "⬅️ ត្រឡប់ទៅបញ្ជី Bot", "callback_data": "adm:bot"}]]}

    bname = b.get("name") or "Payout Bot"
    buname = b.get("roblox_username") or "Unknown"
    buid = b.get("roblox_user_id") or "N/A"
    funds = int(float(b.get("group_funds") or 0))
    is_on = bool(b.get("enabled", True))
    last_sync = b.get("last_synced") or "មិនទាន់ Sync"
    st_status = "🟢 កំពុងបើក (ON - រាប់បញ្ចូលក្នុងស្តុកហាង)" if is_on else "⛔ បានបិទ (OFF - មិនរាប់ក្នុងស្តុក)"

    text = (
        f"📦 <b>[ព័ត៌មានលម្អិតអំពី {bname}]</b>\n\n"
        + (f"🔔 {status_note}\n\n" if status_note else "")
        + f"• <b>ឈ្មោះសម្គាល់៖</b> {bname}\n"
        f"• <b>គណនី Roblox៖</b> @{buname} (ID: <code>{buid}</code>)\n"
        f"• <b>ស្ថានភាពដំណើរការ៖</b> {st_status}\n"
        f"• <b>តុល្យភាព Robux៖</b> <code>{funds:,} R$</code>\n"
        f"• <b>Sync ចុងក្រោយ៖</b> <code>{last_sync}</code>\n\n"
        f"👇 <i>សូមចុចប៊ូតុងខាងក្រោមដើម្បី បិទ/បើក (ON/OFF), Sync ឬលុប៖</i>"
    )

    tog_text = "⛔ បិទ Bot នេះ (OFF)" if is_on else "✅ បើក Bot នេះ (ON)"
    markup = {
        "inline_keyboard": [
            [
                {"text": tog_text, "callback_data": f"adm:bot_tog:{bot_id}"},
                {"text": "🔄 Sync Bot នេះ", "callback_data": f"adm:bot_sync1:{bot_id}"}
            ],
            [
                {"text": "🗑️ លុប Bot នេះចេញ (Delete)", "callback_data": f"adm:bot_del:{bot_id}"}
            ],
            [
                {"text": "⬅️ ត្រឡប់ទៅបញ្ជី Bot", "callback_data": "adm:bot"},
                {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_spin_card(status_note: str = "") -> tuple[str, Dict[str, Any]]:
    global spin_data
    st_en = "🟢 កំពុងបើក (Enabled)" if spin_data.get("enabled", True) else "⛔ បានបិទ (Disabled)"
    sp_price = float(spin_data.get("spin_price_usd") or 0.5)
    tot_spins = int(spin_data.get("total_spins") or len(spin_data.get("history", [])))
    tot_rev = float(spin_data.get("total_revenue_usd") or 0.0)
    tot_rbx = int(spin_data.get("total_robux_awarded") or 0)

    slices = spin_data.get("slices", [])
    total_w = sum(max(0.0, float(s.get("weight", 0))) for s in slices) or 1.0

    slice_lines = []
    for s in slices:
        w = max(0.0, float(s.get("weight", 0)))
        pct = (w / total_w) * 100
        lbl = s.get("label", "Prize")
        rob = int(s.get("robux", 0))
        icon = "❌" if rob == 0 else ("🏆" if rob >= 500 else "🎁")
        slice_lines.append(f"{icon} <b>{lbl}</b>: <code>{w:g}</code> ({pct:.1f}%)")

    slices_str = "\n".join(slice_lines)

    text = (
        f"🎡 <b>[ផ្ទាំងគ្រប់គ្រង LUCKY SPIN ROBUX]</b>\n\n"
        + (f"🔔 {status_note}\n\n" if status_note else "")
        + f"• <b>ស្ថានភាព៖</b> {st_en}\n"
        f"• <b>តម្លៃបង្វិល៖</b> <code>${sp_price:.2f} USD</code>\n"
        f"• <b>បង្វិលសរុប៖</b> {tot_spins} ដង | <b>ចំណូល៖</b> ${tot_rev:.2f} USD\n"
        f"• <b>Robux ចេញសរុប៖</b> {tot_rbx:,} R$\n\n"
        f"📊 <b>ទម្ងន់ & ឱកាសចេញរង្វាន់ (Weights & Chances)៖</b>\n"
        f"{slices_str}\n\n"
        f"👇 <i>សូមជ្រើសរើស Preset កំណត់ទម្ងន់លឿន ឬកែតាមចិត្ត៖</i>"
    )

    markup = {
        "inline_keyboard": [
            [
                {"text": "🔒 ដាក់ Thank You 80% (តឹង/ចំណេញ)", "callback_data": "adm:spin_pre:hard"},
                {"text": "⚖️ 60% (មធ្យម)", "callback_data": "adm:spin_pre:mid"}
            ],
            [
                {"text": "🎁 ដាក់ Thank You 40% (ងាយឈ្នះ)", "callback_data": "adm:spin_pre:easy"},
                {"text": "✏️ កែទម្ងន់តាមចិត្ត (Custom)", "callback_data": "adm:spin_slices"}
            ],
            [
                {"text": "💲 $0.25", "callback_data": "adm:spin_p:0.25"},
                {"text": "💲 $0.50", "callback_data": "adm:spin_p:0.50"},
                {"text": "💲 $1.00", "callback_data": "adm:spin_p:1.00"}
            ],
            [
                {"text": "⛔ បិទ Spin" if spin_data.get("enabled", True) else "✅ បើក Spin", "callback_data": "adm:spin_tog"}
            ],
            [
                {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_spin_slices_picker() -> tuple[str, Dict[str, Any]]:
    global spin_data
    slices = spin_data.get("slices", [])
    text = (
        "✏️ <b>ជ្រើសរើសរង្វាន់ដើម្បីកែប្រែទម្ងន់ (Edit Slice Weight)</b>\n\n"
        "ចុចលើប៊ូតុងរង្វាន់ខាងក្រោម រួច Reply បញ្ចូលលេខទម្ងន់ថ្មី (Weight):\n"
        "<i>(លេខកាន់តែធំ = ឱកាសចេញកាន់តែខ្ពស់)</i>"
    )
    rows = []
    curr_row = []
    for s in slices:
        sid = s.get("id")
        lbl = s.get("label", "Prize")
        w = max(0.0, float(s.get("weight", 0)))
        btn_text = f"{lbl} ({w:g})"
        curr_row.append({"text": btn_text, "callback_data": f"adm:spw_ed:{sid}"})
        if len(curr_row) == 2:
            rows.append(curr_row)
            curr_row = []
    if curr_row:
        rows.append(curr_row)
    rows.append([{"text": "⬅️ ត្រឡប់ទៅផ្ទាំង Spin", "callback_data": "adm:spin"}])
    return text, {"inline_keyboard": rows}

def _build_tg_admin_scratch(status_note: str = "") -> tuple[str, Dict[str, Any]]:
    global scratch_data
    en = bool(scratch_data.get("enabled", True))
    st_en = "🟢 បើកដំណើរការ (ON)" if en else "⛔ បិទដំណើរការ (OFF)"
    sc_price = float(scratch_data.get("card_price_usd", 0.25))
    tot_cards = int(scratch_data.get("total_cards_scratched", 0))
    tot_rev = float(scratch_data.get("total_revenue_usd", 0.0))
    tot_rbx = int(scratch_data.get("total_robux_awarded", 0))
    free_en = bool(scratch_data.get("daily_free_scratch_enabled", True))
    free_str = "🟢 បើក (ON)" if free_en else "⛔ បិទ (OFF)"
    free_max = int(scratch_data.get("daily_free_scratch_max_robux", 10))

    prizes = scratch_data.get("prizes", [])
    total_w = sum(max(0.0, float(p.get("weight", 0))) for p in prizes) or 1.0

    prize_lines = []
    for p in prizes:
        w = max(0.0, float(p.get("weight", 0)))
        pct = (w / total_w) * 100
        lbl = p.get("label", "Prize")
        rob = int(p.get("robux", 0))
        icon = "❌" if rob == 0 else ("🏆" if rob >= 500 else "🎁")
        prize_lines.append(f"{icon} <b>{lbl}</b>: <code>{w:g}</code> ({pct:.1f}%)")

    prizes_str = "\n".join(prize_lines)

    text = (
        f"🎫 <b>[ផ្ទាំងគ្រប់គ្រង GOLDEN SCRATCH CARD]</b>\n\n"
        + (f"🔔 {status_note}\n\n" if status_note else "")
        + f"• <b>ស្ថានភាពកាត៖</b> {st_en}\n"
        f"• <b>តម្លៃសំបុត្រ៖</b> <code>${sc_price:.2f} USD</code>\n"
        f"• <b>កាត Free ប្រចាំថ្ងៃ៖</b> {free_str} (Max: {free_max} R$)\n"
        f"• <b>កោសសរុប៖</b> {tot_cards} សន្លឹក | <b>ចំណូល៖</b> ${tot_rev:.2f} USD\n"
        f"• <b>Robux ចេញសរុប៖</b> {tot_rbx:,} R$\n\n"
        f"📊 <b>ឱកាសឈ្នះរង្វាន់ (Probabilities & Weights)៖</b>\n"
        f"{prizes_str}\n\n"
        f"👇 <i>សូមជ្រើសរើសប៊ូតុងខាងក្រោមដើម្បីកំណត់ (មិនបាច់វាយអក្សរ)៖</i>"
    )

    markup = {
        "inline_keyboard": [
            [
                {"text": "⛔ បិទ Scratch" if en else "✅ បើក Scratch", "callback_data": "adm:sc_tog"},
                {"text": f"🎁 Free: {'បិទ' if free_en else 'បើក'}", "callback_data": "adm:sc_free_tog"}
            ],
            [
                {"text": "💲 $0.25", "callback_data": "adm:sc_p:0.25"},
                {"text": "💲 $0.50", "callback_data": "adm:sc_p:0.50"},
                {"text": "💲 $1.00", "callback_data": "adm:sc_p:1.00"}
            ],
            [
                {"text": "✏️ ដាក់តម្លៃតាមចិត្ត (Custom)", "callback_data": "adm:sc_p_custom"},
                {"text": f"🎁 Max Free: {free_max} R$", "callback_data": "adm:sc_fmax_menu"}
            ],
            [
                {"text": "🔒 ដាក់ 85% Thank You (តឹង)", "callback_data": "adm:sc_pre:hard"},
                {"text": "⚖️ 70% (មធ្យម)", "callback_data": "adm:sc_pre:mid"}
            ],
            [
                {"text": "🎉 ដាក់ 50% (ងាយឈ្នះ)", "callback_data": "adm:sc_pre:easy"},
                {"text": "📊 ស្ថិតិ & អ្នកឈ្នះថ្មីៗ", "callback_data": "adm:sc_winners"}
            ],
            [
                {"text": "🔄 Reset ស្ថិតិសរុប", "callback_data": "adm:sc_reset_stats"},
                {"text": "🏠 ម៉ឺនុយដើម (Admin Home)", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_admin_crash(status_note: str = "") -> tuple[str, Dict[str, Any]]:
    global crash_data
    en = bool(crash_data.get("enabled", True))
    st_en = "🟢 បើកដំណើរការ (ON)" if en else "⛔ បិទដំណើរការ (OFF)"
    tot_bets = int(crash_data.get("total_bets", 0))
    tot_rev = float(crash_data.get("total_wagered_usd", 0.0))
    tot_rbx = int(crash_data.get("total_robux_awarded", 0))
    edge = float(crash_data.get("house_edge_pct", 6.0))
    cost_per_r = float(crash_data.get("cost_per_1k_robux_usd", 4.0)) / 1000.0
    est_cost = tot_rbx * cost_per_r
    net_profit = tot_rev - est_cost
    margin = (net_profit / tot_rev * 100) if tot_rev > 0 else 0

    note_line = f"<b>{html.escape(status_note)}</b>\n\n" if status_note else ""

    text = (
        "🚀 <b>ផ្ទាំងគ្រប់គ្រង ROBUX CRASH</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{note_line}"
        f"• ស្ថានភាពទូទៅ៖ <b>{st_en}</b>\n"
        f"• House Edge (កម្រៃចំណេញ)៖ <b>{edge:.1f}%</b>\n"
        f"• ចំនួនជុំលេងសរុប៖ <b>{tot_bets:,} Rounds</b>\n"
        f"• ចំណូលសរុប (Wagered)៖ <code>${tot_rev:.2f} USD</code>\n"
        f"• Robux បានចែកជូន៖ <b>{tot_rbx:,} R$</b> (ថ្លៃដើម: <code>${est_cost:.2f}</code>)\n"
        f"• 💰 <b>ប្រាក់ចំណេញសុទ្ធ៖</b> <code>${net_profit:.2f} USD</code> ({margin:.1f}% Margin)\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "🕹️ <i>ជ្រើសរើសប៊ូតុងខាងក្រោមដើម្បីគ្រប់គ្រង ឬ Simulate៖</i>"
    )

    markup = {
        "inline_keyboard": [
            [
                {"text": "⛔ បិទ Robux Crash" if en else "🟢 បើក Robux Crash", "callback_data": "adm:crash_tog"},
                {"text": "📊 Simulate 1,000 Rounds", "callback_data": "adm:crash_sim"}
            ],
            [
                {"text": "🔄 Reset ស្ថិតិ Crash", "callback_data": "adm:crash_reset_stats"},
                {"text": "🏠 ត្រឡប់ទៅ Home", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_admin_box(status_note: str = "") -> tuple[str, Dict[str, Any]]:
    global box_data
    en = bool(box_data.get("enabled", True))
    st_en = "🟢 បើកដំណើរការ (ON)" if en else "⛔ បិទដំណើរការ (OFF)"
    tot_boxes = int(box_data.get("total_boxes_opened", 0))
    tot_rev = float(box_data.get("total_revenue_usd", 0.0))
    tot_rbx = int(box_data.get("total_robux_awarded", 0))
    cases = box_data.get("cases", {})

    cases_summary = []
    for cid in ("bronze", "silver", "golden", "diamond"):
        cinfo = cases.get(cid, {})
        cname = cinfo.get("name", cid.title())
        cprice = float(cinfo.get("price_usd", 0.20))
        items = cinfo.get("items", [])
        top_prize = max([int(x.get("robux", 0)) for x in items] or [0])
        cases_summary.append(f"• <b>{cname}</b>: <code>${cprice:.2f} USD</code> (រហូតដល់ {top_prize:,} R$)")

    cases_str = "\n".join(cases_summary)

    text = (
        f"📦 <b>[ផ្ទាំងគ្រប់គ្រង ROBLOX MYSTERY BOX]</b>\n\n"
        + (f"🔔 {status_note}\n\n" if status_note else "")
        + f"• <b>ស្ថានភាពប្រព័ន្ធ៖</b> {st_en}\n"
        f"• <b>បើកប្រអប់សរុប៖</b> {tot_boxes} ដង | <b>ចំណូល៖</b> ${tot_rev:.2f} USD\n"
        f"• <b>Robux ចេញសរុប៖</b> {tot_rbx:,} R$\n\n"
        f"🎁 <b>កម្រិតប្រអប់សំណាងទាំង ៤ (Case Tiers)៖</b>\n"
        f"{cases_str}\n\n"
        f"👇 <i>សូមជ្រើសរើសប៊ូតុងខាងក្រោមដើម្បីគ្រប់គ្រង (មិនបាច់វាយអក្សរ)៖</i>"
    )

    markup = {
        "inline_keyboard": [
            [
                {"text": "⛔ បិទ Mystery Box" if en else "🟢 បើក Mystery Box", "callback_data": "adm:box_tog"},
                {"text": "📊 Simulate 1,000 Boxes", "callback_data": "adm:box_sim:bronze"}
            ],
            [
                {"text": "🥉 Bronze $0.20", "callback_data": "adm:box_view:bronze"},
                {"text": "🥈 Silver $0.50", "callback_data": "adm:box_view:silver"}
            ],
            [
                {"text": "🥇 Golden $1.00", "callback_data": "adm:box_view:golden"},
                {"text": "💎 Diamond $2.50", "callback_data": "adm:box_view:diamond"}
            ],
            [
                {"text": "🔄 Reset ស្ថិតិប្រអប់", "callback_data": "adm:box_reset_stats"},
                {"text": "🏠 ម៉ឺនុយដើម (Admin Home)", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_admin_box_case(case_id: str, status_note: str = "") -> tuple[str, Dict[str, Any]]:
    global box_data
    cases = box_data.get("cases", {})
    if case_id not in cases:
        case_id = "bronze"
    cinfo = cases.get(case_id, {})
    cname = cinfo.get("name", case_id.title())
    cprice = float(cinfo.get("price_usd", 0.20))
    items = cinfo.get("items", [])
    total_w = sum(max(0.0, float(x.get("weight", 0))) for x in items) or 1.0

    lines = []
    for it in items:
        w = max(0.0, float(it.get("weight", 0)))
        pct = (w / total_w) * 100
        lbl = it.get("label", "Prize")
        rob = int(it.get("robux", 0))
        icon = "❌" if rob == 0 else ("🏆" if rob >= 1000 else "🎁")
        lines.append(f"{icon} <b>{lbl}</b>: <code>{w:g}</code> ({pct:.1f}%)")

    items_str = "\n".join(lines)

    text = (
        f"📦 <b>[កំណត់រង្វាន់ {cname.upper()}]</b>\n\n"
        + (f"🔔 {status_note}\n\n" if status_note else "")
        + f"• <b>តម្លៃបើកប្រអប់៖</b> <code>${cprice:.2f} USD</code>\n"
        f"• <b>ចំនួនរង្វាន់សរុប៖</b> {len(items)} កម្រិត\n\n"
        f"📊 <b>ឱកាសឈ្នះរង្វាន់ (Chances & Weights)៖</b>\n"
        f"{items_str}\n\n"
        f"👇 <i>សូមជ្រើសរើស៖</i>"
    )

    markup = {
        "inline_keyboard": [
            [
                {"text": "📊 Simulate 1,000 Boxes", "callback_data": f"adm:box_sim:{case_id}"}
            ],
            [
                {"text": "⬅️ ត្រឡប់ទៅ Mystery Box", "callback_data": "adm:box"},
                {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_admin_home() -> tuple[str, Dict[str, Any]]:
    pending_cnt = sum(
        1 for o in orders 
        if o.get("paid") 
        and not o.get("delivered") 
        and o.get("status") not in ("completed", "refunded", "expired")
        and o.get("type") != "wallet_topup" 
        and o.get("product_type") != "wallet" 
        and not str(o.get("order_id", "")).startswith("WLT")
        and not (o.get("package_id") in ("spin_reward", "scratch_reward", "box_reward") and not o.get("claim_submitted"))
    )
    total_users = len(users)
    total_wallet = sum(float(u.get("balance") or 0.0) for u in users)
    store_name = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)
    maint_str = "🛠️ កំពុងជួសជុល (MAINTENANCE)" if settings.get("maintenance_mode") else "🟢 កំពុងដំណើរការ (ONLINE)"
    spin_str = "🟢 បើក (ON)" if spin_data.get("enabled", True) else "⛔ បិទ (OFF)"
    scratch_str = "🟢 បើក (ON)" if scratch_data.get("enabled", True) else "⛔ បិទ (OFF)"
    box_str = "🟢 បើក (ON)" if box_data.get("enabled", True) else "⛔ បិទ (OFF)"
    crash_str = "🟢 បើក (ON)" if crash_data.get("enabled", True) else "⛔ បិទ (OFF)"
    fs_active = is_flash_sale_active()

    text = (
        f"🛡️ <b>{store_name} — ផ្ទាំងគ្រប់គ្រង Admin (Telegram Panel)</b>\n\n"
        f"🌐 <b>ស្ថានភាពហាង៖</b> {maint_str}\n"
        f"👥 <b>អតិថិជនសរុប៖</b> {total_users} នាក់  |  💳 <b>លុយក្នុង Wallet៖</b> ${total_wallet:.2f}\n"
        f"📦 <b>Order កំពុងរង់ចាំ៖</b> {pending_cnt} កុម្ម៉ង់  |  ⚡ <b>Flash Sale៖</b> {'🟢 បើក' if fs_active else '⛔ បិទ'}\n"
        f"🎮 <b>Games៖</b> Spin ({spin_str}) · Scratch ({scratch_str}) · Box ({box_str}) · Crash ({crash_str})\n\n"
        f"📁 <b>សូមជ្រើសរើសផ្នែកដែលចង់គ្រប់គ្រង (Categories)៖</b>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "👤 គណនីអតិថិជន & Wallet", "callback_data": "adm:cat_acc"},
                {"text": f"📦 ការកុម្ម៉ង់ & របាយការណ៍ ({pending_cnt})", "callback_data": "adm:cat_ord"}
            ],
            [
                {"text": "🎮 គ្រប់គ្រងហ្គេម & រង្វាន់", "callback_data": "adm:cat_games"},
                {"text": "⚙️ ប្រព័ន្ធ & ស្តុកហាង", "callback_data": "adm:cat_settings"}
            ],
            [
                {"text": "💰 បញ្ចូល/កាត់លុយ Wallet (Quick)", "callback_data": "adm:users:0"},
                {"text": "🔍 ស្វែងរក User", "callback_data": "adm:find"}
            ],
            [
                {"text": "🔄 Refresh ផ្ទាំងបញ្ជា", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_cat_accounts() -> tuple[str, Dict[str, Any]]:
    total_users = len(users)
    total_wallet = sum(float(u.get("balance") or 0.0) for u in users)
    frozen_cnt = sum(1 for u in users if u.get("wallet_frozen"))
    text = (
        f"👤 <b>[CATEGORY: គណនីអតិថិជន & WALLET]</b>\n\n"
        f"👥 <b>អតិថិជនសរុប៖</b> {total_users} នាក់\n"
        f"💳 <b>ទឹកប្រាក់សរុបក្នុង Wallet៖</b> ${total_wallet:.2f} USD\n"
        f"❄️ <b>គណនីបង្កក (Frozen)៖</b> {frozen_cnt} នាក់\n\n"
        f"👇 <i>សូមជ្រើសរើសមុខងារខាងក្រោម៖</i>"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "💰 បញ្ចូល / កាត់លុយ Wallet (Top-up Money)", "callback_data": "adm:users:0"}],
            [
                {"text": "🔍 ស្វែងរកតាម User ID / Username", "callback_data": "adm:find"},
                {"text": "👥 បញ្ជីអតិថិជនទាំងអស់", "callback_data": "adm:users:0"}
            ],
            [
                {"text": "🏠 ម៉ឺនុយដើម (Main Menu)", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_cat_orders() -> tuple[str, Dict[str, Any]]:
    pending_cnt = sum(
        1 for o in orders 
        if o.get("paid") 
        and not o.get("delivered") 
        and o.get("status") not in ("completed", "refunded", "expired")
        and o.get("type") != "wallet_topup" 
        and o.get("product_type") != "wallet" 
        and not str(o.get("order_id", "")).startswith("WLT")
        and not (o.get("package_id") in ("spin_reward", "scratch_reward", "box_reward") and not o.get("claim_submitted"))
    )
    today_dt = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    today_orders = [o for o in orders if str(o.get("created_at", "")).startswith(today_dt) and o.get("paid")]
    today_rev = sum(float(o.get("amount") or 0.0) for o in today_orders)
    text = (
        f"📦 <b>[CATEGORY: ការកុម្ម៉ង់ & របាយការណ៍ / ORDERS]</b>\n\n"
        f"📦 <b>Order កំពុងរង់ចាំ (Pending)៖</b> {pending_cnt} កុម្ម៉ង់\n"
        f"💵 <b>ការលក់ថ្ងៃនេះ៖</b> {len(today_orders)} Orders (${today_rev:.2f} USD)\n\n"
        f"👇 <i>សូមជ្រើសរើសមុខងារខាងក្រោម៖</i>"
    )
    markup = {
        "inline_keyboard": [
            [{"text": f"📦 Order កំពុងរង់ចាំ ({pending_cnt})", "callback_data": "adm:pending:0"}],
            [
                {"text": "🔎 ស្វែងរកតាម Order ID", "callback_data": "adm:find_ord"},
                {"text": "📊 របាយការណ៍លក់ថ្ងៃនេះ", "callback_data": "adm:daily_rep"}
            ],
            [
                {"text": "📈 ស្ថិតិហាងសរុប", "callback_data": "adm:stats"},
                {"text": "💾 Backup Data ចូល Telegram", "callback_data": "adm:backup_now"}
            ],
            [
                {"text": "🏠 ម៉ឺនុយដើម (Main Menu)", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_cat_games() -> tuple[str, Dict[str, Any]]:
    spin_str = "🟢 បើក (ON)" if spin_data.get("enabled", True) else "⛔ បិទ (OFF)"
    scratch_str = "🟢 បើក (ON)" if scratch_data.get("enabled", True) else "⛔ បិទ (OFF)"
    box_str = "🟢 បើក (ON)" if box_data.get("enabled", True) else "⛔ បិទ (OFF)"
    crash_str = "🟢 បើក (ON)" if crash_data.get("enabled", True) else "⛔ បិទ (OFF)"
    text = (
        f"🎮 <b>[CATEGORY: គ្រប់គ្រងហ្គេម & រង្វាន់ / MINI-GAMES]</b>\n\n"
        f"🎡 <b>Lucky Spin៖</b> {spin_str}\n"
        f"🎫 <b>Golden Scratch៖</b> {scratch_str}\n"
        f"📦 <b>Mystery Box៖</b> {box_str}\n"
        f"🚀 <b>Robux Crash៖</b> {crash_str}\n\n"
        f"👇 <i>ជ្រើសរើសហ្គេមដើម្បីកែប្រែភាគរយឈ្នះ រង្វាន់ និងបើក/បិទ៖</i>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "🎡 គ្រប់គ្រង Spin", "callback_data": "adm:spin"},
                {"text": "🎫 គ្រប់គ្រង Scratch", "callback_data": "adm:scratch"}
            ],
            [
                {"text": "📦 គ្រប់គ្រង Mystery Box", "callback_data": "adm:box"},
                {"text": "🚀 គ្រប់គ្រង Robux Crash", "callback_data": "adm:crash"}
            ],
            [
                {"text": "🏪 បិទ/បើក ហ្គេមនីមួយៗ", "callback_data": "adm:games"}
            ],
            [
                {"text": "🏠 ម៉ឺនុយដើម (Main Menu)", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_cat_settings() -> tuple[str, Dict[str, Any]]:
    maint_str = "🛠️ កំពុងជួសជុល (MAINTENANCE)" if settings.get("maintenance_mode") else "🟢 កំពុងដំណើរការ (ONLINE)"
    fs_active = is_flash_sale_active()
    bot_stk = get_total_inventory_stock()
    text = (
        f"⚙️ <b>[CATEGORY: ប្រព័ន្ធ ហាង & ស្តុក / STORE SETTINGS]</b>\n\n"
        f"🌐 <b>ស្ថានភាពហាង៖</b> {maint_str}\n"
        f"🤖 <b>ស្តុក Bot Robux៖</b> {bot_stk:,} R$\n"
        f"⚡ <b>Flash Sale៖</b> {'🟢 កំពុងបើក' if fs_active else '⛔ បិទ'}\n\n"
        f"👇 <i>សូមជ្រើសរើសការកំណត់ខាងក្រោម៖</i>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "📦 Roblox Bot & Cookie", "callback_data": "adm:bot"},
                {"text": f"⚡ Flash Sale ({'ON' if fs_active else 'OFF'})", "callback_data": "adm:fsale"}
            ],
            [
                {"text": "🎟️ កូដបញ្ចុះតម្លៃ (Promo)", "callback_data": "adm:promos:0"},
                {"text": "🚫 Blacklist / ប្លុក", "callback_data": "adm:blk"}
            ],
            [
                {"text": "📢 ផ្សាយដំណឹង / បិទបើកហាង", "callback_data": "adm:store_ctrl"},
                {"text": "💾 Backup Data ភ្លាមៗ", "callback_data": "adm:backup_now"}
            ],
            [
                {"text": "🏠 ម៉ឺនុយដើម (Main Menu)", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _build_tg_users_page(page: int = 0) -> tuple[str, Dict[str, Any]]:
    per_page = 6
    total = len(users)
    max_page = max(0, (total - 1) // per_page)
    page = max(0, min(page, max_page))
    slice_users = users[page * per_page : (page + 1) * per_page]

    text = (
        f"💰 <b>ជ្រើសរើសអតិថិជនដើម្បីកែសម្រួលលុយ Wallet</b>\n"
        f"ទំព័រ {page + 1}/{max_page + 1} · សរុប: {total} នាក់\n\n"
        f"👇 ចុចលើលេខរៀង/ឈ្មោះ ដើម្បី បន្ថែម (+) ឬ កាត់ (-) លុយ:"
    )
    rows = []
    for idx, u in enumerate(slice_users, start=page * per_page + 1):
        uid = str(u.get("id") or "")
        uname = str(u.get("username") or "User")[:18]
        bal = float(u.get("balance") or 0.0)
        frozen_tag = " ❄️ (កក)" if u.get("wallet_frozen") else ""
        rows.append([{"text": f"{idx}. 👤 {uname} — ${bal:.2f}{frozen_tag}", "callback_data": f"adm:u:{uid}:{page}"}])

    nav = []
    if page > 0:
        nav.append({"text": "⬅️ ថយក្រោយ", "callback_data": f"adm:users:{page - 1}"})
    if page < max_page:
        nav.append({"text": "បន្ទាប់ ➡️", "callback_data": f"adm:users:{page + 1}"})
    if nav:
        rows.append(nav)
    rows.append([
        {"text": "🔍 បញ្ចូល User ID", "callback_data": "adm:find"},
        {"text": "⬅️ ផ្នែក Accounts", "callback_data": "adm:cat_acc"},
        {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}
    ])
    return text, {"inline_keyboard": rows}

def _build_tg_user_card(user_id: str, return_page: int = 0) -> Optional[tuple[str, Dict[str, Any]]]:
    u = next((usr for usr in users if str(usr.get("id")) == str(user_id)), None)
    if not u:
        return None
    uid = str(u.get("id") or "")
    raw_uname = str(u.get("username") or "User")
    uname = html.escape(raw_uname, quote=False)
    email = html.escape(str(u.get("email") or "—"), quote=False)
    bal = float(u.get("balance") or 0.0)
    frozen = bool(u.get("wallet_frozen"))
    status_str = "❄️ បានបង្កក (FROZEN)" if frozen else "✅ ធម្មតា (ACTIVE)"
    text = (
        f"👤 <b>ការគ្រប់គ្រង Wallet អតិថិជន</b>\n\n"
        f"<b>ឈ្មោះ (ចុច Copy)៖</b> <code>{html.escape(raw_uname, quote=False)}</code>\n"
        f"<b>User ID (ចុច Copy)៖</b> <code>{html.escape(uid, quote=False)}</code>\n"
        f"<b>Email៖</b> {email}\n"
        f"<b>ស្ថានភាព Wallet៖</b> {status_str}\n"
        f"💵 <b>សមតុល្យបច្ចុប្បន្ន៖</b> <code>${bal:.2f} USD</code>\n\n"
        f"👇 <i>ចុចប៊ូតុងខាងក្រោមដើម្បី បន្ថែម (+) ឬ កាត់ (-) ប្រាក់៖</i>"
    )
    markup = {
        "inline_keyboard": [
            [
                {"text": "+$0.50", "callback_data": f"adm:adj:{uid}:0.5:{return_page}"},
                {"text": "+$1.00", "callback_data": f"adm:adj:{uid}:1:{return_page}"},
                {"text": "+$5.00", "callback_data": f"adm:adj:{uid}:5:{return_page}"},
                {"text": "+$10.00", "callback_data": f"adm:adj:{uid}:10:{return_page}"}
            ],
            [
                {"text": "-$0.50", "callback_data": f"adm:adj:{uid}:-0.5:{return_page}"},
                {"text": "-$1.00", "callback_data": f"adm:adj:{uid}:-1:{return_page}"},
                {"text": "-$5.00", "callback_data": f"adm:adj:{uid}:-5:{return_page}"},
                {"text": "-$10.00", "callback_data": f"adm:adj:{uid}:-10:{return_page}"}
            ],
            [
                {"text": "✏️ ដាក់ចំនួនខ្លួនឯង +$", "callback_data": f"adm:cadd:{uid}:{return_page}"},
                {"text": "✏️ កាត់ចំនួនខ្លួនឯង -$", "callback_data": f"adm:csub:{uid}:{return_page}"}
            ],
            [
                {"text": "🔓 ដោះបង្កក" if frozen else "❄️ បង្កក Wallet", "callback_data": f"adm:frz:{uid}:{return_page}"},
                {"text": "🗑️ លុបគណនី (Delete)", "callback_data": f"adm:u_del_ask:{uid}:{return_page}"}
            ],
            [
                {"text": "⬅️ បញ្ជីអតិថិជន", "callback_data": f"adm:users:{return_page}"},
                {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}
            ]
        ]
    }
    return text, markup

def _apply_tg_wallet_adjust(user_id: str, delta: float, admin_label: str) -> tuple[bool, str, Optional[Dict[str, Any]]]:
    u = next((usr for usr in users if str(usr.get("id")) == str(user_id)), None)
    if not u:
        return False, "User not found.", None
    old_bal = float(u.get("balance") or 0.0)
    new_bal = round(max(0.0, old_bal + float(delta)), 2)
    actual_diff = round(new_bal - old_bal, 2)
    u["balance"] = new_bal
    save_users()
    if actual_diff > 0:
        asyncio.create_task(notify_customer_wallet_deposit(u, actual_diff))
    wallet_transactions.insert(0, {
        "id": "wtx_" + secrets.token_hex(4),
        "user_id": u["id"],
        "type": "deposit" if actual_diff >= 0 else "spend",
        "amount": abs(actual_diff),
        "order_id": "",
        "product": f"Admin Telegram {'Top-up' if actual_diff >= 0 else 'Deduction'} ({admin_label})",
        "date": datetime.now(timezone.utc).isoformat()
    })
    save_wallet_tx()
    sign = "+" if actual_diff >= 0 else "-"
    return True, f"{sign}${abs(actual_diff):.2f} USD applied to {u.get('username')} (New: ${new_bal:.2f})", u

async def handle_telegram_admin_callback(query: Dict[str, Any], token: str, data: str):
    query_id = query.get("id")
    msg = query.get("message") or {}
    chat_id = str(msg.get("chat", {}).get("id") or query.get("from", {}).get("id") or "")
    msg_id = msg.get("message_id")
    parts = data.split(":")
    sub = parts[1] if len(parts) > 1 else "home"

    from_user = query.get("from", {})
    admin_label = f"@{from_user['username']}" if from_user.get("username") else (from_user.get("first_name") or "Admin")
    status_note = ""

    if sub == "home":
        _clear_tg_admin_state(chat_id)
        text, markup = _build_tg_admin_home()
        await answer_callback_query(token, query_id, "Admin Panel refreshed")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub == "cat_acc":
        _clear_tg_admin_state(chat_id)
        text, markup = _build_tg_cat_accounts()
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub == "cat_ord":
        _clear_tg_admin_state(chat_id)
        text, markup = _build_tg_cat_orders()
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub == "cat_games":
        _clear_tg_admin_state(chat_id)
        text, markup = _build_tg_cat_games()
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub == "cat_settings":
        _clear_tg_admin_state(chat_id)
        text, markup = _build_tg_cat_settings()
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub == "users":
        page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        text, markup = _build_tg_users_page(page)
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub == "u":
        uid = parts[2] if len(parts) > 2 else ""
        ret_p = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        card = _build_tg_user_card(uid, ret_p)
        if not card:
            await answer_callback_query(token, query_id, "User not found.")
            return
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, card[0], card[1])

    elif sub == "adj" and len(parts) >= 4:
        uid = parts[2]
        ret_p = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
        try:
            delta = float(parts[3])
        except ValueError:
            await answer_callback_query(token, query_id, "Invalid amount.")
            return
        async with _tx_lock:
            ok, note, _ = _apply_tg_wallet_adjust(uid, delta, admin_label)
        if not ok:
            await answer_callback_query(token, query_id, note)
            return
        await answer_callback_query(token, query_id, f"✅ {note}")
        card = _build_tg_user_card(uid, ret_p)
        if card and msg_id:
            await edit_telegram_message(token, chat_id, msg_id, card[0], card[1])

    elif sub == "u_del_ask" and len(parts) >= 3:
        uid = parts[2]
        ret_p = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        u = next((usr for usr in users if str(usr.get("id")) == uid), None)
        if not u:
            await answer_callback_query(token, query_id, "User not found.")
            return
        await answer_callback_query(token, query_id, "")
        raw_uname = str(u.get("username") or "User")
        bal = float(u.get("balance") or 0.0)
        confirm_text = (
            f"⚠️ <b>[បញ្ជាក់ការលុបគណនីអតិថិជន / DELETE USER]</b>\n\n"
            f"តើអ្នកពិតជាចង់លុបគណនីនេះចោលមែនទេ?\n"
            f"👤 <b>ឈ្មោះ៖</b> <code>{html.escape(raw_uname, quote=False)}</code>\n"
            f"🆔 <b>User ID៖</b> <code>{html.escape(uid, quote=False)}</code>\n"
            f"💵 <b>សមតុល្យ Wallet៖</b> <code>${bal:.2f} USD</code>\n\n"
            f"🚨 <i>ចំណាំ៖ ទិន្នន័យគណនីនេះនឹងត្រូវលុបចេញពីប្រព័ន្ធជាអចិន្ត្រៃយ៍ មិនអាចត្រឡប់ក្រោយវិញបានឡើយ!</i>"
        )
        confirm_markup = {
            "inline_keyboard": [
                [{"text": f"🔴 បាទ/ចាស! លុបគណនី @{raw_uname} ចោល", "callback_data": f"adm:u_del_cfm:{uid}:{ret_p}"}],
                [{"text": "❌ ទេ! ត្រឡប់ក្រោយ (Cancel)", "callback_data": f"adm:u:{uid}:{ret_p}"}]
            ]
        }
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, confirm_text, confirm_markup)
        else:
            await send_telegram_direct_message(token, chat_id, confirm_text, confirm_markup)

    elif sub == "u_del_cfm" and len(parts) >= 3:
        uid = parts[2]
        ret_p = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        async with _tx_lock:
            idx = next((i for i, usr in enumerate(users) if str(usr.get("id")) == uid or str(usr.get("username")) == uid), -1)
            if idx == -1:
                await answer_callback_query(token, query_id, "រកមិនឃើញគណនីនេះទេ (ប្រហែលត្រូវបានលុបរួចហើយ)។")
                return
            deleted = users.pop(idx)
            save_users()
            del_uid = deleted.get("id")
            del_uname = str(deleted.get("username") or "").strip().lower()

            # 1. Invalidate all active sessions of the deleted user
            stale_tokens = [tok for tok, s in list(sessions.items()) if s.get("userId") == del_uid]
            for tok in stale_tokens:
                sessions.pop(tok, None)
            if stale_tokens:
                save_sessions()

            # 2. Flag and disconnect any orders associated with this deleted user so they cannot resurrect the account
            for o in orders:
                if o.get("user_id") == del_uid or (del_uname and str(o.get("roblox_username") or o.get("player_id") or "").strip().lower() == del_uname):
                    o["user_id"] = None
                    o["user_deleted_by_admin"] = True
            save_orders()
        del_name = str(deleted.get("username") or uid)
        await answer_callback_query(token, query_id, f"✅ បានលុបគណនី {del_name} ជោគជ័យ!")
        success_text = (
            f"🗑️ <b>[បានលុបគណនីជោគជ័យ / USER DELETED]</b>\n\n"
            f"គណនី <b>@{html.escape(del_name, quote=False)}</b> (ID: <code>{html.escape(uid, quote=False)}</code>) ត្រូវបានលុបចេញពីប្រព័ន្ធរួចរាល់ហើយ។"
        )
        users_txt, users_markup = _build_tg_users_page(ret_p)
        full_text = f"{success_text}\n\n{users_txt}"
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, full_text, users_markup)
        else:
            await send_telegram_direct_message(token, chat_id, full_text, users_markup)

    elif sub == "frz" and len(parts) >= 3:
        uid = parts[2]
        ret_p = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        async with _tx_lock:
            u = next((usr for usr in users if str(usr.get("id")) == uid), None)
            if not u:
                await answer_callback_query(token, query_id, "User not found.")
                return
            u["wallet_frozen"] = not bool(u.get("wallet_frozen"))
            save_users()
            st_lbl = "Frozen ❄️" if u["wallet_frozen"] else "Active ✅"
        await answer_callback_query(token, query_id, f"Wallet is now {st_lbl}")
        card = _build_tg_user_card(uid, ret_p)
        if card and msg_id:
            await edit_telegram_message(token, chat_id, msg_id, card[0], card[1])

    elif sub in ("find", "find_ord", "cadd", "csub", "promo_new", "blk_u", "blk_ip", "bcast"):
        uid = parts[2] if len(parts) > 2 else ""
        ret_p = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        if sub == "find":
            _set_tg_admin_state(chat_id, {"mode": "find"})
            prompt = "🔍 <b>ស្វែងរកអតិថិជន (Find User)</b>\nសូម Reply សារនេះដោយបញ្ជូន <b>User ID</b> (ឧ. <code>usr_...</code>), ឈ្មោះ Username ឬ Email:"
        elif sub == "find_ord":
            _set_tg_admin_state(chat_id, {"mode": "find_ord"})
            prompt = "🔎 <b>ស្វែងរក Order (Find Order)</b>\nសូម Reply សារនេះដោយបញ្ជូន <b>Order ID</b> (ឧ. <code>ORD-...</code> ឬ <code>SPIN...</code>):"
        elif sub == "cadd":
            _set_tg_admin_state(chat_id, {"mode": "cadd", "user_id": uid, "page": ret_p})
            prompt = f"✏️ <b>បញ្ចូលទឹកប្រាក់តាមចិត្ត</b>\nសូម Reply សារនេះដោយបញ្ជូនចំនួនទឹកប្រាក់ USD ដែលត្រូវ <b>បន្ថែម</b> ទៅកាន់ User <code>{html.escape(uid, quote=False)}</code> (ឧ. <code>25</code>):"
        elif sub == "csub":
            _set_tg_admin_state(chat_id, {"mode": "csub", "user_id": uid, "page": ret_p})
            prompt = f"✏️ <b>កាត់ទឹកប្រាក់តាមចិត្ត</b>\nសូម Reply សារនេះដោយបញ្ជូនចំនួនទឹកប្រាក់ USD ដែលត្រូវ <b>កាត់ចេញពី</b> User <code>{html.escape(uid, quote=False)}</code> (ឧ. <code>5</code>):"
        elif sub == "promo_new":
            _set_tg_admin_state(chat_id, {"mode": "promo_new"})
            prompt = "🎟️ <b>បង្កើតកូដបញ្ចុះតម្លៃថ្មី</b>\nសូម Reply សារនេះតាមទម្រង់ <code>CODE ចំនួន</code> (ឧ. <code>ROLEA10 10%</code> ឬ <code>SAVE5 $5</code>):"
        elif sub == "blk_u":
            _set_tg_admin_state(chat_id, {"mode": "blk_u"})
            prompt = "🚫 <b>ប្លុកឈ្មោះ (Block Username)</b>\nសូម Reply សារនេះដោយបញ្ជូនឈ្មោះ Roblox Username ដែលត្រូវ Blacklist:"
        elif sub == "blk_ip":
            _set_tg_admin_state(chat_id, {"mode": "blk_ip"})
            prompt = "🚫 <b>ប្លុកអាសយដ្ឋាន IP (Block IP)</b>\nសូម Reply សារនេះដោយបញ្ជូន IP Address ដែលត្រូវ Blacklist:"
        else:
            _set_tg_admin_state(chat_id, {"mode": "bcast"})
            prompt = "📢 <b>ផ្ញើសារ Broadcast ទៅកាន់អតិថិជនទាំងអស់</b>\nសូម Reply សារនេះនូវខ្លឹមសារដែលត្រូវផ្ញើជូនអតិថិជនទាំងអស់តាម Telegram:"
        await answer_callback_query(token, query_id, "")
        await send_telegram_direct_message(token, chat_id, prompt, {"force_reply": True, "selective": True})

    elif sub == "pending":
        page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        active_orders = [
            o for o in orders 
            if o.get("paid") 
            and not o.get("delivered") 
            and o.get("status") not in ("completed", "refunded", "expired")
            and o.get("type") != "wallet_topup" 
            and o.get("product_type") != "wallet" 
            and not str(o.get("order_id", "")).startswith("WLT")
            and not (o.get("package_id") in ("spin_reward", "scratch_reward", "box_reward") and not o.get("claim_submitted"))
        ]
        total = len(active_orders)
        if total == 0:
            text = "📦 <b>បញ្ជី Order កំពុងរង់ចាំ (PAID ONLY)</b>\n\n✅ គ្មាន Order បានបង់ប្រាក់ណាកំពុងរង់ចាំនៅពេលនេះទេ!"
            rows = [
                [{"text": "🔄 Refresh", "callback_data": "adm:pending:0"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]
            ]
        else:
            per_page = 5
            max_page = max(0, (total - 1) // per_page)
            page = max(0, min(page, max_page))
            slice_orders = active_orders[page * per_page : (page + 1) * per_page]

            lines = [
                f"📦 <b>បញ្ជី Order បានបង់ប្រាក់ / កំពុងរង់ចាំបាញ់</b>\n"
                f"ទំព័រ {page + 1}/{max_page + 1} · សរុប: {total} Order (បង់ប្រាក់រួច)\n"
            ]
            rows = []
            for idx, o in enumerate(slice_orders, start=page * per_page + 1):
                oid = str(o.get("order_id") or "")
                raw_c = str(o.get("roblox_username") or o.get("buyer_account") or "Customer")
                cust = html.escape(raw_c, quote=False)
                amt = float(o.get("amount") or 0)
                lines.append(f"{idx}. <code>{html.escape(oid, quote=False)}</code> — <code>{cust}</code> (${amt:.2f}) [🟢 PAID]")
                rows.append([
                    {"text": f"✅ {idx}. បាញ់រួច ({oid[:8]})", "callback_data": f"complete:{oid}"},
                    {"text": f"❌ បដិសេធ ({oid[:8]})", "callback_data": f"reject:{oid}"}
                ])

            nav = []
            if page > 0:
                nav.append({"text": "⬅️ ថយក្រោយ", "callback_data": f"adm:pending:{page - 1}"})
            if page < max_page:
                nav.append({"text": "បន្ទាប់ ➡️", "callback_data": f"adm:pending:{page + 1}"})
            if nav:
                rows.append(nav)

            rows.append([
                {"text": "🔄 Refresh", "callback_data": f"adm:pending:{page}"},
                {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}
            ])
            text = "\n".join(lines)
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, {"inline_keyboard": rows})

    elif sub == "stats":
        completed_orders = [o for o in orders if o.get("status") == "completed" or o.get("delivered")]
        paid_rev = sum(float(o.get("amount") or 0) for o in orders if o.get("paid") and o.get("status") != "refunded")
        text = (
            f"📊 <b>ស្ថិតិហាងសរុប (Store Statistics)</b>\n\n"
            f"📦 <b>ការកុម្ម៉ង់សរុប៖</b> {len(orders)} កុម្ម៉ង់\n"
            f"✅ <b>បាញ់ទំនិញរួចរាល់៖</b> {len(completed_orders)} កុម្ម៉ង់\n"
            f"💵 <b>ចំណូលលុយពិតដែលបានបង់៖</b> ${paid_rev:.2f} USD\n"
            f"👥 <b>អតិថិជនចុះឈ្មោះ៖</b> {len(users)} នាក់"
        )
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, {"inline_keyboard": [[{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]})

    elif sub == "daily_rep":
        text = build_daily_sales_report()
        markup = {"inline_keyboard": [
            [{"text": "🔄 Refresh របាយការណ៍", "callback_data": "adm:daily_rep"}],
            [{"text": "💾 Backup Data ចូល Telegram", "callback_data": "adm:backup_now"}],
            [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]
        ]}
        await answer_callback_query(token, query_id, "")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub == "backup_now":
        await answer_callback_query(token, query_id, "កំពុងបង្កើត File Backup...")
        ok = await send_telegram_data_backup(chat_id)
        if ok:
            await send_telegram_direct_message(token, chat_id, "✅ <b>បានផ្ញើឯកសារ Backup ចូល Telegram ជោគជ័យ!</b>", {"inline_keyboard": [[{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]})
        else:
            await send_telegram_direct_message(token, chat_id, "❌ <b>ការផ្ញើ Backup បរាជ័យ។</b>")

    elif sub in ("spin", "spin_tog", "spin_slices", "spin_pre", "spw_ed") or sub.startswith("spin_p"):
        status_note = ""
        if sub == "spin_tog":
            spin_data["enabled"] = not bool(spin_data.get("enabled", True))
            save_spin_data()
            status_note = f"Spin Wheel ត្រូវបាន {'បើកដំណើរការ 🟢' if spin_data['enabled'] else 'បិទដំណើរការ ⛔'}"
            await answer_callback_query(token, query_id, status_note)
        elif sub.startswith("spin_p") and len(parts) >= 3:
            try:
                p_val = float(parts[2])
                if p_val > 0:
                    spin_data["spin_price_usd"] = round(p_val, 2)
                    save_spin_data()
                    status_note = f"✅ តម្លៃ Spin ត្រូវបានដាក់ ${p_val:.2f} USD"
                    await answer_callback_query(token, query_id, status_note)
            except ValueError:
                await answer_callback_query(token, query_id, "តម្លៃមិនត្រឹមត្រូវ។")
        elif sub == "spin_pre" and len(parts) >= 3:
            pre = parts[2]
            slices = spin_data.get("slices", [])
            if pre == "hard":
                preset_weights = {"sl_1": 80.0, "sl_2": 12.0, "sl_3": 5.0, "sl_4": 2.0, "sl_5": 0.7, "sl_6": 0.2, "sl_7": 0.08, "sl_8": 0.02}
                status_note = "🛡️ បានកំណត់ Thank You 80% (កម្រិតតឹង/ការពារការខាត) ជោគជ័យ!"
            elif pre == "mid":
                preset_weights = {"sl_1": 60.0, "sl_2": 22.0, "sl_3": 11.0, "sl_4": 5.0, "sl_5": 1.4, "sl_6": 0.4, "sl_7": 0.15, "sl_8": 0.05}
                status_note = "⚖️ បានកំណត់ Thank You 60% (កម្រិតមធ្យម) ជោគជ័យ!"
            else:
                preset_weights = {"sl_1": 40.0, "sl_2": 32.0, "sl_3": 17.0, "sl_4": 7.0, "sl_5": 2.5, "sl_6": 1.0, "sl_7": 0.4, "sl_8": 0.1}
                status_note = "🎁 បានកំណត់ Thank You 40% (កម្រិតងាយឈ្នះ) ជោគជ័យ!"

            for s in slices:
                sid = s.get("id")
                if sid in preset_weights:
                    s["weight"] = preset_weights[sid]
            save_spin_data()
            await answer_callback_query(token, query_id, status_note)
        elif sub == "spin_slices":
            await answer_callback_query(token, query_id, "")
            st_txt, st_markup = _build_tg_spin_slices_picker()
            if msg_id:
                await edit_telegram_message(token, chat_id, msg_id, st_txt, st_markup)
            return
        elif sub == "spw_ed" and len(parts) >= 3:
            sid = parts[2]
            slices = spin_data.get("slices", [])
            target = next((s for s in slices if s.get("id") == sid), None)
            if not target:
                await answer_callback_query(token, query_id, "រកមិនឃើញរង្វាន់នេះទេ។")
                return
            _set_tg_admin_state(chat_id, {"mode": "spin_w_set", "slice_id": sid})
            t_lbl = target.get("label", sid)
            t_w = float(target.get("weight", 0))
            prompt = (
                f"✏️ <b>កំណត់ទម្ងន់ (Weight) សម្រាប់៖ {t_lbl}</b>\n\n"
                f"• ទម្ងន់បច្ចុប្បន្ន៖ <code>{t_w:g}</code>\n\n"
                f"សូម Reply សារនេះដោយបញ្ចូលទម្ងន់ថ្មី (Weight):\n"
                f"• ឧទាហរណ៍ <code>70</code> (ប្រសិនបើចង់ឱ្យចេញញឹកញាប់)\n"
                f"• ឧទាហរណ៍ <code>10</code> (ប្រសិនបើចង់ឱ្យចេញមធ្យម)\n"
                f"• ឧទាហរណ៍ <code>0.5</code> (ប្រសិនបើចង់ឱ្យកម្រចេញ)"
            )
            await answer_callback_query(token, query_id, "")
            await send_telegram_direct_message(token, chat_id, prompt, {"force_reply": True, "selective": True})
            return
        else:
            await answer_callback_query(token, query_id, "")

        text, markup = _build_tg_spin_card(status_note)
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub in ("scratch", "sc_tog", "sc_free_tog", "sc_p", "sc_p_custom", "sc_fmax_menu", "sc_fmax", "sc_reset_stats", "sc_pre", "sc_winners"):
        status_note = ""
        if sub == "sc_tog":
            scratch_data["enabled"] = not scratch_data.get("enabled", True)
            save_scratch_data()
            st = "បើកដំណើរការ (ON) 🟢" if scratch_data["enabled"] else "បិទដំណើរការ (OFF) ⛔"
            status_note = f"✅ Scratch Card ត្រូវបាន {st}"
            await answer_callback_query(token, query_id, f"Scratch: {st}")
        elif sub == "sc_free_tog":
            scratch_data["daily_free_scratch_enabled"] = not scratch_data.get("daily_free_scratch_enabled", True)
            save_scratch_data()
            st = "បើក (ON) 🟢" if scratch_data["daily_free_scratch_enabled"] else "បិទ (OFF) ⛔"
            status_note = f"✅ កាត Free ប្រចាំថ្ងៃត្រូវបាន {st}"
            await answer_callback_query(token, query_id, f"Daily Free: {st}")
        elif sub == "sc_p" and len(parts) >= 3:
            try:
                np = round(float(parts[2]), 2)
                scratch_data["card_price_usd"] = np
                save_scratch_data()
                status_note = f"✅ បានប្តូរតម្លៃសំបុត្រទៅ៖ ${np:.2f} USD"
                await answer_callback_query(token, query_id, f"Price: ${np:.2f}")
            except Exception:
                await answer_callback_query(token, query_id, "Invalid price")
        elif sub == "sc_p_custom":
            await answer_callback_query(token, query_id, "")
            _set_tg_admin_state(chat_id, {"mode": "scratch_price"})
            c_price = float(scratch_data.get("card_price_usd", 0.25))
            c_txt = (
                "✏️ <b>កំណត់តម្លៃកាតកោស Scratch Card តាមចិត្ត៖</b>\n\n"
                f"• តម្លៃបច្ចុប្បន្ន៖ <code>${c_price:.2f} USD</code>\n\n"
                "👉 សូម Reply ឬវាយបញ្ចូលតម្លៃថ្មីគិតជា USD (ឧទាហរណ៍៖ <code>0.35</code> ឬ <code>1.50</code>)៖"
            )
            c_markup = {"inline_keyboard": [
                [{"text": "⬅️ ត្រឡប់ទៅ Scratch", "callback_data": "adm:scratch"}],
                [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]
            ]}
            if msg_id:
                await edit_telegram_message(token, chat_id, msg_id, c_txt, c_markup)
            return
        elif sub == "sc_fmax_menu":
            await answer_callback_query(token, query_id, "")
            cur_max = int(scratch_data.get("daily_free_scratch_max_robux", 10))
            fmax_text = (
                "🎁 <b>កំណត់រង្វាន់ Robux អតិបរមាសម្រាប់កាត Free ប្រចាំថ្ងៃ៖</b>\n\n"
                f"• បច្ចុប្បន្ន៖ <b>{cur_max} R$</b>\n\n"
                "<i>(នៅពេលកោសកាត Free ប្រចាំថ្ងៃ អ្នកលេងអាចឈ្នះច្រើនបំផុតត្រឹមចំនួននេះ មិនអាចត្រូវរង្វាន់ធំលើសនេះឡើយ)</i>\n\n"
                "សូមចុចជ្រើសរើសចំនួន Robux អតិបរមា៖"
            )
            fmax_markup = {"inline_keyboard": [
                [
                    {"text": f"{'✅ ' if cur_max == 0 else ''}0 R$ (Thanks Only)", "callback_data": "adm:sc_fmax:0"},
                    {"text": f"{'✅ ' if cur_max == 10 else ''}10 R$", "callback_data": "adm:sc_fmax:10"}
                ],
                [
                    {"text": f"{'✅ ' if cur_max == 25 else ''}25 R$", "callback_data": "adm:sc_fmax:25"},
                    {"text": f"{'✅ ' if cur_max == 50 else ''}50 R$", "callback_data": "adm:sc_fmax:50"}
                ],
                [
                    {"text": f"{'✅ ' if cur_max == 100 else ''}100 R$", "callback_data": "adm:sc_fmax:100"},
                    {"text": f"{'✅ ' if cur_max == 500 else ''}500 R$ (No Limit)", "callback_data": "adm:sc_fmax:500"}
                ],
                [{"text": "⬅️ ត្រឡប់ទៅ Scratch", "callback_data": "adm:scratch"}]
            ]}
            if msg_id:
                await edit_telegram_message(token, chat_id, msg_id, fmax_text, fmax_markup)
            return
        elif sub == "sc_fmax" and len(parts) >= 3:
            try:
                new_max = int(parts[2])
                scratch_data["daily_free_scratch_max_robux"] = new_max
                save_scratch_data()
                status_note = f"✅ បានកំណត់ Free Max Robux ទៅ៖ {new_max} R$"
                await answer_callback_query(token, query_id, f"Max Free: {new_max} R$")
            except Exception:
                await answer_callback_query(token, query_id, "Error")
        elif sub == "sc_reset_stats":
            scratch_data["total_cards_scratched"] = 0
            scratch_data["total_revenue_usd"] = 0.0
            scratch_data["total_robux_awarded"] = 0
            scratch_data["total_scratched"] = 0
            scratch_data["total_free_scratched"] = 0
            scratch_data["total_paid_scratched"] = 0
            scratch_data["total_robux_won"] = 0
            scratch_data["total_usd_spent"] = 0.0
            save_scratch_data()
            status_note = "🔄 បាន Reset ស្ថិតិ Scratch Card សរុបទៅ 0 រួចរាល់!"
            await answer_callback_query(token, query_id, "Stats Reset Done!")
        elif sub == "sc_pre" and len(parts) >= 3:
            pre = parts[2]
            prizes = scratch_data.get("prizes", [])
            if pre == "hard":
                for p in prizes:
                    r = int(p.get("robux", 0))
                    if r == 0: p["weight"] = 85.0
                    elif r <= 25: p["weight"] = 8.0
                    elif r <= 100: p["weight"] = 5.0
                    else: p["weight"] = 0.5
                status_note = "🔒 បានកំណត់ Preset: 85% Thank You (House Safe/ចំណេញខ្ពស់)"
            elif pre == "mid":
                for p in prizes:
                    r = int(p.get("robux", 0))
                    if r == 0: p["weight"] = 70.0
                    elif r <= 25: p["weight"] = 18.0
                    elif r <= 100: p["weight"] = 9.0
                    else: p["weight"] = 1.0
                status_note = "⚖️ បានកំណត់ Preset: 70% Thank You (មធ្យម/Balanced)"
            elif pre == "easy":
                for p in prizes:
                    r = int(p.get("robux", 0))
                    if r == 0: p["weight"] = 50.0
                    elif r <= 25: p["weight"] = 28.0
                    elif r <= 100: p["weight"] = 16.0
                    else: p["weight"] = 3.0
                status_note = "🎉 បានកំណត់ Preset: 50% Thank You (ងាយឈ្នះ/Promo Event)"
            save_scratch_data()
            await answer_callback_query(token, query_id, status_note)
        elif sub == "sc_winners":
            await answer_callback_query(token, query_id, "")
            hist = scratch_data.get("history", [])
            win_hist = [h for h in hist if int(h.get("robux", 0)) > 0]
            if not win_hist:
                w_text = (
                    "🎫 <b>[ប្រវត្តិអ្នកឈ្នះកាតកោស SCRATCH WINNERS]</b>\n\n"
                    "<i>មិនទាន់មានអ្នកកោសឈ្នះ Robux នៅឡើយទេ។</i>"
                )
            else:
                lines = []
                for h in win_hist[:10]:
                    u = str(h.get("username") or "Player")
                    rb = int(h.get("robux", 0))
                    d = str(h.get("created_at", ""))[:16].replace("T", " ")
                    lines.append(f"• @{u}: <b>+{rb:,} R$</b> (<code>{d}</code>)")
                w_text = (
                    f"🎫 <b>[អ្នកឈ្នះកាតកោស SCRATCH WINNERS ({len(win_hist)})]</b>\n\n"
                    + "\n".join(lines)
                )
            w_markup = {"inline_keyboard": [
                [{"text": "⬅️ ត្រឡប់ទៅផ្ទាំង Scratch", "callback_data": "adm:scratch"}],
                [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]
            ]}
            if msg_id:
                await edit_telegram_message(token, chat_id, msg_id, w_text, w_markup)
            return
        else:
            await answer_callback_query(token, query_id, "")

        text, markup = _build_tg_admin_scratch(status_note)
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub.startswith("crash"):
        status_note = ""
        if sub == "crash_tog":
            crash_data["enabled"] = not crash_data.get("enabled", True)
            save_crash_data()
            st = "បើកដំណើរការ (ON)" if crash_data["enabled"] else "បិទដំណើរការ (OFF)"
            status_note = f"✅ Robux Crash ត្រូវបាន {st}!"
            await answer_callback_query(token, query_id, f"Crash: {st}")
        elif sub == "crash_reset_stats":
            crash_data["total_bets"] = 0
            crash_data["total_wagered_usd"] = 0.0
            crash_data["total_robux_awarded"] = 0
            crash_data["history"] = []
            save_crash_data()
            status_note = "🔄 បាន Reset ស្ថិតិ Robux Crash ទាំងអស់ទៅ 0 រួចរាល់!"
            await answer_callback_query(token, query_id, "Crash Stats Reset Done!")
        elif sub == "crash_sim":
            edge = float(crash_data.get("house_edge_pct", 6.0))
            max_m = float(crash_data.get("max_multiplier", 100.0))
            mults = [generate_crash_multiplier(edge, max_m) for _ in range(1000)]
            avg_m = sum(mults) / 1000.0
            status_note = f"📊 1,000 Rounds Sim: Avg Multiplier: {avg_m:.2f}x | Max: {max(mults):.2f}x | Edge: {edge}%"
            await answer_callback_query(token, query_id, f"Avg Mult: {avg_m:.2f}x")
        else:
            status_note = ""
            await answer_callback_query(token, query_id, "")

        text, markup = _build_tg_admin_crash(status_note)
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)
    elif sub.startswith("box"):
        status_note = ""
        if sub == "box_tog":
            box_data["enabled"] = not box_data.get("enabled", True)
            save_box_data()
            st = "បើកដំណើរការ (ON)" if box_data["enabled"] else "បិទដំណើរការ (OFF)"
            status_note = f"✅ Mystery Box ត្រូវបាន {st}!"
            await answer_callback_query(token, query_id, f"Mystery Box: {st}")
        elif sub == "box_reset_stats":
            box_data["total_boxes_opened"] = 0
            box_data["total_revenue_usd"] = 0.0
            box_data["total_robux_awarded"] = 0
            box_data["history"] = []
            save_box_data()
            status_note = "🔄 បាន Reset ស្ថិតិ Mystery Box ទាំងអស់ទៅ 0 រួចរាល់!"
            await answer_callback_query(token, query_id, "Stats Reset Done!")
        elif sub.startswith("box_sim") and len(parts) >= 3:
            cid = parts[2]
            cinfo = box_data.get("cases", {}).get(cid, {})
            price = float(cinfo.get("price_usd", 0.20))
            cost_r = float(box_data.get("cost_per_1k_robux_usd", 4.0)) / 1000.0
            tot_r = sum(int(roll_mystery_box(cid).get("robux", 0)) for _ in range(1000))
            sim_rev = 1000 * price
            sim_cost = tot_r * cost_r
            prof = sim_rev - sim_cost
            status_note = f"📊 1,000 {cinfo.get('name', cid)}: ចំណូល ${sim_rev:.2f} | Robux: {tot_r:,} R$ (${sim_cost:.2f}) | ចំណេញសុទ្ធ: ${prof:.2f}"
            await answer_callback_query(token, query_id, f"Profit: ${prof:.2f}")
        elif sub.startswith("box_view") and len(parts) >= 3:
            cid = parts[2]
            await answer_callback_query(token, query_id, "")
            c_text, c_markup = _build_tg_admin_box_case(cid)
            if msg_id:
                await edit_telegram_message(token, chat_id, msg_id, c_text, c_markup)
            return
        else:
            status_note = ""
            await answer_callback_query(token, query_id, "")

        text, markup = _build_tg_admin_box(status_note)
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

    elif sub in ("games", "gtog"):
        if sub == "gtog" and len(parts) >= 3:
            gid = parts[2]
            if gid in games:
                games[gid]["enabled"] = not games[gid].get("enabled", True)
                save_games()
                await answer_callback_query(token, query_id, f"{games[gid].get('name', gid)} គឺ {'បើក 🟢' if games[gid]['enabled'] else 'បិទ ⛔'}")
            else:
                await answer_callback_query(token, query_id, "រកមិនឃើញហ្គេមនេះទេ។")
        else:
            await answer_callback_query(token, query_id, "")
        rows = []
        for gid, g in games.items():
            en = g.get("enabled", True)
            gname = str(g.get("name") or gid)
            rows.append([{"text": f"{'🟢' if en else '⛔'} {gname} ({'បើក' if en else 'បិទ'})", "callback_data": f"adm:gtog:{gid}"}])
        rows.append([{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}])
        text = "🎮 <b>ស្ថានភាពហ្គេម (ចុចលើប៊ូតុងដើម្បី បិទ/បើក)</b>"
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, {"inline_keyboard": rows})

    elif sub in ("bot", "bot_sync", "bot_add", "bot_view", "bot_tog", "bot_sync1", "bot_del"):
        status_note = ""
        bid = parts[2] if len(parts) > 2 else ""

        if sub == "bot_sync":
            await answer_callback_query(token, query_id, "កំពុង Sync ឆែកស្តុក Robux គ្រប់ Bot…")
            sr = await sync_all_bots_balance()
            sync_package_stock_with_inventory()
            status_note = "✅ បាន Sync ជាមួយគ្រប់ Bot ជោគជ័យ!" if sr.get("ok") else f"⚠️ Sync: {sr.get('error', 'បរាជ័យ')}"
            text, markup = _build_tg_stock_card(status_note)
        elif sub == "bot_add":
            _set_tg_admin_state(chat_id, {"mode": "bot_cookie_add"})
            prompt = (
                "➕ <b>បន្ថែម ROBLOX BOT & COOKIE ថ្មី</b>\n\n"
                "សូម <b>Reply (ឆ្លើយតប)</b> សារនេះដោយផ្ញើកូដ <code>.ROBLOSECURITY</code> cookie របស់ Bot ថ្មី (Bot B / Bot C…):\n\n"
                "<i>🔐 ប្រព័ន្ធនឹងធ្វើការផ្ទៀងផ្ទាត់ឈ្មោះ និង Live Robux Funds ដោយស្វ័យប្រវត្ត។</i>"
            )
            await answer_callback_query(token, query_id, "")
            await send_telegram_direct_message(token, chat_id, prompt, {"force_reply": True, "selective": True})
            return
        elif sub == "bot_view":
            await answer_callback_query(token, query_id, "")
            text, markup = _build_tg_bot_view(bid)
        elif sub == "bot_tog":
            target = _find_tg_bot(bid)
            if target:
                target["enabled"] = not target.get("enabled", True)
                target["status"] = "active" if target["enabled"] else "disabled"
                save_inventory()
                sync_package_stock_with_inventory()
                bname = target.get("name") or "Bot"
                is_on = target["enabled"]
                st_label = "បើកដំណើរការ (ON) 🟢" if is_on else "បិទដំណើរការ (OFF) ⛔"
                await answer_callback_query(token, query_id, f"{bname} គឺ {st_label}")
                status_note = f"✅ បាន{'បើក' if is_on else 'បិទ'} {bname} ({st_label}) រួចរាល់!"
                text, markup = _build_tg_stock_card(status_note)
            else:
                await answer_callback_query(token, query_id, "រកមិនឃើញ Bot នេះទេ។")
                text, markup = _build_tg_stock_card()
        elif sub == "bot_sync1":
            target = _find_tg_bot(bid)
            if target:
                await answer_callback_query(token, query_id, f"កំពុង Sync {target.get('name')}…")
                s_res = await sync_single_bot(target)
                save_inventory()
                sync_package_stock_with_inventory()
                status_note = f"✅ បាន Sync {target.get('name')} ជោគជ័យ! ({target.get('group_funds', 0):,} R$)" if s_res.get("ok") else f"⚠️ Sync: {s_res.get('error')}"
                text, markup = _build_tg_bot_view(bid, status_note)
            else:
                await answer_callback_query(token, query_id, "រកមិនឃើញ Bot នេះទេ។")
                text, markup = _build_tg_stock_card()
        elif sub == "bot_del":
            target = _find_tg_bot(bid)
            bots = inventory.get("bots", [])
            inventory["bots"] = [b for b in bots if b is not target]
            save_inventory()
            sync_package_stock_with_inventory()
            bname = target.get("name") if target else "Bot"
            await answer_callback_query(token, query_id, f"🗑️ បានលុប {bname} រួចរាល់!")
            text, markup = _build_tg_stock_card(f"🗑️ បានលុប {bname} ចេញពីប្រព័ន្ធរួចរាល់!")
        else:
            await answer_callback_query(token, query_id, "")
            text, markup = _build_tg_stock_card(status_note)

        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)
        else:
            await send_telegram_direct_message(token, chat_id, text, markup)

    elif sub == "mute_stock_alert":
        inventory["telegram_alert_enabled"] = False
        save_inventory()
        await answer_callback_query(token, query_id, "🔕 បានបិទ Low Stock Alert ជោគជ័យ!")
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, "🔕 <b>ការដាស់តឿនស្តុក Robux (Low Stock Alert) ត្រូវបានបិទដំណើរការ (Muted) រួចរាល់។</b>\nលោកអ្នកអាចបើកវាឡើងវិញតាម Admin Panel បានគ្រប់ពេល។", {"inline_keyboard": [[{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]})

    elif sub in ("fsale", "fstog", "fstime"):
        if sub == "fstog":
            flash_sale["enabled"] = not flash_sale.get("enabled", False)
            if flash_sale["enabled"]:
                rem = get_flash_sale_remaining_seconds()
                if rem <= 0:
                    next_24h = datetime.now(timezone(timedelta(hours=7))) + timedelta(hours=24)
                    flash_sale["end_time"] = next_24h.isoformat()
            save_flash_sale()
            await answer_callback_query(token, query_id, f"Flash Sale ត្រូវបាន {'បើក' if flash_sale['enabled'] else 'បិទ'}")
        elif sub == "fstime" and len(parts) >= 3:
            try:
                hrs = int(parts[2])
            except Exception:
                hrs = 24
            next_t = datetime.now(timezone(timedelta(hours=7))) + timedelta(hours=hrs)
            flash_sale["end_time"] = next_t.isoformat()
            flash_sale["enabled"] = True
            save_flash_sale()
            await answer_callback_query(token, query_id, f"បានកំណត់ម៉ោងបញ្ចប់ Flash Sale (+{hrs}h)")
        else:
            await answer_callback_query(token, query_id, "")

        fs_active = is_flash_sale_active()
        fs_rem = get_flash_sale_remaining_seconds()
        fs_h = fs_rem // 3600
        fs_m = (fs_rem % 3600) // 60
        st_label = f"🟢 បើកដំណើរការ (នៅសល់ {fs_h}h {fs_m}m)" if fs_active else "⛔ បិទដំណើរការ (OFF)"
        deals_cnt = len(flash_sale.get("deals", {}))
        end_display = flash_sale.get("end_time") or "មិនទាន់កំណត់"

        fs_text = (
            "⚡ <b>[គ្រប់គ្រង FLASH SALE & COUNTDOWN TIMER]</b>\n\n"
            f"<b>ស្ថានភាព៖</b> {st_label}\n"
            f"🏷️ <b>ចំណងជើង៖</b> {html.escape(flash_sale.get('title', 'FLASH SALE'), quote=False)}\n"
            f"📦 <b>កញ្ចប់ក្នុង Deal៖</b> {deals_cnt} កញ្ចប់\n"
            f"🕒 <b>ពេលបញ្ចប់៖</b> <code>{html.escape(str(end_display), quote=False)}</code>\n\n"
            "👇 <i>ជ្រើសរើសពាក្យបញ្ជាខាងក្រោម៖</i>"
        )
        fs_rows = [
            [{"text": f"{'⛔ បិទ Flash Sale' if fs_active else '⚡ បើក Flash Sale ភ្លាមៗ'}", "callback_data": "adm:fstog"}],
            [
                {"text": "🕒 កំណត់ +2 ម៉ោង", "callback_data": "adm:fstime:2"},
                {"text": "🕒 កំណត់ +6 ម៉ោង", "callback_data": "adm:fstime:6"}
            ],
            [
                {"text": "🕒 កំណត់ +24 ម៉ោង", "callback_data": "adm:fstime:24"},
                {"text": "🕒 កំណត់ +48 ម៉ោង", "callback_data": "adm:fstime:48"}
            ],
            [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]
        ]
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, fs_text, {"inline_keyboard": fs_rows})
        return

    elif sub in ("promos", "ptog", "pauto", "pgen"):
        if sub == "pauto":
            await answer_callback_query(token, query_id, "")
            rows = [
                [{"text": "✨ បញ្ចុះ 10% (Auto)", "callback_data": "adm:pgen:p10"}, {"text": "✨ បញ្ចុះ 20% (Auto)", "callback_data": "adm:pgen:p20"}],
                [{"text": "💵 បញ្ចុះ $1.00 USD (Auto)", "callback_data": "adm:pgen:f1"}, {"text": "💵 បញ្ចុះ $2.00 USD (Auto)", "callback_data": "adm:pgen:f2"}],
                [{"text": "🔙 ថយក្រោយ (Promo Codes)", "callback_data": "adm:promos:0"}]
            ]
            text = (
                "🎟️ <b>[AUTO GENERATE PROMO CODE]</b>\n\n"
                "👇 ជ្រើសរើសប្រភេទបញ្ចុះតម្លៃដើម្បីបង្កើតកូដ Promo ដោយស្វ័យប្រវត្តិតែម្ដង (ចុចភ្លាម បង្កើតភ្លាម):"
            )
            if msg_id:
                await edit_telegram_message(token, chat_id, msg_id, text, {"inline_keyboard": rows})
            return
        elif sub == "pgen" and len(parts) >= 3:
            gen_type = parts[2]
            if gen_type == "p10":
                ptype, val, max_u, min_s, prefix, d_label = "percentage", 10.0, 50, 0.0, "ROLEA10", "10%"
            elif gen_type == "p20":
                ptype, val, max_u, min_s, prefix, d_label = "percentage", 20.0, 30, 0.0, "ROLEA20", "20%"
            elif gen_type == "f1":
                ptype, val, max_u, min_s, prefix, d_label = "fixed", 1.0, 50, 3.0, "SAVE1", "$1.00 USD"
            elif gen_type == "f2":
                ptype, val, max_u, min_s, prefix, d_label = "fixed", 2.0, 30, 5.0, "SAVE2", "$2.00 USD"
            else:
                ptype, val, max_u, min_s, prefix, d_label = "percentage", 10.0, 50, 0.0, "ROLEA", "10%"

            new_code = generate_unique_promo_code(prefix)
            new_p = {
                "id": "cpn_" + secrets.token_hex(4),
                "code": new_code,
                "type": ptype,
                "value": val,
                "min_spend": min_s,
                "max_uses": max_u,
                "used_count": 0,
                "enabled": True,
                "description": f"Auto-generated {d_label} discount"
            }
            coupons.insert(0, new_p)
            save_coupons()
            await answer_callback_query(token, query_id, f"បានបង្កើតកូដ {new_code} ជោគជ័យ!")
            res_rows = [
                [{"text": "✨ បង្កើតកូដ Auto ថែមទៀត", "callback_data": "adm:pauto"}],
                [{"text": "🎟️ មើលកូដទាំងអស់", "callback_data": "adm:promos:0"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]
            ]
            res_text = (
                "🎉 <b>[ជោគជ័យ - បានបង្កើតកូដ PROMO AUTO]</b>\n\n"
                f"🎟️ កូដ Promo (ចុច Copy): <code>{new_code}</code>\n"
                f"🏷️ ប្រភេទ: <b>{d_label}</b>\n"
                f"💵 លក្ខខណ្ឌចំណាយអប្បបរមា: <b>${min_s:.2f} USD</b>\n"
                f"👥 ចំនួនប្រើប្រាស់បាន: <b>{max_u} ដង</b>\n"
                "🟢 ស្ថានភាព: <b>បើកដំណើរការ (Active)</b>"
            )
            if msg_id:
                await edit_telegram_message(token, chat_id, msg_id, res_text, {"inline_keyboard": res_rows})
            return

        page = 0
        if sub == "ptog" and len(parts) >= 3:
            pid = parts[2]
            cp = next((c for c in coupons if c.get("id") == pid or c.get("code") == pid), None)
            if cp:
                cp["enabled"] = not cp.get("enabled", True)
                save_coupons()
                await answer_callback_query(token, query_id, f"កូដ {cp['code']} ត្រូវបាន {'បើក' if cp['enabled'] else 'បិទ'}")
            else:
                await answer_callback_query(token, query_id, "រកមិនឃើញ Promo code នេះទេ។")
        else:
            page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
            await answer_callback_query(token, query_id, "")
        per_p = 6
        max_p = max(0, (len(coupons) - 1) // per_p)
        page = max(0, min(page, max_p))
        sl = coupons[page * per_p : (page + 1) * per_p]
        rows = []
        for c in sl:
            en = c.get("enabled", True)
            val_str = f"${c.get('value')}" if c.get("type") == "fixed" else f"{c.get('value')}%"
            st_badge = "🟢" if en else "⛔"
            rows.append([{"text": f"{st_badge} {c.get('code')} ({val_str}) · ប្រើ {c.get('used_count', 0)} ដង", "callback_data": f"adm:ptog:{c.get('id')}"}])
        nav = []
        if page > 0:
            nav.append({"text": "⬅️ ថយក្រោយ", "callback_data": f"adm:promos:{page - 1}"})
        if page < max_p:
            nav.append({"text": "➡️ បន្ទាប់", "callback_data": f"adm:promos:{page + 1}"})
        if nav:
            rows.append(nav)
        rows.append([{"text": "✨ Auto-Generate Promo (បង្កើតកូដ Auto)", "callback_data": "adm:pauto"}])
        rows.append([{"text": "➕ បង្កើតកូដ Promo ថ្មី (បញ្ចូលដៃ)", "callback_data": "adm:promo_new"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}])
        text = f"🎟️ <b>កូដបញ្ចុះតម្លៃ Promo Codes ({len(coupons)})</b>\n👇 ចុចលើកូដដើម្បី បិទ/បើក:"
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, {"inline_keyboard": rows})

    elif sub in ("blk", "unblk"):
        if sub == "unblk" and len(parts) >= 4:
            btype, bval = parts[2], ":".join(parts[3:])
            if btype == "u":
                blacklist["blocked_users"] = [x for x in blacklist.get("blocked_users", []) if x != bval]
            elif btype == "ip":
                blacklist["blocked_ips"] = [x for x in blacklist.get("blocked_ips", []) if x != bval]
            save_blacklist()
            await answer_callback_query(token, query_id, f"🔓 បានដោះប្លុក {bval}")
        else:
            await answer_callback_query(token, query_id, "")
        bu = blacklist.get("blocked_users", [])
        bi = blacklist.get("blocked_ips", [])
        rows = []
        for u_blk in bu[:4]:
            rows.append([{"text": f"🔓 ដោះប្លុកឈ្មោះ៖ {u_blk}", "callback_data": f"adm:unblk:u:{u_blk}"}])
        for ip_blk in bi[:4]:
            rows.append([{"text": f"🔓 ដោះប្លុក IP៖ {ip_blk}", "callback_data": f"adm:unblk:ip:{ip_blk}"}])
        rows.append([{"text": "➕ ប្លុកឈ្មោះ Username", "callback_data": "adm:blk_u"}, {"text": "➕ ប្លុកអាសយដ្ឋាន IP", "callback_data": "adm:blk_ip"}])
        rows.append([{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}])
        text = f"🚫 <b>ការគ្រប់គ្រង Blacklist</b>\n\n<b>ឈ្មោះដែលបានប្លុក៖</b> {len(bu)}\n<b>IP ដែលបានប្លុក៖</b> {len(bi)}\n\nចុចលើឈ្មោះ ឬ IP ដើម្បីដោះប្លុក៖"
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, {"inline_keyboard": rows})

    elif sub in ("store_ctrl", "maint_tog"):
        if sub == "maint_tog":
            settings["maintenance_mode"] = not bool(settings.get("maintenance_mode", False))
            save_settings()
            await answer_callback_query(token, query_id, f"Maintenance Mode: {'បើក 🛠️' if settings['maintenance_mode'] else 'បិទ 🟢'}")
        else:
            await answer_callback_query(token, query_id, "")
        maint = bool(settings.get("maintenance_mode", False))
        text = (
            f"📢 <b>ការគ្រប់គ្រងហាង និងផ្សាយដំណឹង (Broadcast)</b>\n\n"
            f"<b>ស្ថានភាពហាង៖</b> {'🛠️ កំពុងជួសជុល (Maintenance ON)' if maint else '🟢 ដំណើរការធម្មតា (Online)'}\n\n"
            f"សូមជ្រើសរើសប៊ូតុងខាងក្រោមដើម្បី បិទ/បើក របៀបជួសជុល ឬផ្ញើសារដំណឹងទៅអតិថិជនទាំងអស់៖"
        )
        markup = {
            "inline_keyboard": [
                [{"text": "🟢 បើកដំណើរការហាង (Online)" if maint else "🛠️ ដាក់ហាងជួសជុល (Maintenance)", "callback_data": "adm:maint_tog"}],
                [{"text": "📢 ផ្ញើសារដំណឹង (Broadcast)", "callback_data": "adm:bcast"}],
                [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]
            ]
        }
        if msg_id:
            await edit_telegram_message(token, chat_id, msg_id, text, markup)

def process_reward_claim_reject(order: Dict[str, Any]) -> tuple[bool, str]:
    """
    Rejects a spin or scratch reward claim WITHOUT refunding money into user wallet.
    Resets the claim state so the user can re-submit their Roblox username/details.
    """
    if order.get("delivered") or order.get("status") == "completed":
        return False, "រង្វាន់នេះបានបាញ់រួចរាល់ហើយ មិនអាចបដិសេធបានទេ។"

    order["claim_submitted"] = False
    order["rejected"] = True
    order["status"] = "paid"
    order["step"] = "rejected_resubmit"
    order["delivered"] = False
    order["telegram_alerted"] = False
    order["rejected_at"] = datetime.now(timezone.utc).isoformat()
    order["label"] = f"Claim Rejected by Admin ({order.get('robux_amount', 0)} R$) — User can re-submit (@{order.get('roblox_username', '')})"
    save_orders()
    return True, "បានបដិសេធសំណើ (មិនបង្វិលលុយទេ ហើយអនុញ្ញាតឱ្យអតិថិជន Submit ឈ្មោះម្តងទៀត)"

def process_order_refund(order: Dict[str, Any]) -> tuple[bool, str, Optional[Dict[str, Any]]]:
    """
    Marks order as refunded.
    If order was paid by an existing user: credits their existing wallet.
    If order was paid by a guest (no user_id): automatically creates a Rolea User Account & Wallet,
    deposits the refunded amount into it, and links the order so the guest can 1-click claim it!
    """
    global users, wallet_transactions, orders
    if order.get("package_id") in ("spin_reward", "scratch_reward", "box_reward"):
        ok_rej, rej_msg = process_reward_claim_reject(order)
        return ok_rej, rej_msg, None

    if order.get("status") == "refunded" and order.get("wallet_refunded"):
        return False, "Order ត្រូវបានសងប្រាក់វិញរួចហើយ។", None
    if order.get("delivered") or order.get("status") == "completed":
        return False, "Order បានបាញ់រួចរាល់ហើយ មិនអាចបដិសេធបានទេ។", None

    order["status"] = "refunded"
    order["step"] = "refunded"
    order["delivered"] = False
    order["label"] = "Order rejected and refunded to customer by Admin"

    amount = float(order.get("amount") or 0.0)
    target_user = None

    # 1. Check if order already has an explicitly linked registered user
    user_id = order.get("user_id")
    if user_id:
        target_user = next((u for u in users if u.get("id") == user_id), None)

    # 2. Check if player has an existing account in Rolea (by Roblox username, player_id, or buyer email)
    # "if user have account dont create account auto just add balance money"
    if not target_user and amount > 0 and order.get("paid"):
        raw_name = str(order.get("roblox_username") or order.get("player_id") or order.get("buyer_account") or "").strip()
        clean_uname = re.sub(r"[^a-zA-Z0-9_]", "", raw_name).lower()
        raw_email = str(order.get("email") or "").strip().lower()

        if clean_uname:
            target_user = next((u for u in users if u.get("username", "").strip().lower() == clean_uname), None)

        if not target_user and raw_email:
            target_user = next((u for u in users if u.get("email", "").strip().lower() == raw_email), None)

        if target_user:
            # Re-use existing account and credit the money directly
            order["user_id"] = target_user["id"]
            order["auto_created_user"] = False

    # 3. ONLY if player has NO existing account anywhere in Rolea -> auto-create a brand new account!
    if not target_user and amount > 0 and order.get("paid"):
        raw_name = str(order.get("roblox_username") or order.get("player_id") or order.get("buyer_account") or f"Guest_{order.get('order_id', '')[-4:]}").strip()
        base_uname = re.sub(r"[^a-zA-Z0-9_]", "", raw_name) or "RoleaGuest"
        candidate_uname = base_uname
        counter = 1
        while any(u.get("username", "").lower() == candidate_uname.lower() for u in users):
            candidate_uname = f"{base_uname}_{counter}"
            counter += 1

        new_uid = "usr_" + secrets.token_hex(6)
        avatar = order.get("avatar") or "/media/rolea-logo.webp"
        if (order.get("game") or "roblox") == "roblox" and order.get("player_id"):
            pid = order.get("player_id")
            if str(pid).isdigit():
                avatar = f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={pid}&size=150x150&format=Png&isCircular=true"

        target_user = {
            "id": new_uid,
            "username": candidate_uname,
            "email": "",
            "balance": 0.0,
            "avatar": avatar,
            "role": "user",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "auto_created_from_refund": True,
            "origin_order_id": order.get("order_id"),
            "claim_token": secrets.token_urlsafe(32)
        }
        users.append(target_user)
        order["user_id"] = new_uid
        order["auto_created_user"] = True

    # Credit the target user's wallet
    if target_user and amount > 0 and not order.get("wallet_refunded"):
        target_user["balance"] = round(float(target_user.get("balance", 0.0)) + amount, 2)
        order["wallet_refunded"] = True
        wallet_transactions.insert(0, {
            "id": "wtx_" + secrets.token_hex(4),
            "user_id": target_user["id"],
            "type": "deposit",
            "amount": amount,
            "order_id": order.get("order_id"),
            "product": f"Refund for Order #{order.get('order_id')}",
            "date": datetime.now(timezone.utc).isoformat()
        })
        save_users()
        save_wallet_tx()

    save_orders()
    return True, "Order refunded and credited to wallet", target_user

async def handle_telegram_callback_query(query: Dict[str, Any], token: str):
    query_id = query.get("id")
    data = query.get("data", "")
    from_user = query.get("from") or {}
    from_id = str(from_user.get("id") or "")
    from_uname = str(from_user.get("username") or "")
    msg = query.get("message") or {}
    msg_chat_id = str(msg.get("chat", {}).get("id") or "")

    if data.startswith("cust:"):
        await handle_telegram_customer_callback(query, token, data)
        return

    if not is_telegram_admin(from_id, from_uname, msg_chat_id):
        await answer_callback_query(token, query_id, "⛔ Unauthorized: Admin action only.", show_alert=True)
        return

    if data.startswith("adm:"):
        await handle_telegram_admin_callback(query, token, data)
        return

    parts = data.split(":")
    if len(parts) < 2:
        await answer_callback_query(token, query_id, "Invalid request data.")
        return

    action, order_id = parts[0], parts[1]
    async with _tx_lock:
        target_oid = str(order_id).strip().upper()
        order = next((o for o in orders if str(o.get("order_id", "")).strip().upper() in (target_oid, f"ORD-{target_oid}", target_oid.replace("ORD-", ""))), None)
        if not order:
            refreshed = load_json(DB_PATH, orders)
            if isinstance(refreshed, list):
                orders[:] = refreshed
                order = next((o for o in orders if str(o.get("order_id", "")).strip().upper() in (target_oid, f"ORD-{target_oid}", target_oid.replace("ORD-", ""))), None)
        if not order:
            await answer_callback_query(token, query_id, f"Order #{order_id} not found.")
            return

        now_ict = format_ict_time()
        g = games.get(order.get("game", "roblox"), {})
        game_name = html.escape(str(g.get("name") or order.get("game") or "Rolea Topup"), quote=False)
        raw_cust_acc = str(order.get("roblox_username") or order.get("username") or order.get("display_name") or "Customer")
        customer = html.escape(raw_cust_acc, quote=False)
        amount = f"{float(order.get('amount') or order.get('price') or 0):.2f}"
        pkg_name = html.escape(str(order.get("package") or f"{order.get('robux_amount', '')} {g.get('unit', 'Units')}".strip()), quote=False)
        from_user = query.get("from", {})
        raw_admin = f"@{from_user['username']}" if from_user.get("username") else (from_user.get("first_name") or "Admin")
        admin_name = html.escape(str(raw_admin), quote=False)

        if action == "complete":
            if order.get("status") == "refunded":
                await answer_callback_query(token, query_id, f"⚠️ Order #{order_id} ត្រូវបានសងប្រាក់វិញរួចហើយ។")
                return
            order["paid"] = True
            order["delivered"] = True
            order["status"] = "completed"
            order["step"] = "delivered"
            order["label"] = "Order fulfilled and confirmed by Admin via Telegram"
            try:
                deduct_inventory_on_deliver(order)
            except Exception as eInv:
                print("Inventory deduction error:", eInv)
            save_orders()
            asyncio.create_task(notify_customer_order_completed(order))

            await answer_callback_query(token, query_id, f"✅ Order #{order_id} បានបាញ់រួចរាល់!")

            updated_text = (
                f"✅ <b>[ORDER COMPLETED BY ADMIN]</b>\n"
                f"🏪 <b>Store:</b> {html.escape(str(settings.get('store_name', 'Rolea Topup')), quote=False)}\n"
                f"🆔 <b>Order ID:</b> <code>{html.escape(str(order.get('order_id') or ''), quote=False)}</code>\n"
                f"🎮 <b>Game:</b> {game_name}\n"
                f"👤 <b>Account (ចុច Copy):</b> <code>{html.escape(raw_cust_acc, quote=False)}</code>\n"
                f"📦 <b>Package:</b> {pkg_name}\n"
                f"💵 <b>Amount:</b> ${amount} USD\n"
                f"🎉 <b>Status:</b> COMPLETED &amp; DELIVERED\n"
                f"👮 <b>Action By:</b> {admin_name}\n"
                f"🕒 <b>Action Time:</b> {now_ict}"
            )
            if query.get("message"):
                msg = query["message"]
                await edit_telegram_message(token, msg["chat"]["id"], msg["message_id"], updated_text)

        elif action == "b2g_reorder":
            if order.get("delivered"):
                await answer_callback_query(token, query_id, "✅ Order នេះបានបញ្ចូលរួចរាល់ហើយ!", show_alert=True)
                return
            if order.get("provider") == "vngzz" or str(order.get("game") or "") in ("b2g_vngzz_robux_send", "b2g_vngzz_freefire_like"):
                res = await fulfill_vngzz_robux_order(order)
            else:
                res = await fulfill_bay2game_order(order, is_reorder=True)
            if res.get("ok"):
                order["delivered"] = True
                order["status"] = "delivered"
                save_orders()
                api_id = res.get("vngzz_order_id") or res.get("bay2game_order_id") or "-"
                await answer_callback_query(token, query_id, "✅ Reorder ជោគជ័យ!", show_alert=True)
                if query.get("message"):
                    msg = query["message"]
                    await edit_telegram_message(
                        token, msg["chat"]["id"], msg["message_id"],
                        f"✅ <b>[REORDER SUCCESS]</b>\n🆔 <b>Order ID:</b> <code>{target_oid}</code>\n🔗 <b>API Order ID:</b> <code>{api_id}</code>\n🕒 <b>Action Time:</b> {now_ict}"
                    )
            else:
                await answer_callback_query(token, query_id, f"❌ {str(res.get('error') or 'Reorder failed')[:160]}", show_alert=True)

        elif action == "reject":
            is_reward_claim = order.get("package_id") in ("spin_reward", "scratch_reward", "box_reward", "crash_reward")
            if is_reward_claim:
                ok_rej, rej_msg = process_reward_claim_reject(order)
                if not ok_rej:
                    await answer_callback_query(token, query_id, f"⚠️ {rej_msg}")
                    return
                asyncio.create_task(notify_customer_order_refunded(order))
                await answer_callback_query(token, query_id, f"⚠️ បានបដិសេធសំណើបើករង្វាន់! មិនបង្វិលលុយទេ ហើយអនុញ្ញាតឱ្យអតិថិជន Submit ម្តងទៀត។")

                rob_amt = int(order.get("robux_amount", 0))
                reward_type_name = {
                    "spin_reward": "កងបង្វិល (Spin Reward)",
                    "scratch_reward": "កាតកោស (Scratch Reward)",
                    "box_reward": "ប្រអប់សំណាង (Mystery Box)",
                    "crash_reward": "កាំជ្រួច (Robux Crash)"
                }.get(order.get("package_id"), "រង្វាន់ពិសេស (Game Reward)")
                updated_text = (
                    f"❌ <b>[សំណើបើករង្វាន់ត្រូវបានបដិសេធ (REJECTED)]</b>\n"
                    f"🏪 <b>ហាង៖</b> {html.escape(str(settings.get('store_name', 'Rolea Topup')), quote=False)}\n"
                    f"🆔 <b>Order ID:</b> <code>{html.escape(str(order.get('order_id') or ''), quote=False)}</code>\n"
                    f"🎮 <b>ប្រភេទ៖</b> {reward_type_name}\n"
                    f"👤 <b>ឈ្មោះ Roblox ដាក់ស្នើ៖</b> <code>@{html.escape(raw_cust_acc, quote=False)}</code>\n"
                    f"🎁 <b>រង្វាន់៖</b> <b>+{rob_amt:,} Robux</b>\n"
                    f"🚫 <b>លទ្ធផល៖</b> បានបដិសេធ (មិនបង្វិលប្រាក់ — អនុញ្ញាតឱ្យអតិថិជន Submit ឈ្មោះម្តងទៀត)\n"
                    f"👮 <b>រៀបចំដោយ Admin៖</b> {admin_name}\n"
                    f"🕒 <b>ពេលវេលា៖</b> {now_ict}"
                )
                if query.get("message"):
                    msg = query["message"]
                    await edit_telegram_message(token, msg["chat"]["id"], msg["message_id"], updated_text)
            else:
                ok_ref, ref_msg, ref_user = process_order_refund(order)
                if not ok_ref:
                    await answer_callback_query(token, query_id, f"⚠️ {ref_msg}")
                    return
                asyncio.create_task(notify_customer_order_refunded(order))

                uname_note = f" (@{ref_user['username']})" if ref_user else ""
                await answer_callback_query(token, query_id, f"⚠️ Order #{order_id} បានបដិសេធ & សងប្រាក់ចូល Wallet{uname_note}!")

                updated_text = (
                    f"❌ <b>[ការកុម្ម៉ង់ត្រូវបានបដិសេធ & សងប្រាក់វិញ]</b>\n"
                    f"🏪 <b>ហាង៖</b> {html.escape(str(settings.get('store_name', 'Rolea Topup')), quote=False)}\n"
                    f"🆔 <b>Order ID:</b> <code>{html.escape(str(order.get('order_id') or ''), quote=False)}</code>\n"
                    f"🎮 <b>ហ្គេម៖</b> {game_name}\n"
                    f"👤 <b>ឈ្មោះក្នុងហ្គេម (ចុច Copy)៖</b> <code>{html.escape(raw_cust_acc, quote=False)}</code>\n"
                    f"📦 <b>កញ្ចប់៖</b> {pkg_name}\n"
                    f"💵 <b>តម្លៃ៖</b> ${amount} USD\n"
                    f"💰 <b>បង្វិលសងចូល៖</b> Rolea Wallet{uname_note}\n"
                    f"🚫 <b>ស្ថានភាព៖</b> បដិសេធ និងសងប្រាក់វិញ (REFUNDED)\n"
                    f"👮 <b>រៀបចំដោយ Admin៖</b> {admin_name}\n"
                    f"🕒 <b>ពេលវេលា៖</b> {now_ict}"
                )
                if query.get("message"):
                    msg = query["message"]
                    await edit_telegram_message(token, msg["chat"]["id"], msg["message_id"], updated_text)

telegram_offset = 0
_last_daily_report_date = ""
_last_daily_backup_date = ""

async def process_telegram_update(update: Dict[str, Any], token: str):
    if not update or not isinstance(update, dict):
        return

    # Extract sender info early for security checks
    from_u = (update.get("message") or update.get("callback_query", {})).get("from", {})
    sender_id = str(from_u.get("id") or "")
    sender_uname = str(from_u.get("username") or "")

    # Security: check if sender or username is blacklisted
    blocked_tg = set(str(x).strip().lower() for x in blacklist.get("blocked_tg_users", []))
    if sender_id and (sender_id.lower() in blocked_tg or sender_uname.lower() in blocked_tg):
        # Silent drop: don't respond to blacklisted attacker
        return

    # Anti-Flood / Rate Limiting per Telegram User ID (Admin has NO LIMIT)
    if sender_id and not _check_telegram_rate_limit(sender_id, sender_uname):
        if "callback_query" in update:
            cb_id = update["callback_query"].get("id")
            if cb_id:
                asyncio.create_task(answer_callback_query(token, cb_id, "Please slow down.", show_alert=False))
        return

    if "callback_query" in update:
        async def _safe_cb_handler(cb_obj: Dict[str, Any], bot_tok: str):
            try:
                await handle_telegram_callback_query(cb_obj, bot_tok)
            except Exception as eCb:
                print(f"[handle_telegram_callback_query unhandled error]: {eCb}")
                q_id = cb_obj.get("id")
                if q_id:
                    await answer_callback_query(bot_tok, q_id, "⚠️ កំហុសដំណើរការ (Error processing request)", show_alert=True)
        asyncio.create_task(_safe_cb_handler(update["callback_query"], token))
    elif "message" in update:
        msg = update["message"]
        chat_id = str(msg.get("chat", {}).get("id"))
        chat_type = str(msg.get("chat", {}).get("type") or "private").lower()
        text = (msg.get("text") or "").strip()
        from_user = msg.get("from") or {}
        from_id = str(from_user.get("id") or "")
        from_uname = str(from_user.get("username") or "")
        reply_to = msg.get("reply_to_message") or {}
        reply_text = str(reply_to.get("text") or "")

        if text == "/admin" or text.startswith("/admin ") or text.startswith("/admin@"):
            if not is_telegram_admin(from_id, from_uname, chat_id):
                asyncio.create_task(record_unauthorized_bot_attempt(from_id, from_uname, chat_id, text))
                asyncio.create_task(send_telegram_direct_message(token, chat_id, "Access Denied: Admin authentication required."))
            elif chat_type != "private":
                # Security: prevent exposing admin console and customer data in public/shared groups
                warn_msg = (
                    "<b>[SECURITY NOTICE / សុវត្ថិភាព]</b>\n\n"
                    "ដើម្បីសុវត្ថិភាពទិន្នន័យអតិថិជន និងស្តុក ផ្ទាំងបញ្ជា <b>Admin Console</b> អាចដំណើរការបានតែក្នុង <b>Private Chat (សារផ្ទាល់ខ្លួន)</b> ជាមួយ Bot តែប៉ុណ្ណោះ។\n\n"
                    "សូមចុចប៊ូតុងខាងក្រោមដើម្បីបើកផ្ទាំងបញ្ជា Admin ក្នុង Private Chat៖"
                )
                markup = {"inline_keyboard": [[{"text": "បើក Admin ក្នុង Private Chat", "url": "https://t.me/RothzStore_bot?start=admin"}]]}
                asyncio.create_task(send_telegram_direct_message(token, chat_id, warn_msg, markup))
            else:
                _clear_tg_admin_state(chat_id)
                adm_text, adm_markup = _build_tg_admin_home()
                asyncio.create_task(send_telegram_direct_message(token, chat_id, adm_text, adm_markup))
        elif text == "/scratch" or text.startswith("/scratch ") or text.startswith("/scratch@"):
            if not is_telegram_admin(from_id, from_uname, chat_id):
                asyncio.create_task(record_unauthorized_bot_attempt(from_id, from_uname, chat_id, text))
                asyncio.create_task(send_telegram_direct_message(token, chat_id, "Access Denied: Admin authentication required."))
            else:
                arg = text[8:].strip().lower() if text.startswith("/scratch ") else ""
                if arg == "on":
                    scratch_data["enabled"] = True
                    save_scratch_data()
                    sc_txt, sc_markup = _build_tg_admin_scratch("✅ Golden Scratch Card ត្រូវបានបើកដំណើរការ (ON)!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                elif arg == "off":
                    scratch_data["enabled"] = False
                    save_scratch_data()
                    sc_txt, sc_markup = _build_tg_admin_scratch("⛔ Golden Scratch Card ត្រូវបានបិទដំណើរការ (OFF)!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                elif arg == "free on":
                    scratch_data["daily_free_scratch_enabled"] = True
                    save_scratch_data()
                    sc_txt, sc_markup = _build_tg_admin_scratch("✅ កាត Free ប្រចាំថ្ងៃត្រូវបានបើក (ON)!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                elif arg == "free off":
                    scratch_data["daily_free_scratch_enabled"] = False
                    save_scratch_data()
                    sc_txt, sc_markup = _build_tg_admin_scratch("⛔ កាត Free ប្រចាំថ្ងៃត្រូវបានបិទ (OFF)!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                elif arg.startswith("price "):
                    try:
                        p_val = round(float(arg[6:].strip().replace("$", "")), 2)
                        if p_val <= 0: raise ValueError()
                        scratch_data["card_price_usd"] = p_val
                        save_scratch_data()
                        sc_txt, sc_markup = _build_tg_admin_scratch(f"✅ បានប្តូរតម្លៃសំបុត្រទៅ៖ ${p_val:.2f} USD")
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                    except Exception:
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ទម្រង់តម្លៃមិនត្រឹមត្រូវ ឧទាហរណ៍៖ <code>/scratch price 0.25</code>"))
                elif arg.startswith("max "):
                    try:
                        m_val = int(arg[4:].strip())
                        scratch_data["daily_free_scratch_max_robux"] = m_val
                        save_scratch_data()
                        sc_txt, sc_markup = _build_tg_admin_scratch(f"✅ បានកំណត់ Daily Free Max Robux ទៅ៖ {m_val} R$")
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                    except Exception:
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ទម្រង់មិនត្រឹមត្រូវ ឧទាហរណ៍៖ <code>/scratch max 25</code>"))
                elif arg.startswith("cooldown "):
                    try:
                        cd_val = int(arg[9:].strip())
                        scratch_data["daily_free_scratch_cooldown_hours"] = cd_val
                        save_scratch_data()
                        sc_txt, sc_markup = _build_tg_admin_scratch(f"✅ បានកំណត់ Daily Free Cooldown ទៅ៖ {cd_val} ម៉ោង")
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                    except Exception:
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ទម្រង់មិនត្រឹមត្រូវ ឧទាហរណ៍៖ <code>/scratch cooldown 24</code>"))
                elif arg.startswith("preset "):
                    p_type = arg[7:].strip()
                    prizes = scratch_data.get("prizes", [])
                    if p_type == "hard":
                        for p in prizes:
                            r = int(p.get("robux", 0))
                            if r == 0: p["weight"] = 85.0
                            elif r <= 25: p["weight"] = 8.0
                            elif r <= 100: p["weight"] = 5.0
                            else: p["weight"] = 0.5
                        save_scratch_data()
                        sc_txt, sc_markup = _build_tg_admin_scratch("🔒 បានកំណត់ Preset: 85% Thank You (House Safe/ចំណេញខ្ពស់)")
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                    elif p_type == "mid":
                        for p in prizes:
                            r = int(p.get("robux", 0))
                            if r == 0: p["weight"] = 70.0
                            elif r <= 25: p["weight"] = 18.0
                            elif r <= 100: p["weight"] = 9.0
                            else: p["weight"] = 1.0
                        save_scratch_data()
                        sc_txt, sc_markup = _build_tg_admin_scratch("⚖️ បានកំណត់ Preset: 70% Thank You (មធ្យម/Balanced)")
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                    elif p_type == "easy":
                        for p in prizes:
                            r = int(p.get("robux", 0))
                            if r == 0: p["weight"] = 50.0
                            elif r <= 25: p["weight"] = 28.0
                            elif r <= 100: p["weight"] = 16.0
                            else: p["weight"] = 3.0
                        save_scratch_data()
                        sc_txt, sc_markup = _build_tg_admin_scratch("🎉 បានកំណត់ Preset: 50% Thank You (ងាយឈ្នះ/Promo Event)")
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                    else:
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ Preset មិនត្រឹមត្រូវ។ ជ្រើសរើស៖ <code>/scratch preset hard</code>, <code>mid</code>, ឬ <code>easy</code>"))
                elif arg == "reset":
                    scratch_data["total_cards_scratched"] = 0
                    scratch_data["total_revenue_usd"] = 0.0
                    scratch_data["total_robux_awarded"] = 0
                    scratch_data["total_scratched"] = 0
                    scratch_data["total_free_scratched"] = 0
                    scratch_data["total_paid_scratched"] = 0
                    scratch_data["total_robux_won"] = 0
                    scratch_data["total_usd_spent"] = 0.0
                    save_scratch_data()
                    sc_txt, sc_markup = _build_tg_admin_scratch("🔄 បាន Reset ស្ថិតិ Scratch Card សរុបទៅ 0 រួចរាល់!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                else:
                    sc_txt, sc_markup = _build_tg_admin_scratch()
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
        elif text == "/crash" or text.startswith("/crash ") or text.startswith("/crash@") or text == "/rocket":
            if not is_telegram_admin(from_id, from_uname, chat_id):
                asyncio.create_task(record_unauthorized_bot_attempt(from_id, from_uname, chat_id, text))
                asyncio.create_task(send_telegram_direct_message(token, chat_id, "Access Denied: Admin authentication required."))
            else:
                arg = text.split(" ", 1)[1].strip().lower() if " " in text else ""
                if arg == "on":
                    crash_data["enabled"] = True
                    save_crash_data()
                    c_txt, c_markup = _build_tg_admin_crash("✅ Robux Crash ត្រូវបានបើកដំណើរការ (ON)!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, c_txt, c_markup))
                elif arg == "off":
                    crash_data["enabled"] = False
                    save_crash_data()
                    c_txt, c_markup = _build_tg_admin_crash("⛔ Robux Crash ត្រូវបានបិទដំណើរការ (OFF)!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, c_txt, c_markup))
                elif arg.startswith("edge "):
                    try:
                        eval_pct = round(float(arg.split()[1]), 1)
                        crash_data["house_edge_pct"] = max(1.0, min(25.0, eval_pct))
                        save_crash_data()
                        c_txt, c_markup = _build_tg_admin_crash(f"✅ បានកំណត់ House Edge: {crash_data['house_edge_pct']}%")
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, c_txt, c_markup))
                    except Exception:
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ទម្រង់មិនត្រឹមត្រូវ ឧទាហរណ៍៖ <code>/crash edge 6.0</code>"))
                elif arg == "reset":
                    crash_data["total_bets"] = 0
                    crash_data["total_wagered_usd"] = 0.0
                    crash_data["total_robux_awarded"] = 0
                    crash_data["history"] = []
                    save_crash_data()
                    c_txt, c_markup = _build_tg_admin_crash("🔄 បាន Reset ស្ថិតិ Robux Crash ទាំងអស់ទៅ 0 រួចរាល់!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, c_txt, c_markup))
                else:
                    c_txt, c_markup = _build_tg_admin_crash()
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, c_txt, c_markup))
        elif text == "/box" or text.startswith("/box ") or text.startswith("/box@") or text == "/mysterybox" or text.startswith("/mysterybox "):
            if not is_telegram_admin(from_id, from_uname, chat_id):
                asyncio.create_task(record_unauthorized_bot_attempt(from_id, from_uname, chat_id, text))
                asyncio.create_task(send_telegram_direct_message(token, chat_id, "Access Denied: Admin authentication required."))
            else:
                arg = text.split(" ", 1)[1].strip().lower() if " " in text else ""
                if arg == "on":
                    box_data["enabled"] = True
                    save_box_data()
                    bx_txt, bx_markup = _build_tg_admin_box("✅ Mystery Box ត្រូវបានបើកដំណើរការ (ON)!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, bx_txt, bx_markup))
                elif arg == "off":
                    box_data["enabled"] = False
                    save_box_data()
                    bx_txt, bx_markup = _build_tg_admin_box("⛔ Mystery Box ត្រូវបានបិទដំណើរការ (OFF)!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, bx_txt, bx_markup))
                elif arg.startswith("price "):
                    p_parts = arg.split()
                    if len(p_parts) >= 3 and p_parts[1] in box_data.get("cases", {}):
                        try:
                            cid = p_parts[1]
                            pval = round(float(p_parts[2].replace("$", "")), 2)
                            box_data["cases"][cid]["price_usd"] = pval
                            save_box_data()
                            bx_txt, bx_markup = _build_tg_admin_box(f"✅ បានប្តូរតម្លៃ {cid.title()} Case ទៅ៖ ${pval:.2f} USD")
                            asyncio.create_task(send_telegram_direct_message(token, chat_id, bx_txt, bx_markup))
                        except Exception:
                            asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ទម្រង់មិនត្រឹមត្រូវ ឧទាហរណ៍៖ <code>/box price bronze 0.25</code>"))
                    else:
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ឧទាហរណ៍៖ <code>/box price bronze 0.25</code> ឬ <code>/box price diamond 3.00</code>"))
                elif arg == "reset":
                    box_data["total_boxes_opened"] = 0
                    box_data["total_revenue_usd"] = 0.0
                    box_data["total_robux_awarded"] = 0
                    box_data["history"] = []
                    save_box_data()
                    bx_txt, bx_markup = _build_tg_admin_box("🔄 បាន Reset ស្ថិតិ Mystery Box ទាំងអស់ទៅ 0 រួចរាល់!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, bx_txt, bx_markup))
                else:
                    bx_txt, bx_markup = _build_tg_admin_box()
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, bx_txt, bx_markup))

        elif text in ("/testbug", "/test_bug", "/bugtest") or text.startswith("/testbug"):
            if not is_telegram_admin(from_id, from_uname, chat_id):
                asyncio.create_task(record_unauthorized_bot_attempt(from_id, from_uname, chat_id, text))
                asyncio.create_task(send_telegram_direct_message(token, chat_id, "Access Denied: Admin authentication required."))
            else:
                asyncio.create_task(send_telegram_direct_message(token, chat_id, "⏳ <i>កំពុងផ្ញើសារសាកល្បង Bug Alert ទៅកាន់គ្រុប Monitor log Rolea (-1004361070205)…</i>"))
                ok = await send_bug_alert_telegram(
                    title="Manual Test Bug Alert",
                    error_msg="Testing website bug alert dispatch to Monitor log Rolea group (-1004361070205).",
                    path="/testbug",
                    method="TELEGRAM_CMD",
                    client_ip=f"Admin @{from_uname or from_id}",
                    extra_info={"Triggered By": f"@{from_uname}" if from_uname else from_id, "Status": "System Fully Operational"},
                    severity="WARNING"
                )
                if ok:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, "✅ <b>បានផ្ញើសារសាកល្បង Bug Alert ចូលគ្រុប Monitor log Rolea (<code>-1004361070205</code>) រួចរាល់!</b>"))
                else:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, "⚠️ <b>ការផ្ញើ Bug Alert បរាជ័យ។ សូមពិនិត្យសិទ្ធិរបស់ Bot ក្នុងគ្រុប។</b>"))
        elif is_telegram_admin(from_id, from_uname, chat_id) and text and not text.startswith("/"):
            st_info = _pop_tg_admin_state(chat_id)
            if not st_info and reply_text:
                if "ស្វែងរកអតិថិជន" in reply_text or "Find User" in reply_text:
                    st_info = {"mode": "find"}
                elif "ស្វែងរក Order" in reply_text or "Find Order" in reply_text:
                    st_info = {"mode": "find_ord"}
                elif "បញ្ចូលទឹកប្រាក់" in reply_text:
                    m = re.search(r'usr_[a-zA-Z0-9]+', reply_text)
                    st_info = {"mode": "cadd", "user_id": m.group(0) if m else "", "page": 0}
                elif "កាត់ទឹកប្រាក់" in reply_text:
                    m = re.search(r'usr_[a-zA-Z0-9]+', reply_text)
                    st_info = {"mode": "csub", "user_id": m.group(0) if m else "", "page": 0}
                elif "កូដបញ្ចុះតម្លៃ" in reply_text:
                    st_info = {"mode": "promo_new"}
                elif "ប្លុកឈ្មោះ" in reply_text:
                    st_info = {"mode": "blk_u"}
                elif "ប្លុកអាសយដ្ឋាន IP" in reply_text:
                    st_info = {"mode": "blk_ip"}
                elif "Broadcast" in reply_text:
                    st_info = {"mode": "bcast"}
                elif "Spin" in reply_text:
                    st_info = {"mode": "spin_w_set"}
                elif "Scratch" in reply_text:
                    st_info = {"mode": "scratch_price"}
                elif "Cookie" in reply_text or ".ROBLOSECURITY" in reply_text:
                    st_info = {"mode": "bot_cookie_add"}

            if not st_info:
                clean_t = text.strip()
                if clean_t.lower().startswith("usr_"):
                    st_info = {"mode": "find"}
                elif clean_t.upper().startswith(("ORD-", "WLT-", "SPIN-", "BOX-", "CRASH-", "PRE-", "PR", "SCRATCH")):
                    st_info = {"mode": "find_ord"}
                elif "@" in clean_t and "." in clean_t and " " not in clean_t:
                    st_info = {"mode": "find"}

            if not st_info:
                return

            mode = st_info.get("mode")
            if mode == "find":
                global users
                q_low = text.strip().lower()
                found = next((usr for usr in users if str(usr.get("id", "")).lower() == q_low or str(usr.get("username", "")).lower() == q_low or str(usr.get("email", "")).lower() == q_low), None)
                if not found:
                    found = next((usr for usr in users if q_low in str(usr.get("id", "")).lower() or q_low in str(usr.get("username", "")).lower()), None)
                if not found:
                    fresh_u = load_json(USERS_PATH, None)
                    if fresh_u and isinstance(fresh_u, list):
                        users = fresh_u
                        found = next((usr for usr in users if str(usr.get("id", "")).lower() == q_low or str(usr.get("username", "")).lower() == q_low or str(usr.get("email", "")).lower() == q_low), None)
                        if not found:
                            found = next((usr for usr in users if q_low in str(usr.get("id", "")).lower() or q_low in str(usr.get("username", "")).lower()), None)
                if found:
                    card = _build_tg_user_card(str(found.get("id")), 0)
                    if card:
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, card[0], card[1]))
                else:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, f"❌ រកមិនឃើញអតិថិជនណាត្រូវនឹង <code>{html.escape(text, quote=False)}</code> ទេ។", {"inline_keyboard": [[{"text": "🔍 សាកល្បងម្តងទៀត", "callback_data": "adm:find"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}))
            elif mode in ("cadd", "csub"):
                uid = st_info.get("user_id", "")
                ret_p = int(st_info.get("page") or 0)
                try:
                    amt_val = float(text.replace("$", "").strip())
                    if amt_val <= 0 or not math.isfinite(amt_val):
                        raise ValueError()
                except ValueError:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ចំនួនទឹកប្រាក់មិនត្រឹមត្រូវ។ សូមបញ្ចូលលេខវិជ្ជមាន (ឧ. <code>10</code>)។", {"inline_keyboard": [[{"text": "⬅️ ត្រឡប់ទៅកាន់ User", "callback_data": f"adm:u:{uid}:{ret_p}"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}))
                    return
                delta = amt_val if mode == "cadd" else -amt_val
                async with _tx_lock:
                    ok, note, _ = _apply_tg_wallet_adjust(uid, delta, "Admin")
                if ok:
                    card = _build_tg_user_card(uid, ret_p)
                    if card:
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, f"✅ <b>{html.escape(note, quote=False)}</b>\n\n{card[0]}", card[1]))
                else:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, f"❌ {html.escape(note, quote=False)}"))
            elif mode == "spin_w_set":
                sid = st_info.get("slice_id")
                try:
                    clean_txt = text.replace(",", "").strip()
                    val = float(clean_txt)
                    if val < 0 or not math.isfinite(val):
                        raise ValueError()
                except ValueError:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ទម្ងន់ Weight ត្រូវតែជាលេខវិជ្ជមាន (ឧ. <code>70</code> ឬ <code>15.5</code>)។", {"inline_keyboard": [[{"text": "⬅️ ត្រឡប់ក្រោយ", "callback_data": "adm:spin_slices"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}))
                    return

                slices = spin_data.get("slices", [])
                sl = next((s for s in slices if s.get("id") == sid), None)
                if sl:
                    sl["weight"] = round(val, 2)
                    save_spin_data()
                    st_txt, st_markup = _build_tg_spin_card(f"✅ បានកំណត់ទម្ងន់ <b>{sl.get('label')}</b> ទៅជា <b>{val:g}</b> ជោគជ័យ!")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, st_txt, st_markup))
                else:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ រកមិនឃើញរង្វាន់នេះទេ។", {"inline_keyboard": [[{"text": "⬅️ ត្រឡប់ក្រោយ", "callback_data": "adm:spin_slices"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}))
            elif mode == "scratch_price":
                try:
                    p_val = round(float(text.replace("$", "").strip()), 2)
                    if p_val <= 0 or not math.isfinite(p_val):
                        raise ValueError()
                    scratch_data["card_price_usd"] = p_val
                    save_scratch_data()
                    sc_txt, sc_markup = _build_tg_admin_scratch(f"✅ បានកំណត់តម្លៃសំបុត្រ Scratch Card ទៅ៖ ${p_val:.2f} USD")
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, sc_txt, sc_markup))
                except Exception:
                    asyncio.create_task(send_telegram_direct_message(
                        token, chat_id,
                        "❌ តម្លៃមិនត្រឹមត្រូវ។ សូមបញ្ចូលលេខវិជ្ជមាន (ឧទាហរណ៍៖ <code>0.25</code> ឬ <code>1.00</code>)។",
                        {"inline_keyboard": [[{"text": "⬅️ ត្រឡប់ទៅ Scratch", "callback_data": "adm:scratch"}]]}
                    ))
            elif mode == "bot_cookie_add":
                clean_c = text.strip()
                if clean_c.startswith(".ROBLOSECURITY="):
                    clean_c = clean_c[len(".ROBLOSECURITY="):].strip()
                if not clean_c or len(clean_c) < 50:
                    asyncio.create_task(send_telegram_direct_message(
                        token, chat_id,
                        "❌ <b>Cookie មិនត្រឹមត្រូវ!</b>\nសូមផ្ញើកូដ <code>.ROBLOSECURITY</code> cookie ពេញលេញ។",
                        {"inline_keyboard": [[{"text": "🔄 សាកល្បងម្ដងទៀត", "callback_data": "adm:bot_add"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}
                    ))
                    return

                asyncio.create_task(send_telegram_direct_message(token, chat_id, "⏳ <i>កំពុងផ្ទៀងផ្ទាត់ Cookie ជាមួយ Roblox Server…</i>"))

                header_cookie = f".ROBLOSECURITY={clean_c}"
                try:
                    async with httpx.AsyncClient(timeout=10.0) as cl:
                        r_auth = await cl.get("https://users.roblox.com/v1/users/authenticated", headers={"Cookie": header_cookie, "User-Agent": "Mozilla/5.0"})
                        if r_auth.status_code != 200:
                            asyncio.create_task(send_telegram_direct_message(
                                token, chat_id,
                                f"❌ <b>Cookie មិនត្រឹមត្រូវ ឬផុតកំណត់ (HTTP {r_auth.status_code})!</b>\nសូមចម្លង .ROBLOSECURITY ថ្មីពី Browser។",
                                {"inline_keyboard": [[{"text": "🔄 សាកល្បងម្ដងទៀត", "callback_data": "adm:bot_add"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}
                            ))
                            return
                        u_data = r_auth.json()
                        uid = u_data.get("id")
                        uname = u_data.get("name")
                        disp = u_data.get("displayName")

                        avatar = "/media/rolea-logo.webp"
                        try:
                            r_th = await cl.get(f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={uid}&size=150x150&format=Png&isCircular=true")
                            if r_th.status_code == 200 and r_th.json().get("data"):
                                avatar = r_th.json()["data"][0].get("imageUrl") or avatar
                        except Exception:
                            pass

                        funds = 0
                        try:
                            rc = await cl.get(f"https://economy.roblox.com/v1/users/{uid}/currency", headers={"Cookie": header_cookie, "User-Agent": "Mozilla/5.0"})
                            if rc.status_code == 200:
                                funds = int(rc.json().get("robux", 0))
                        except Exception:
                            pass

                        bots = inventory.get("bots", [])
                        existing = next((b for b in bots if b.get("roblox_user_id") == uid), None)
                        if existing:
                            existing["cookie"] = _encrypt_secret(clean_c)
                            existing["group_funds"] = funds
                            existing["status"] = "active"
                            existing["last_synced"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            bot_name = existing.get("name") or "Bot"
                        else:
                            bot_name = f"Bot {chr(65 + len(bots))}"
                            new_b = {
                                "id": "bot_" + str(int(time.time() * 1000)),
                                "name": bot_name,
                                "enabled": True,
                                "roblox_user_id": uid,
                                "roblox_username": uname,
                                "display_name": disp,
                                "avatar_url": avatar,
                                "group_id": "",
                                "group_name": "",
                                "cookie": _encrypt_secret(clean_c),
                                "group_funds": funds,
                                "status": "active",
                                "last_synced": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            }
                            bots.append(new_b)

                        inventory["bots"] = bots
                        save_inventory()
                        sync_package_stock_with_inventory()

                        st_txt, st_markup = _build_tg_stock_card(f"🎉 <b>ភ្ជាប់ជោគជ័យ!</b> បានបន្ថែម <b>{bot_name}</b> (@{uname}) ជាមួយ <code>{funds:,} R$</code>។")
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, st_txt, st_markup))
                except Exception as ex:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, f"❌ បរាជ័យក្នុងការតភ្ជាប់៖ {ex}"))
            elif mode == "find_ord":
                global orders
                q_ord = text.strip().lstrip("#").upper()
                ord_obj = next((o for o in orders if str(o.get("order_id", "")).upper() in (q_ord, f"ORD-{q_ord}") or q_ord in str(o.get("order_id", "")).upper()), None)
                if not ord_obj:
                    fresh_orders = load_json(DB_PATH, None)
                    if fresh_orders and isinstance(fresh_orders, list):
                        orders = fresh_orders
                        ord_obj = next((o for o in orders if str(o.get("order_id", "")).upper() in (q_ord, f"ORD-{q_ord}") or q_ord in str(o.get("order_id", "")).upper()), None)
                if not ord_obj:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, f"❌ រកមិនឃើញ Order <code>{html.escape(text, quote=False)}</code> ទេ។", {"inline_keyboard": [[{"text": "🔎 សាកល្បងម្តងទៀត", "callback_data": "adm:find_ord"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}))
                else:
                    oid = str(ord_obj.get("order_id") or "")
                    raw_cust = str(ord_obj.get("roblox_username") or ord_obj.get("buyer_account") or "Customer")
                    cust = html.escape(raw_cust, quote=False)
                    pkg = html.escape(str(ord_obj.get("package") or "—"), quote=False)
                    amt = float(ord_obj.get("amount") or 0)
                    st = str(ord_obj.get("status") or "pending").upper()
                    is_paid = bool(ord_obj.get("paid"))
                    paid_badge = "🟢 បានបង់ប្រាក់រួច (PAID)" if is_paid else "⏳ មិនទាន់បង់ប្រាក់ (UNPAID)"
                    o_txt = (
                         f"🔎 <b>ព័ត៌មានលម្អិតអំពីការកុម្ម៉ង់ (Order Details)</b>\n\n"
                         f"🆔 <b>Order ID (ចុច Copy)៖</b> <code>{html.escape(oid, quote=False)}</code>\n"
                         f"👤 <b>ឈ្មោះក្នុងហ្គេម (ចុច Copy)៖</b> <code>{html.escape(raw_cust, quote=False)}</code>\n"
                         f"📦 <b>កញ្ចប់៖</b> {pkg}\n"
                         f"💵 <b>តម្លៃ៖</b> ${amt:.2f} USD\n"
                         f"💳 <b>ការទូទាត់៖</b> {paid_badge}\n"
                         f"📌 <b>ស្ថានភាព៖</b> {st}"
                    )
                    o_rows = []
                    if is_paid and ord_obj.get("status") not in ("completed", "refunded"):
                        o_rows.append([{"text": "✅ បាញ់រួចរាល់ (Complete)", "callback_data": f"complete:{oid}"}, {"text": "❌ បដិសេធ & សងប្រាក់ (Reject)", "callback_data": f"reject:{oid}"}])
                    o_rows.append([{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}])
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, o_txt, {"inline_keyboard": o_rows}))
            elif mode == "promo_new":
                parts_p = text.strip().split()
                if len(parts_p) < 2:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ទម្រង់មិនត្រឹមត្រូវ: <code>CODE 10%</code> ឬ <code>CODE $5</code>", {"inline_keyboard": [[{"text": "🎟️ Promo Codes", "callback_data": "adm:promos:0"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}))
                else:
                    p_code = parts_p[0].upper()
                    raw_v = parts_p[1]
                    p_type = "fixed" if "$" in raw_v else "percentage"
                    try:
                        p_val = float(raw_v.replace("$", "").replace("%", ""))
                        if p_val <= 0:
                            raise ValueError()
                        if any(c.get("code", "").upper() == p_code for c in coupons):
                            asyncio.create_task(send_telegram_direct_message(token, chat_id, f"⚠️ កូដ Promo <code>{html.escape(p_code, quote=False)}</code> មានរួចហើយ។", {"inline_keyboard": [[{"text": "🎟️ Promo Codes", "callback_data": "adm:promos:0"}]]}))
                        else:
                            coupons.insert(0, {"id": "cpn_" + secrets.token_hex(4), "code": p_code, "type": p_type, "value": p_val, "min_spend": 0.0, "max_uses": 0, "used_count": 0, "enabled": True, "description": f"{p_val}{'$' if p_type == 'fixed' else '%'} Discount"})
                            save_coupons()
                            asyncio.create_task(send_telegram_direct_message(token, chat_id, f"✅ បានបង្កើតកូដ Promo <code>{html.escape(p_code, quote=False)}</code> ({html.escape(raw_v, quote=False)}) ជោគជ័យ!", {"inline_keyboard": [[{"text": "🎟️ មើល Promo Codes", "callback_data": "adm:promos:0"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}))
                    except ValueError:
                        asyncio.create_task(send_telegram_direct_message(token, chat_id, "❌ ចំនួនទឹកប្រាក់បញ្ចុះមិនត្រឹមត្រូវ។", {"inline_keyboard": [[{"text": "🎟️ Promo Codes", "callback_data": "adm:promos:0"}]]}))
            elif mode in ("blk_u", "blk_ip"):
                target_v = text.strip()
                key = "blocked_users" if mode == "blk_u" else "blocked_ips"
                lst = blacklist.setdefault(key, [])
                if target_v and target_v not in lst:
                    lst.append(target_v)
                    save_blacklist()
                asyncio.create_task(send_telegram_direct_message(token, chat_id, f"🚫 បាន Blacklist <code>{html.escape(target_v, quote=False)}</code> ជោគជ័យ!", {"inline_keyboard": [[{"text": "🚫 មឺនុយ Blacklist", "callback_data": "adm:blk"}, {"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]]}))
            elif mode == "bcast":
                targets = set()
                for u_it in users:
                    if u_it.get("telegram_chat_id"):
                        targets.add(str(u_it["telegram_chat_id"]).strip())
                for o_it in orders:
                    if o_it.get("customer_telegram_chat_id"):
                        targets.add(str(o_it["customer_telegram_chat_id"]).strip())
                targets.discard(str(chat_id).strip())
                async def _do_bcast(tg_list, msg_body):
                    sent_cnt = 0
                    for tc in tg_list:
                        if await send_telegram_direct_message(token, tc, msg_body):
                            sent_cnt += 1
                    await send_telegram_direct_message(token, chat_id, f"✅ Broadcast sent to <b>{sent_cnt}</b> customer(s)!", {"inline_keyboard": [[{"text": "🏠 Admin Menu", "callback_data": "adm:home"}]]})
                b_msg = f"📢 <b>{html.escape(str(settings.get('store_name', 'Rolea Topup')), quote=False)}</b>\n\n{html.escape(text.strip(), quote=False)}"
                asyncio.create_task(_do_bcast(targets, b_msg))
        elif text.startswith("/start"):
            parts = text.split(maxsplit=1)
            param = parts[1].strip() if len(parts) > 1 else ""
            if param:
                target_order = next((o for o in orders if str(o.get("order_id", "")).strip().upper() in (param.upper(), f"ORD-{param.upper()}", param.upper().replace("ORD-", ""))), None)
                if target_order:
                    target_order["customer_telegram_chat_id"] = chat_id
                    save_orders()
                    if target_order.get("user_id"):
                        u = next((usr for usr in users if usr.get("id") == target_order.get("user_id")), None)
                        if u:
                            u["telegram_chat_id"] = chat_id
                            save_users()
                    c_txt, c_markup = _build_tg_order_track_card(target_order)
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, f"✅ <b>បានភ្ជាប់ការជូនដំណឹងសម្រាប់ Order នេះជោគជ័យ!</b>\n\n{c_txt}", c_markup))
                else:
                    asyncio.create_task(send_telegram_direct_message(token, chat_id, f"❌ រកមិនឃើញ Order <code>#{param}</code> ទេ។ សូមចុចប៊ូតុងខាងក្រោមដើម្បីជ្រើសរើស៖", {"inline_keyboard": [[{"text": "🔎 តាមដាន Order (Track Order)", "callback_data": "cust:track"}], [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "cust:home"}]]}))
            else:
                c_txt, c_markup = _build_tg_cust_home(chat_id)
                asyncio.create_task(send_telegram_direct_message(token, chat_id, c_txt, c_markup))


async def telegram_polling_loop():
    global telegram_offset, _last_daily_report_date, _last_daily_backup_date, _tg_conflict_alert_cooldown
    while True:
        sleep_sec = 0.5
        try:
            token = get_telegram_bot_token()
            if token:
                admin_private_chats = get_admin_private_chat_ids()

                # Automatic Daily Sales Report at 23:00 (11:00 PM ICT) - Private Admin only
                now_ict = datetime.now(timezone(timedelta(hours=7)))
                today_str = now_ict.strftime("%Y-%m-%d")
                if now_ict.hour == 23 and _last_daily_report_date != today_str:
                    _last_daily_report_date = today_str
                    rep_msg = build_daily_sales_report(today_str)
                    for apc in admin_private_chats:
                        asyncio.create_task(send_telegram_direct_message(token, apc, rep_msg, {"inline_keyboard": [[{"text": "📊 មើលក្នុង Admin Panel", "callback_data": "adm:home"}]]}))

                # Automatic Daily Backup at 00:00 (Midnight ICT) - Private Admin only
                if now_ict.hour == 0 and _last_daily_backup_date != today_str:
                    _last_daily_backup_date = today_str
                    for apc in admin_private_chats:
                        asyncio.create_task(send_telegram_data_backup(apc))

                url = f"https://api.telegram.org/bot{token}/getUpdates?offset={telegram_offset}&timeout=20"
                client = _get_tg_client()
                resp = await client.get(url, timeout=25.0)
                if resp.status_code == 409:
                    # 409 Conflict: Another polling instance or rogue webhook is active
                    now_c = time.time()
                    if now_c - _tg_conflict_alert_cooldown > 300.0:
                        _tg_conflict_alert_cooldown = now_c
                        now_str = datetime.now(timezone(timedelta(hours=7))).strftime("%Y-%m-%d %H:%M:%S ICT")
                        conflict_alert = (
                            "<b>[CRITICAL SECURITY ALERT - TELEGRAM BOT 409 CONFLICT]</b>\n\n"
                            "<b>Event:</b> Telegram getUpdates returned HTTP 409 Conflict.\n"
                            "<b>Cause:</b> Another process or unauthorized runner is polling this bot token, or a rogue webhook was registered.\n"
                            "<b>Action Taken:</b> Auto-purging rogue webhook and maintaining recovery loop.\n"
                            f"<b>Time:</b> {now_str}"
                        )
                        asyncio.create_task(send_telegram_direct_message(token, BUG_ALERT_CHAT_ID, conflict_alert))
                        try:
                            # Auto-purge any rogue webhook
                            await client.post(f"https://api.telegram.org/bot{token}/deleteWebhook?drop_pending_updates=True", timeout=10.0)
                        except Exception:
                            pass
                    sleep_sec = 10.0
                elif resp.status_code == 200:
                    j = resp.json()
                    if j and j.get("ok") and isinstance(j.get("result"), list):
                        for update in j["result"]:
                            telegram_offset = update["update_id"] + 1
                            asyncio.create_task(process_telegram_update(update, token))
            else:
                sleep_sec = 5.0
        except Exception as eLoop:
            sleep_sec = 5.0
        await asyncio.sleep(sleep_sec)

# Security Concurrency & Anti-DDoS Guards
_tx_lock = asyncio.Lock()
_rate_buckets: Dict[str, List[float]] = {}
_credited_khqr_ids: set = set()

MAX_JSON_BODY_BYTES = 2 * 1024 * 1024   # 2 MB limit on public/API payloads
MAX_UPLOAD_BODY_BYTES = 10 * 1024 * 1024  # 10 MB limit for admin image uploads

def _sanitize_plain(val: Any, max_len: int = 200) -> str:
    s = str(val or "").strip()
    s = re.sub(r"<[^>]*>", "", s)
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    return s[:max_len]

def _is_safe_url(val: Any, allow_relative: bool = True, max_len: int = 500) -> bool:
    if not isinstance(val, str):
        return False
    s = val.strip()
    if not s or len(s) > max_len or any(c in s for c in ("\x00", "\r", "\n")):
        return False
    low = s.lower()
    if low.startswith("https://") or low.startswith("http://"):
        return True
    if allow_relative and s.startswith("/") and not s.startswith("//"):
        return True
    return False

def _is_valid_email(val: Any) -> bool:
    if not isinstance(val, str):
        return False
    s = val.strip()
    if len(s) > 160 or any(c in s for c in ("\r", "\n", "\x00", " ")):
        return False
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", s))

def _validate_image_magic(buf: bytes) -> Optional[str]:
    if not buf or len(buf) > MAX_UPLOAD_BODY_BYTES:
        return None
    if buf.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if buf.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if len(buf) >= 12 and buf[:4] == b"RIFF" and buf[8:12] == b"WEBP":
        return "webp"
    if buf.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    return None

def _sanitize_csv_cell(val: Any) -> str:
    s = str(val if val is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s

def _is_https_request(request: Request) -> bool:
    xfp = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return xfp == "https" or request.url.scheme == "https"

def _get_rate_tier(path: str, is_authed_admin: bool = False) -> tuple[str, int, int]:
    if path in ("/api/webhook/khqrpay", "/api/khqrpay/callback", "/api/telegram/webhook"):
        return ("webhook", 1200, 60)
    if path == "/api/admin/login":
        return ("admin_login", 5, 60)
    if path in (
        "/api/auth/forgot-password", "/api/auth/verify-reset-code", "/api/auth/reset-password",
        "/api/admin/forgot-password", "/api/admin/verify-reset-code", "/api/admin/reset-password"
    ):
        return ("otp", 6, 60)
    if path in ("/api/auth/login", "/api/auth/register", "/api/auth/google", "/api/orders/claim-refund-wallet", "/api/auth/check-refund-autologin"):
        return ("auth", 10, 60)
    if path in ("/api/spin/claim", "/api/spin/daily-free-spin", "/api/scratch/claim", "/api/scratch/daily-free", "/api/box/claim", "/api/box/daily-free", "/api/crash/claim"):
        return ("spin_claim", 6, 60)
    if path == "/api/promo/apply":
        return ("promo_apply", 10, 60)
    if path == "/api/reviews/submit":
        return ("review_submit", 5, 60)
    if path in ("/api/create-order", "/api/wallet/topup", "/api/spin/create-ticket", "/api/scratch/create-ticket", "/api/box/create-ticket", "/api/crash/create-bet", "/api/crash/cashout"):
        return ("pay_create", 12, 60)
    if path in ("/api/check-id", "/api/check-order"):
        return ("lookup", 25, 60)
    if is_authed_admin and path.startswith("/api/admin/"):
        return ("admin_authed", 600, 60)
    if path in ("/api/settings", "/api/games", "/api/packages") or path.startswith("/api/game/"):
        return ("static", 300, 60)
    if path.startswith("/api/"):
        return ("api_general", 120, 60)
    return ("static", 300, 60)

def _check_rate_limit(ip: str, path: str, is_authed_admin: bool = False) -> tuple[bool, int]:
    tier, max_req, window_sec = _get_rate_tier(path, is_authed_admin=is_authed_admin)
    now_ts = time.time()
    key = f"{tier}:{ip}"
    if len(_rate_buckets) > 10000:
        stale_keys = [k for k, v in _rate_buckets.items() if not v or (now_ts - v[-1]) > 120]
        for k in stale_keys[:5000]:
            _rate_buckets.pop(k, None)
        if len(_rate_buckets) > 10000:
            _rate_buckets.clear()

    hist = [t for t in _rate_buckets.get(key, []) if now_ts - t < window_sec]
    if len(hist) >= max_req:
        retry_after = max(1, int(window_sec - (now_ts - hist[0])))
        _rate_buckets[key] = hist
        return False, retry_after
    hist.append(now_ts)
    _rate_buckets[key] = hist
    return True, 0

def verify_khqr_bank_payment(live: Optional[Dict[str, Any]], expected_amount: float, expected_order_id: Optional[str] = None) -> tuple[bool, str]:
    """Strict server-side bank/KHQR verification (status + order_id binding + paid amount + currency)."""
    if not isinstance(live, dict):
        return False, "invalid_payload"
    st = str(live.get("status", "")).lower().strip()
    is_paid_status = (st in ("paid", "success", "completed")) or (live.get("paid") is True)
    if not is_paid_status:
        return False, st or "pending"

    if expected_order_id:
        live_oid = str(live.get("order_id") or "").strip().upper().lstrip("#").replace("ORD-", "")
        exp_oid = str(expected_order_id).strip().upper().lstrip("#").replace("ORD-", "")
        if live_oid and exp_oid and live_oid != exp_oid:
            return False, "order_id_mismatch"

    raw_amt = live.get("amount")
    curr = str(live.get("currency") or "USD").upper().strip()
    if raw_amt is not None:
        try:
            paid_amt = float(raw_amt)
        except (ValueError, TypeError):
            return False, "invalid_amount"
        if not math.isfinite(paid_amt):
            return False, "invalid_amount"
        if curr == "KHR":
            # 1 USD ≈ 4000-4150 KHR (Bakong cross-currency payments)
            exp_khr = float(expected_amount) * 4000.0 - 150.0
            if paid_amt < exp_khr:
                return False, "amount_mismatch"
        else:
            if paid_amt < round(float(expected_amount) - 0.01, 2):
                return False, "amount_mismatch"

    if curr not in ("USD", "KHR", ""):
        return False, "currency_mismatch"

    return True, "paid"

_SENSITIVE_PROBE_EXTS = (
    ".env", ".json", ".py", ".pyc", ".pyo", ".db", ".sqlite", ".sqlite3",
    ".bak", ".sql", ".log", ".ini", ".cfg", ".yml", ".yaml", ".toml",
    ".zip", ".tar", ".gz", ".7z", ".key", ".pem", ".rsa"
)
_ADMIN_CSRF_MUTATION_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_VERCEL_ID_RE = re.compile(r"^[a-z0-9]{3,12}::\S{4,}$")
_unpaid_order_tracker: Dict[str, List[Dict[str, Any]]] = {}

def _normalize_request_path(raw_path: str) -> tuple[str, bool]:
    """Decode and canonicalize URL path; flag dot/backslash/null-byte evasion attempts."""
    raw = str(raw_path or "/")
    low_raw = raw.lower()
    if "\\" in raw or "%5c" in low_raw or "\x00" in raw or "%00" in low_raw:
        return "/", True
    decoded = unquote(raw)
    if "%" in decoded:
        decoded = unquote(decoded)
    if "\\" in decoded or "\x00" in decoded:
        return "/", True
    parts = []
    for seg in decoded.split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            return "/", True
        parts.append(seg)
    return ("/" + "/".join(parts)).lower(), False

def _is_sensitive_probe_path(norm_path: str) -> bool:
    if norm_path.endswith(_SENSITIVE_PROBE_EXTS):
        return True
    for seg in norm_path.split("/"):
        if seg.startswith(".") and len(seg) > 1:
            return True
    return False

def _prune_orders_safe(max_orders: int = 500):
    """Trim orders cap by evicting oldest unpaid/expired orders before paid/completed orders."""
    global orders
    if len(orders) <= max_orders:
        return
    drop_needed = len(orders) - max_orders
    remove_indices = []
    # Pass 1: oldest unpaid & non-finalized orders
    for idx in range(len(orders) - 1, -1, -1):
        o = orders[idx]
        if not o.get("paid") and o.get("status") not in ("paid", "completed", "refunded"):
            remove_indices.append(idx)
            if len(remove_indices) >= drop_needed:
                break
    # Pass 2: if still over limit, drop oldest remaining orders
    if len(remove_indices) < drop_needed:
        picked = set(remove_indices)
        for idx in range(len(orders) - 1, -1, -1):
            if idx not in picked:
                remove_indices.append(idx)
                if len(remove_indices) >= drop_needed:
                    break
    drop_set = set(remove_indices)
    orders[:] = [o for i, o in enumerate(orders) if i not in drop_set]

def _record_unpaid_order_attempt(client_ip: str, order_id: str, game_key: str, pkg_id: Any, player_id: str):
    if not client_ip:
        return
    now_ts = time.time()
    bucket = [e for e in _unpaid_order_tracker.get(client_ip, []) if now_ts - e.get("ts", 0) < 900]
    bucket.append({
        "order_id": order_id,
        "ts": now_ts,
        "game": str(game_key or ""),
        "package_id": str(pkg_id or ""),
        "player_id": str(player_id or "").lower().strip()
    })
    _unpaid_order_tracker[client_ip] = bucket[-30:]
    if len(_unpaid_order_tracker) > 5000:
        stale_ips = [k for k, v in _unpaid_order_tracker.items() if not v or (now_ts - v[-1].get("ts", 0)) > 900]
        for k in stale_ips[:2500]:
            _unpaid_order_tracker.pop(k, None)

def _check_unpaid_order_anti_bypass(client_ip: str, game_key: str, pkg_id: Any, player_id: str) -> tuple[bool, str]:
    """Enforce blacklist['rules'] to stop unpaid order flooding and duplicate order spam."""
    rules = blacklist.get("rules") or {}
    try:
        max_unpaid = max(1, int(rules.get("max_unpaid_orders_per_ip", 5) or 5))
    except (ValueError, TypeError):
        max_unpaid = 5
    block_dup = bool(rules.get("block_duplicate_unpaid_orders", True))
    auto_flag = bool(rules.get("auto_flag_suspicious", True))

    now_ts = time.time()
    raw_bucket = [e for e in _unpaid_order_tracker.get(client_ip, []) if now_ts - e.get("ts", 0) < 900]
    order_map = {o.get("order_id"): o for o in orders if o.get("order_id")}
    active_unpaid = []
    for e in raw_bucket:
        ord_obj = order_map.get(e.get("order_id"))
        if ord_obj and not ord_obj.get("paid") and ord_obj.get("status") not in ("paid", "completed", "refunded", "expired", "failed"):
            active_unpaid.append(e)
    _unpaid_order_tracker[client_ip] = active_unpaid

    def _flag_suspicious(reason: str):
        if auto_flag:
            logs = blacklist.setdefault("logs", [])
            logs.insert(0, {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "ip": client_ip,
                "player_id": str(player_id or "")[:60],
                "game": str(game_key or ""),
                "reason": reason
            })
            if len(logs) > 200:
                blacklist["logs"] = logs[:200]
            save_blacklist()

    norm_pid = str(player_id or "").lower().strip()
    if block_dup and norm_pid:
        for e in active_unpaid:
            if (now_ts - e.get("ts", 0)) < 90 and e.get("game") == str(game_key or "") and e.get("package_id") == str(pkg_id or "") and e.get("player_id") == norm_pid:
                _flag_suspicious("Duplicate unpaid order spam within 90s")
                return False, "មានការបញ្ជាទិញដដែលដែលមិនទាន់ទូទាត់រួច។ សូមបង់ប្រាក់លើវិក្កយបត្រចាស់ ឬរង់ចាំ 90 វិនាទី។"

    if len(active_unpaid) >= max_unpaid:
        _flag_suspicious(f"Exceeded max unpaid orders per IP ({len(active_unpaid)}/{max_unpaid})")
        return False, f"អ្នកមានវិក្កយបត្រមិនទាន់បង់ប្រាក់ច្រើនពេក ({len(active_unpaid)}/{max_unpaid})។ សូមបង់ប្រាក់ឬរង់ចាំមុននឹងបង្កើតថ្មី។"

    return True, ""

_ALLOWED_HTTP_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
_HOST_HEADER_RE = re.compile(r"^[A-Za-z0-9.\-:\[\]]{1,253}$")
_HACKER_UA_RE = re.compile(
    r"(?:sqlmap|nikto|nmap|masscan|nuclei|wpscan|dirbuster|gobuster|ffuf|feroxbuster|"
    r"wfuzz|dirsearch|acunetix|nessus|openvas|havij|commix|hydra|medusa|patator|"
    r"zgrab|w3af|skipfish|arachni|netsparker|invicti|dalfox|xsser|appscan|joomscan|"
    r"droopescan|whatweb|zaproxy|owasp\s*zap|burpcollaborator|interactsh|pangolin|jsql)",
    re.IGNORECASE,
)
_HACKER_PROBE_EXACT = {
    "/.htaccess", "/.htpasswd", "/xmlrpc.php", "/wp-login.php", "/wp-cron.php", "/wp-config.php",
    "/readme.html", "/license.txt", "/composer.json", "/composer.lock",
    "/package.json", "/package-lock.json", "/server-status", "/server-info",
    "/eval-stdin.php", "/shell.php", "/c99.php", "/r57.php", "/phpinfo.php",
    "/info.php", "/test.php", "/config.php", "/backup.zip", "/backup.tar.gz", "/dump.sql",
    "/id_rsa", "/id_dsa", "/.env.local", "/.env.production"
}
_HACKER_PROBE_PREFIXES = (
    "/wp-admin", "/wp-content", "/wp-includes", "/phpmyadmin", "/pma", "/adminer",
    "/cgi-bin", "/boaform", "/actuator", "/swagger", "/api-docs", "/graphql",
    "/telescope", "/autodiscover", "/ecp", "/owa", "/vendor/", "/phpunit",
    "/console", "/solr", "/.well-known", "/.git", "/.svn", "/.hg", "/.aws", "/.ssh", "/.vscode", "/.idea",
)
_WAF_PATTERNS = [
    ("sqli", re.compile(
        r"(?:\bunion\s+(?:all\s+)?select\b|\bselect\b.{1,40}\bfrom\s+information_schema\b|"
        r"\b(?:sleep|benchmark|pg_sleep)\s*\(\s*\d|\bwaitfor\s+delay\b|"
        r";\s*(?:drop\s+table|alter\s+table|truncate\s+table|delete\s+from|insert\s+into)\b|"
        r"\b(?:extractvalue|updatexml)\s*\(|(?:['\";]\s*(?:or|and)\s+['\"]?\d+['\"]?\s*=\s*['\"]?\d+))",
        re.IGNORECASE | re.DOTALL,
    )),
    ("xss", re.compile(
        r"(?:<\s*script\b|javascript\s*:\s*|<\s*(?:iframe|svg|object|embed)\b[^>]*\bon\w+\s*=|"
        r"\bon(?:error|load|mouseover|focus|click)\s*=\s*['\"]?(?:alert|prompt|confirm|fetch|eval|document\.))",
        re.IGNORECASE | re.DOTALL,
    )),
    ("rce_lfi", re.compile(
        r"(?:;\s*(?:cat|ls|id|whoami|uname|wget|curl|nc|bash|sh|python|perl|php)\b|`[^`]{2,}`|"
        r"\$\([^)]{2,}\)|/etc/passwd|/etc/shadow|/proc/self/environ|cmd\.exe|powershell(?:\.exe)?\s+-)",
        re.IGNORECASE,
    )),
    ("ssti_ssrf", re.compile(
        r"(?:\{\{.*?(?:__class__|__mro__|__subclasses__|config\.items|cycler|joiner).*?\}\}|"
        r"\$\{(?:jndi|env|sys|java)\s*:|169\.254\.169\.254|metadata\.google\.internal|"
        r"oastify\.com|burpcollaborator\.net|interact\.sh)",
        re.IGNORECASE | re.DOTALL,
    )),
    ("proto_pollution", re.compile(
        r"(?:__proto__|constructor\s*\[?\s*['\"]?prototype)",
        re.IGNORECASE,
    )),
]
_WAF_SKIP_SECRET_KEYS = {"password", "old_password", "new_password", "confirm_password", "pin", "token", "receipt_token", "credential"}
_scanner_strikes: Dict[str, List[float]] = {}
_scanner_bans: Dict[str, float] = {}
_scanner_log_cooldown: Dict[str, float] = {}

def _is_hacker_probe_path(norm_path: str) -> bool:
    if norm_path in _HACKER_PROBE_EXACT:
        return True
    return any(norm_path == p.rstrip("/") or norm_path.startswith(p if p.endswith("/") else p + "/") for p in _HACKER_PROBE_PREFIXES)

def _detect_web_attack_payload(raw_text: str) -> Optional[str]:
    if not raw_text:
        return None
    sample = str(raw_text)[:8192]
    # Decode URL-encoded attack vectors up to 2 levels for inspection
    decoded = unquote(sample)
    if "%" in decoded:
        decoded = unquote(decoded)
    for text_variant in (sample, decoded):
        for category, pattern in _WAF_PATTERNS:
            if pattern.search(text_variant):
                return category
    return None

def _scan_payload_tree_waf(obj: Any, parent_key: str = "") -> Optional[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            k_low = str(k).lower().strip()
            if k_low in ("__proto__", "prototype"):
                return "proto_pollution"
            if k_low in _WAF_SKIP_SECRET_KEYS:
                continue
            hit = _scan_payload_tree_waf(v, k_low)
            if hit:
                return hit
    elif isinstance(obj, list):
        for item in obj[:100]:
            hit = _scan_payload_tree_waf(item, parent_key)
            if hit:
                return hit
    elif isinstance(obj, str):
        return _detect_web_attack_payload(obj)
    return None

def _sync_waf_bans_from_blacklist():
    now_ts = time.time()
    persisted = blacklist.get("waf_bans") or {}
    if not isinstance(persisted, dict):
        return
    for ip_k, info in list(persisted.items()):
        until = float((info or {}).get("banned_until", 0) or 0)
        if until > now_ts:
            _scanner_bans[ip_k] = until
        else:
            persisted.pop(ip_k, None)

def _is_scanner_temp_banned(ip: str) -> tuple[bool, int]:
    if not ip or ip in ("127.0.0.1", "::1", "unknown"):
        return False, 0
    if not _scanner_bans and blacklist.get("waf_bans"):
        _sync_waf_bans_from_blacklist()
    now_ts = time.time()
    ban_until = _scanner_bans.get(ip, 0)
    if ban_until > now_ts:
        return True, max(1, int(ban_until - now_ts))
    if ban_until:
        _scanner_bans.pop(ip, None)
        if isinstance(blacklist.get("waf_bans"), dict) and ip in blacklist["waf_bans"]:
            blacklist["waf_bans"].pop(ip, None)
            save_blacklist()
    return False, 0

def _record_hacker_strike(ip: str, reason: str, detail: str = ""):
    if not ip or ip == "unknown":
        return
    now_ts = time.time()
    is_loopback = ip in ("127.0.0.1", "::1")
    newly_banned = False
    strike_count = 0
    if not is_loopback:
        strikes = [t for t in _scanner_strikes.get(ip, []) if now_ts - t < 600]
        strikes.append(now_ts)
        strike_count = len(strikes)
        _scanner_strikes[ip] = strikes[-20:]
        if len(_scanner_strikes) > 5000:
            _scanner_strikes.clear()
        if strike_count >= 3:
            ban_until = now_ts + 900  # 15-minute automatic temp ban
            _scanner_bans[ip] = ban_until
            newly_banned = True
            if len(_scanner_bans) > 5000:
                _scanner_bans.clear()
            waf_bans = blacklist.setdefault("waf_bans", {})
            waf_bans[ip] = {
                "ip": ip,
                "banned_until": ban_until,
                "reason": f"{reason}: {detail}"[:140],
                "strikes": strike_count,
                "last_seen": datetime.now(timezone.utc).isoformat()
            }
            if len(waf_bans) > 500:
                expired = [k for k, v in waf_bans.items() if float(v.get("banned_until", 0) or 0) <= now_ts]
                for k in expired:
                    waf_bans.pop(k, None)

    if newly_banned or now_ts - _scanner_log_cooldown.get(ip, 0) > 60:
        _scanner_log_cooldown[ip] = now_ts
        if len(_scanner_log_cooldown) > 5000:
            _scanner_log_cooldown.clear()
        try:
            log_admin_security_event("Blocked Hacker/WAF", ip, "-", "locked", f"{reason}: {detail}"[:140])
            if newly_banned or (blacklist.get("rules") or {}).get("auto_flag_suspicious", True):
                logs = blacklist.setdefault("logs", [])
                logs.insert(0, {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "ip": ip,
                    "player_id": "-",
                    "game": "waf",
                    "reason": f"{reason}: {detail}"[:140]
                })
                if len(logs) > 200:
                    blacklist["logs"] = logs[:200]
                save_blacklist()
        except Exception:
            pass
    elif newly_banned:
        try:
            save_blacklist()
        except Exception:
            pass

class _BodyTooLarge(Exception):
    pass

class MaxBodySizeMiddleware:
    """Pure ASGI body-size limiter & JSON/form WAF scanner (handles chunked bodies safely)."""
    WAF_INSPECT_LIMIT = 256 * 1024

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)

        norm_path, _ = _normalize_request_path(scope.get("path", "/"))
        method = str(scope.get("method") or "GET").upper()
        is_upload = norm_path in ("/api/admin/upload-banner", "/api/admin/games/upload-logo", "/api/admin/upload-store-logo")
        max_bytes = MAX_UPLOAD_BODY_BYTES if is_upload else MAX_JSON_BODY_BYTES

        content_type = ""
        for k, v in scope.get("headers", []):
            kl = k.lower()
            if kl == b"content-length":
                try:
                    cl_val = int(v.decode("latin-1").strip())
                except ValueError:
                    return await self._send_json(send, 400, {"ok": False, "error": "Invalid Content-Length"})
                if cl_val < 0 or cl_val > max_bytes:
                    return await self._send_json(send, 413, {"ok": False, "error": "Payload too large"})
            elif kl == b"content-type":
                content_type = v.decode("latin-1", errors="ignore").lower()

        # Inspect small non-admin JSON/form payloads for SQLi/XSS/RCE/SSTI/ProtoPollution before FastAPI runs
        should_waf_body = (
            method in ("POST", "PUT", "PATCH")
            and not is_upload
            and not norm_path.startswith("/api/admin")
            and ("json" in content_type or "x-www-form-urlencoded" in content_type or not content_type)
        )
        if should_waf_body:
            buffered = []
            buf_size = 0
            eof_reached = False
            while True:
                msg = await receive()
                if msg.get("type") != "http.request":
                    buffered.append(msg)
                    if msg.get("type") == "http.disconnect":
                        eof_reached = True
                    break
                chunk = msg.get("body", b"")
                buf_size += len(chunk)
                if buf_size > max_bytes:
                    return await self._send_json(send, 413, {"ok": False, "error": "Payload too large"})
                buffered.append(msg)
                if not msg.get("more_body", False):
                    eof_reached = True
                    break
                if buf_size > self.WAF_INSPECT_LIMIT:
                    break

            if eof_reached:
                raw_bytes = b"".join(m.get("body", b"") for m in buffered if m.get("type") == "http.request")
                if raw_bytes:
                    raw_text = raw_bytes.decode("utf-8", errors="ignore")
                    hit = None
                    if "json" in content_type or raw_text.lstrip().startswith(("{", "[")):
                        try:
                            parsed = json.loads(raw_text)
                            hit = _scan_payload_tree_waf(parsed)
                        except Exception:
                            hit = _detect_web_attack_payload(raw_text)
                    else:
                        hit = _detect_web_attack_payload(raw_text)
                    if hit:
                        from starlette.requests import Request as _StarletteReq
                        eff_ip = get_admin_effective_ip(_StarletteReq(scope)) or "unknown"
                        _record_hacker_strike(eff_ip, f"WAF Body ({hit})", norm_path)
                        return await self._send_json(send, 403, {"ok": False, "error": "Malicious payload blocked by WAF"})

            replay_queue = list(buffered)
            stream_bytes = buf_size
            too_large = False
            sent_413 = False

            async def buffered_receive():
                nonlocal stream_bytes, too_large
                if replay_queue:
                    return replay_queue.pop(0)
                msg = await receive()
                if msg.get("type") == "http.request":
                    stream_bytes += len(msg.get("body", b""))
                    if stream_bytes > max_bytes:
                        too_large = True
                        raise _BodyTooLarge()
                return msg

            async def buffered_send(msg):
                nonlocal sent_413
                if too_large:
                    if not sent_413 and msg.get("type") == "http.response.start":
                        sent_413 = True
                        await self._send_json(send, 413, {"ok": False, "error": "Payload too large"})
                    return
                await send(msg)

            try:
                await self.app(scope, buffered_receive, buffered_send)
            except _BodyTooLarge:
                if not sent_413:
                    await self._send_json(send, 413, {"ok": False, "error": "Payload too large"})
            return

        total_bytes = 0
        too_large = False
        sent_413 = False

        async def wrapped_receive():
            nonlocal total_bytes, too_large
            msg = await receive()
            if msg.get("type") == "http.request":
                chunk = msg.get("body", b"")
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    too_large = True
                    raise _BodyTooLarge()
            return msg

        async def wrapped_send(msg):
            nonlocal sent_413
            if too_large:
                if not sent_413 and msg.get("type") == "http.response.start":
                    sent_413 = True
                    await self._send_json(send, 413, {"ok": False, "error": "Payload too large"})
                return
            await send(msg)

        try:
            await self.app(scope, wrapped_receive, wrapped_send)
        except _BodyTooLarge:
            if not sent_413:
                await self._send_json(send, 413, {"ok": False, "error": "Payload too large"})

    @staticmethod
    async def _send_json(send, status: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        })
        await send({"type": "http.response.body", "body": body, "more_body": False})

# Initialize FastAPI App
app = FastAPI(title="Rolea Topup API", version="2.0.0")

def _is_trusted_proxy_peer(ip_str: str) -> bool:
    if not ip_str:
        return False
    try:
        ip_obj = ipaddress.ip_address(ip_str)
        if getattr(ip_obj, "ipv4_mapped", None):
            ip_obj = ip_obj.ipv4_mapped
        return ip_obj.is_loopback or ip_obj.is_private
    except ValueError:
        return False

def _normalize_ip(raw: str) -> str:
    if not raw:
        return ""
    cand = raw.split(",")[0].strip()
    try:
        ip_obj = ipaddress.ip_address(cand)
        if getattr(ip_obj, "ipv4_mapped", None):
            ip_obj = ip_obj.ipv4_mapped
        return str(ip_obj)
    except ValueError:
        return ""

def _is_trusted_vercel_proxy(request: Request) -> bool:
    vercel_id = (request.headers.get("x-vercel-id") or "").strip()
    if not (_VERCEL_ID_RE.match(vercel_id) and request.headers.get("x-vercel-forwarded-for")):
        return False
    fwd_ip = _normalize_ip(request.headers.get("x-vercel-forwarded-for", ""))
    if not fwd_ip:
        return False
    try:
        ip_obj = ipaddress.ip_address(fwd_ip)
        # Reject spoofed loopback/private client IPs sent over a public connection
        if ip_obj.is_loopback or ip_obj.is_private or ip_obj.is_link_local or ip_obj.is_unspecified or ip_obj.is_reserved:
            return False
    except ValueError:
        return False
    return True

def get_admin_effective_ip(request: Request) -> str:
    peer_ip = _normalize_ip(request.client.host if request.client else "")
    # Only honor forwarded IP headers from a trusted local/private proxy or valid Vercel proxy
    if _is_trusted_proxy_peer(peer_ip):
        for hdr in ("x-vercel-forwarded-for", "cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
            norm = _normalize_ip(request.headers.get(hdr, ""))
            if norm:
                return norm
    elif _is_trusted_vercel_proxy(request):
        return _normalize_ip(request.headers.get("x-vercel-forwarded-for", ""))
    return peer_ip

def _is_allowed_origin(raw_url: str, request: Request) -> bool:
    try:
        u = urlparse(str(raw_url or "").strip())
        if u.scheme not in ("http", "https") or not u.netloc:
            return False
        origin = f"{u.scheme.lower()}://{u.netloc.lower()}"
        req_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip().lower()
        if req_host and u.netloc.lower() == req_host:
            return True
        allowed = {o.lower().rstrip("/") for o in (_default_cors_origins + _extra_cors)}
        if origin in allowed:
            return True
        if re.fullmatch(r"https://rolea-topup(-[a-z0-9-]+)?\.vercel\.app", origin):
            return True
        return False
    except Exception:
        return False

from collections import deque, defaultdict
_traffic_log: deque = deque(maxlen=120)
_traffic_ip_counts: Dict[str, int] = defaultdict(int)
_traffic_total_count: int = 0

@app.middleware("http")
async def security_and_no_cache_middleware(request: Request, call_next):
    if request.method.upper() not in _ALLOWED_HTTP_METHODS:
        return JSONResponse(status_code=405, content={"ok": False, "error": "Method not allowed"})

    # 0. Host header injection check
    host_hdr = (request.headers.get("host") or "").strip()
    xf_host_hdr = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    if (host_hdr and not _HOST_HEADER_RE.match(host_hdr)) or (xf_host_hdr and not _HOST_HEADER_RE.match(xf_host_hdr)):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid Host header"})

    path = request.url.path
    raw_qs = request.url.query or ""
    norm_path, suspicious_path = _normalize_request_path(path)
    eff_ip = get_admin_effective_ip(request) or "unknown"
    if not path.startswith("/api/admin/traffic"):
        global _traffic_total_count
        _traffic_total_count += 1
        _traffic_ip_counts[eff_ip] += 1
        _traffic_log.appendleft({
            "time": datetime.now(timezone.utc).strftime("%H:%M:%S"),
            "ip": eff_ip,
            "method": request.method,
            "path": path[:80]
        })

    # 00. Force HTTPS redirection ONLY for browser page navigation on registered domain (never for APIs or direct IP)
    host_clean = host_hdr.split(":")[0].strip()
    is_ip_host = bool(re.match(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$", host_clean))
    is_local_dev = any(h in host_hdr for h in ("localhost", "127.0.0.1", "0.0.0.0"))
    xf_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if (
        not is_local_dev
        and not is_ip_host
        and not norm_path.startswith("/api/")
        and request.method.upper() in ("GET", "HEAD")
        and xf_proto == "http"
    ):
        redir_target = f"https://{host_hdr or 'rolea-topup.vercel.app'}{norm_path}"
        if raw_qs:
            redir_target += f"?{raw_qs}"
        return RedirectResponse(url=redir_target, status_code=301)

    # 0a. Permanent Blacklist IP check (Immediate drop for known attackers)
    blocked_ips_set = set(str(i).strip() for i in blacklist.get("blocked_ips", []))
    if eff_ip and eff_ip in blocked_ips_set:
        return JSONResponse(status_code=403, content={"ok": False, "error": "Access denied: IP has been permanently blacklisted."})

    # 0b. Temporary auto-ban check for repeat attack/scanner IPs
    banned, ban_left = _is_scanner_temp_banned(eff_ip)
    if banned:
        return JSONResponse(
            status_code=403,
            headers={"Retry-After": str(ban_left)},
            content={"ok": False, "error": f"IP temporarily blocked due to automated attack/scanning activity ({ban_left}s)."}
        )

    # 0c. Automated hacker tool / vulnerability scanner User-Agent guard
    ua_hdr = str(request.headers.get("user-agent") or "")
    ua_match = _HACKER_UA_RE.search(ua_hdr)
    if ua_match:
        _record_hacker_strike(eff_ip, f"Blocked Hacker Tool UA ({ua_match.group(0)})", norm_path)
        return JSONResponse(status_code=403, content={"ok": False, "error": "Automated security scanners are blocked."})

    # 1. Path normalization, traversal, backslash, encoding evasion & null-byte guard
    if suspicious_path or ".." in raw_qs or "\x00" in raw_qs or "%00" in raw_qs.lower():
        _record_hacker_strike(eff_ip, "Path Traversal / Null-Byte Evasion", path[:80])
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid request path"})

    # 1b. Block probing of sensitive files / dotfiles & common hacker exploit honeypot paths
    if _is_sensitive_probe_path(norm_path) or _is_hacker_probe_path(norm_path):
        _record_hacker_strike(eff_ip, "Sensitive/Exploit Path Probe", norm_path[:80])
        return JSONResponse(status_code=403, content={"ok": False, "error": "Access denied"})

    # 1c. WAF signature check on URL path, query string, and spoofable headers
    waf_qs = _detect_web_attack_payload(raw_qs) or _detect_web_attack_payload(path) or _detect_web_attack_payload(request.headers.get("referer") or "")
    if waf_qs:
        _record_hacker_strike(eff_ip, f"WAF Signature ({waf_qs})", norm_path[:80])
        return JSONResponse(status_code=403, content={"ok": False, "error": "Attack signature blocked by WAF"})

    # 2. Request payload size guard (Anti-Payload Flood)
    cl_hdr = request.headers.get("content-length")
    if cl_hdr:
        try:
            cl_val = int(cl_hdr)
            is_upload = norm_path in ("/api/admin/upload-banner", "/api/admin/games/upload-logo", "/api/admin/upload-store-logo")
            max_bytes = MAX_UPLOAD_BODY_BYTES if is_upload else MAX_JSON_BODY_BYTES
            if cl_val > max_bytes or cl_val < 0:
                return JSONResponse(status_code=413, content={"ok": False, "error": "Payload too large"})
        except ValueError:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid Content-Length"})

    # 3. Anti-DDoS sliding-window rate limiter per client IP (using canonicalized path)
    _is_authed_adm_req = bool(
        norm_path.startswith("/api/admin/")
        and norm_path not in ("/api/admin/login", "/api/admin/forgot-password", "/api/admin/verify-reset-code", "/api/admin/reset-password")
        and verify_admin_session(request)
    )
    ok_rate, retry_after = _check_rate_limit(eff_ip, norm_path, is_authed_admin=_is_authed_adm_req)
    if not ok_rate:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={"ok": False, "error": f"Too many requests. Please wait {retry_after}s and try again."}
        )

    # Strict CSRF Origin / Sec-Fetch-Site check on admin mutating endpoints
    if request.method.upper() in _ADMIN_CSRF_MUTATION_METHODS and norm_path.startswith("/api/admin"):
        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        origin_hdr = request.headers.get("origin") or request.headers.get("referer")
        if sec_fetch_site == "cross-site" or (origin_hdr and not _is_allowed_origin(origin_hdr, request)):
            return JSONResponse(status_code=403, content={"ok": False, "error": "CSRF origin validation failed"})

    # Enforce strict server-side session verification for Admin APIs and Admin Console
    if (norm_path == "/api/admin" or norm_path.startswith("/api/admin/")) and norm_path not in ("/api/admin/login", "/api/admin/forgot-password", "/api/admin/verify-reset-code", "/api/admin/reset-password"):
        if not verify_admin_session(request):
            return JSONResponse(
                status_code=401,
                content={"ok": False, "error": "Unauthorized. Admin session required."}
            )
    elif norm_path in ("/admin", "/admin.html"):
        if not verify_admin_session(request):
            return RedirectResponse(url="/admin/login", status_code=302)

    try:
        response = await call_next(request)
    except (ClientDisconnect, asyncio.CancelledError):
        # Client aborted connection or closed window prematurely - do not treat as server error or send alert
        return Response(status_code=499)
    except Exception as exc:
        tb = traceback.format_exc()
        asyncio.create_task(send_bug_alert_telegram(
            title=f"Unhandled Server Error ({exc.__class__.__name__})",
            error_msg=str(exc) or "Unhandled exception during request processing",
            path=norm_path,
            method=request.method,
            client_ip=eff_ip,
            stack_trace=tb,
            severity="CRITICAL"
        ))
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "Internal server error. The engineering team has been automatically alerted."}
        )

    # High-performance caching rules (Fast loading while preserving strict security on admin/auth/transactions)
    req_method = request.method.upper()
    if req_method not in ("GET", "HEAD"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    elif any(norm_path.endswith(ext) for ext in (".webp", ".png", ".jpg", ".jpeg", ".svg", ".ico", ".woff2", ".woff", ".ttf")):
        response.headers["Cache-Control"] = "public, max-age=2592000, immutable"
    elif any(norm_path.endswith(ext) for ext in (".js", ".css")):
        response.headers["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
    elif norm_path in ("/api/settings", "/api/flash-sale", "/api/reviews"):
        response.headers["Cache-Control"] = "public, max-age=15, stale-while-revalidate=60"
    elif norm_path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    elif norm_path.startswith("/admin") or norm_path in ("/admin", "/admin/login", "/scratch", "/box", "/crash", "/spin", "/games", "/my-account", "/check-order"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    else:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    response.headers["X-DNS-Prefetch-Control"] = "off"
    response.headers["X-Download-Options"] = "noopen"
    response.headers["Content-Security-Policy"] = "upgrade-insecure-requests; frame-ancestors 'self'; object-src 'none'; base-uri 'self'"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=(), payment=(), usb=(), display-capture=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
    return response

@app.exception_handler(ClientDisconnect)
async def client_disconnect_exception_handler(request: Request, exc: ClientDisconnect):
    return Response(status_code=499)

@app.exception_handler(json.JSONDecodeError)
async def json_decode_exception_handler(request: Request, exc: json.JSONDecodeError):
    return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    tb = traceback.format_exc()
    eff_ip = get_admin_effective_ip(request) or "unknown"
    asyncio.create_task(send_bug_alert_telegram(
        title=f"500 Internal Error ({exc.__class__.__name__})",
        error_msg=str(exc) or "Unhandled exception",
        path=request.url.path,
        method=request.method,
        client_ip=eff_ip,
        stack_trace=tb,
        severity="CRITICAL"
    ))
    return JSONResponse(
        status_code=500,
        content={"ok": False, "error": "Internal server error. The engineering team has been automatically alerted."}
    )

_default_cors_origins = [
    "https://rolea-topup.vercel.app",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://51.81.90.228:35507",
]
_extra_cors = [o.strip() for o in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_default_cors_origins + _extra_cors,
    allow_origin_regex=r"^https://rolea-topup(-[a-z0-9-]+)?\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Auth-Token", "X-Requested-With"],
)
app.add_middleware(MaxBodySizeMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=500)

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(telegram_polling_loop())
    asyncio.create_task(robux_balance_auto_sync_loop())

# ==========================================
# PUBLIC STORE APIS
# ==========================================

def _cached_json_response(payload: Any, cache_state: str) -> JSONResponse:
    return JSONResponse(
        content=payload,
        headers={
            "X-Cache": cache_state,
            "X-Cache-Backend": cache_backend_name(),
            "Cache-Control": "public, max-age=15, stale-while-revalidate=60",
        },
    )


@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request):
    try:
        body = await request.json()
        token = get_telegram_bot_token()
        if body and isinstance(body, dict):
            asyncio.create_task(process_telegram_update(body, token))
        return {"ok": True}
    except Exception as e:
        print("[Telegram Webhook] Error:", e)
        return {"ok": False, "error": str(e)}

@app.get("/api/telegram/webhook")
async def telegram_webhook_get():
    return {"ok": True, "status": "active", "bot": "@RothzStore_bot"}


@app.get("/api/settings")
async def get_public_settings():
    data, state = cache_aside_get(
        "rolea:settings:public",
        300,
        lambda: {
            "ok": True,
            "store_name": settings.get("store_name"),
            "store_logo": settings.get("store_logo", "/media/rolea-logo.webp"),
            "telegram_handle": settings.get("telegram_handle"),
            "khqr_merchant_name": settings.get("khqr_merchant_name"),
            "home_banner": settings.get("home_banner", "/media/banner1.webp"),
            "home_banner_2": settings.get("home_banner_2", ""),
            "home_banner_3": settings.get("home_banner_3", ""),
            "roblox_banner": settings.get("roblox_banner", "/media/roblox-banner.webp"),
            "support_widget_enabled": bool(settings.get("support_widget_enabled", True)),
            "bgm_enabled": bool(settings.get("bgm_enabled", True)),
            "bgm_url": str(settings.get("bgm_url") or "").strip(),
            "bgm_volume": float(settings.get("bgm_volume") or 0.25),
            "google_client_id": settings.get("google_client_id", "220196407393-n5m72vbjquni5g4uuo9bfpdrmmn41c24.apps.googleusercontent.com"),
            "turnstile_site_key": _get_turnstile_config()[0] if _get_turnstile_config()[1] else ""
        },
    )
    return _cached_json_response(data, state)

@app.get("/api/games")
async def get_games():
    en_map = bay2game_data.get("enabled_games", {})
    games.pop("b2g_vngzz_freefire_like", None)
    games.pop("b2g_vngzz_robux_send", None)
    fox_map = {str(fg.get("code") or fg.get("game_code") or ""): fg for fg in (bay2game_data.get("fox_games") or []) if isinstance(fg, dict)}
    for gk, is_on in en_map.items():
        if gk.startswith("b2g_fox_") and is_on and gk not in games:
            fc = gk[8:]
            fg = fox_map.get(fc) or {}
            logo_url = "/media/roblox-send-fox.jpg" if "roblox_send" in fc.lower() else str(fg.get("image_url") or fg.get("logo") or fg.get("image") or "/media/robux-coin.svg")
            games[gk] = {
                "id": gk,
                "name": str(fg.get("name") or fc),
                "unit": "Top-up",
                "category": "Games",
                "logo": logo_url,
                "enabled": True,
                "provider": "vngzz",
                "bay2game_game_code": fc,
            }
    data, state = cache_aside_get("rolea:games:all", 300, lambda: {"ok": True, "games": games})
    return _cached_json_response(data, state)

@app.get("/api/packages")
async def get_public_packages(game: Optional[str] = None):
    if game and game in ("b2g_vngzz_robux_send", "b2g_vngzz_freefire_like") and not any(p.get("game") == game for p in packages):
        v_code = "robux_send" if "robux" in game else "fflikes"
        v_key = _get_vngzz_api_key()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await _fox_request("GET", f"/games/{v_code}")
                prods = r.get("items") or r.get("products") or (r.get("data") if isinstance(r.get("data"), list) else [])
                for p in prods:
                    pid = str(p.get("product_code") or p.get("id") or "").strip()
                    if not pid:
                        continue
                    price_val = round(float(p.get("price") or 0), 2)
                    packages.append({
                        "id": f"b2g_pkg_{game}_{pid}",
                        "game": game,
                        "name": str(p.get("name") or pid),
                        "price": price_val,
                        "api_price": price_val,
                        "ok": 1,
                        "in_stock": True,
                        "provider": "vngzz",
                        "bay2game_product_id": pid,
                    })
                if prods:
                    save_packages()
        except Exception as e:
            print(f"[Vngzz] Products fetch error: {e}")
    if game and game.startswith("b2g_") and game in games and not any(p.get("game") == game for p in packages):
        game_code = games[game].get("bay2game_game_code") or game[4:]
        prod_res = await _bay2game_request("products", {"game_code": game_code}, method="GET")
        prods = prod_res.get("data") if isinstance(prod_res.get("data"), list) else (prod_res.get("products") if isinstance(prod_res.get("products"), list) else [])
        added = False
        for p in prods:
            pid = str(p.get("id") or p.get("product_id") or p.get("code") or "").strip()
            if not pid:
                continue
            pkg_id = f"b2g_pkg_{game}_{pid}"
            price_val = round(float(p.get("sell_price") or p.get("price") or p.get("amount") or 0), 2)
            packages.append({
                "id": pkg_id,
                "game": game,
                "name": str(p.get("name") or p.get("title") or f"Package {pid}"),
                "price": price_val,
                "api_price": price_val,
                "ok": 1,
                "in_stock": p.get("in_stock", True) is not False,
                "provider": "bay2game",
                "bay2game_product_id": pid,
                "bay2game_game_code": game_code,
            })
            added = True
        if added:
            save_packages()
    sync_package_stock_with_inventory()
    total_stock = get_total_inventory_stock()
    fs_active = is_flash_sale_active()
    res = []
    for p in packages:
        if (not game or p.get("game", "roblox") == game) and p.get("ok") != 0:
            p_copy = dict(p)
            if (p_copy.get("game") or "roblox") == "roblox":
                req_robux = float(p_copy.get("robux") or 0)
                if req_robux > 0:
                    p_copy["in_stock"] = bool(p.get("in_stock", True)) and (total_stock >= req_robux)
            if fs_active:
                deal = get_active_flash_sale_deal(p_copy.get("id"))
                if deal and float(deal.get("sale_price", 0)) > 0:
                    orig_p = round(float(p_copy.get("price", 0)), 2)
                    sale_p = round(float(deal["sale_price"]), 2)
                    if sale_p < orig_p:
                        p_copy["is_flash_sale"] = True
                        p_copy["original_price"] = orig_p
                        p_copy["price"] = sale_p
                        disc = round(((orig_p - sale_p) / orig_p) * 100)
                        p_copy["discount_percent"] = disc
            res.append(p_copy)

    fs_payload = None
    if fs_active:
        fs_payload = {
            "active": True,
            "title": flash_sale.get("title") or "FLASH SALE",
            "subtitle": flash_sale.get("subtitle") or "",
            "end_time": flash_sale.get("end_time"),
            "remaining_seconds": get_flash_sale_remaining_seconds()
        }
    return JSONResponse(content={"ok": True, "packages": res, "total_stock": total_stock, "flash_sale": fs_payload}, headers={"Cache-Control": "no-store, max-age=0"})

@app.get("/api/game/{game_id}")
async def get_game_detail(game_id: str):
    if game_id == "roblox":
        sync_package_stock_with_inventory()
    g = games.get(game_id)
    if not g:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Game not found"})
    total_stock = get_total_inventory_stock()
    fs_active = is_flash_sale_active()
    game_pkgs = []
    for p in packages:
        if p.get("game", "roblox") == game_id and p.get("ok") != 0:
            p_copy = dict(p)
            if game_id == "roblox":
                req_robux = float(p_copy.get("robux") or 0)
                if req_robux > 0:
                    p_copy["in_stock"] = bool(p.get("in_stock", True)) and (total_stock >= req_robux)
            if fs_active:
                deal = get_active_flash_sale_deal(p_copy.get("id"))
                if deal and float(deal.get("sale_price", 0)) > 0:
                    orig_p = round(float(p_copy.get("price", 0)), 2)
                    sale_p = round(float(deal["sale_price"]), 2)
                    if sale_p < orig_p:
                        p_copy["is_flash_sale"] = True
                        p_copy["original_price"] = orig_p
                        p_copy["price"] = sale_p
                        disc = round(((orig_p - sale_p) / orig_p) * 100)
                        p_copy["discount_percent"] = disc
            game_pkgs.append(p_copy)

    fs_payload = None
    if fs_active:
        fs_payload = {
            "active": True,
            "title": flash_sale.get("title") or "FLASH SALE",
            "subtitle": flash_sale.get("subtitle") or "",
            "end_time": flash_sale.get("end_time"),
            "remaining_seconds": get_flash_sale_remaining_seconds()
        }
    return JSONResponse(content={"ok": True, "game": g, "packages": game_pkgs, "total_stock": total_stock, "flash_sale": fs_payload}, headers={"Cache-Control": "no-store, max-age=0"})

@app.post("/api/check-id")
async def check_player_id(request: Request):
    body = await request.json() if (await request.body()) else {}
    game = body.get("game")
    player_id = body.get("player_id", "")
    server_id = body.get("server_id")
    query = str(player_id or "").strip().lstrip("@")

    if not query:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter a valid username or ID."})

    if game and str(game).startswith("b2g_") and str(game) != "b2g_vngzz_robux_send":
        vng_key = (os.environ.get("VNGZZ_API_KEY") or "pwkCw4Sly7CIWLBLtajJP4LSZ7MC2k8O").strip()
        raw_code = str(game)[4:].lower()
        if raw_code == "vngzz_robux_send":
            v_game = "robux_send"
        elif raw_code == "vngzz_freefire_like":
            v_game = "fflikes"
        elif "freefire" in raw_code:
            v_game = "freefire"
        elif "mlbb" in raw_code or "mobile_legends" in raw_code:
            v_game = "mlbb"
        elif "pubg" in raw_code:
            v_game = "pubgm"
        elif "valorant" in raw_code:
            v_game = "valorant"
        elif "genshin" in raw_code:
            v_game = "genshin"
        elif "hok" in raw_code or "honor_of_kings" in raw_code:
            v_game = "hok"
        else:
            v_game = raw_code.split("_")[0]
        zid = str(server_id or body.get("zone_id") or "").strip()
        try:
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    r = await client.post(
                        f"{VNGZZ_BASE_URL}/games/{v_game}/lookup",
                        json={"userid": query, "serverid": zid, "user_id": query, "server_id": zid},
                        headers=_topupfox_headers()
                    )
            except FileNotFoundError:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    r = await client.post(
                        f"{VNGZZ_BASE_URL}/games/{v_game}/lookup",
                        json={"userid": query, "serverid": zid, "user_id": query, "server_id": zid},
                        headers=_topupfox_headers()
                    )
                try:
                    d = r.json()
                except Exception:
                    d = {"valid": False, "message": f"API returned HTTP {r.status_code}"}
                if d.get("valid") is True and (d.get("username") or d.get("name")):
                    uname_val = d.get("username") or d.get("name")
                    g_entry = games.get(game) or {}
                    return {
                        "ok": True,
                        "username": uname_val,
                        "displayName": uname_val,
                        "roblox_id": d.get("roblox_id"),
                        "region": d.get("region", ""),
                        "avatar": d.get("avatar") or g_entry.get("logo") or "/media/rolea-logo.webp",
                        "verified": True,
                    }
                return JSONResponse(status_code=404, content={"ok": False, "error": d.get("message") or "Player ID not found. Please check ID & Server."})
        except Exception as e:
            return JSONResponse(status_code=400, content={"ok": False, "error": f"Check ID error: {e}"})

    if game == "roblox":
        r_key = f"rolea:roblox_user:{query.lower()}"
        cached_u = cache_get(r_key)
        if cached_u is not None:
            return _cached_json_response(cached_u, "HIT")
        try:
            async with httpx.AsyncClient(timeout=3.5) as client:
                res = await client.post(
                    "https://users.roblox.com/v1/usernames/users",
                    json={"usernames": [query], "excludeBannedUsers": True}
                )
                data = res.json()
                users_list = data.get("data") if (data and isinstance(data.get("data"), list)) else []
                if not users_list:
                    # Retry with excludeBannedUsers: False (handles inactive/case accounts)
                    try:
                        res2 = await client.post(
                            "https://users.roblox.com/v1/usernames/users",
                            json={"usernames": [query], "excludeBannedUsers": False}
                        )
                        data2 = res2.json()
                        users_list = data2.get("data") if (data2 and isinstance(data2.get("data"), list)) else []
                    except Exception:
                        pass

                if users_list and len(users_list) > 0:
                    u = users_list[0]
                    avatar = ""
                    try:
                        av_res = await client.get(
                            f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={u['id']}&size=150x150&format=Png&isCircular=false"
                        )
                        av_data = av_res.json()
                        if av_data and av_data.get("data") and len(av_data["data"]) > 0:
                            raw_img = av_data["data"][0].get("imageUrl", "")
                            if raw_img and "UnapprovedImage" not in raw_img:
                                avatar = raw_img
                    except Exception:
                        pass
                    payload = {
                        "ok": True,
                        "verified": True,
                        "username": u["name"],
                        "display_name": u.get("displayName") or u["name"],
                        "roblox_id": str(u["id"]),
                        "avatar": avatar or "/media/rolea-logo.webp"
                    }
                    cache_set(r_key, payload, 600)
                    return _cached_json_response(payload, "MISS")
        except Exception:
            pass

        fake_id = (abs(sum((ord(c) << (i % 5)) for i, c in enumerate(query))) % 900000000) + 100000000
        return {
            "ok": True,
            "verified": False,
            "username": query,
            "display_name": query.capitalize(),
            "roblox_id": str(fake_id),
            "avatar": "/media/rolea-logo.webp"
        }

    if game == "mlbb":
        if server_id and not re.match(r"^\d{3,6}$", str(server_id)):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Zone ID must be 4 or 5 digits."})
        return {
            "ok": True,
            "username": query,
            "display_name": f"Mythic Player ({query})",
            "server_id": server_id or "2034",
            "avatar": "/media/mlbb-thumb.svg"
        }

    if game == "tiktok":
        return {
            "ok": True,
            "username": query,
            "display_name": f"@{query}",
            "avatar": "/media/tiktok-thumb.svg"
        }

    return {"ok": True, "username": query, "display_name": query}

@app.get("/api/roblox-avatar/{user_id}")
async def get_roblox_avatar(user_id: str):
    av_key = f"rolea:roblox_avatar:{user_id}"
    cached_av = cache_get(av_key)
    if cached_av is not None:
        return _cached_json_response(cached_av, "HIT")
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            av_res = await client.get(
                f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={user_id}&size=150x150&format=Png&isCircular=false"
            )
            av_data = av_res.json()
            if av_data and av_data.get("data") and len(av_data["data"]) > 0:
                img_url = av_data["data"][0].get("imageUrl")
                if img_url:
                    payload = {"avatar": img_url}
                    cache_set(av_key, payload, 900)
                    return _cached_json_response(payload, "MISS")
    except Exception:
        pass
    return {"avatar": "/media/rolea-logo.webp"}

# ==========================================
# ==========================================
# LUCKY SPIN ROBUX APIS (PUBLIC & ADMIN)
# ==========================================

def _finalize_spin_win_order(username: str, roblox_id: Optional[str], avatar: str, display_name: str, pay_method: str, spin_id: str, slice_obj: Dict[str, Any], user_obj: Optional[Dict[str, Any]], guard_triggered: bool) -> tuple[Optional[str], Optional[str]]:
    robux_won = int(slice_obj.get("robux", 0))
    now_iso = datetime.now(timezone.utc).isoformat()
    order_id = None
    receipt_token = None
    clean_user = (username or "").strip().lstrip("@")
    fallback_buyer = (user_obj["username"] if user_obj else None) or clean_user or "Lucky Player"

    if robux_won > 0:
        order_id = spin_id
        receipt_token = secrets.token_hex(16)
        new_order = {
            "order_id": order_id,
            "token": receipt_token,
            "user_id": user_obj["id"] if user_obj else None,
            "buyer_account": fallback_buyer,
            "game": "roblox",
            "product_name": "Lucky Spin Robux",
            "product_type": "roblox",
            "package": f"Spin Win: {robux_won} Robux",
            "package_id": "spin_reward",
            "robux_amount": robux_won,
            "original_amount": float(spin_data.get("spin_price_usd", 0.50)),
            "discount": 0.0,
            "promo_code": None,
            "amount": float(spin_data.get("spin_price_usd", 0.50)),
            "payment_method": pay_method,
            "player_id": clean_user,
            "roblox_username": clean_user,
            "display_name": display_name or fallback_buyer,
            "roblox_id": roblox_id,
            "avatar": avatar or "/media/robux-coin.svg",
            "profile_url": f"https://www.roblox.com/users/{roblox_id}/profile" if roblox_id else "",
            "status": "paid",
            "step": "unclaimed",
            "paid": True,
            "delivered": False,
            "claim_submitted": False,
            "telegram_alerted": False,
            "claim_note": "",
            "created_at": now_iso,
            "label": f"Lucky Spin Winner ({robux_won} R$) — Waiting user claim"
        }
        orders.insert(0, new_order)
        _prune_orders_safe(500)
        save_orders()

    hist_entry = {
        "spin_id": spin_id,
        "username": fallback_buyer,
        "label": slice_obj.get("label", "Thank You"),
        "robux": robux_won,
        "price_usd": float(spin_data.get("spin_price_usd", 0.50)),
        "payment_method": pay_method,
        "guard_triggered": guard_triggered,
        "order_id": order_id,
        "created_at": now_iso
    }
    spin_data.setdefault("history", []).insert(0, hist_entry)
    if len(spin_data["history"]) > 300:
        spin_data["history"] = spin_data["history"][:300]
    save_spin_data()
    return order_id, receipt_token

@app.get("/api/spin/config")
async def get_public_spin_config(request: Request):
    public_slices = [
        {
            "id": s.get("id"),
            "label": s.get("label"),
            "robux": int(s.get("robux", 0)),
            "color": s.get("color", "#2563eb"),
            "text_color": s.get("text_color", "#ffffff")
        }
        for s in spin_data.get("slices", [])
    ]
    recent_winners = []
    for h in spin_data.get("history", []):
        if int(h.get("robux", 0)) > 0:
            u = str(h.get("username") or "Player")
            masked = (u[:3] + "***") if len(u) > 3 else (u + "***")
            recent_winners.append({
                "username": masked,
                "robux": int(h.get("robux", 0)),
                "label": h.get("label"),
                "created_at": h.get("created_at")
            })
            if len(recent_winners) >= 12:
                break

    # Calculate user's daily free spin status
    daily_enabled = bool(spin_data.get("daily_free_spin_enabled", True))
    cooldown_hours = max(1, int(spin_data.get("daily_free_spin_cooldown_hours", 24)))
    can_daily_spin = False
    remaining_seconds = 0
    cur_u = get_user_from_req(request)

    if cur_u:
        last_spin = cur_u.get("last_daily_spin_at")
        if not last_spin:
            can_daily_spin = True
            remaining_seconds = 0
        else:
            try:
                last_dt = datetime.fromisoformat(str(last_spin).replace("Z", "+00:00"))
                elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
                total_cd = cooldown_hours * 3600
                if elapsed >= total_cd:
                    can_daily_spin = True
                    remaining_seconds = 0
                else:
                    can_daily_spin = False
                    remaining_seconds = max(0, int(total_cd - elapsed))
            except Exception:
                can_daily_spin = True
                remaining_seconds = 0
    else:
        can_daily_spin = True
        remaining_seconds = 0

    return {
        "ok": True,
        "enabled": bool(spin_data.get("enabled", True)),
        "title": spin_data.get("title", "Lucky Robux Wheel"),
        "subtitle": spin_data.get("subtitle", "Spin to win instant Robux up to 1,000 R$!"),
        "spin_price_usd": float(spin_data.get("spin_price_usd", 0.50)),
        "slices": public_slices,
        "recent_winners": recent_winners,
        "daily_free_spin": {
            "enabled": daily_enabled,
            "cooldown_hours": cooldown_hours,
            "max_robux": int(spin_data.get("daily_free_spin_max_robux", 10)),
            "can_spin": can_daily_spin,
            "remaining_seconds": remaining_seconds,
            "is_logged_in": bool(cur_u)
        }
    }

def _has_paid_order_since(user: Optional[Dict[str, Any]], last_claim_iso: Optional[str]) -> bool:
    """Return True if user has at least 1 paid non-free order created after last_claim_iso."""
    if not user:
        return False
    uid = str(user.get("id") or "")
    uname = str(user.get("username") or "").lower()
    uemail = str(user.get("email") or "").lower()
    last_dt = None
    if last_claim_iso:
        try:
            last_dt = datetime.fromisoformat(str(last_claim_iso).replace("Z", "+00:00"))
        except Exception:
            last_dt = None
    for o in orders:
        if not o.get("paid") or float(o.get("amount") or 0) <= 0 or o.get("is_daily_free"):
            continue
        o_uid = str(o.get("user_id") or "")
        o_uname = str(o.get("username") or "").lower()
        o_email = str(o.get("email") or "").lower()
        if not ((uid and o_uid == uid) or (uname and o_uname == uname) or (uemail and o_email == uemail)):
            continue
        if last_dt is not None:
            try:
                o_dt = datetime.fromisoformat(str(o.get("created_at") or "").replace("Z", "+00:00"))
                if o_dt <= last_dt:
                    continue
            except Exception:
                pass
        return True
    return False


@app.post("/api/spin/daily-free-spin")
async def claim_daily_free_spin(request: Request):
    if not spin_data.get("enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Lucky Spin Robux is temporarily disabled by Admin."})

    if not spin_data.get("daily_free_spin_enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Daily Free Spin is temporarily disabled by Admin."})

    current_user = get_user_from_req(request)
    if not current_user:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Please sign in to claim your Daily Free Spin!"})

    cooldown_hours = max(1, int(spin_data.get("daily_free_spin_cooldown_hours", 24)))
    total_cd = cooldown_hours * 3600

    last_spin = current_user.get("last_daily_spin_at")
    if last_spin:
        try:
            last_dt = datetime.fromisoformat(str(last_spin).replace("Z", "+00:00"))
            elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
            if elapsed < total_cd:
                rem_sec = int(total_cd - elapsed)
                hh = rem_sec // 3600
                mm = (rem_sec % 3600) // 60
                return JSONResponse(status_code=400, content={
                    "ok": False,
                    "error": f"Daily Free Spin already claimed! Next spin available in {hh}h {mm}m.",
                    "remaining_seconds": rem_sec
                })
        except Exception:
            pass

    if not _has_paid_order_since(current_user, current_user.get("last_daily_spin_at")):
        return JSONResponse(status_code=400, content={
            "ok": False,
            "error": "ត្រូវទិញទំនិញ ឬសំបុត្រយ៉ាងតិច ១ ដងសិន ទើបអាចទទួលបាន Daily Free Spin! (Buy at least 1 paid order to unlock Daily Free Spin)"
        })

    client_ip = get_admin_effective_ip(request)
    blocked, b_reason = is_blacklisted(username=current_user.get("username"), ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    max_free_r = max(1, int(spin_data.get("daily_free_spin_max_robux", 10)))
    roll = perform_spin_roll(is_daily_free=True, max_free_robux=max_free_r)
    sl = roll["slice"]
    robux_won = int(sl.get("robux", 0))

    spin_id = "SPIN" + secrets.token_hex(4).upper()
    now_iso = datetime.now(timezone.utc).isoformat()
    current_user["last_daily_spin_at"] = now_iso
    current_user["daily_spin_count"] = int(current_user.get("daily_spin_count", 0)) + 1
    save_users()

    username = current_user.get("username", "Lucky Player")
    avatar = current_user.get("avatar") or "/media/robux-coin.svg"
    display_name = current_user.get("username")

    order_id = None
    receipt_token = None
    if robux_won > 0:
        order_id = spin_id
        receipt_token = secrets.token_hex(16)
        new_order = {
            "order_id": order_id,
            "token": receipt_token,
            "user_id": current_user["id"],
            "buyer_account": username,
            "game": "roblox",
            "product_name": "Daily Free Spin Robux",
            "product_type": "roblox",
            "package": f"Daily Free Spin: {robux_won} Robux",
            "package_id": "spin_reward",
            "robux_amount": robux_won,
            "original_amount": 0.0,
            "discount": 0.0,
            "promo_code": None,
            "amount": 0.0,
            "payment_method": "Daily Free Spin",
            "player_id": username,
            "roblox_username": username,
            "display_name": display_name,
            "avatar": avatar,
            "status": "paid",
            "step": "unclaimed",
            "paid": True,
            "delivered": False,
            "claim_submitted": False,
            "telegram_alerted": False,
            "claim_note": "",
            "created_at": now_iso,
            "label": f"Daily Free Spin Winner ({robux_won} R$) — Waiting user claim"
        }
        orders.insert(0, new_order)
        _prune_orders_safe(500)
        save_orders()

    hist_entry = {
        "spin_id": spin_id,
        "username": username,
        "label": sl.get("label", "Thank You"),
        "robux": robux_won,
        "price_usd": 0.0,
        "payment_method": "Daily Free Spin",
        "guard_triggered": False,
        "order_id": order_id,
        "created_at": now_iso
    }
    spin_data.setdefault("history", []).insert(0, hist_entry)
    if len(spin_data["history"]) > 300:
        spin_data["history"] = spin_data["history"][:300]
    save_spin_data()

    return {
        "ok": True,
        "paid": True,
        "spin_id": spin_id,
        "slice_index": roll["slice_index"],
        "slice": {
            "id": sl.get("id"),
            "label": sl.get("label"),
            "robux": robux_won,
            "color": sl.get("color")
        },
        "order_id": order_id,
        "receipt_token": receipt_token,
        "remaining_seconds": total_cd,
        "message": f"Congratulations! You won {robux_won} Robux from your Daily Free Spin!" if robux_won > 0 else "Thank you for playing your Daily Free Spin! Come back tomorrow for another chance."
    }

@app.post("/api/spin/create-ticket")
async def create_spin_ticket(request: Request):
    if not spin_data.get("enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Lucky Spin Robux is temporarily disabled by Admin."})

    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    current_user = get_user_from_req(request)
    username = _sanitize_plain(body.get("username") or "", 60).lstrip("@")
    pay_method = str(body.get("payment_method") or "wallet").lower().strip()
    roblox_id = _sanitize_plain(body.get("roblox_id") or "", 40) or None
    display_name = _sanitize_plain(body.get("display_name") or username or (current_user["username"] if current_user else "Lucky Player"), 60)
    raw_avatar = str(body.get("avatar") or "").strip()
    avatar = raw_avatar if _is_safe_url(raw_avatar) else "/media/robux-coin.svg"

    if pay_method not in ("wallet", "khqr"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payment method"})

    client_ip = get_admin_effective_ip(request)
    blocked, b_reason = is_blacklisted(player_id=username or None, username=username or None, ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    price = round(float(spin_data.get("spin_price_usd", 0.50)), 2)
    if not math.isfinite(price) or price < 0.05:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid spin ticket configuration."})

    spin_id = "SPIN" + secrets.token_hex(4).upper()

    if pay_method == "wallet":
        if not current_user:
            return JSONResponse(status_code=401, content={"ok": False, "error": "Please sign in to spin using your Rolea Wallet balance."})
        async with _tx_lock:
            wg_ok, wg_msg = _check_and_enforce_wallet_guard(current_user, price)
            if not wg_ok:
                return JSONResponse(status_code=403, content={"ok": False, "error": wg_msg})
            if float(current_user.get("balance", 0.0)) < price:
                return JSONResponse(status_code=400, content={"ok": False, "error": f"Insufficient Rolea Wallet balance (${float(current_user.get('balance', 0.0)):.2f}). Please top up first or use KHQR."})

            current_user["balance"] = round(float(current_user.get("balance", 0.0)) - price, 2)
            save_users()
            wallet_transactions.insert(0, {
                "id": "wtx_" + secrets.token_hex(4),
                "user_id": current_user["id"],
                "type": "spend",
                "amount": -price,
                "order_id": spin_id,
                "product": "Lucky Robux Spin Ticket",
                "date": datetime.now(timezone.utc).isoformat()
            })
            save_wallet_tx()

            roll = perform_spin_roll()
            sl = roll["slice"]
            order_id, receipt_token = _finalize_spin_win_order(username, roblox_id, avatar, display_name, "Rolea Wallet", spin_id, sl, current_user, roll["guard_triggered"])
            return {
                "ok": True,
                "paid": True,
                "spin_id": spin_id,
                "slice_index": roll["slice_index"],
                "slice": {
                    "id": sl.get("id"),
                    "label": sl.get("label"),
                    "robux": int(sl.get("robux", 0)),
                    "color": sl.get("color")
                },
                "order_id": order_id,
                "receipt_token": receipt_token,
                "remaining_balance": current_user["balance"]
            }

    # KHQR payment ticket
    khqr_res = await create_khqrpay_order(price, spin_id)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(minutes=5)).isoformat()
    khqrpay_id = None
    qr_url = ""
    payment_url = ""
    aba_deeplink = ""

    if khqr_res and khqr_res.get("id"):
        khqrpay_id = khqr_res["id"]
        qr_url = khqr_res.get("qr_image", "")
        payment_url = khqr_res.get("checkout_url") or f"https://khqrpay.site/pay/{khqrpay_id}"
        aba_deeplink = khqr_res.get("aba_deeplink", "")
        if khqr_res.get("expires_at"):
            expires_at = khqr_res["expires_at"]
    if not qr_url:
        amt_str = f"{price:.2f}"
        amt_len = f"{len(amt_str):02d}"
        khqr_payload = f"00020101021229370016bakong@rolea010108{spin_id}520459995303840540{amt_len}{amt_str}5802KH5911ROLEA TOPUP6010PHNOM PENH62240108{spin_id}0708ROLEATOPUP6304"
        qr_url = generate_khqr_data_url(khqr_payload)
        payment_url = f"https://khqrpay.site/pay/{spin_id}"

    if len(pending_spin_tickets) >= 2000:
        unpaid_keys = [k for k, v in pending_spin_tickets.items() if not v.get("paid") or v.get("spun")]
        for k in unpaid_keys[:500]:
            pending_spin_tickets.pop(k, None)
        while len(pending_spin_tickets) >= 2000:
            oldest_k = next(iter(pending_spin_tickets))
            pending_spin_tickets.pop(oldest_k, None)

    pending_spin_tickets[spin_id] = {
        "spin_id": spin_id,
        "khqrpay_id": khqrpay_id,
        "username": username,
        "roblox_id": roblox_id,
        "display_name": display_name,
        "avatar": avatar,
        "user_id": current_user["id"] if current_user else None,
        "amount": price,
        "qr_url": qr_url,
        "payment_url": payment_url,
        "aba_deeplink": aba_deeplink,
        "expires_at": expires_at,
        "paid": False,
        "spun": False,
        "result": None
    }
    return {
        "ok": True,
        "paid": False,
        "spin_id": spin_id,
        "amount": price,
        "qr_url": qr_url,
        "payment_url": payment_url,
        "aba_deeplink": aba_deeplink,
        "expires_at": expires_at
    }

@app.get("/api/spin/ticket/{spin_id}")
async def check_spin_ticket(spin_id: str):
    tkt = pending_spin_tickets.get(spin_id)
    if not tkt:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Spin ticket not found"})

    if not tkt["paid"] and tkt.get("khqrpay_id"):
        live = await check_khqrpay_status(tkt["khqrpay_id"])
        if live:
            verified_paid, v_st = verify_khqr_bank_payment(live, float(tkt.get("amount", 0.50)), expected_order_id=spin_id)
            if verified_paid:
                async with _tx_lock:
                    kid = str(tkt["khqrpay_id"])
                    if not tkt["paid"] and kid not in _credited_khqr_ids:
                        _credited_khqr_ids.add(kid)
                        tkt["paid"] = True
            elif v_st in ["expired", "failed"]:
                return {"ok": True, "paid": False, "status": v_st}

    if tkt["paid"] and not tkt["spun"]:
        async with _tx_lock:
            if tkt["paid"] and not tkt["spun"]:
                tkt["spun"] = True
                roll = perform_spin_roll()
                sl = roll["slice"]
                u_obj = next((u for u in users if u.get("id") == tkt.get("user_id")), None) if tkt.get("user_id") else None
                order_id, receipt_token = _finalize_spin_win_order(
                    tkt["username"], tkt.get("roblox_id"), tkt.get("avatar", "/media/robux-coin.svg"),
                    tkt.get("display_name", tkt["username"]), "ABA KHQR", spin_id, sl, u_obj, roll["guard_triggered"]
                )
                tkt["result"] = {
                    "slice_index": roll["slice_index"],
                    "slice": {
                        "id": sl.get("id"),
                        "label": sl.get("label"),
                        "robux": int(sl.get("robux", 0)),
                        "color": sl.get("color")
                    },
                    "order_id": order_id,
                    "receipt_token": receipt_token
                }

    return {
        "ok": True,
        "paid": tkt["paid"],
        "spun": tkt["spun"],
        "result": tkt["result"]
    }

@app.post("/api/spin/claim")
async def submit_spin_claim(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})

    order_id = _sanitize_plain(body.get("order_id"), 48)
    receipt_token = str(body.get("receipt_token") or "").strip()
    roblox_username = _sanitize_plain(body.get("roblox_username"), 60).lstrip("@")
    note = _sanitize_plain(body.get("note"), 180)

    if not order_id or not receipt_token:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Missing spin prize order ID or receipt token."})
    if not roblox_username or len(roblox_username) < 2:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter a valid Roblox username to claim your prize."})

    client_ip = get_admin_effective_ip(request)
    blocked, b_reason = is_blacklisted(player_id=roblox_username, username=roblox_username, ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    async with _tx_lock:
        order = next((o for o in orders if o.get("order_id") == order_id and o.get("package_id") == "spin_reward"), None)
        if not order:
            return JSONResponse(status_code=404, content={"ok": False, "error": "Spin prize order not found."})
        if order.get("paid") is not True:
            return JSONResponse(status_code=403, content={"ok": False, "error": "Spin ticket payment has not been verified."})
        if not hmac.compare_digest(str(order.get("token") or ""), receipt_token):
            return JSONResponse(status_code=403, content={"ok": False, "error": "Invalid claim receipt token."})
        if order.get("delivered") or order.get("status") == "completed":
            return JSONResponse(status_code=400, content={"ok": False, "error": "This spin prize order has already been finalized."})

        robux_won = int(order.get("robux_amount", 0))
        if robux_won <= 0:
            return JSONResponse(status_code=400, content={"ok": False, "error": "No Robux prize to claim on this spin."})

        if order.get("claim_submitted") and not order.get("rejected"):
            return JSONResponse(status_code=400, content={
                "ok": False,
                "error": "រង្វាន់នេះបាន Submit ជូន Admin រួចរាល់ហើយ! សូមរង់ចាំ Admin ពិនិត្យ និងបាញ់ Robux ជូន (មិនអនុញ្ញាតឱ្យ Submit ម្ដងទៀតឡើយ)។"
            })

        order["roblox_username"] = roblox_username
        order["player_id"] = roblox_username
        order["display_name"] = roblox_username
        order["claim_submitted"] = True
        order["rejected"] = False
        order["telegram_alerted"] = False
        order["claim_note"] = note
        order["claimed_at"] = datetime.now(timezone.utc).isoformat()
        order["status"] = "paid"
        order["step"] = "sending"
        order["delivered"] = False
        order["label"] = f"Claim Submitted for @{roblox_username} ({robux_won} R$)" + (f" · {note}" if note else "")
        save_orders()

        hist_updated = False
        for h in spin_data.get("history", []):
            if h.get("order_id") == order_id:
                h["username"] = roblox_username
                hist_updated = True
                break
        if hist_updated:
            save_spin_data()

    claim_markup = {
        "inline_keyboard": [
            [{"text": f"🌐 Roblox Profile (@{roblox_username})", "url": f"https://www.roblox.com/search/users?keyword={quote_plus(roblox_username)}"}],
            [
                {"text": "✅ បាញ់រួចរាល់ (Complete)", "callback_data": f"complete:{order_id}"},
                {"text": "❌ បដិសេធ (Reject / ឱ្យ Submit ឡើងវិញ)", "callback_data": f"reject:{order_id}"}
            ]
        ]
    }
    async def _send_spin_claim_tg():
        safe_store = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)
        time_str = format_ict_time()
        note_str = f"\n📝 <b>សម្គាល់ពីអតិថិជន៖</b> <i>{html.escape(note, quote=False)}</i>" if note else ""
        claim_text = (
            f"🎡 <b>[ការស្នើសុំបើករង្វាន់កងបង្វិល (LUCKY SPIN CLAIM)]</b>\n"
            f"🏪 <b>ហាង៖</b> {safe_store}\n"
            f"🆔 <b>លេខកូដកុម្ម៉ង់ (Order ID)៖</b> <code>{html.escape(order_id, quote=False)}</code>\n"
            f"👤 <b>ឈ្មោះគណនី Roblox (ចុច Copy)៖</b> <code>{html.escape(roblox_username, quote=False)}</code>\n"
            f"🎁 <b>រង្វាន់ឈ្នះ៖</b> <b>+{robux_won:,} Robux</b>{note_str}\n"
            f"⚡ <b>ស្ថានភាព៖</b> បង់ថ្លៃ Spin រួច - រង់ចាំ Admin បាញ់រង្វាន់ Robux\n"
            f"🕒 <b>ពេលវេលា៖</b> {time_str}\n\n"
            f"👉 <i>ចុច 'បាញ់រួចរាល់' នៅពេលបាញ់ជូនរួច ឬចុច 'បដិសេធ' (បើខុសឈ្មោះ/មិនទាន់ Setup Gamepass) ដើម្បីឱ្យអតិថិជន Submit ម្តងទៀត (មិនបង្វិលលុយទេ)។</i>"
        )
        sent = await send_telegram_admin_alert(
            claim_text,
            reply_markup=claim_markup
        )
        if sent:
            order["telegram_alerted"] = True
            save_orders()
    asyncio.create_task(_send_spin_claim_tg())

    return {
        "ok": True,
        "order_id": order_id,
        "roblox_username": roblox_username,
        "robux_amount": robux_won,
        "status": "paid",
        "message": f"Claim request submitted to Admin for @{roblox_username}!"
    }


@app.post("/api/spin/unclaimed")
async def get_unclaimed_spin_rewards(request: Request):
    """Return pending Robux spin prizes owned by the signed-in user or verified local tickets."""
    user = get_user_from_req(request)
    body = await request.json() if (await request.body()) else {}
    raw_tickets = body.get("tickets") if isinstance(body, dict) else []
    token_map: Dict[str, str] = {}
    if isinstance(raw_tickets, list):
        for t in raw_tickets[:60]:
            if isinstance(t, dict) and t.get("order_id") and t.get("token"):
                token_map[str(t["order_id"]).strip()] = str(t["token"]).strip()

    rewards = []
    for o in orders:
        if o.get("package_id") != "spin_reward" or not o.get("paid"):
            continue
        if o.get("delivered") or o.get("status") == "completed":
            continue
        if o.get("status") == "refunded" and not o.get("rejected"):
            continue
        robux_amt = int(o.get("robux_amount", 0))
        if robux_amt <= 0:
            continue

        oid = str(o.get("order_id") or "")
        tok = str(o.get("token") or "")
        owns_by_user = bool(user and o.get("user_id") == user["id"])
        owns_by_tok = bool(oid in token_map and tok and hmac.compare_digest(tok, token_map[oid]))
        if not owns_by_user and not owns_by_tok:
            continue

        rewards.append({
            "order_id": oid,
            "receipt_token": tok,
            "robux_amount": robux_amt,
            "roblox_username": o.get("roblox_username") or "",
            "claim_submitted": bool(o.get("claim_submitted")),
            "rejected": bool(o.get("rejected")),
            "claim_note": o.get("claim_note") or "",
            "payment_method": o.get("payment_method") or "KHQR",
            "created_at": o.get("created_at") or "",
        })
        if len(rewards) >= 30:
            break

    return {"ok": True, "rewards": rewards}

@app.get("/api/admin/spin")
async def admin_get_spin():
    cost_per_r = float(spin_data.get("cost_per_1k_robux_usd", 4.0)) / 1000.0
    total_rev = float(spin_data.get("total_revenue_usd", 0.0))
    total_robux = int(spin_data.get("total_robux_awarded", 0))
    est_cost = round(total_robux * cost_per_r, 4)
    est_profit = round(total_rev - est_cost, 2)

    slices = spin_data.get("slices", [])
    total_w = sum(max(0.0, float(s.get("weight", 0))) for s in slices) or 1.0
    expected_robux_per_spin = sum((max(0.0, float(s.get("weight", 0))) / total_w) * int(s.get("robux", 0)) for s in slices)
    expected_cost_per_spin = round(expected_robux_per_spin * cost_per_r, 4)
    spin_price = float(spin_data.get("spin_price_usd", 0.50))
    expected_margin_pct = round(((spin_price - expected_cost_per_spin) / spin_price) * 100, 1) if spin_price > 0 else 0.0

    return {
        "ok": True,
        "spin": spin_data,
        "metrics": {
            "total_spins": int(spin_data.get("total_spins", 0)),
            "total_revenue_usd": round(total_rev, 2),
            "total_robux_awarded": total_robux,
            "est_net_profit_usd": est_profit,
            "expected_cost_per_spin": expected_cost_per_spin,
            "expected_margin_pct": expected_margin_pct,
            "spins_since_last_big_win": int(spin_data.get("spins_since_last_big_win", 0))
        }
    }

@app.post("/api/admin/spin/save")
async def admin_save_spin(request: Request):
    body = await request.json() if (await request.body()) else {}
    if "enabled" in body:
        spin_data["enabled"] = bool(body["enabled"])
    if "title" in body and body["title"]:
        spin_data["title"] = str(body["title"]).strip()
    if "subtitle" in body and body["subtitle"] is not None:
        spin_data["subtitle"] = str(body["subtitle"]).strip()
    if "spin_price_usd" in body:
        spin_data["spin_price_usd"] = max(0.05, round(float(body["spin_price_usd"]), 2))
    if "cost_per_1k_robux_usd" in body:
        spin_data["cost_per_1k_robux_usd"] = max(0.5, round(float(body["cost_per_1k_robux_usd"]), 2))
    if "big_prize_threshold_robux" in body:
        spin_data["big_prize_threshold_robux"] = max(0, int(body["big_prize_threshold_robux"]))
    if "max_big_wins_per_day" in body:
        spin_data["max_big_wins_per_day"] = max(0, int(body["max_big_wins_per_day"]))
    if "min_spins_between_big_wins" in body:
        spin_data["min_spins_between_big_wins"] = max(0, int(body["min_spins_between_big_wins"]))
    if "require_profit_reserve" in body:
        spin_data["require_profit_reserve"] = bool(body["require_profit_reserve"])
    if "daily_free_spin_enabled" in body:
        spin_data["daily_free_spin_enabled"] = bool(body["daily_free_spin_enabled"])
    if "daily_free_spin_cooldown_hours" in body:
        spin_data["daily_free_spin_cooldown_hours"] = max(1, int(body["daily_free_spin_cooldown_hours"]))
    if "daily_free_spin_max_robux" in body:
        spin_data["daily_free_spin_max_robux"] = max(1, int(body["daily_free_spin_max_robux"]))

    if "slices" in body and isinstance(body["slices"], list) and len(body["slices"]) >= 2:
        cleaned = []
        for idx, s in enumerate(body["slices"]):
            lbl = str(s.get("label") or f"Slice {idx+1}").strip()
            robux = max(0, int(s.get("robux", 0)))
            weight = max(0.0, float(s.get("weight", 0)))
            color = str(s.get("color") or "#2563eb").strip()
            text_color = str(s.get("text_color") or ("#0f172a" if color.lower() in ("#f59e0b", "#facc15", "#fef08a", "#ffffff") else "#ffffff")).strip()
            cleaned.append({
                "id": str(s.get("id") or f"sl_{idx+1}"),
                "label": lbl,
                "robux": robux,
                "weight": weight,
                "color": color,
                "text_color": text_color
            })
        if sum(x["weight"] for x in cleaned) <= 0:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Total win weight must be greater than 0."})
        spin_data["slices"] = cleaned

    save_spin_data()
    return {"ok": True, "spin": spin_data, "message": "Lucky Spin configuration saved!"}

@app.post("/api/admin/spin/test-roll")
async def admin_test_spin_roll():
    """Runs a 1,000-spin Monte Carlo simulation without affecting real stats."""
    sim_state = json.loads(json.dumps(spin_data))
    sim_state["history"] = []
    sim_state["total_spins"] = 0
    sim_state["total_revenue_usd"] = 0.0
    sim_state["total_robux_awarded"] = 0
    sim_state["spins_since_last_big_win"] = int(spin_data.get("spins_since_last_big_win", 0))

    counts: Dict[str, int] = {}
    guard_blocks = 0
    for _ in range(1000):
        res = perform_spin_roll(sim_state=sim_state)
        lbl = res["slice"]["label"]
        counts[lbl] = counts.get(lbl, 0) + 1
        if res["guard_triggered"]:
            guard_blocks += 1

    cost_per_r = float(sim_state.get("cost_per_1k_robux_usd", 4.0)) / 1000.0
    sim_rev = round(float(sim_state["total_revenue_usd"]), 2)
    sim_cost = round(int(sim_state["total_robux_awarded"]) * cost_per_r, 2)
    sim_profit = round(sim_rev - sim_cost, 2)
    return {
        "ok": True,
        "simulated_spins": 1000,
        "revenue_usd": sim_rev,
        "robux_awarded": sim_state["total_robux_awarded"],
        "estimated_cost_usd": sim_cost,
        "estimated_profit_usd": sim_profit,
        "guard_blocks": guard_blocks,
        "breakdown": counts
    }

@app.post("/api/admin/spin/reset-stats")
async def admin_reset_spin_stats():
    spin_data["total_spins"] = 0
    spin_data["total_revenue_usd"] = 0.0
    spin_data["total_robux_awarded"] = 0
    spin_data["spins_since_last_big_win"] = 0
    spin_data["history"] = []
    save_spin_data()
    return {"ok": True, "message": "Spin statistics and history cleared."}

# ==========================================
# SCRATCH CARD ENDPOINTS & LOGIC
# ==========================================

@app.get("/api/scratch/config")
async def get_public_scratch_config(request: Request):
    recent_winners = []
    for h in scratch_data.get("history", []):
        if int(h.get("robux", 0)) > 0:
            u = str(h.get("username") or "Player")
            masked = (u[:3] + "***") if len(u) > 3 else (u + "***")
            recent_winners.append({
                "username": masked,
                "robux": int(h.get("robux", 0)),
                "label": h.get("label"),
                "created_at": h.get("created_at")
            })
            if len(recent_winners) >= 12:
                break

    daily_enabled = bool(scratch_data.get("daily_free_scratch_enabled", True))
    cooldown_hours = max(1, int(scratch_data.get("daily_free_scratch_cooldown_hours", 24)))
    can_daily = False
    remaining_seconds = 0
    cur_u = get_user_from_req(request)

    if cur_u:
        last_s = cur_u.get("last_daily_scratch_at")
        if not last_s:
            can_daily = True
            remaining_seconds = 0
        else:
            try:
                last_dt = datetime.fromisoformat(str(last_s).replace("Z", "+00:00"))
                elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
                total_cd = cooldown_hours * 3600
                if elapsed >= total_cd:
                    can_daily = True
                    remaining_seconds = 0
                else:
                    can_daily = False
                    remaining_seconds = max(0, int(total_cd - elapsed))
            except Exception:
                can_daily = True
                remaining_seconds = 0
    else:
        can_daily = True
        remaining_seconds = 0

    return {
        "ok": True,
        "enabled": bool(scratch_data.get("enabled", True)),
        "title": scratch_data.get("title", "Golden Scratch Card"),
        "subtitle": scratch_data.get("subtitle", "កោសផ្ទាំងប្រាក់សំណាង រកលេខ Robux ដូចគ្នា ៣ ដើម្បីឈ្នះ!"),
        "card_price_usd": float(scratch_data.get("card_price_usd", 0.25)),
        "prizes": scratch_data.get("prizes", []),
        "recent_winners": recent_winners,
        "daily_free_scratch": {
            "enabled": daily_enabled,
            "cooldown_hours": cooldown_hours,
            "max_robux": int(scratch_data.get("daily_free_scratch_max_robux", 10)),
            "can_scratch": can_daily,
            "remaining_seconds": remaining_seconds,
            "is_logged_in": bool(cur_u)
        }
    }

@app.get("/api/scratch/recent-winners")
async def get_scratch_recent_winners():
    recent_winners = []
    for h in scratch_data.get("history", []):
        if int(h.get("robux", 0)) > 0:
            u = str(h.get("username") or "Player")
            masked = (u[:3] + "***") if len(u) > 3 else (u + "***")
            recent_winners.append({
                "username": masked,
                "robux": int(h.get("robux", 0)),
                "label": h.get("label"),
                "created_at": h.get("created_at")
            })
            if len(recent_winners) >= 15:
                break
    return JSONResponse(
        content={"ok": True, "recent_winners": recent_winners},
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"}
    )

@app.post("/api/scratch/daily-free")
async def claim_daily_free_scratch(request: Request):
    if not scratch_data.get("enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Golden Scratch Card is temporarily disabled by Admin."})

    if not scratch_data.get("daily_free_scratch_enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Daily Free Scratch is temporarily disabled by Admin."})

    current_user = get_user_from_req(request)
    if not current_user:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Please sign in to claim your Daily Free Scratch Card!"})

    cooldown_hours = max(1, int(scratch_data.get("daily_free_scratch_cooldown_hours", 24)))
    total_cd = cooldown_hours * 3600

    last_s = current_user.get("last_daily_scratch_at")
    if last_s:
        try:
            last_dt = datetime.fromisoformat(str(last_s).replace("Z", "+00:00"))
            elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
            if elapsed < total_cd:
                rem_sec = int(total_cd - elapsed)
                hh = rem_sec // 3600
                mm = (rem_sec % 3600) // 60
                return JSONResponse(status_code=400, content={
                    "ok": False,
                    "error": f"Daily Free Scratch already claimed! Next card available in {hh}h {mm}m.",
                    "remaining_seconds": rem_sec
                })
        except Exception:
            pass

    # Require at least 1 paid order since last_daily_scratch_at (buy today -> free tomorrow, buy again -> free next)
    uid = str(current_user.get("id") or "")
    uname = str(current_user.get("username") or "").lower()
    uemail = str(current_user.get("email") or "").lower()
    last_free_dt = None
    if last_s:
        try:
            last_free_dt = datetime.fromisoformat(str(last_s).replace("Z", "+00:00"))
        except Exception:
            last_free_dt = None
    has_paid_purchase = False
    for o in orders:
        if not o.get("paid") or float(o.get("amount") or 0) <= 0:
            continue
        if o.get("is_daily_free"):
            continue
        o_uid = str(o.get("user_id") or "")
        o_uname = str(o.get("username") or "").lower()
        o_email = str(o.get("email") or "").lower()
        if not ((uid and o_uid == uid) or (uname and o_uname == uname) or (uemail and o_email == uemail)):
            continue
        if last_free_dt is not None:
            try:
                o_dt = datetime.fromisoformat(str(o.get("created_at") or "").replace("Z", "+00:00"))
                if o_dt <= last_free_dt:
                    continue
            except Exception:
                pass
        has_paid_purchase = True
        break
    if not has_paid_purchase:
        return JSONResponse(status_code=400, content={
            "ok": False,
            "error": "ត្រូវទិញទំនិញ ឬសំបុត្រកោសយ៉ាងតិច ១ ដងសិន ទើបអាចទទួលបាន Daily Free Scratch! (Buy at least 1 paid order to unlock Daily Free Scratch)"
        })

    client_ip = get_admin_effective_ip(request)
    blocked, b_reason = is_blacklisted(username=current_user.get("username"), ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    max_free_r = max(1, int(scratch_data.get("daily_free_scratch_max_robux", 10)))
    card = generate_scratch_card(is_daily_free=True, max_free_robux=max_free_r)
    robux_won = int(card.get("win_robux", 0))

    now_iso = datetime.now(timezone.utc).isoformat()
    current_user["last_daily_scratch_at"] = now_iso
    current_user["daily_scratch_count"] = int(current_user.get("daily_scratch_count", 0)) + 1
    save_users()

    username = current_user.get("username", "Lucky Player")
    avatar = current_user.get("avatar") or "/media/rolea-logo.webp"
    display_name = current_user.get("username")

    order_id, receipt_token = _finalize_scratch_win_order(username, None, avatar, display_name, "Daily Free Scratch", card["card_id"], card, current_user)

    return {
        "ok": True,
        "paid": True,
        "scratch_id": card["card_id"],
        "card": card,
        "order_id": order_id,
        "receipt_token": receipt_token,
        "remaining_seconds": total_cd,
        "message": f"Congratulations! You won {robux_won} Robux!" if robux_won > 0 else "Thank you for playing! Come back tomorrow for another Free Scratch Card."
    }

@app.post("/api/scratch/create-ticket")
async def create_scratch_ticket(request: Request):
    if not scratch_data.get("enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Golden Scratch Card is temporarily disabled by Admin."})

    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    current_user = get_user_from_req(request)
    username = _sanitize_plain(body.get("username") or "", 60).lstrip("@")
    pay_method = str(body.get("payment_method") or "wallet").lower().strip()
    roblox_id = _sanitize_plain(body.get("roblox_id") or "", 40) or None
    display_name = _sanitize_plain(body.get("display_name") or username or (current_user["username"] if current_user else "Lucky Player"), 60)
    raw_avatar = str(body.get("avatar") or "").strip()
    avatar = raw_avatar if _is_safe_url(raw_avatar) else "/media/rolea-logo.webp"

    if pay_method not in ("wallet", "khqr"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payment method"})

    client_ip = get_admin_effective_ip(request)
    blocked, b_reason = is_blacklisted(player_id=username or None, username=username or None, ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    price = round(float(scratch_data.get("card_price_usd", 0.25)), 2)
    if not math.isfinite(price) or price < 0.05:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid scratch ticket configuration."})

    scratch_id = "SCRATCH" + secrets.token_hex(4).upper()

    if pay_method == "wallet":
        if not current_user:
            return JSONResponse(status_code=401, content={"ok": False, "error": "Please sign in to buy cards with Rolea Wallet."})
        async with _tx_lock:
            wg_ok, wg_msg = _check_and_enforce_wallet_guard(current_user, price)
            if not wg_ok:
                return JSONResponse(status_code=403, content={"ok": False, "error": wg_msg})
            if float(current_user.get("balance", 0.0)) < price:
                return JSONResponse(status_code=400, content={"ok": False, "error": f"Insufficient Rolea Wallet balance (${float(current_user.get('balance', 0.0)):.2f}). Please top up first or use KHQR."})

            current_user["balance"] = round(float(current_user.get("balance", 0.0)) - price, 2)
            save_users()
            wallet_transactions.insert(0, {
                "id": "wtx_" + secrets.token_hex(4),
                "user_id": current_user["id"],
                "type": "spend",
                "amount": -price,
                "order_id": scratch_id,
                "product": "Golden Scratch Card",
                "date": datetime.now(timezone.utc).isoformat()
            })
            save_wallet_tx()

            card = generate_scratch_card(is_daily_free=False)
            order_id, receipt_token = _finalize_scratch_win_order(username, roblox_id, avatar, display_name, "Rolea Wallet", scratch_id, card, current_user)
            return {
                "ok": True,
                "paid": True,
                "scratch_id": scratch_id,
                "card": card,
                "order_id": order_id,
                "receipt_token": receipt_token,
                "remaining_balance": current_user["balance"]
            }

    # KHQR payment ticket
    khqr_res = await create_khqrpay_order(price, scratch_id)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(minutes=5)).isoformat()
    khqrpay_id = None
    qr_url = ""
    payment_url = ""
    aba_deeplink = ""

    if khqr_res and khqr_res.get("id"):
        khqrpay_id = khqr_res["id"]
        qr_url = khqr_res.get("qr_image", "")
        payment_url = khqr_res.get("checkout_url") or f"https://khqrpay.site/pay/{khqrpay_id}"
        aba_deeplink = khqr_res.get("aba_deeplink", "")
        if khqr_res.get("expires_at"):
            expires_at = khqr_res["expires_at"]
    if not qr_url:
        amt_str = f"{price:.2f}"
        amt_len = f"{len(amt_str):02d}"
        khqr_payload = f"00020101021229370016bakong@rolea010108{scratch_id}520459995303840540{amt_len}{amt_str}5802KH5911ROLEA TOPUP6010PHNOM PENH62240108{scratch_id}0708ROLEATOPUP6304"
        qr_url = generate_khqr_data_url(khqr_payload)
        payment_url = f"https://khqrpay.site/pay/{scratch_id}"

    if len(pending_scratch_tickets) >= 2000:
        unpaid_keys = [k for k, v in pending_scratch_tickets.items() if not v.get("paid") or v.get("scratched")]
        for k in unpaid_keys[:500]:
            pending_scratch_tickets.pop(k, None)

    pending_scratch_tickets[scratch_id] = {
        "scratch_id": scratch_id,
        "khqrpay_id": khqrpay_id,
        "username": username,
        "roblox_id": roblox_id,
        "display_name": display_name,
        "avatar": avatar,
        "price": price,
        "paid": False,
        "scratched": False,
        "card": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": expires_at,
        "user_id": current_user["id"] if current_user else None
    }

    return {
        "ok": True,
        "paid": False,
        "scratch_id": scratch_id,
        "price": price,
        "qr_image": qr_url,
        "qr_url": qr_url,
        "payment_url": payment_url,
        "aba_deeplink": aba_deeplink,
        "expires_at": expires_at
    }

@app.get("/api/scratch/ticket/{scratch_id}")
async def check_scratch_ticket_status(scratch_id: str, request: Request):
    t = pending_scratch_tickets.get(scratch_id)
    if not t:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Scratch ticket not found"})

    if t.get("paid") and t.get("card"):
        return {
            "ok": True,
            "paid": True,
            "scratched": bool(t.get("scratched")),
            "scratch_id": scratch_id,
            "card": t.get("card"),
            "order_id": t.get("order_id"),
            "receipt_token": t.get("receipt_token")
        }

    # Verify KHQR payment
    now = datetime.now(timezone.utc)
    try:
        exp_dt = datetime.fromisoformat(str(t.get("expires_at", "")).replace("Z", "+00:00"))
        if now > exp_dt:
            return {"ok": True, "paid": False, "expired": True, "error": "QR code expired"}
    except Exception:
        pass

    paid_status = False
    if t.get("khqrpay_id"):
        v_res = await check_khqrpay_status(t["khqrpay_id"])
        if v_res and (v_res.get("paid") is True or str(v_res.get("status", "")).lower() in ("paid", "completed", "success")):
            paid_status = True

    if paid_status and not t.get("paid"):
        t["paid"] = True
        card = generate_scratch_card(is_daily_free=False)
        t["card"] = card
        cur_u = next((u for u in users if u.get("id") == t.get("user_id")), None) if t.get("user_id") else None
        order_id, receipt_token = _finalize_scratch_win_order(t["username"], t.get("roblox_id"), t.get("avatar", ""), t.get("display_name", ""), "ABA KHQR", scratch_id, card, cur_u)
        t["order_id"] = order_id
        t["receipt_token"] = receipt_token

        return {
            "ok": True,
            "paid": True,
            "scratched": False,
            "scratch_id": scratch_id,
            "card": card,
            "order_id": order_id,
            "receipt_token": receipt_token
        }

    return {"ok": True, "paid": False, "expired": False}

@app.post("/api/scratch/claim")
async def claim_scratch_reward(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payload"})

    order_id = str(body.get("order_id") or "").strip()
    receipt_token = str(body.get("receipt_token") or "").strip()
    roblox_username = _sanitize_plain(body.get("roblox_username") or "", 60).lstrip("@")
    roblox_id = _sanitize_plain(body.get("roblox_id") or "", 40) or None

    if not order_id or not receipt_token or not roblox_username:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Missing order ID, receipt token, or Roblox username."})

    client_ip = get_admin_effective_ip(request)
    blocked, b_reason = is_blacklisted(player_id=roblox_username, username=roblox_username, ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    async with _tx_lock:
        ord_match = next((o for o in orders if o.get("order_id") == order_id), None)
        if not ord_match:
            return JSONResponse(status_code=404, content={"ok": False, "error": "Reward order not found."})

        if not hmac.compare_digest(str(ord_match.get("token") or ""), receipt_token):
            return JSONResponse(status_code=403, content={"ok": False, "error": "Unauthorized: Invalid receipt token."})

        if ord_match.get("delivered") or ord_match.get("status") == "completed":
            return JSONResponse(status_code=400, content={"ok": False, "error": "This reward has already been delivered."})

        cur_u = get_user_from_req(request)
        if cur_u and not ord_match.get("user_id"):
            ord_match["user_id"] = cur_u["id"]

        ord_match["roblox_username"] = roblox_username
        ord_match["player_id"] = roblox_username
        if roblox_id:
            ord_match["roblox_id"] = roblox_id
            ord_match["profile_url"] = f"https://www.roblox.com/users/{roblox_id}/profile"
        ord_match["claim_submitted"] = True
        ord_match["rejected"] = False
        ord_match["status"] = "paid"
        ord_match["step"] = "pending"
        ord_match["label"] = f"Golden Scratch Winner ({ord_match.get('robux_amount', 0)} R$) — Claim submitted"
        save_orders()

    # Update real-time scratch history entry with verified Roblox username
    for h in scratch_data.get("history", []):
        if h.get("order_id") == order_id or h.get("scratch_id") == order_id:
            h["username"] = roblox_username
            save_scratch_data()
            break

    if not ord_match.get("telegram_alerted"):
        claim_markup = {
            "inline_keyboard": [
                [{"text": f"🌐 Roblox Profile (@{roblox_username})", "url": f"https://www.roblox.com/search/users?keyword={quote_plus(roblox_username)}"}],
                [
                    {"text": "✅ បាញ់រួចរាល់ (Complete)", "callback_data": f"complete:{order_id}"},
                    {"text": "❌ បដិសេធ (Reject)", "callback_data": f"reject:{order_id}"}
                ]
            ]
        }
        async def _send_scratch_claim_tg():
            rob_won = int(ord_match.get("robux_amount", 0))
            sent = await send_telegram_admin_alert(
                "🎫 <b>[SCRATCH CARD CLAIM] អតិថិជនស្នើសុំបើករង្វាន់ Robux</b>\n"
                f"🆔 <b>Order ID:</b> <code>{html.escape(order_id, quote=False)}</code>\n"
                f"👤 <b>ឈ្មោះគណនី Roblox:</b> <code>@{html.escape(roblox_username, quote=False)}</code>\n"
                f"🎁 <b>រង្វាន់ឈ្នះ៖</b> <b>{rob_won:,} Robux</b>\n"
                "⚡ សូមចូលទៅកាន់ Admin Orders Queue ដើម្បីបាញ់ Robux ជូនអតិថិជន!",
                reply_markup=claim_markup
            )
            if sent:
                ord_match["telegram_alerted"] = True
                save_orders()
        asyncio.create_task(_send_scratch_claim_tg())

    return {
        "ok": True,
        "message": "Claim submitted successfully! Admin will send your Robux shortly.",
        "order": {
            "order_id": ord_match["order_id"],
            "roblox_username": ord_match["roblox_username"],
            "robux_amount": ord_match.get("robux_amount", 0),
            "status": ord_match["status"],
            "step": ord_match["step"]
        }
    }

@app.post("/api/scratch/unclaimed")
@app.get("/api/scratch/unclaimed")
async def get_unclaimed_scratch_rewards(request: Request):
    try:
        body = await request.json() if (request.method == "POST" and await request.body()) else {}
    except Exception:
        body = {}
    cur_u = get_user_from_req(request)
    local_orders = body.get("local_orders", [])

    unclaimed = []
    for o in orders:
        if o.get("package_id") == "scratch_reward" and (o.get("step") in ("unclaimed", "rejected_resubmit", "pending", "pending_claim") or not o.get("delivered")):
            if cur_u and o.get("user_id") == cur_u["id"]:
                unclaimed.append(o)
            elif isinstance(local_orders, list):
                for lo in local_orders:
                    if lo.get("order_id") == o.get("order_id") and lo.get("token") == o.get("token"):
                        unclaimed.append(o)
                        break

    return {"ok": True, "unclaimed": unclaimed}

@app.get("/api/admin/scratch")
async def admin_get_scratch():
    return {
        "ok": True,
        "scratch_data": scratch_data
    }

@app.post("/api/admin/scratch/save")
async def admin_save_scratch(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payload"})

    scratch_data["enabled"] = bool(body.get("enabled", True))
    scratch_data["title"] = str(body.get("title") or "Golden Scratch Card").strip()
    scratch_data["subtitle"] = str(body.get("subtitle") or "").strip()
    if "card_price_usd" in body:
        scratch_data["card_price_usd"] = round(float(body["card_price_usd"]), 2)
    if "cost_per_1k_robux_usd" in body:
        scratch_data["cost_per_1k_robux_usd"] = round(float(body["cost_per_1k_robux_usd"]), 2)
    if "daily_free_scratch_enabled" in body:
        scratch_data["daily_free_scratch_enabled"] = bool(body["daily_free_scratch_enabled"])
    if "daily_free_scratch_cooldown_hours" in body:
        scratch_data["daily_free_scratch_cooldown_hours"] = int(body["daily_free_scratch_cooldown_hours"])
    if "daily_free_scratch_max_robux" in body:
        scratch_data["daily_free_scratch_max_robux"] = int(body["daily_free_scratch_max_robux"])
    if "prizes" in body and isinstance(body["prizes"], list):
        scratch_data["prizes"] = body["prizes"]

    save_scratch_data()
    return {"ok": True, "scratch_data": scratch_data}

@app.post("/api/admin/scratch/test-roll")
async def admin_test_scratch_roll():
    """Runs a 1,000-card Monte Carlo simulation for Scratch Card."""
    price = float(scratch_data.get("card_price_usd", 0.25))
    cost_per_r = float(scratch_data.get("cost_per_1k_robux_usd", 4.0)) / 1000.0

    counts: Dict[str, int] = {}
    total_robux = 0
    for _ in range(1000):
        c = generate_scratch_card(is_daily_free=False)
        lbl = c.get("prize_label", "Thank You")
        counts[lbl] = counts.get(lbl, 0) + 1
        total_robux += int(c.get("win_robux", 0))

    sim_rev = round(price * 1000, 2)
    sim_cost = round(total_robux * cost_per_r, 2)
    sim_profit = round(sim_rev - sim_cost, 2)
    return {
        "ok": True,
        "simulated_cards": 1000,
        "revenue_usd": sim_rev,
        "robux_awarded": total_robux,
        "estimated_cost_usd": sim_cost,
        "estimated_profit_usd": sim_profit,
        "breakdown": counts
    }

@app.post("/api/admin/scratch/reset-stats")
async def admin_reset_scratch_stats():
    scratch_data["total_cards_scratched"] = 0
    scratch_data["total_revenue_usd"] = 0.0
    scratch_data["total_robux_awarded"] = 0
    scratch_data["history"] = []
    save_scratch_data()
    return {"ok": True, "message": "Scratch statistics and history cleared."}

# ==========================================
# ROBLOX MYSTERY BOX / LUCKY CASES API
# ==========================================

@app.get("/api/box/config")
async def get_box_config(request: Request):
    token = request.headers.get("Authorization", "").replace("Bearer ", "").strip()
    cur_u = None
    if token:
        cur_u = next((u for u in users if u.get("token") == token), None)

    recent_winners = []
    for h in box_data.get("history", []):
        if int(h.get("robux", 0)) > 0:
            recent_winners.append({
                "username": h.get("username", "Lucky Player"),
                "case_name": h.get("case_name", "Mystery Case"),
                "robux": h.get("robux", 0),
                "created_at": h.get("created_at")
            })
            if len(recent_winners) >= 15:
                break

    client_ip = get_admin_effective_ip(request)
    daily_enabled = bool(box_data.get("daily_free_enabled", True))
    cooldown_hours = max(1, int(box_data.get("daily_free_cooldown_hours", 24)))
    now = datetime.now(timezone.utc)

    can_free = False
    remaining_sec = 0

    if daily_enabled:
        last_dt = None
        if cur_u and cur_u.get("last_daily_free_box_at"):
            try:
                last_dt = datetime.fromisoformat(cur_u["last_daily_free_box_at"])
            except Exception:
                pass
        if not last_dt:
            ip_str = _free_spin_ips.get("box:" + client_ip)
            if ip_str:
                try:
                    last_dt = datetime.fromisoformat(ip_str)
                except Exception:
                    pass

        if not last_dt:
            can_free = True
        else:
            diff_sec = (now - last_dt).total_seconds()
            total_cd = cooldown_hours * 3600
            if diff_sec >= total_cd:
                can_free = True
            else:
                remaining_sec = max(0, int(total_cd - diff_sec))

    return {
        "ok": True,
        "enabled": bool(box_data.get("enabled", True)),
        "title": box_data.get("title", "Roblox Mystery Box"),
        "subtitle": box_data.get("subtitle", "Open lucky cases to reveal instant Robux prizes!"),
        "cases": box_data.get("cases", {}),
        "recent_winners": recent_winners,
        "daily_free": {
            "enabled": daily_enabled,
            "case_id": "bronze",
            "cooldown_hours": cooldown_hours,
            "max_robux": int(box_data.get("daily_free_max_robux", 25)),
            "can_open": can_free,
            "remaining_seconds": remaining_sec,
            "is_logged_in": bool(cur_u)
        }
    }

@app.get("/api/box/recent-winners")
async def get_box_recent_winners():
    recent = []
    for h in box_data.get("history", []):
        if int(h.get("robux", 0)) > 0:
            recent.append({
                "username": h.get("username", "Lucky Player"),
                "case_name": h.get("case_name", "Mystery Case"),
                "robux": h.get("robux", 0),
                "created_at": h.get("created_at")
            })
            if len(recent) >= 20:
                break
    return {"ok": True, "recent_winners": recent}

@app.post("/api/box/daily-free")
async def claim_daily_free_box(request: Request):
    if not box_data.get("enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Mystery Box is temporarily disabled by Admin."})
    if not box_data.get("daily_free_enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Daily Free Box is disabled by Admin."})

    client_ip = get_admin_effective_ip(request)
    cur_u = get_user_from_req(request)
    if not cur_u:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Please sign in to claim your Daily Free Box!"})
    if not _has_paid_order_since(cur_u, cur_u.get("last_daily_free_box_at")):
        return JSONResponse(status_code=400, content={
            "ok": False,
            "error": "ត្រូវទិញទំនិញ ឬប្រអប់យ៉ាងតិច ១ ដងសិន ទើបអាចទទួលបាន Daily Free Box! (Buy at least 1 paid order to unlock Daily Free Box)"
        })
    body = await request.json() if (await request.body()) else {}
    username = _sanitize_plain(body.get("username") or "", 60).lstrip("@")
    display_name = _sanitize_plain(body.get("display_name") or username or (cur_u["username"] if cur_u else "Lucky Player"), 60)
    avatar = "/media/rolea-logo.webp"

    cooldown_hours = max(1, int(box_data.get("daily_free_cooldown_hours", 24)))
    now = datetime.now(timezone.utc)
    total_cd = cooldown_hours * 3600

    last_dt = None
    if cur_u and cur_u.get("last_daily_free_box_at"):
        try:
            last_dt = datetime.fromisoformat(cur_u["last_daily_free_box_at"])
        except Exception:
            pass
    if not last_dt:
        ip_str = _free_spin_ips.get("box:" + client_ip)
        if ip_str:
            try:
                last_dt = datetime.fromisoformat(ip_str)
            except Exception:
                pass

    if last_dt:
        diff_sec = (now - last_dt).total_seconds()
        if diff_sec < total_cd:
            rem = int(total_cd - diff_sec)
            return JSONResponse(status_code=429, content={"ok": False, "error": f"Daily Free Box already claimed. Try again in {rem // 3600}h {(rem % 3600) // 60}m.", "remaining_seconds": rem})

    if cur_u:
        cur_u["last_daily_free_box_at"] = now.isoformat()
        save_users()
    _free_spin_ips["box:" + client_ip] = now.isoformat()

    max_free_r = max(1, int(box_data.get("daily_free_max_robux", 25)))
    win_item, reel, win_idx = roll_mystery_box("bronze", is_daily_free=True, max_free_robux=max_free_r)
    ticket_id = "BOXFREE" + secrets.token_hex(4).upper()
    order_id, receipt_token = _finalize_box_win_order("bronze", "Bronze Case", username, None, avatar, display_name, "Daily Free", ticket_id, win_item, cur_u)

    robux_won = int(win_item.get("robux", 0))
    return {
        "ok": True,
        "paid": True,
        "case_id": "bronze",
        "case_name": "Bronze Case",
        "ticket_id": ticket_id,
        "result": win_item,
        "reel": reel,
        "win_index": win_idx,
        "order_id": order_id,
        "receipt_token": receipt_token,
        "remaining_seconds": total_cd,
        "message": f"Congratulations! You won {robux_won} Robux!" if robux_won > 0 else "Thank you for opening! Come back tomorrow for another Free Box."
    }

@app.post("/api/box/create-ticket")
async def create_box_ticket(request: Request):
    if not box_data.get("enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Mystery Box is temporarily disabled by Admin."})

    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payload"})

    case_id = str(body.get("case_id") or "bronze").lower().strip()
    cases = box_data.get("cases", {})
    if case_id not in cases:
        return JSONResponse(status_code=400, content={"ok": False, "error": f"Unknown case '{case_id}'"})

    case_info = cases[case_id]
    price = round(float(case_info.get("price_usd", 0.20)), 2)
    pay_method = str(body.get("payment_method") or "wallet").lower().strip()
    if pay_method not in ("wallet", "khqr"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payment method"})

    current_user = get_user_from_req(request)
    username = _sanitize_plain(body.get("username") or "", 60).lstrip("@")
    display_name = _sanitize_plain(body.get("display_name") or username or (current_user["username"] if current_user else "Lucky Player"), 60)
    avatar = "/media/rolea-logo.webp"

    client_ip = get_admin_effective_ip(request)
    blocked, b_reason = is_blacklisted(player_id=username or None, username=username or None, ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    ticket_id = "BOX" + secrets.token_hex(4).upper()

    if pay_method == "wallet":
        if not current_user:
            return JSONResponse(status_code=401, content={"ok": False, "error": "Please sign in to open boxes with Rolea Wallet."})
        async with _tx_lock:
            wg_ok, wg_msg = _check_and_enforce_wallet_guard(current_user, price)
            if not wg_ok:
                return JSONResponse(status_code=403, content={"ok": False, "error": wg_msg})
            if float(current_user.get("balance", 0.0)) < price:
                return JSONResponse(status_code=400, content={"ok": False, "error": f"Insufficient Rolea Wallet balance (${float(current_user.get('balance', 0.0)):.2f}). Please top up first or use KHQR."})

            current_user["balance"] = round(float(current_user.get("balance", 0.0)) - price, 2)
            save_users()
            wallet_transactions.insert(0, {
                "id": "wtx_" + secrets.token_hex(4),
                "user_id": current_user["id"],
                "type": "spend",
                "amount": -price,
                "order_id": ticket_id,
                "product": f"Mystery Box ({case_info.get('name', case_id)})",
                "date": datetime.now(timezone.utc).isoformat()
            })
            save_wallet_tx()

            win_item, reel, win_idx = roll_mystery_box(case_id, is_daily_free=False)
            order_id, receipt_token = _finalize_box_win_order(case_id, case_info.get("name", case_id), username, None, avatar, display_name, "Rolea Wallet", ticket_id, win_item, current_user)
            return {
                "ok": True,
                "paid": True,
                "case_id": case_id,
                "case_name": case_info.get("name", case_id),
                "ticket_id": ticket_id,
                "result": win_item,
                "reel": reel,
                "win_index": win_idx,
                "order_id": order_id,
                "receipt_token": receipt_token,
                "remaining_balance": current_user["balance"]
            }

    # KHQR payment ticket
    khqr_res = await create_khqrpay_order(price, ticket_id)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(minutes=5)).isoformat()
    khqrpay_id = None
    qr_url = ""
    payment_url = ""
    aba_deeplink = ""

    if khqr_res and khqr_res.get("id"):
        khqrpay_id = khqr_res["id"]
        qr_url = khqr_res.get("qr_image", "")
        payment_url = khqr_res.get("checkout_url") or f"https://khqrpay.site/pay/{khqrpay_id}"
        aba_deeplink = khqr_res.get("aba_deeplink", "")
        if khqr_res.get("expires_at"):
            expires_at = khqr_res["expires_at"]
    if not qr_url:
        amt_str = f"{price:.2f}"
        amt_len = f"{len(amt_str):02d}"
        khqr_payload = f"00020101021229370016bakong@rolea010108{ticket_id}520459995303840540{amt_len}{amt_str}5802KH5911ROLEA TOPUP6010PHNOM PENH62240108{ticket_id}0708ROLEATOPUP6304"
        qr_url = generate_khqr_data_url(khqr_payload)
        payment_url = f"https://khqrpay.site/pay/{ticket_id}"

    if len(pending_box_tickets) >= 2000:
        unpaid_keys = [k for k, v in pending_box_tickets.items() if not v.get("paid") or v.get("opened")]
        for k in unpaid_keys[:500]:
            pending_box_tickets.pop(k, None)

    pending_box_tickets[ticket_id] = {
        "ticket_id": ticket_id,
        "case_id": case_id,
        "case_name": case_info.get("name", case_id),
        "khqrpay_id": khqrpay_id,
        "username": username,
        "display_name": display_name,
        "avatar": avatar,
        "price": price,
        "paid": False,
        "opened": False,
        "created_at": now.isoformat(),
        "expires_at": expires_at,
        "client_ip": client_ip,
        "user_id": current_user["id"] if current_user else None
    }

    return {
        "ok": True,
        "paid": False,
        "ticket_id": ticket_id,
        "case_id": case_id,
        "case_name": case_info.get("name", case_id),
        "price": price,
        "currency": "USD",
        "qr_image": qr_url,
        "qr_url": qr_url,
        "payment_url": payment_url,
        "aba_deeplink": aba_deeplink,
        "expires_at": expires_at
    }

@app.get("/api/box/ticket/{ticket_id}")
async def get_box_ticket_status(ticket_id: str):
    ticket = pending_box_tickets.get(ticket_id)
    if not ticket:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Mystery Box ticket not found."})

    if ticket.get("paid"):
        return {
            "ok": True,
            "paid": True,
            "opened": bool(ticket.get("opened")),
            "ticket_id": ticket_id,
            "case_id": ticket.get("case_id"),
            "case_name": ticket.get("case_name"),
            "result": ticket.get("result"),
            "reel": ticket.get("reel"),
            "win_index": ticket.get("win_index"),
            "order_id": ticket.get("order_id"),
            "receipt_token": ticket.get("receipt_token")
        }

    khqrpay_id = ticket.get("khqrpay_id")
    is_paid = False
    if khqrpay_id:
        try:
            status_data = await check_khqrpay_status(khqrpay_id)
            if status_data and (status_data.get("paid") is True or str(status_data.get("status", "")).lower() in ("paid", "completed", "success")):
                is_paid = True
        except Exception:
            pass

    if is_paid:
        ticket["paid"] = True
        ticket["opened"] = True
        case_id = ticket.get("case_id", "bronze")
        case_name = ticket.get("case_name", "Bronze Case")
        cur_u = next((u for u in users if u.get("id") == ticket.get("user_id")), None) if ticket.get("user_id") else None

        win_item, reel, win_idx = roll_mystery_box(case_id, is_daily_free=False)
        order_id, receipt_token = _finalize_box_win_order(
            case_id, case_name, ticket.get("username", ""), None,
            ticket.get("avatar", ""), ticket.get("display_name", ""),
            "ABA KHQR", ticket_id, win_item, cur_u
        )

        ticket["result"] = win_item
        ticket["reel"] = reel
        ticket["win_index"] = win_idx
        ticket["order_id"] = order_id
        ticket["receipt_token"] = receipt_token

        return {
            "ok": True,
            "paid": True,
            "opened": True,
            "ticket_id": ticket_id,
            "case_id": case_id,
            "case_name": case_name,
            "result": win_item,
            "reel": reel,
            "win_index": win_idx,
            "order_id": order_id,
            "receipt_token": receipt_token
        }

    return {"ok": True, "paid": False, "ticket_id": ticket_id}

@app.post("/api/box/claim")
async def claim_box_reward(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payload"})

    order_id = str(body.get("order_id") or "").strip()
    receipt_token = str(body.get("receipt_token") or "").strip()
    roblox_username = _sanitize_plain(body.get("roblox_username") or "", 60).lstrip("@")
    roblox_id = _sanitize_plain(body.get("roblox_id") or "", 40) or None

    if not order_id or not receipt_token or not roblox_username:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Missing order ID, receipt token, or Roblox username."})

    client_ip = get_admin_effective_ip(request)
    blocked, b_reason = is_blacklisted(player_id=roblox_username, username=roblox_username, ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    async with _tx_lock:
        ord_match = next((o for o in orders if o.get("order_id") == order_id), None)
        if not ord_match:
            return JSONResponse(status_code=404, content={"ok": False, "error": "Reward order not found."})

        if not hmac.compare_digest(str(ord_match.get("token") or ""), receipt_token):
            return JSONResponse(status_code=403, content={"ok": False, "error": "Unauthorized: Invalid receipt token."})

        if ord_match.get("delivered") or ord_match.get("status") == "completed":
            return JSONResponse(status_code=400, content={"ok": False, "error": "This reward has already been delivered."})

        cur_u = get_user_from_req(request)
        if cur_u and not ord_match.get("user_id"):
            ord_match["user_id"] = cur_u["id"]

        ord_match["roblox_username"] = roblox_username
        ord_match["player_id"] = roblox_username
        if roblox_id:
            ord_match["roblox_id"] = roblox_id
            ord_match["profile_url"] = f"https://www.roblox.com/users/{roblox_id}/profile"
        ord_match["claim_submitted"] = True
        ord_match["rejected"] = False
        ord_match["status"] = "paid"
        ord_match["step"] = "pending"
        ord_match["label"] = f"Mystery Box Winner ({ord_match.get('robux_amount', 0)} R$) - Claim submitted (@{roblox_username})"
        save_orders()

    for h in box_data.get("history", []):
        if h.get("order_id") == order_id or h.get("box_id") == order_id:
            h["username"] = roblox_username
            save_box_data()
            break

    if not ord_match.get("telegram_alerted"):
        claim_markup = {
            "inline_keyboard": [
                [{"text": f"Roblox Profile (@{roblox_username})", "url": f"https://www.roblox.com/search/users?keyword={quote_plus(roblox_username)}"}],
                [
                    {"text": "Complete", "callback_data": f"complete:{order_id}"},
                    {"text": "Reject", "callback_data": f"reject:{order_id}"}
                ]
            ]
        }
        async def _send_box_claim_tg():
            rob_won = int(ord_match.get("robux_amount", 0))
            case_label = html.escape(str(ord_match.get("case_name") or "Mystery Box"), quote=False)
            alert_msg = (
                "📦 <b>[MYSTERY BOX CLAIM] អតិថិជនស្នើសុំបើករង្វាន់ Robux</b>\n"
                f"🆔 <b>Order ID:</b> <code>{html.escape(order_id, quote=False)}</code>\n"
                f"🎁 <b>ប្រភេទប្រអប់៖</b> <b>{case_label}</b>\n"
                f"👤 <b>ឈ្មោះគណនី Roblox:</b> <code>@{html.escape(roblox_username, quote=False)}</code>\n"
                f"💎 <b>រង្វាន់ឈ្នះ៖</b> <b>+{rob_won:,} Robux</b>\n"
                "⚡ សូមចូលទៅកាន់ Admin Orders Queue ដើម្បីបាញ់ Robux ជូនអតិថិជន!"
            )
            sent = await send_telegram_admin_alert(alert_msg, reply_markup=claim_markup)
            if sent:
                ord_match["telegram_alerted"] = True
                save_orders()
        asyncio.create_task(_send_box_claim_tg())

    return {
        "ok": True,
        "message": "Claim submitted successfully! Admin will send your Robux shortly.",
        "order": {
            "order_id": ord_match["order_id"],
            "roblox_username": ord_match["roblox_username"],
            "robux_amount": ord_match.get("robux_amount", 0),
            "status": ord_match["status"],
            "step": ord_match["step"]
        }
    }

@app.post("/api/box/unclaimed")
async def get_unclaimed_box_rewards(request: Request):
    body = await request.json() if (await request.body()) else {}
    cur_u = get_user_from_req(request)
    local_orders = body.get("local_orders", [])

    unclaimed = []
    for o in orders:
        if o.get("package_id") == "box_reward" and (o.get("step") in ("unclaimed", "rejected_resubmit", "pending") or not o.get("delivered")):
            if cur_u and o.get("user_id") == cur_u["id"]:
                unclaimed.append(o)
            elif isinstance(local_orders, list):
                for lo in local_orders:
                    if lo.get("order_id") == o.get("order_id") and lo.get("token") == o.get("token"):
                        unclaimed.append(o)
                        break

    return {"ok": True, "unclaimed": unclaimed}

@app.get("/api/admin/box")
async def admin_get_box():
    return {
        "ok": True,
        "box_data": box_data
    }

@app.post("/api/admin/box/save")
async def admin_save_box(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payload"})

    box_data["enabled"] = bool(body.get("enabled", True))
    box_data["title"] = str(body.get("title") or "Roblox Mystery Box").strip()
    box_data["subtitle"] = str(body.get("subtitle") or "").strip()
    if "cost_per_1k_robux_usd" in body:
        box_data["cost_per_1k_robux_usd"] = round(float(body["cost_per_1k_robux_usd"]), 2)
    if "telegram_alert_enabled" in body:
        box_data["telegram_alert_enabled"] = bool(body["telegram_alert_enabled"])
    if "cases" in body and isinstance(body["cases"], dict):
        box_data["cases"] = body["cases"]

    save_box_data()
    return {"ok": True, "box_data": box_data}

@app.post("/api/admin/box/test-roll")
async def admin_test_box_roll(request: Request):
    """Runs a 1,000-box simulation for a given case tier."""
    body = await request.json() if (await request.body()) else {}
    target_case_id = str(body.get("case_id") or "bronze").lower().strip()
    cases = box_data.get("cases", {})
    if target_case_id not in cases:
        target_case_id = "bronze"
    case_info = cases.get(target_case_id, {})
    price = float(case_info.get("price_usd", 0.20))
    cost_per_r = float(box_data.get("cost_per_1k_robux_usd", 4.0)) / 1000.0

    counts: Dict[str, int] = {}
    total_robux = 0
    for _ in range(1000):
        res_item, _, _ = roll_mystery_box(target_case_id)
        lbl = res_item.get("label", "Thank You")
        counts[lbl] = counts.get(lbl, 0) + 1
        total_robux += int(res_item.get("robux", 0))

    sim_rev = round(price * 1000, 2)
    sim_cost = round(total_robux * cost_per_r, 2)
    sim_prof = round(sim_rev - sim_cost, 2)

    return {
        "ok": True,
        "case_id": target_case_id,
        "case_name": case_info.get("name", target_case_id),
        "cards_simulated": 1000,
        "revenue_usd": sim_rev,
        "robux_awarded": total_robux,
        "estimated_cost_usd": sim_cost,
        "estimated_profit_usd": sim_prof,
        "profit_margin_pct": round((sim_prof / sim_rev * 100), 1) if sim_rev > 0 else 0,
        "prize_counts": counts
    }

@app.post("/api/admin/box/reset-stats")
async def admin_reset_box_stats():
    box_data["total_boxes_opened"] = 0
    box_data["total_revenue_usd"] = 0.0
    box_data["total_robux_awarded"] = 0
    box_data["history"] = []
    save_box_data()
    return {"ok": True, "message": "Mystery Box statistics and history cleared."}


# ==========================================
# ROBUX CRASH ROCKET API
# ==========================================

@app.get("/api/crash/config")
@app.get("/api/crash/config/")
async def get_crash_config():
    recent_winners = []
    for h in crash_data.get("history", [])[:15]:
        if h.get("won") and int(h.get("robux", 0)) > 0:
            recent_winners.append({
                "username": h.get("username", "Lucky Player"),
                "multiplier": h.get("multiplier", 1.00),
                "robux": h.get("robux", 0),
                "created_at": h.get("created_at")
            })

    return {
        "ok": True,
        "enabled": bool(crash_data.get("enabled", True)),
        "title": crash_data.get("title", "Robux Crash"),
        "subtitle": crash_data.get("subtitle", ""),
        "min_bet_usd": float(crash_data.get("min_bet_usd", 0.10)),
        "max_bet_usd": float(crash_data.get("max_bet_usd", 25.00)),
        "max_multiplier": float(crash_data.get("max_multiplier", 100.0)),
        "robux_per_usd": int(crash_data.get("robux_per_usd", 100)),
        "recent_crash_points": crash_data.get("recent_crash_points", [])[:15],
        "recent_winners": recent_winners
    }

@app.get("/api/crash/create-bet")
@app.get("/api/crash/create-bet/")
async def get_crash_bet_help():
    return JSONResponse(status_code=405, content={"ok": False, "error": "POST method required to launch Crash game."})

@app.post("/api/crash/create-bet")
@app.post("/api/crash/create-bet/")
async def create_crash_bet(request: Request):
    if not crash_data.get("enabled", True):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Robux Crash is temporarily disabled by Admin."})

    try:
        body = await request.json() if (await request.body()) else {}
    except (ClientDisconnect, asyncio.CancelledError):
        return Response(status_code=499)
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payload"})

    bet_amount = round(float(body.get("bet_amount_usd") or 0.20), 2)
    min_b = float(crash_data.get("min_bet_usd", 0.10))
    max_b = float(crash_data.get("max_bet_usd", 25.00))

    if bet_amount < min_b or bet_amount > max_b:
        return JSONResponse(status_code=400, content={"ok": False, "error": f"Bet amount must be between ${min_b:.2f} and ${max_b:.2f} USD."})

    pay_method = str(body.get("payment_method") or "wallet").lower().strip()
    current_user = get_user_from_req(request)
    client_ip = get_admin_effective_ip(request)

    username = _sanitize_plain(body.get("username") or (current_user["username"] if current_user else "Lucky Player"), 60).lstrip("@")
    blocked, b_reason = is_blacklisted(player_id=username or None, username=username or None, ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    session_id = "CRASH_" + secrets.token_hex(6).upper()
    edge = float(crash_data.get("house_edge_pct", 6.0))
    max_m = float(crash_data.get("max_multiplier", 100.0))
    crash_point = generate_crash_multiplier(edge, max_m)
    r_rate = int(crash_data.get("robux_per_usd", 100))
    base_robux = int(round(bet_amount * r_rate))

    now = datetime.now(timezone.utc)

    if pay_method == "wallet":
        if not current_user:
            return JSONResponse(status_code=401, content={"ok": False, "error": "Please sign in to play Robux Crash with Rolea Wallet."})

        async with _tx_lock:
            wg_ok, wg_msg = _check_and_enforce_wallet_guard(current_user, bet_amount)
            if not wg_ok:
                return JSONResponse(status_code=403, content={"ok": False, "error": wg_msg})
            if float(current_user.get("balance", 0.0)) < bet_amount:
                return JSONResponse(status_code=400, content={"ok": False, "error": f"Insufficient Rolea Wallet balance (${float(current_user.get('balance', 0.0)):.2f}). Please top up first or use KHQR."})

            current_user["balance"] = round(float(current_user.get("balance", 0.0)) - bet_amount, 2)
            save_users()
            wallet_transactions.insert(0, {
                "id": "wtx_" + secrets.token_hex(4),
                "user_id": current_user["id"],
                "type": "spend",
                "amount": -bet_amount,
                "order_id": session_id,
                "product": "Robux Crash Bet",
                "date": now.isoformat()
            })
            save_wallet_tx()

        # Save session
        active_crash_sessions[session_id] = {
            "session_id": session_id,
            "user_id": current_user["id"],
            "username": username,
            "bet_usd": bet_amount,
            "base_robux": base_robux,
            "crash_point": crash_point,
            "started_at": now.isoformat(),
            "cashed_out": False,
            "won": False,
            "client_ip": client_ip,
            "payment_method": "Rolea Wallet"
        }

        # Update crash stats
        crash_data["total_bets"] = int(crash_data.get("total_bets", 0)) + 1
        crash_data["total_wagered_usd"] = round(float(crash_data.get("total_wagered_usd", 0.0)) + bet_amount, 2)
        save_crash_data()

        return {
            "ok": True,
            "paid": True,
            "session_id": session_id,
            "bet_usd": bet_amount,
            "base_robux": base_robux,
            "crash_point": crash_point, # delivered to client loop
            "remaining_balance": current_user["balance"]
        }

    # KHQR Ticket Flow
    khqr_res = await create_khqrpay_order(bet_amount, session_id)
    expires_at = (now + timedelta(minutes=5)).isoformat()
    khqrpay_id = None
    qr_url = ""
    aba_deeplink = ""

    if khqr_res and khqr_res.get("id"):
        khqrpay_id = khqr_res["id"]
        qr_url = khqr_res.get("qr_image", "")
        aba_deeplink = khqr_res.get("aba_deeplink", "")
        if khqr_res.get("expires_at"):
            expires_at = khqr_res["expires_at"]

    if not qr_url:
        amt_str = f"{bet_amount:.2f}"
        amt_len = f"{len(amt_str):02d}"
        khqr_payload = f"00020101021229370016bakong@rolea010108{session_id}520459995303840540{amt_len}{amt_str}5802KH5911ROLEA TOPUP6010PHNOM PENH62240108{session_id}0708ROLEATOPUP6304"
        qr_url = generate_khqr_data_url(khqr_payload)

    pending_crash_tickets[session_id] = {
        "session_id": session_id,
        "user_id": current_user["id"] if current_user else None,
        "username": username,
        "bet_usd": bet_amount,
        "base_robux": base_robux,
        "crash_point": crash_point,
        "paid": False,
        "khqrpay_id": khqrpay_id,
        "created_at": now.isoformat(),
        "expires_at": expires_at,
        "client_ip": client_ip,
        "payment_method": "ABA KHQR"
    }

    return {
        "ok": True,
        "paid": False,
        "ticket_id": session_id,
        "session_id": session_id,
        "bet_usd": bet_amount,
        "qr_image": qr_url,
        "aba_deeplink": aba_deeplink,
        "expires_at": expires_at
    }

@app.get("/api/crash/ticket/{ticket_id}")
@app.get("/api/crash/ticket/{ticket_id}/")
async def get_crash_ticket(ticket_id: str):
    ticket = pending_crash_tickets.get(ticket_id)
    if not ticket:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Ticket not found"})

    if not ticket.get("paid"):
        khqrpay_id = ticket.get("khqrpay_id")
        if khqrpay_id:
            status_res = await check_khqrpay_status(khqrpay_id)
            if status_res and (status_res.get("paid") is True or str(status_res.get("status", "")).lower() in ("paid", "completed", "success")):
                ticket["paid"] = True

    if ticket.get("paid"):
        active_crash_sessions[ticket_id] = {
            "session_id": ticket_id,
            "user_id": ticket.get("user_id"),
            "username": ticket.get("username", "Lucky Player"),
            "bet_usd": ticket.get("bet_usd", 0.20),
            "base_robux": ticket.get("base_robux", 20),
            "crash_point": ticket.get("crash_point", 2.00),
            "started_at": datetime.now(timezone.utc).isoformat(),
            "cashed_out": False,
            "won": False,
            "client_ip": ticket.get("client_ip"),
            "payment_method": "ABA KHQR"
        }
        crash_data["total_bets"] = int(crash_data.get("total_bets", 0)) + 1
        crash_data["total_wagered_usd"] = round(float(crash_data.get("total_wagered_usd", 0.0)) + ticket.get("bet_usd", 0.20), 2)
        save_crash_data()

        return {
            "ok": True,
            "paid": True,
            "session_id": ticket_id,
            "base_robux": ticket.get("base_robux"),
            "crash_point": ticket.get("crash_point")
        }

    return {"ok": True, "paid": False}

@app.post("/api/crash/cashout")
@app.post("/api/crash/cashout/")
async def cashout_crash_bet(request: Request):
    try:
        body = await request.json() if (await request.body()) else {}
    except (ClientDisconnect, asyncio.CancelledError):
        return Response(status_code=499)
    except Exception:
        body = {}
    session_id = str(body.get("session_id") or "").strip()
    cashout_mult = round(float(body.get("cashout_multiplier") or 1.00), 2)

    sess = active_crash_sessions.get(session_id)
    if not sess:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Session not found or expired"})

    if sess.get("cashed_out"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Already cashed out"})

    crash_point = float(sess.get("crash_point", 1.00))
    started_at_str = sess.get("started_at")
    now_dt = datetime.now(timezone.utc)

    # Mathematical Anti-Speedhack & Flight Verification
    if started_at_str:
        try:
            started_dt = datetime.fromisoformat(started_at_str.replace("Z", "+00:00"))
            elapsed_sec = max(0.0, (now_dt - started_dt).total_seconds())
            crash_flight_duration = max(0.0, math.log(max(1.0, crash_point)) / 0.065)
            if elapsed_sec > (crash_flight_duration + 0.6):
                sess["cashed_out"] = True
                sess["won"] = False
                return {
                    "ok": True,
                    "won": False,
                    "message": f"Rocket crashed at {crash_point:.2f}x before cashout!",
                    "crash_point": crash_point
                }
            max_possible_mult = round(math.exp(0.065 * (elapsed_sec + 0.8)), 2)
            if cashout_mult > max_possible_mult:
                cashout_mult = max(1.00, min(cashout_mult, max_possible_mult))
        except Exception:
            pass

    if cashout_mult > crash_point:
        sess["cashed_out"] = True
        sess["won"] = False
        return {
            "ok": True,
            "won": False,
            "message": f"Rocket crashed at {crash_point:.2f}x before cashout!",
            "crash_point": crash_point
        }

    # WIN!
    sess["cashed_out"] = True
    sess["won"] = True
    sess["claimed_mult"] = cashout_mult
    base_robux = int(sess.get("base_robux", 20))
    robux_won = int(round(base_robux * cashout_mult))

    now_iso = datetime.now(timezone.utc).isoformat()
    order_id = "CRASH_" + secrets.token_hex(4).upper()
    receipt_token = secrets.token_hex(16)
    clean_user = _sanitize_plain(sess.get("username", "Lucky Player"), 60)

    # Record winning order in store orders queue
    new_order = {
        "order_id": order_id,
        "token": receipt_token,
        "user_id": sess.get("user_id"),
        "player_id": "",
        "username": clean_user,
        "roblox_username": "",
        "product_id": "robux",
        "product_name": f"Robux Crash ({cashout_mult:.2f}x Win)",
        "package_id": "crash_reward",
        "package_name": f"{robux_won:,} Robux",
        "amount": float(sess.get("bet_usd", 0.20)),
        "robux_amount": robux_won,
        "quantity": 1,
        "payment_method": sess.get("payment_method", "Rolea Wallet"),
        "status": "pending",
        "step": "unclaimed",
        "delivered": False,
        "created_at": now_iso
    }
    orders.insert(0, new_order)
    save_orders()

    # Update stats & history
    crash_data["total_robux_awarded"] = int(crash_data.get("total_robux_awarded", 0)) + robux_won
    history = crash_data.setdefault("history", [])
    history.insert(0, {
        "order_id": order_id,
        "username": clean_user,
        "bet_usd": sess.get("bet_usd", 0.20),
        "multiplier": cashout_mult,
        "crash_point": crash_point,
        "robux": robux_won,
        "won": True,
        "payment_method": sess.get("payment_method", "Rolea Wallet"),
        "created_at": now_iso
    })
    if len(history) > 200:
        crash_data["history"] = history[:200]

    # Prepend to recent crash points
    recent_pts = crash_data.setdefault("recent_crash_points", [])
    recent_pts.insert(0, crash_point)
    if len(recent_pts) > 20:
        crash_data["recent_crash_points"] = recent_pts[:20]

    save_crash_data()

    # Telegram alert for Big Wins (>= 5.0x)
    if crash_data.get("telegram_alert_enabled", True) and (cashout_mult >= 3.0 or robux_won >= 100):
        async def _send_crash_tg():
            bot_token = get_telegram_bot_token()
            chat_id = settings.get("telegram_chat_id")
            if bot_token and chat_id:
                msg = (
                    f"🚀 <b>ROBUX CRASH BIG WIN!</b>\n\n"
                    f"👤 Player: <b>{html.escape(clean_user)}</b>\n"
                    f"💰 Multiplier: <b>{cashout_mult:.2f}x</b> (Crash Point: {crash_point:.2f}x)\n"
                    f"🎉 Robux Won: <b>{robux_won:,} Robux</b>\n"
                    f"💵 Bet Amount: ${sess.get('bet_usd', 0.20):.2f}\n"
                    f"🆔 Order: <code>{order_id}</code>"
                )
                await send_telegram_direct_message(bot_token, chat_id, msg)
        asyncio.create_task(_send_crash_tg())

    return {
        "ok": True,
        "won": True,
        "robux": robux_won,
        "multiplier": cashout_mult,
        "crash_point": crash_point,
        "order_id": order_id,
        "receipt_token": receipt_token
    }

@app.post("/api/crash/claim")
@app.post("/api/crash/claim/")
async def claim_crash_reward(request: Request):
    try:
        body = await request.json() if (await request.body()) else {}
    except (ClientDisconnect, asyncio.CancelledError):
        return Response(status_code=499)
    except Exception:
        body = {}
    order_id = str(body.get("order_id") or "").strip()
    token = str(body.get("receipt_token") or "").strip()
    roblox_user = _sanitize_plain(body.get("roblox_username") or "", 60).lstrip("@")

    if not order_id or not token or not roblox_user:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Order ID, receipt token, and Roblox username are required."})

    client_ip = get_admin_effective_ip(request)
    blocked, b_reason = is_blacklisted(player_id=roblox_user, username=roblox_user, ip=client_ip)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": f"Account blocked: {b_reason}"})

    async with _tx_lock:
        ord_match = next((o for o in orders if o.get("order_id") == order_id), None)
        if not ord_match:
            return JSONResponse(status_code=404, content={"ok": False, "error": "Crash winning order not found."})

        if not hmac.compare_digest(str(ord_match.get("token") or ""), token):
            return JSONResponse(status_code=403, content={"ok": False, "error": "Unauthorized: Invalid claim receipt token."})

        if ord_match.get("delivered") or ord_match.get("status") == "completed":
            return JSONResponse(status_code=400, content={"ok": False, "error": "This reward has already been delivered."})

        cur_u = get_user_from_req(request)
        if cur_u and not ord_match.get("user_id"):
            ord_match["user_id"] = cur_u["id"]

        ord_match["player_id"] = roblox_user
        ord_match["roblox_username"] = roblox_user
        ord_match["step"] = "pending_claim"
        ord_match["claim_submitted"] = True
        save_orders()

    return {
        "ok": True,
        "message": "Claim submitted successfully! Admin will send your Robux shortly."
    }

@app.post("/api/crash/unclaimed")
@app.get("/api/crash/unclaimed")
async def get_unclaimed_crash_rewards(request: Request):
    try:
        body = await request.json() if (request.method == "POST" and await request.body()) else {}
    except Exception:
        body = {}
    cur_u = get_user_from_req(request)
    local_orders = body.get("local_orders", [])

    unclaimed = []
    for o in orders:
        if o.get("package_id") == "crash_reward" and (o.get("step") in ("unclaimed", "rejected_resubmit", "pending", "pending_claim") or not o.get("delivered")):
            if cur_u and o.get("user_id") == cur_u["id"]:
                unclaimed.append(o)
            elif isinstance(local_orders, list):
                for lo in local_orders:
                    if lo.get("order_id") == o.get("order_id") and lo.get("token") == o.get("token"):
                        unclaimed.append(o)
                        break

    return {"ok": True, "unclaimed": unclaimed}

# Crash Admin Endpoints
@app.get("/api/admin/crash")
async def admin_get_crash():
    return {
        "ok": True,
        "crash_data": crash_data
    }

@app.post("/api/admin/crash/save")
async def admin_save_crash(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payload"})

    crash_data["enabled"] = bool(body.get("enabled", True))
    crash_data["title"] = str(body.get("title") or "Robux Crash").strip()
    crash_data["subtitle"] = str(body.get("subtitle") or "").strip()
    if "house_edge_pct" in body:
        crash_data["house_edge_pct"] = round(float(body["house_edge_pct"]), 1)
    if "min_bet_usd" in body:
        crash_data["min_bet_usd"] = round(float(body["min_bet_usd"]), 2)
    if "max_bet_usd" in body:
        crash_data["max_bet_usd"] = round(float(body["max_bet_usd"]), 2)
    if "max_multiplier" in body:
        crash_data["max_multiplier"] = round(float(body["max_multiplier"]), 1)
    if "cost_per_1k_robux_usd" in body:
        crash_data["cost_per_1k_robux_usd"] = round(float(body["cost_per_1k_robux_usd"]), 2)
    if "telegram_alert_enabled" in body:
        crash_data["telegram_alert_enabled"] = bool(body["telegram_alert_enabled"])

    save_crash_data()
    return {"ok": True, "crash_data": crash_data}

@app.post("/api/admin/crash/test-roll")
async def admin_test_crash(request: Request):
    edge = float(crash_data.get("house_edge_pct", 6.0))
    max_m = float(crash_data.get("max_multiplier", 100.0))
    mults = [generate_crash_multiplier(edge, max_m) for _ in range(1000)]

    avg_mult = round(sum(mults) / len(mults), 2)
    under_2x = sum(1 for m in mults if m < 2.0)
    over_10x = sum(1 for m in mults if m >= 10.0)
    max_rolled = max(mults)

    return {
        "ok": True,
        "rounds_simulated": 1000,
        "avg_multiplier": avg_mult,
        "under_2x_count": under_2x,
        "over_10x_count": over_10x,
        "max_multiplier_rolled": max_rolled,
        "house_edge_pct": edge
    }

@app.post("/api/admin/crash/reset-stats")
async def admin_reset_crash_stats():
    crash_data["total_bets"] = 0
    crash_data["total_wagered_usd"] = 0.0
    crash_data["total_robux_awarded"] = 0
    crash_data["history"] = []
    save_crash_data()
    return {"ok": True, "message": "Robux Crash statistics and history cleared."}



# CUSTOMER AUTHENTICATION & PROFILE
# ==========================================

@app.post("/api/auth/register")
async def register(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    ts_ok, ts_err = await _verify_turnstile_if_enabled(request, body)
    if not ts_ok:
        return JSONResponse(status_code=403, content={"ok": False, "error": ts_err})
    username = str(body.get("username") or "").strip()
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")

    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Username must be 3-32 characters (letters, numbers, _, ., - only)"})
    if email and not _is_valid_email(email):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid email address"})
    if len(password) < 6 or len(password) > 128:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Password must be between 6 and 128 characters"})

    clean_username = username
    clean_email = email

    for u in users:
        if u.get("username", "").lower() == clean_username.lower():
            return JSONResponse(status_code=400, content={"ok": False, "error": "Username already registered"})
        if clean_email and u.get("email", "").lower() == clean_email:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Email already registered"})

    new_user = {
        "id": "usr_" + secrets.token_hex(4) + hex(int(time.time()))[2:],
        "username": clean_username,
        "email": clean_email,
        "password_hash": hash_password(password),
        "balance": 0.00,
        "avatar": "/media/rolea-logo.webp",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    users.append(new_user)
    save_users()

    token = secrets.token_hex(32)
    sessions[token] = {
        "userId": new_user["id"],
        "expiresAt": int((time.time() + 30 * 24 * 3600) * 1000)
    }
    save_sessions()

    resp = JSONResponse(content={
        "ok": True,
        "token": token,
        "user": {
            "id": new_user["id"],
            "username": new_user["username"],
            "email": new_user["email"],
            "balance": new_user["balance"],
            "avatar": new_user["avatar"]
        }
    })
    resp.set_cookie(
        key="rolea_token",
        value=token,
        httponly=False,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
        max_age=30 * 24 * 3600,
    )
    return resp

@app.post("/api/auth/login")
async def login(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    ts_ok, ts_err = await _verify_turnstile_if_enabled(request, body)
    if not ts_ok:
        return JSONResponse(status_code=403, content={"ok": False, "error": ts_err})
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")

    if not username or not password:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter username and password"})

    client_ip = get_admin_effective_ip(request) or "unknown"
    lookup = username.lower()
    lock_key = f"{client_ip}:{lookup}"
    now_ts = time.time()
    if customer_lockouts.get(lock_key, 0) > now_ts:
        wait_s = max(1, int(customer_lockouts[lock_key] - now_ts))
        return JSONResponse(status_code=429, content={"ok": False, "error": f"Too many failed login attempts. Try again in {wait_s}s."})

    user = next((u for u in users if u.get("username", "").lower() == lookup or (u.get("email") and u.get("email", "").lower() == lookup)), None)
    matched, needs_upgrade = verify_password(password, str(user.get("password_hash") or "")) if user else (False, False)
    if not user or not matched:
        hist = [t for t in customer_failed_attempts.get(lock_key, []) if now_ts - t < 900]
        hist.append(now_ts)
        customer_failed_attempts[lock_key] = hist
        if len(hist) >= 6:
            customer_lockouts[lock_key] = now_ts + 300
            customer_failed_attempts[lock_key] = []
            return JSONResponse(status_code=429, content={"ok": False, "error": "Too many failed login attempts. Account sign-in temporarily locked for 5 minutes."})
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid username or password"})

    customer_failed_attempts.pop(lock_key, None)
    customer_lockouts.pop(lock_key, None)
    if needs_upgrade or "password_plain" in user:
        user["password_hash"] = hash_password(password)
        user.pop("password_plain", None)
        save_users()

    token = secrets.token_hex(32)
    sessions[token] = {
        "userId": user["id"],
        "expiresAt": int((time.time() + 30 * 24 * 3600) * 1000)
    }
    save_sessions()

    resp = JSONResponse(content={
        "ok": True,
        "token": token,
        "user": {
            "id": user["id"],
            "username": user["username"],
            "email": user["email"],
            "balance": user["balance"],
            "avatar": user["avatar"]
        }
    })
    resp.set_cookie(
        key="rolea_token",
        value=token,
        httponly=False,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
        max_age=30 * 24 * 3600,
    )
    return resp

# Password Reset OTP Store (in-memory, salted SHA-256)
customer_reset_otps: Dict[str, Dict[str, Any]] = {}
customer_reset_rate: Dict[str, List[float]] = {}

@app.post("/api/auth/forgot-password")
async def customer_forgot_password(request: Request):
    client_ip = get_admin_effective_ip(request) or "unknown"
    now_ts = time.time()
    recent = [t for t in customer_reset_rate.get(client_ip, []) if now_ts - t < 900]
    if len(recent) >= 8:
        return JSONResponse(status_code=429, content={"ok": False, "error": "Too many reset requests. Please try again in 15 minutes."})
    recent.append(now_ts)
    customer_reset_rate[client_ip] = recent

    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    ts_ok, ts_err = await _verify_turnstile_if_enabled(request, body)
    if not ts_ok:
        return JSONResponse(status_code=403, content={"ok": False, "error": ts_err})
    identifier = str(body.get("identifier") or "").strip().lower()
    if not identifier:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter your email or username."})

    user = next((u for u in users if u.get("username", "").lower() == identifier or (u.get("email") and u.get("email", "").lower() == identifier)), None)
    if not user:
        return JSONResponse(status_code=404, content={"ok": False, "error": "No customer account found with this email or username. Please register first (or use /admin/login for Admin)."})

    smtp_ready = bool(settings.get("smtp_email") and settings.get("smtp_password"))
    user_email = str(user.get("email") or "").strip()
    tg_token = get_telegram_bot_token()
    user_chat = user.get("telegram_chat_id")

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    otp_salt = secrets.token_hex(8)
    customer_reset_otps[user["id"]] = {
        "salt": otp_salt,
        "hash": hashlib.sha256((otp_code + otp_salt).encode("utf-8")).hexdigest(),
        "expires_at": now_ts + 600,
        "attempts": 0,
        "verified": False,
        "reset_token": ""
    }

    sent_email = False
    mail_err = ""
    if user_email and smtp_ready:
        store_name = settings.get("store_name", "Rolea Topup")
        subj = f"{store_name} Password Reset Code: {otp_code}"
        html_body = build_password_reset_email_html(store_name, user.get("username", user_email), otp_code, client_ip)
        txt_body = f"{store_name} Password Reset Code: {otp_code}\nHello {user.get('username')}, a password reset code was requested from IP {client_ip}. Valid for 10 minutes."
        ok_mail, mail_err = await send_smtp_email(user_email, subj, html_body, txt_body)
        if ok_mail:
            sent_email = True
        else:
            print("[SMTP Customer Reset Error]:", mail_err)

    sent_tg = False
    if tg_token and user_chat:
        msg = (
            f"<b>Password Reset Code · {settings.get('store_name', 'Rolea Topup')}</b>\n\n"
            f"Your 6-digit password reset code is: <code>{otp_code}</code>\n"
            f"Account: <code>{user.get('username')}</code>\n"
            f"Valid for 10 minutes. Never share this code with anyone."
        )
        asyncio.create_task(send_telegram_direct_message(tg_token, user_chat, msg))
        sent_tg = True

    if sent_email:
        return {"ok": True, "channel": "email", "message": f"A 6-digit Password Reset Code has been sent to {user_email}!"}
    if sent_tg:
        return {"ok": True, "channel": "telegram", "message": "A 6-digit Password Reset Code has been sent to your linked Telegram!"}

    customer_reset_otps.pop(user["id"], None)
    if mail_err:
        return JSONResponse(status_code=500, content={"ok": False, "error": f"Failed to send email: {mail_err}"})
    return JSONResponse(status_code=400, content={"ok": False, "error": "This account has no email or Telegram linked to receive a reset code."})

@app.post("/api/auth/verify-reset-code")
async def customer_verify_reset_code(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    identifier = str(body.get("identifier") or "").strip().lower()
    code = str(body.get("code") or "").strip()

    if not identifier or not code:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter the 6-digit verification code."})

    user = next((u for u in users if u.get("username", "").lower() == identifier or (u.get("email") and u.get("email", "").lower() == identifier)), None)
    if not user or user["id"] not in customer_reset_otps:
        return JSONResponse(status_code=400, content={"ok": False, "error": "No active reset code found. Please request a new code."})

    rec = customer_reset_otps[user["id"]]
    if time.time() > rec["expires_at"]:
        customer_reset_otps.pop(user["id"], None)
        return JSONResponse(status_code=400, content={"ok": False, "error": "Verification code expired. Please request a new one."})

    rec["attempts"] += 1
    if rec["attempts"] > 5:
        customer_reset_otps.pop(user["id"], None)
        return JSONResponse(status_code=429, content={"ok": False, "error": "Too many wrong attempts. Please request a new code."})

    cand_hash = hashlib.sha256((code + rec["salt"]).encode("utf-8")).hexdigest()
    if not hmac.compare_digest(cand_hash, rec["hash"]):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Incorrect 6-digit verification code."})

    reset_token = secrets.token_urlsafe(24)
    rec["verified"] = True
    rec["reset_token"] = reset_token
    return {"ok": True, "reset_token": reset_token, "message": "Code verified! Now enter your new password."}

@app.post("/api/auth/reset-password")
async def customer_reset_password(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    identifier = str(body.get("identifier") or "").strip().lower()
    reset_token = str(body.get("reset_token") or "").strip()
    new_pw = str(body.get("new_password") or "")
    confirm_pw = str(body.get("confirm_password") or "")

    if not identifier or not reset_token:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please verify your 6-digit OTP code first."})
    if len(new_pw) < 6:
        return JSONResponse(status_code=400, content={"ok": False, "error": "New password must be at least 6 characters."})
    if new_pw != confirm_pw:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Passwords do not match."})

    user = next((u for u in users if u.get("username", "").lower() == identifier or (u.get("email") and u.get("email", "").lower() == identifier)), None)
    if not user or user["id"] not in customer_reset_otps:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Reset session expired. Please start again."})

    rec = customer_reset_otps[user["id"]]
    if time.time() > rec["expires_at"]:
        customer_reset_otps.pop(user["id"], None)
        return JSONResponse(status_code=400, content={"ok": False, "error": "Reset session expired. Please request a new code."})

    if not rec.get("verified") or not hmac.compare_digest(rec.get("reset_token", ""), reset_token):
        return JSONResponse(status_code=403, content={"ok": False, "error": "OTP verification required before changing password."})

    user["password_hash"] = hash_password(new_pw)
    save_users()
    customer_reset_otps.pop(user["id"], None)

    # Invalidate existing sessions for this user
    stale_tokens = [tok for tok, s in sessions.items() if s.get("userId") == user["id"]]
    for tok in stale_tokens:
        sessions.pop(tok, None)
    if stale_tokens:
        save_sessions()

    return {"ok": True, "message": "Password reset successfully! You can now sign in with your new password."}

@app.post("/api/auth/google")
async def auth_google(request: Request):
    body = await request.json() if (await request.body()) else {}
    credential = str(body.get("credential") or "").strip()
    access_token = str(body.get("access_token") or "").strip()
    expected_cid = str(settings.get("google_client_id") or "220196407393-n5m72vbjquni5g4uuo9bfpdrmmn41c24.apps.googleusercontent.com").strip()

    email = ""
    name = ""
    avatar = ""
    google_id = ""

    # Strictly verify token server-side with Google OAuth servers (never trust raw client email!)
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            if credential:
                r = await client.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": credential})
                if r.status_code == 200:
                    claims = r.json()
                    aud = str(claims.get("aud") or "").strip()
                    verified = str(claims.get("email_verified") or "").lower() in ("true", "1")
                    if verified and (not expected_cid or aud == expected_cid):
                        email = str(claims.get("email") or "").strip().lower()
                        name = _sanitize_plain(claims.get("name") or claims.get("given_name") or "", 60)
                        avatar = str(claims.get("picture") or "").strip()
                        google_id = str(claims.get("sub") or "").strip()
            elif access_token:
                ti = await client.get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": access_token})
                ui = await client.get("https://www.googleapis.com/oauth2/v3/userinfo", headers={"Authorization": f"Bearer {access_token}"})
                if ti.status_code == 200 and ui.status_code == 200:
                    ti_data = ti.json()
                    ui_data = ui.json()
                    aud = str(ti_data.get("aud") or ti_data.get("azp") or "").strip()
                    verified = ui_data.get("email_verified") is True
                    if verified and aud and (not expected_cid or aud == expected_cid):
                        email = str(ui_data.get("email") or "").strip().lower()
                        name = _sanitize_plain(ui_data.get("name") or ui_data.get("given_name") or "", 60)
                        raw_pic = str(ui_data.get("picture") or "").strip()
                        avatar = raw_pic if _is_safe_url(raw_pic, allow_relative=False) else ""
                        google_id = str(ui_data.get("sub") or "").strip()
    except Exception:
        return JSONResponse(status_code=502, content={"ok": False, "error": "Unable to verify Google Sign-In token"})

    if not email or not google_id:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Invalid or unverified Google authentication token"})

    user = next((u for u in users if (u.get("email") and u.get("email", "").lower() == email) or (u.get("google_id") and u.get("google_id") == google_id)), None)

    if not user:
        base_uname = (name.replace(" ", "").lower() if name else email.split("@")[0])[:12]
        base_uname = re.sub(r'[^a-zA-Z0-9_]', '', base_uname) or "user"
        username = base_uname
        counter = 1
        while any(u.get("username", "").lower() == username.lower() for u in users):
            username = f"{base_uname}{counter}"
            counter += 1

        user = {
            "id": "usr_" + secrets.token_hex(4) + hex(int(time.time()))[2:],
            "username": username,
            "email": email,
            "google_id": google_id,
            "auth_provider": "google",
            "avatar": avatar or "/media/rolea-logo.webp",
            "password_hash": "",
            "balance": 0.0,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        users.append(user)
        save_users()
    else:
        if google_id and not user.get("google_id"):
            user["google_id"] = google_id
        if avatar and (not user.get("avatar") or user.get("avatar") == "/media/rolea-logo.webp"):
            user["avatar"] = avatar
        if not user.get("email"):
            user["email"] = email
        save_users()

    token = secrets.token_hex(32)
    sessions[token] = {
        "userId": user["id"],
        "expiresAt": int((time.time() + 30 * 24 * 3600) * 1000)
    }
    save_sessions()

    resp = JSONResponse(content={
        "ok": True,
        "token": token,
        "user": {
            "id": user["id"],
            "username": user["username"],
            "email": user.get("email"),
            "avatar": user.get("avatar"),
            "balance": user.get("balance", 0.0)
        }
    })
    resp.set_cookie(
        key="rolea_token",
        value=token,
        httponly=False,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
        max_age=30 * 24 * 3600,
    )
    return resp

@app.get("/api/auth/me")
async def get_current_user(request: Request):
    user = get_user_from_req(request)
    if not user:
        return JSONResponse(status_code=401, content={"ok": False, "user": None}, headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache"})

    token = None
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    elif request.headers.get("x-auth-token"):
        token = request.headers.get("x-auth-token", "").strip()
    elif "rolea_token" in request.cookies:
        token = request.cookies.get("rolea_token", "").strip()

    if token and token in sessions:
        # Extend active session for another 30 days
        sessions[token]["expiresAt"] = int((time.time() + 30 * 24 * 3600) * 1000)
        save_sessions()

    resp = JSONResponse(
        content={
            "ok": True,
            "token": token,
            "user": {
                "id": user["id"],
                "username": user["username"],
                "email": user["email"],
                "balance": float(user.get("balance", 0.0)),
                "avatar": user.get("avatar") or "/media/rolea-logo.webp",
                "role": user.get("role", "user")
            }
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache"}
    )
    if token:
        resp.set_cookie(
            key="rolea_token",
            value=token,
            httponly=False,
            samesite="lax",
            secure=_is_https_request(request),
            path="/",
            max_age=30 * 24 * 3600,
        )
    return resp

@app.post("/api/auth/check-refund-autologin")
async def check_refund_autologin(request: Request):
    """
    Seamless auto-login when guest returns to the website on ANY page after an order was refunded by Admin.
    Enforces strict cryptographic token verification:
    If order has a private receipt token, caller MUST provide the matching receipt token.
    Rate-limited under 'auth' tier.
    """
    global orders, users, sessions
    body = await request.json() if (await request.body()) else {}
    order_ids = body.get("order_ids", [])
    tokens_map = body.get("tokens", {}) if isinstance(body.get("tokens"), dict) else {}
    if not isinstance(order_ids, list):
        return {"ok": False}

    for raw_oid in order_ids[:10]:
        oid = str(raw_oid or "").strip()
        if not oid:
            continue
        clean_id = oid.lstrip("#")
        order = next((o for o in orders if str(o.get("order_id", "")).strip().upper() in (clean_id.upper(), f"ORD-{clean_id}".upper(), clean_id.replace("ORD-", "").upper())), None)
        if not order:
            continue

        if order.get("status") == "refunded":
            # Cryptographic token verification: require matching receipt token for this order
            exp_tok = str(order.get("token") or "")
            prov_tok = str(tokens_map.get(oid) or tokens_map.get(clean_id) or "").strip()
            if exp_tok and (not prov_tok or not hmac.compare_digest(exp_tok, prov_tok)):
                continue

            # Ensure wallet refund is processed (credits existing user or creates guest account)
            if not order.get("wallet_refunded"):
                process_order_refund(order)
                save_orders()

            if order.get("user_deleted_by_admin"):
                continue

            user_id = order.get("user_id")
            target_user = next((u for u in users if u.get("id") == user_id), None) if user_id else None
            if not target_user:
                # Account was deleted or not found; NEVER auto-restore a deleted user
                continue

            if target_user:
                now_ms = int(time.time() * 1000)
                tok = next((t for t, s in sessions.items() if s.get("userId") == target_user["id"] and s.get("expiresAt", 0) > now_ms), None)
                if not tok:
                    tok = secrets.token_hex(32)
                    sessions[tok] = {
                        "userId": target_user["id"],
                        "expiresAt": int((time.time() + 30 * 24 * 3600) * 1000)
                    }
                    save_sessions()

                resp = JSONResponse(content={
                    "ok": True,
                    "auto_login_token": tok,
                    "refunded_order_id": order.get("order_id"),
                    "refunded_amount": float(order.get("amount") or 0.0),
                    "user": {
                        "id": target_user["id"],
                        "username": target_user["username"],
                        "email": target_user.get("email", ""),
                        "balance": float(target_user.get("balance", 0.0)),
                        "avatar": target_user.get("avatar", "/media/rolea-logo.webp")
                    }
                })
                resp.set_cookie(
                    key="rolea_token",
                    value=tok,
                    httponly=False,
                    samesite="lax",
                    secure=_is_https_request(request),
                    path="/",
                    max_age=30 * 24 * 3600
                )
                return resp

    return {"ok": False}

@app.post("/api/auth/logout")
async def logout(request: Request):
    auth_header = request.headers.get("authorization")
    token = None
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    elif request.headers.get("x-auth-token"):
        token = request.headers.get("x-auth-token", "").strip()
    elif "rolea_token" in request.cookies:
        token = request.cookies.get("rolea_token", "").strip()
    if token and token in sessions:
        sessions.pop(token, None)
        save_sessions()
    resp = JSONResponse(content={"ok": True})
    resp.delete_cookie("rolea_token", path="/")
    return resp

@app.post("/api/auth/profile/update")
async def update_customer_profile(request: Request):
    user = get_user_from_req(request)
    if not user:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Not authenticated"})
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    email = body.get("email")
    telegram = body.get("telegram")
    current_password = str(body.get("current_password") or "")
    new_password = str(body.get("new_password") or "")

    if email is not None and str(email).strip():
        clean_email = str(email).strip().lower()
        if not _is_valid_email(clean_email):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid email address"})
        conflict = next((u for u in users if u.get("id") != user.get("id") and (u.get("email") or "").lower() == clean_email), None)
        if conflict:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Email already in use by another account"})
        user["email"] = clean_email
    if telegram is not None:
        user["telegram"] = re.sub(r"[^A-Za-z0-9_]", "", str(telegram).strip().lstrip("@"))[:40]

    if new_password:
        if len(new_password) < 6 or len(new_password) > 128:
            return JSONResponse(status_code=400, content={"ok": False, "error": "New password must be between 6 and 128 characters long"})
        if user.get("password_hash"):
            if not current_password:
                return JSONResponse(status_code=400, content={"ok": False, "error": "Current password is required to change your password"})
            ok_pw, _ = verify_password(current_password, str(user.get("password_hash") or ""))
            if not ok_pw:
                return JSONResponse(status_code=400, content={"ok": False, "error": "Current password is incorrect"})
        user["password_hash"] = hash_password(new_password)
        user.pop("password_plain", None)
        # Revoke other sessions of this user
        auth_hdr = request.headers.get("authorization") or ""
        cur_tok = auth_hdr[7:].strip() if auth_hdr.startswith("Bearer ") else (request.headers.get("x-auth-token") or request.cookies.get("rolea_token") or "").strip()
        stale = [tok for tok, s in sessions.items() if s.get("userId") == user["id"] and tok != cur_tok]
        for tok in stale:
            sessions.pop(tok, None)
        if stale:
            save_sessions()

    save_users()
    return {
        "ok": True,
        "message": "Profile updated successfully",
        "user": {
            "id": user["id"],
            "username": user["username"],
            "email": user.get("email"),
            "telegram": user.get("telegram", ""),
            "balance": user.get("balance", 0.0),
            "created_at": user.get("created_at")
        }
    }

@app.get("/api/auth/my-orders")
async def get_my_orders(request: Request):
    user = get_user_from_req(request)
    if not user:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Not authenticated"})
    # Only return orders owned by this authenticated user_id (never expose guest orders via username match)
    my_orders = [
        o for o in orders
        if o.get("user_id") == user["id"]
        and o.get("type") != "wallet_topup"
        and o.get("product_type") != "wallet"
        and not str(o.get("order_id", "")).startswith("WLT")
    ]
    return {"ok": True, "orders": my_orders}

# ==========================================
# WALLET & BALANCE
# ==========================================

@app.post("/api/wallet/topup")
async def wallet_topup(request: Request):
    user = get_user_from_req(request)
    if not user:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Please log in to top up your wallet"})

    body = await request.json() if (await request.body()) else {}
    try:
        amount = float(body.get("amount", 0))
    except (ValueError, TypeError):
        amount = 0.0

    if not math.isfinite(amount) or amount < 0.50 or amount > 2000.00:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Deposit amount must be between $0.50 and $2,000.00 USD"})
    amount = round(amount, 2)

    now = datetime.now(timezone.utc)
    order_id = "WLT" + hex(int(time.time()))[2:].upper() + secrets.token_hex(2).upper()
    token = secrets.token_hex(16)

    khqr_res = await create_khqrpay_order(amount, order_id)
    qr_url = ""
    khqrpay_id = None
    payment_url = ""
    aba_deeplink = ""
    expires_at = (now + timedelta(minutes=10)).isoformat()

    if khqr_res and khqr_res.get("id"):
        khqrpay_id = khqr_res["id"]
        qr_url = khqr_res.get("qr_image", "")
        payment_url = khqr_res.get("checkout_url") or f"https://khqrpay.site/pay/{khqrpay_id}"
        aba_deeplink = khqr_res.get("aba_deeplink", "")
        if khqr_res.get("expires_at"):
            expires_at = khqr_res["expires_at"]

    if not qr_url:
        amt_str = f"{amount:.2f}"
        amt_len = f"{len(amt_str):02d}"
        khqr_payload = f"00020101021229370016bakong@rolea010108{order_id}520459995303840540{amt_len}{amt_str}5802KH5911ROLEA TOPUP6010PHNOM PENH62240108{order_id}0708ROLEATOPUP6304"
        qr_url = generate_khqr_data_url(khqr_payload)
        payment_url = f"https://khqrpay.site/pay/{order_id}"

    topup_order = {
        "order_id": order_id,
        "khqrpay_id": khqrpay_id,
        "token": token,
        "user_id": user["id"],
        "buyer_account": user["username"],
        "roblox_username": user["username"],
        "type": "wallet_topup",
        "product_name": "Rolea Wallet Top-up",
        "product_type": "wallet",
        "package": f"${amount:.2f} USD Wallet Balance",
        "amount": amount,
        "status": "pending",
        "step": "wait",
        "paid": False,
        "delivered": False,
        "created_at": now.isoformat(),
        "expires_at": expires_at,
        "payment_url": payment_url,
        "aba_deeplink": aba_deeplink,
        "qr_url": qr_url,
        "label": "Scan KHQR to deposit into your wallet"
    }

    orders.insert(0, topup_order)
    save_orders()

    return {
        "ok": True,
        "order_id": order_id,
        "amount": amount,
        "qr_url": qr_url,
        "payment_url": payment_url,
        "aba_deeplink": aba_deeplink,
        "expires_at": expires_at
    }

@app.get("/api/wallet/transactions")
async def get_wallet_transactions(request: Request):
    user = get_user_from_req(request)
    if not user:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Not authenticated"})
    txs = [t for t in wallet_transactions if t.get("user_id") == user["id"]]
    return {"ok": True, "balance": user.get("balance", 0.0), "transactions": txs}

# ==========================================
# PROMOS & COUPONS
# ==========================================

@app.post("/api/promo/apply")
async def apply_promo(request: Request):
    body = await request.json() if (await request.body()) else {}
    code = body.get("code")
    if not code or not isinstance(code, str):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter a promo code"})

    try:
        order_amount = float(body.get("amount", 0))
    except (ValueError, TypeError):
        order_amount = 0.0

    if not math.isfinite(order_amount) or order_amount <= 0:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid order amount"})

    cp = next((c for c in coupons if c.get("code", "").upper() == code.strip().upper() and c.get("enabled")), None)
    if not cp:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Invalid or inactive promo code"})

    if cp.get("max_uses") and cp.get("used_count", 0) >= cp["max_uses"]:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Promo code usage limit has been reached"})

    if order_amount < float(cp.get("min_spend", 0)):
        return JSONResponse(status_code=400, content={"ok": False, "error": f"Minimum order of ${float(cp.get('min_spend', 0)):.2f} required for this coupon"})

    val = float(cp.get("value", 0))
    if not math.isfinite(val) or val <= 0:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid promo code configuration"})
    if cp.get("type") == "percentage":
        discount = order_amount * (min(100.0, val) / 100.0)
    else:
        discount = val

    discount = min(discount, max(0.0, order_amount - 0.05))
    discount = round(discount, 2)
    new_amount = round(max(0.05, order_amount - discount), 2)

    return {
        "ok": True,
        "code": cp["code"],
        "type": cp.get("type"),
        "value": cp.get("value"),
        "discount": discount,
        "new_amount": new_amount,
        "description": cp.get("description") or f"{cp.get('value')}{'%' if cp.get('type') == 'percentage' else '$'} discount"
    }

# ==========================================
# REVIEWS & LIVE PROOF
# ==========================================

@app.get("/api/reviews")
async def get_reviews():
    def _build_reviews():
        approved = [r for r in reviews if r.get("approved") is not False]
        total = len(approved)
        avg = sum(float(r.get("rating", 5)) for r in approved) / total if total > 0 else 5.0
        return {
            "ok": True,
            "reviews": approved,
            "stats": {
                "total": total,
                "average_rating": round(avg, 1)
            }
        }

    data, state = cache_aside_get("rolea:reviews:approved", 300, _build_reviews)
    return _cached_json_response(data, state)

@app.post("/api/reviews/submit")
async def submit_review(request: Request):
    body = await request.json() if (await request.body()) else {}
    comment = body.get("comment", "")
    if not comment or len(comment.strip()) < 2:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter a review comment"})

    try:
        rating = max(1, min(5, int(body.get("rating", 5))))
    except Exception:
        rating = 5

    username = body.get("username", "Verified Customer").strip()
    masked = username[:3] + "***" if len(username) > 3 else username
    game_key = body.get("game", "general")
    g = games.get(game_key, {})

    new_rev = {
        "id": "rev_" + secrets.token_hex(4),
        "order_id": _sanitize_plain(body.get("order_id") or "", 48),
        "game": game_key,
        "game_name": _sanitize_plain(g.get("name") or "Store Top-up", 80),
        "username": _sanitize_plain(masked, 40),
        "rating": max(1, min(5, int(rating))),
        "comment": _sanitize_plain(comment, 400),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "approved": True
    }
    reviews.insert(0, new_rev)
    if len(reviews) > 500:
        reviews[:] = reviews[:500]
    save_reviews()

    return {"ok": True, "message": "Thank you! Your review has been published.", "review": new_rev}

@app.get("/api/live-proof")
async def get_live_proof():
    def _build_live_proof():
        live_list = []
        for o in orders:
            if o.get("paid") and o.get("type") != "wallet_topup":
                raw_name = o.get("roblox_username") or o.get("username") or o.get("display_name") or "Customer"
                masked = raw_name[:3] + "***" if len(raw_name) > 3 else raw_name + "***"
                g_name = o.get("product_name") or games.get(o.get("game", ""), {}).get("name") or "Game Topup"
                live_list.append({
                    "order_id": o.get("order_id"),
                    "username": masked,
                    "game": g_name,
                    "package": o.get("package"),
                    "amount": o.get("amount"),
                    "time": o.get("created_at")
                })
                if len(live_list) >= 15:
                    break
        return {"ok": True, "live_proof": live_list}

    data, state = cache_aside_get("rolea:live_proof", 45, _build_live_proof)
    return _cached_json_response(data, state)


@app.get("/api/admin/cache/status")
async def admin_cache_status(request: Request):
    if not verify_admin_session(request):
        return JSONResponse(status_code=401, content={"ok": False, "error": "Unauthorized"})
    hits = int(_cache_stats.get("hits", 0))
    misses = int(_cache_stats.get("misses", 0))
    total = hits + misses
    hit_rate = round((hits / total) * 100.0, 1) if total > 0 else 0.0
    r = _get_redis()
    redis_keys = None
    if r is not None:
        try:
            redis_keys = sum(1 for _ in r.scan_iter(match="rolea:*", count=200))
        except Exception:
            redis_keys = None
    return {
        "ok": True,
        "strategy": "cache-aside",
        "backend": "redis" if r is not None else "memory-fallback",
        "redis_configured": bool(_get_redis_url()),
        "redis_connected": r is not None,
        "cached_keys": redis_keys if redis_keys is not None else len(_mem_cache),
        "hits": hits,
        "misses": misses,
        "hit_rate_pct": hit_rate,
        "writes": int(_cache_stats.get("writes", 0)),
        "invalidations": int(_cache_stats.get("invalidations", 0)),
        "errors": int(_cache_stats.get("errors", 0)),
        "last_error": _cache_stats.get("last_error", ""),
    }


@app.post("/api/admin/cache/flush")
async def admin_cache_flush(request: Request):
    if not verify_admin_session(request):
        return JSONResponse(status_code=401, content={"ok": False, "error": "Unauthorized"})
    cache_delete("rolea:*")
    return {"ok": True, "message": "Cache flushed successfully."}

# ==========================================
# CREATE & CHECK ORDERS
# ==========================================

@app.post("/api/create-order")
async def create_order(request: Request):
    try:
        body = await request.json() if (await request.body()) else {}
        if not isinstance(body, dict):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
        client_ip = get_admin_effective_ip(request)
        current_user = get_user_from_req(request)
        blocked, b_reason = is_blacklisted(
            player_id=body.get("player_id") or body.get("roblox_username") or "",
            username=body.get("username") or (current_user.get("username") if current_user else ""),
            email=body.get("email") or (current_user.get("email") if current_user else ""),
            ip=client_ip
        )
        if blocked:
            return JSONResponse(status_code=403, content={"ok": False, "error": f"គណនី ឬ IP របស់អ្នកត្រូវបានបិទ (Blacklisted) ដោយសារការសង្ស័យបន្លំ: {b_reason}"})
        is_wallet_pay = str(body.get("payment_method") or "").strip().lower() == "wallet"

        # Turnstile verification for guest checkouts only (authenticated users & wallet payments pre-verified)
        if not current_user and not is_wallet_pay:
            ts_ok, ts_err = await _verify_turnstile_if_enabled(request, body, current_user=current_user)
            if not ts_ok:
                return JSONResponse(status_code=403, content={"ok": False, "error": ts_err})

        game_key = _sanitize_plain(body.get("game") or "roblox", 40)
        game_data = games.get(game_key)
        if not game_data or game_data.get("enabled") is False:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Selected product is unavailable."})

        pkg_id = body.get("package_id")
        if pkg_id:
            pkg = next((p for p in packages if p.get("id") == pkg_id and p.get("game", "roblox") == game_key), None)
        else:
            game_packages = [p for p in packages if p.get("game", "roblox") == game_key and p.get("ok", 1)]
            pkg = game_packages[0] if game_packages else None
        if not pkg or not pkg.get("ok", 1):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid or unavailable package."})
        if pkg.get("in_stock") is False:
            return JSONResponse(status_code=400, content={"ok": False, "error": f"កញ្ចប់ '{pkg.get('name')}' គឺអស់ពីស្តុកបណ្តោះអាសន្ន (Out of Stock)។ សូមជ្រើសរើសកញ្ចប់ផ្សេង។"})
        if (pkg.get("game") or "roblox") == "roblox":
            cur_stk = get_total_inventory_stock()
            req_r = float(pkg.get("robux") or 0)
            if req_r > 0 and cur_stk < req_r:
                return JSONResponse(status_code=400, content={"ok": False, "error": f"កញ្ចប់ '{pkg.get('name')}' គឺអស់ពីស្តុកបណ្តោះអាសន្ន (ស្តុកនៅសល់ត្រឹមតែ {cur_stk:,} Robux)។ សូមជ្រើសរើសកញ្ចប់ផ្សេង។"})

        anti_ok, anti_msg = _check_unpaid_order_anti_bypass(client_ip, game_key, pkg.get("id"), body.get("player_id") or "")
        if not anti_ok:
            return JSONResponse(status_code=429, content={"ok": False, "error": anti_msg})

        now = datetime.now(timezone.utc)
        raw_ref = str(body.get("checkout_ref") or "").strip()
        if re.fullmatch(r"PR[A-Za-z0-9_-]{8,38}", raw_ref) and not any(o.get("order_id") == raw_ref for o in orders):
            order_id = raw_ref
        else:
            order_id = "PR" + hex(int(time.time()))[2:].upper() + secrets.token_hex(3).upper()
        # Always generate random receipt token server-side
        token = secrets.token_hex(16)

        amount = round(float(pkg.get("price", 0)), 2)
        if not math.isfinite(amount) or amount < 0.01:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid package pricing."})
        original_amount = amount
        applied_flash_sale = False
        deal = get_active_flash_sale_deal(pkg.get("id"))
        if deal and float(deal.get("sale_price", 0)) > 0:
            sale_p = round(float(deal["sale_price"]), 2)
            if sale_p < amount:
                amount = sale_p
                applied_flash_sale = True

        discount = 0.0
        applied_promo = None
        current_user = get_user_from_req(request)

        async with _tx_lock:
            matched_cp = None
            promo_code = body.get("promo_code")
            if promo_code and isinstance(promo_code, str):
                code_upper = promo_code.strip().upper()
                cp = next((c for c in coupons if c.get("code", "").upper() == code_upper and c.get("enabled")), None)
                if cp and (not cp.get("max_uses") or cp.get("used_count", 0) < cp["max_uses"]) and amount >= float(cp.get("min_spend", 0)):
                    val = float(cp.get("value", 0))
                    if math.isfinite(val) and val > 0:
                        if cp.get("type") == "percentage":
                            discount = amount * (min(100.0, val) / 100.0)
                        else:
                            discount = val
                        discount = min(discount, max(0.0, amount - 0.05))
                        discount = round(discount, 2)
                        amount = round(max(0.05, amount - discount), 2)
                        applied_promo = cp["code"]
                        matched_cp = cp

            # 1-Click Wallet Checkout (atomic inside _tx_lock)
            if body.get("payment_method") == "wallet":
                if not current_user:
                    return JSONResponse(status_code=401, content={"ok": False, "error": "Please log in to pay with your Rolea Wallet balance"})
                wg_ok, wg_msg = _check_and_enforce_wallet_guard(current_user, amount)
                if not wg_ok:
                    return JSONResponse(status_code=403, content={"ok": False, "error": wg_msg})
                if float(current_user.get("balance", 0.0)) < amount:
                    return JSONResponse(status_code=400, content={"ok": False, "error": f"Insufficient wallet balance (${float(current_user.get('balance', 0)):.2f} USD). Please top up first."})

                if matched_cp is not None:
                    matched_cp["used_count"] = matched_cp.get("used_count", 0) + 1
                    save_coupons()

                current_user["balance"] = round(float(current_user.get("balance", 0.0)) - amount, 2)
                save_users()

                wallet_transactions.insert(0, {
                    "id": "wtx_" + secrets.token_hex(4),
                    "user_id": current_user["id"],
                    "type": "spend",
                    "amount": -amount,
                    "order_id": order_id,
                    "product": f"{game_data.get('name')} - {pkg.get('name')}",
                    "date": now.isoformat()
                })
                save_wallet_tx()

                auto_del = bool(settings.get("auto_deliver", False))
                is_smm = (game_data.get("type") == "smm") or (game_key == "tiktok")
                t_input = _sanitize_plain(body.get("player_id") or "", 180)
                tt_link = t_input if (t_input.startswith("http://") or t_input.startswith("https://")) else (f"https://www.tiktok.com/@{t_input.replace('@', '')}" if t_input else "")
                new_order = {
                    "order_id": order_id,
                    "token": token,
                    "user_id": current_user["id"],
                    "buyer_account": current_user["username"],
                    "game": game_key,
                    "product_name": game_data.get("name"),
                    "product_type": game_data.get("type"),
                    "package": pkg.get("name"),
                    "package_id": pkg.get("id"),
                    "robux_amount": pkg.get("robux", 0),
                    "original_amount": original_amount,
                    "is_flash_sale": applied_flash_sale,
                    "discount": discount,
                    "promo_code": applied_promo,
                    "amount": amount,
                    "payment_method": "Rolea Wallet",
                    "player_id": t_input,
                    "roblox_username": _sanitize_plain(body.get("username") or t_input, 60),
                    "display_name": _sanitize_plain((body.get("username") or t_input or current_user["username"]) if not is_smm else "TikTok Customer", 60),
                    "roblox_id": None if is_smm else str(abs(sum(ord(c) for c in (t_input or "12345678")))),
                    "profile_url": tt_link if is_smm else (f"https://www.roblox.com/users/1/profile" if game_key == "roblox" else ""),
                    "avatar": "/media/tiktok-thumb.svg" if is_smm else "/media/robux-coin.svg",
                    "target_url": t_input if is_smm else "",
                    "status": "completed" if auto_del else "paid",
                    "step": "delivered" if auto_del else "sending",
                    "paid": True,
                    "delivered": auto_del,
                    "created_at": now.isoformat(),
                    "provider": pkg.get("provider") or game_data.get("provider") or "",
                    "bay2game_product_id": pkg.get("bay2game_product_id") or "",
                    "zone_id": _sanitize_plain(body.get("zone_id") or "", 40),
                    "label": "Payment confirmed via Wallet & items delivered" if auto_del else "Payment confirmed via Wallet. Processing delivery…"
                }

                orders.insert(0, new_order)
                if len(orders) > 500: orders[:] = orders[:500]
                if new_order.get("provider") == "bay2game":
                    new_order["status"] = "pending"
                    new_order["delivered"] = False
                    asyncio.create_task(fulfill_bay2game_order(new_order))
                elif game_key in ("b2g_vngzz_robux_send", "b2g_vngzz_freefire_like", "freefire_like", "ff_like"):
                    asyncio.create_task(fulfill_vngzz_robux_order(new_order))
                elif auto_del:
                    try:
                        deduct_inventory_on_deliver(new_order)
                    except Exception as eInv:
                        print("Inventory deduction error:", eInv)
                    asyncio.create_task(notify_customer_order_completed(new_order))
                save_orders()
                if new_order.get("provider") not in ("bay2game", "vngzz") and not str(new_order.get("game") or "").startswith("b2g_"):
                    asyncio.create_task(send_telegram_paid_alert(new_order))

                return {
                    "ok": True,
                    "paid_with_wallet": True,
                    "order_id": new_order["order_id"],
                    "receipt_token": new_order["token"],
                    "amount": new_order["amount"],
                    "original_amount": new_order["original_amount"],
                    "discount": new_order["discount"],
                    "promo_code": new_order["promo_code"],
                    "status": new_order["status"],
                    "step": new_order["step"],
                    "remaining_balance": current_user["balance"],
                    "label": new_order["label"]
                }

            if matched_cp is not None:
                matched_cp["used_count"] = matched_cp.get("used_count", 0) + 1
                save_coupons()

        # KHQR Checkout
        khqr_res = await create_khqrpay_order(amount, order_id)
        qr_url = ""
        khqrpay_id = None
        payment_url = ""
        aba_deeplink = ""
        expires_at = (now + timedelta(minutes=5)).isoformat()

        if khqr_res and khqr_res.get("id"):
            khqrpay_id = khqr_res["id"]
            qr_url = khqr_res.get("qr_image", "")
            payment_url = khqr_res.get("checkout_url") or f"https://khqrpay.site/pay/{khqrpay_id}"
            aba_deeplink = khqr_res.get("aba_deeplink", "")
            if khqr_res.get("expires_at"):
                expires_at = khqr_res["expires_at"]

        if not qr_url:
            amt_str = f"{amount:.2f}"
            amt_len = f"{len(amt_str):02d}"
            khqr_payload = f"00020101021229370016bakong@rolea010108{order_id}520459995303840540{amt_len}{amt_str}5802KH5911ROLEA TOPUP6010PHNOM PENH62240108{order_id}0708ROLEATOPUP6304"
            qr_url = generate_khqr_data_url(khqr_payload)
            payment_url = f"https://khqrpay.site/pay/{order_id}"

        is_smm = (game_data.get("type") == "smm") or (game_key == "tiktok")
        t_input = _sanitize_plain(body.get("player_id") or "", 180)
        safe_uname = _sanitize_plain(body.get("username") or t_input, 60)
        tt_link = t_input if (t_input.startswith("http://") or t_input.startswith("https://")) else (f"https://www.tiktok.com/@{t_input.replace('@', '')}" if t_input else "")
        new_order = {
            "order_id": order_id,
            "khqrpay_id": khqrpay_id,
            "token": token,
            "user_id": current_user["id"] if current_user else None,
            "buyer_account": current_user["username"] if current_user else safe_uname,
            "game": game_key,
            "product_name": game_data.get("name"),
            "product_type": game_data.get("type"),
            "package": pkg.get("name"),
            "package_id": pkg.get("id"),
            "robux_amount": pkg.get("robux", 0),
            "original_amount": original_amount,
            "is_flash_sale": applied_flash_sale,
            "discount": discount,
            "promo_code": applied_promo,
            "amount": amount,
            "payment_method": "ABA KHQR",
            "player_id": t_input,
            "roblox_username": safe_uname,
            "display_name": _sanitize_plain(safe_uname or "Player", 60) if not is_smm else "TikTok Customer",
            "roblox_id": None if is_smm else str(abs(sum(ord(c) for c in (t_input or "12345678")))),
            "profile_url": tt_link if is_smm else (f"https://www.roblox.com/users/1/profile" if game_key == "roblox" else ""),
            "avatar": "/media/tiktok-thumb.svg" if is_smm else "/media/robux-coin.svg",
            "target_url": t_input if is_smm else "",
            "status": "pending",
            "step": "wait",
            "paid": False,
            "delivered": False,
            "created_at": now.isoformat(),
            "expires_at": expires_at,
            "payment_url": payment_url,
            "aba_deeplink": aba_deeplink,
            "qr_url": qr_url,
            "provider": pkg.get("provider") or game_data.get("provider") or "",
            "bay2game_product_id": pkg.get("bay2game_product_id") or "",
            "zone_id": _sanitize_plain(body.get("zone_id") or "", 40),
            "label": "Waiting for KHQR payment…"
        }

        orders.insert(0, new_order)
        _record_unpaid_order_attempt(client_ip, new_order["order_id"], game_key, pkg.get("id"), t_input)
        _prune_orders_safe(500)
        save_orders()

        return {
            "ok": True,
            "order_id": new_order["order_id"],
            "khqrpay_id": new_order["khqrpay_id"],
            "receipt_token": new_order["token"],
            "amount": new_order["amount"],
            "original_amount": new_order["original_amount"],
            "discount": new_order["discount"],
            "promo_code": new_order["promo_code"],
            "qr_url": new_order["qr_url"],
            "payment_url": new_order["payment_url"],
            "aba_deeplink": new_order["aba_deeplink"],
            "expires_at": new_order["expires_at"],
            "status": new_order["status"],
            "step": new_order["step"],
            "robux_amount": new_order["robux_amount"],
            "server_now": datetime.now(timezone.utc).isoformat(),
            "label": new_order["label"]
        }
    except Exception as err:
        print("Create order error:", err)
        tb = traceback.format_exc()
        asyncio.create_task(send_bug_alert_telegram(
            title="Create Order Exception",
            error_msg=str(err),
            path="/api/create-order",
            method="POST",
            stack_trace=tb,
            severity="ERROR"
        ))
        return JSONResponse(status_code=500, content={"ok": False, "error": "Unable to process order right now. Please try again."})

@app.get("/api/order-status/{order_id}")
async def get_order_status(order_id: str, request: Request):
    clean_id = str(order_id or "").strip().upper().lstrip("#")
    order = next((o for o in orders if str(o.get("order_id", "")).strip().upper() in (clean_id, f"ORD-{clean_id}", clean_id.replace("ORD-", ""))), None)
    if not order:
        # Hot-reload from database/file to ensure real-time sync across all processes/workers
        refreshed = load_json(DB_PATH, orders)
        if isinstance(refreshed, list):
            orders[:] = refreshed
            order = next((o for o in orders if str(o.get("order_id", "")).strip().upper() in (clean_id, f"ORD-{clean_id}", clean_id.replace("ORD-", ""))), None)
    if not order:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found"})

    # Check ownership security: only buyer with valid receipt token or logged-in account can claim / see login info
    client_token = str(request.query_params.get("token") or request.headers.get("X-Receipt-Token") or "").strip()
    current_usr = get_user_from_req(request)
    is_owner = False
    exp_tok = str(order.get("token") or "")
    if client_token and exp_tok and hmac.compare_digest(exp_tok, client_token):
        is_owner = True
    elif current_usr and order.get("user_id") and str(current_usr.get("id")) == str(order.get("user_id")):
        is_owner = True

    if order.get("khqrpay_id") and not order.get("paid") and order.get("status") not in ("completed", "expired", "failed", "refunded"):
        live = await check_khqrpay_status(order["khqrpay_id"])
        if live:
            verified_paid, v_st = verify_khqr_bank_payment(live, float(order.get("amount", 0)), expected_order_id=order.get("order_id"))
            if verified_paid:
                async with _tx_lock:
                    kid = str(order.get("khqrpay_id") or order.get("order_id"))
                    if not order.get("paid") and kid not in _credited_khqr_ids:
                        _credited_khqr_ids.add(kid)
                        order["paid"] = True
                        if order.get("type") == "wallet_topup":
                            order["status"] = "completed"
                            order["step"] = "delivered"
                            order["delivered"] = True
                            if not order.get("wallet_credited"):
                                order["wallet_credited"] = True
                                u = next((usr for usr in users if usr.get("id") == order.get("user_id") or (order.get("buyer_account") and str(usr.get("username", "")).lower() == str(order.get("buyer_account", "")).lower())), None)
                                if u:
                                    u["balance"] = round(float(u.get("balance", 0.0)) + float(order["amount"]), 2)
                                    save_users()
                                    asyncio.create_task(notify_customer_wallet_deposit(u, float(order["amount"])))
                                    wallet_transactions.insert(0, {
                                        "id": "wtx_" + secrets.token_hex(4),
                                        "user_id": u["id"],
                                        "type": "deposit",
                                        "amount": float(order["amount"]),
                                        "order_id": order["order_id"],
                                        "product": "Wallet Top-up",
                                        "date": datetime.now(timezone.utc).isoformat()
                                    })
                                    save_wallet_tx()
                            order["label"] = f"Wallet successfully topped up (+${float(order['amount']):.2f} USD)"
                        else:
                            if order.get("provider") == "bay2game":
                                order["status"] = "pending"
                                order["step"] = "sending"
                                order["delivered"] = False
                                order["label"] = "Payment confirmed. Sending order to Bay2Game…"
                                asyncio.create_task(fulfill_bay2game_order(order))
                            else:
                                order["status"] = "paid"
                                auto_del = bool(settings.get("auto_deliver", False))
                                order["step"] = "delivered" if auto_del else "sending"
                                if auto_del:
                                    order["delivered"] = True
                                    order["status"] = "completed"
                                    order["label"] = "Payment confirmed & items delivered"
                                    try:
                                        deduct_inventory_on_deliver(order)
                                    except Exception as eInv:
                                        print("Inventory deduction error:", eInv)
                                    asyncio.create_task(notify_customer_order_completed(order))
                                else:
                                    order["delivered"] = False
                                    order["status"] = "paid"
                                    order["label"] = "Payment confirmed. Waiting for Admin to deliver Robux…"
                            if order.get("provider") not in ("bay2game", "vngzz") and not str(order.get("game") or "").startswith("b2g_"):
                                asyncio.create_task(send_telegram_paid_alert(order))
                        save_orders()
            elif v_st == "scanned" and order.get("status") == "pending":
                order["status"] = "scanned"
                order["step"] = "scanned"
                order["label"] = "QR Scanned in ABA Mobile"
                save_orders()
            elif v_st == "expired":
                order["status"] = "expired"
                order["step"] = "expired"
                order["label"] = "Payment expired"
                save_orders()
            elif v_st in ("failed", "amount_mismatch", "currency_mismatch"):
                order["status"] = "failed"
                order["step"] = "failed"
                order["label"] = "Payment verification failed"
                save_orders()

    # Expiry check
    if order.get("status") == "pending" and order.get("expires_at"):
        try:
            exp = datetime.fromisoformat(order["expires_at"].replace("Z", "+00:00"))
            if exp < datetime.now(timezone.utc):
                order["status"] = "expired"
                order["step"] = "expired"
                order["label"] = "Payment expired"
                save_orders()
        except Exception:
            pass

    ref_usr = next((u for u in users if u.get("id") == order.get("user_id") or (order.get("buyer_account") and str(u.get("username", "")).lower() == str(order.get("buyer_account", "")).lower())), None) if (order.get("user_id") or order.get("buyer_account")) else None

    order_status_payload = {
        "ok": True,
        "order_id": order.get("order_id"),
        "khqrpay_id": order.get("khqrpay_id"),
        "amount": order.get("amount"),
        "status": order.get("status"),
        "step": order.get("step"),
        "paid": order.get("paid"),
        "delivered": order.get("delivered"),
        "robux_amount": order.get("robux_amount"),
        "roblox_username": order.get("roblox_username"),
        "display_name": order.get("display_name"),
        "roblox_id": order.get("roblox_id"),
        "package": order.get("package"),
        "product_name": order.get("product_name"),
        "product_type": order.get("product_type"),
        "qr_url": order.get("qr_url"),
        "payment_url": order.get("payment_url"),
        "aba_deeplink": order.get("aba_deeplink"),
        "expires_at": order.get("expires_at"),
        "server_now": datetime.now(timezone.utc).isoformat(),
        "label": order.get("label"),
        "is_refunded": bool(order.get("status") == "refunded"),
        "wallet_refunded": bool(order.get("wallet_refunded")),
        "is_owner": bool(is_owner),
        "can_claim_wallet": bool(order.get("status") == "refunded" and order.get("wallet_refunded") and order.get("user_id")),
        "refunded_username": (ref_usr.get("username") if ref_usr else None),
        "refunded_balance": (float(ref_usr.get("balance", 0.0)) if ref_usr else None),
        "current_balance": (float(ref_usr.get("balance", 0.0)) if ref_usr else None)
    }

    # Auto-Login & Wallet Credit: ONLY authenticate if request has verified ownership (is_owner == True)
    auto_login_token = None
    if order.get("status") == "refunded" and is_owner:
        # If wallet refund wasn't credited yet (e.g. older refunded order or skipped step), process it now
        if not order.get("wallet_refunded"):
            process_order_refund(order)
            save_orders()

        if order.get("user_id"):
            ref_usr = next((u for u in users if u.get("id") == order.get("user_id")), None)

        # Only provide auto-login if the user account actually exists and was not deleted by admin
        if ref_usr and not order.get("user_deleted_by_admin"):
            now_ms = int(time.time() * 1000)
            existing_tok = next((tok for tok, s in sessions.items() if s.get("userId") == ref_usr["id"] and s.get("expiresAt", 0) > now_ms), None)
            if existing_tok:
                auto_login_token = existing_tok
            else:
                auto_login_token = secrets.token_hex(32)
                sessions[auto_login_token] = {
                    "userId": ref_usr["id"],
                    "expiresAt": int((time.time() + 30 * 24 * 3600) * 1000)
                }
                save_sessions()
            order_status_payload["auto_login_token"] = auto_login_token
            order_status_payload["wallet_refunded"] = True
            order_status_payload["refunded_username"] = ref_usr.get("username")
            order_status_payload["refunded_balance"] = float(ref_usr.get("balance", 0.0))
            order_status_payload["user"] = {
                "id": ref_usr["id"],
                "username": ref_usr["username"],
                "balance": float(ref_usr.get("balance", 0.0)),
                "avatar": ref_usr.get("avatar") or "/media/rolea-logo.webp"
            }

    resp = JSONResponse(content=order_status_payload, headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache"})
    if auto_login_token:
        resp.set_cookie(
            key="rolea_token",
            value=auto_login_token,
            httponly=False,
            samesite="lax",
            secure=_is_https_request(request),
            path="/",
            max_age=30 * 24 * 3600
        )
    return resp

@app.post("/api/orders/claim-refund-wallet")
async def claim_refund_wallet(request: Request):
    """
    1-Click Claim / Auto-Login for Auto-Created Wallet Account after Guest Refund.
    Issues a live session token so customer is instantly logged in with their refunded balance.
    """
    global users, sessions, orders
    try:
        body = await request.json()
    except Exception:
        body = {}

    order_id = str(body.get("order_id") or "").strip().upper()
    receipt_token = str(body.get("receipt_token") or body.get("token") or "").strip()

    if not order_id:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Order ID is required"})

    clean_id = order_id.lstrip("#")
    order = next((o for o in orders if str(o.get("order_id", "")).strip().upper() in (clean_id, f"ORD-{clean_id}", clean_id.replace("ORD-", ""))), None)
    if not order:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found"})

    if order.get("status") != "refunded" or not order.get("wallet_refunded"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "This order does not have a refundable wallet balance."})

    user_id = order.get("user_id")
    if not user_id:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Refunded wallet account not found."})

    target_user = next((u for u in users if u.get("id") == user_id), None)
    if not target_user:
        return JSONResponse(status_code=404, content={"ok": False, "error": "User account not found."})

    # Validate receipt token: strictly required to prevent unauthorized claim hijacking
    exp_tok = str(order.get("token") or "")
    if exp_tok:
        if not receipt_token or not hmac.compare_digest(exp_tok, receipt_token):
            return JSONResponse(status_code=403, content={"ok": False, "error": "Invalid or missing receipt token."})

    token = secrets.token_hex(32)
    sessions[token] = {
        "userId": target_user["id"],
        "expiresAt": int((time.time() + 30 * 24 * 3600) * 1000)
    }
    save_sessions()

    safe_user = {
        "id": target_user["id"],
        "username": target_user["username"],
        "email": target_user.get("email", ""),
        "balance": float(target_user.get("balance", 0.0)),
        "avatar": target_user.get("avatar", "/media/rolea-logo.webp"),
        "role": target_user.get("role", "user")
    }

    resp = JSONResponse(content={
        "ok": True,
        "token": token,
        "user": safe_user,
        "balance": safe_user["balance"],
        "message": f"Successfully logged in as {safe_user['username']}! Balance: ${safe_user['balance']:.2f} USD."
    })
    resp.set_cookie(
        key="rolea_token",
        value=token,
        httponly=False,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
        max_age=30 * 24 * 3600
    )
    return resp


@app.post("/api/webhook/khqrpay")
@app.post("/api/khqrpay/callback")
async def khqrpay_webhook(request: Request):
    """Instant IPN / Webhook processor for KHQRPay live transactions."""
    try:
        body = await request.json() if (await request.body()) else {}
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid payload"})

    payment_data = body.get("payment") if isinstance(body.get("payment"), dict) else body
    target_oid = str(payment_data.get("order_id") or body.get("order_id") or "").strip().upper().lstrip("#")
    target_kid = str(payment_data.get("id") or body.get("id") or "").strip()
    if not target_oid and not target_kid:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Missing order_id"})

    async with _tx_lock:
        order = next((o for o in orders if (target_oid and str(o.get("order_id", "")).strip().upper() in (target_oid, f"ORD-{target_oid}", target_oid.replace("ORD-", ""))) or (target_kid and str(o.get("khqrpay_id", "")).strip() == target_kid)), None)
        if not order:
            refreshed = load_json(DB_PATH, orders)
            if isinstance(refreshed, list):
                orders[:] = refreshed
                order = next((o for o in orders if (target_oid and str(o.get("order_id", "")).strip().upper() in (target_oid, f"ORD-{target_oid}", target_oid.replace("ORD-", ""))) or (target_kid and str(o.get("khqrpay_id", "")).strip() == target_kid)), None)

        if not order:
            return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found"})

        # Security: Server-to-Server Verification with KHQRPay official API
        # Prevents spoofed/forged HTTP POST attacks from unauthorized actors
        khqr_id = str(order.get("khqrpay_id") or target_kid or "").strip()
        live_bank_data = payment_data
        if khqr_id:
            official_check = await check_khqrpay_status(khqr_id)
            if official_check:
                live_bank_data = official_check
            else:
                return JSONResponse(status_code=400, content={"ok": False, "error": "Unable to verify transaction with KHQRPay bank server"})

        verified_paid, v_st = verify_khqr_bank_payment(live_bank_data, float(order.get("amount", 0)), expected_order_id=order.get("order_id"))
        cred_key = str(khqr_id or order.get("order_id"))
        if verified_paid and not order.get("paid") and cred_key not in _credited_khqr_ids:
            _credited_khqr_ids.add(cred_key)
            order["paid"] = True
            if order.get("type") == "wallet_topup":
                order["status"] = "completed"
                order["step"] = "delivered"
                order["delivered"] = True
                if not order.get("wallet_credited"):
                    order["wallet_credited"] = True
                    u = next((usr for usr in users if usr.get("id") == order.get("user_id") or (order.get("buyer_account") and str(usr.get("username", "")).lower() == str(order.get("buyer_account", "")).lower())), None)
                    if u:
                        u["balance"] = round(float(u.get("balance", 0.0)) + float(order["amount"]), 2)
                        save_users()
                        asyncio.create_task(notify_customer_wallet_deposit(u, float(order["amount"])))
                        wallet_transactions.insert(0, {
                            "id": "wtx_" + secrets.token_hex(4),
                            "user_id": u["id"],
                            "type": "deposit",
                            "amount": float(order["amount"]),
                            "order_id": order["order_id"],
                            "product": "Wallet Top-up",
                            "date": datetime.now(timezone.utc).isoformat()
                        })
                        save_wallet_tx()
            else:
                auto_del = bool(settings.get("auto_deliver", False))
                order["status"] = "completed" if auto_del else "paid"
                order["step"] = "delivered" if auto_del else "sending"
                order["delivered"] = auto_del
                order["label"] = "Payment confirmed & items delivered" if auto_del else "Payment confirmed. Waiting for Admin to deliver Robux…"
                if auto_del:
                    try:
                        deduct_inventory_on_deliver(order)
                    except Exception as eInv:
                        print("Inventory deduction error:", eInv)
                    asyncio.create_task(notify_customer_order_completed(order))
                asyncio.create_task(send_telegram_paid_alert(order))

            save_orders()
            return {"ok": True, "message": "Payment verified and order updated"}

    return {"ok": True, "message": f"Processed with status: {v_st}"}

@app.post("/api/check-order")
async def check_single_order(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    order_id = str(body.get("order_id") or "").strip()
    username = str(body.get("username") or "").strip()
    receipt_token = str(body.get("receipt_token") or "").strip()

    clean_id = str(order_id or "").strip().upper().lstrip("#")
    order = next((o for o in orders if str(o.get("order_id", "")).strip().upper() in (clean_id, f"ORD-{clean_id}", clean_id.replace("ORD-", ""))), None)
    if not order:
        refreshed = load_json(DB_PATH, orders)
        if isinstance(refreshed, list):
            orders[:] = refreshed
            order = next((o for o in orders if str(o.get("order_id", "")).strip().upper() in (clean_id, f"ORD-{clean_id}", clean_id.replace("ORD-", ""))), None)
    if not order:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found. Please verify your Order ID."})

    stored_tok = str(order.get("token") or "")
    token_match = bool(receipt_token and stored_tok and hmac.compare_digest(stored_tok, receipt_token))
    user_match = bool(username and str(order.get("roblox_username") or "").lower() == username.lower())

    if not token_match and not user_match:
        return JSONResponse(status_code=403, content={
            "ok": False,
            "error": "Receipt token does not match. For privacy, use the token saved on this device or contact support."
        })

    if token_match:
        return {"ok": True, "order": order}

    safe_order = {k: v for k, v in order.items() if k not in ("token", "khqrpay_id", "qr_url", "payment_url", "aba_deeplink")}
    return {"ok": True, "order": safe_order}

@app.post("/api/customer-orders")
async def get_customer_orders(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return {"ok": True, "orders": []}
    refs = body.get("orders")
    if not isinstance(refs, list):
        return {"ok": True, "orders": []}

    token_map = {str(r["order_id"]).strip(): str(r["token"]).strip() for r in refs[:60] if isinstance(r, dict) and r.get("order_id") and r.get("token")}
    matched = [
        o for o in orders
        if o.get("order_id") in token_map and o.get("token") and hmac.compare_digest(str(o.get("token")), token_map[o.get("order_id")])
    ]
    return {"ok": True, "orders": matched}

@app.post("/api/simulate-pay")
async def simulate_pay(request: Request):
    if not verify_admin_session(request):
        return JSONResponse(status_code=403, content={"ok": False, "error": "Forbidden: Admin authentication required"})
    body = await request.json() if (await request.body()) else {}
    order_id = body.get("order_id")
    action = body.get("action")
    order = next((o for o in orders if o.get("order_id") == order_id), None)
    if not order:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found"})

    if action == "scan":
        order["status"] = "scanned"
        order["step"] = "scanned"
        order["label"] = "QR Scanned in ABA Mobile"
    elif action == "pay":
        order["status"] = "paid"
        order["paid"] = True
        order["step"] = "sending"
        order["label"] = "Payment Confirmed! Queuing delivery…"

        async def auto_deliver_after_delay(target_id):
            await asyncio.sleep(3.5)
            live = next((o for o in orders if o.get("order_id") == target_id), None)
            if live and live.get("paid"):
                live["status"] = "completed"
                live["delivered"] = True
                live["step"] = "delivered"
                live["label"] = "Delivery confirmed!"
                save_orders()
                try:
                    deduct_inventory_on_deliver(live)
                except Exception as eInv:
                    print("Inventory deduction error:", eInv)
        asyncio.create_task(auto_deliver_after_delay(order_id))

    elif action == "deliver":
        order["status"] = "completed"
        order["paid"] = True
        order["delivered"] = True
        order["step"] = "delivered"
        order["label"] = "Sent successfully!"
        try:
            deduct_inventory_on_deliver(order)
        except Exception as eInv:
            print("Inventory deduction error:", eInv)
    elif action == "hold":
        order["step"] = "hold"
        order["label"] = "Order on hold (awaiting account)"
    elif action == "fail":
        order["status"] = "failed"
        order["step"] = "failed"
        order["label"] = "Payment failed"

    save_orders()
    return {"ok": True, "order": order}

# ==========================================
# ADMIN DASHBOARD APIS
# ==========================================

@app.post("/api/admin/login")
async def admin_login(request: Request):
    client_ip = get_admin_effective_ip(request) or "unknown"
    now_ts = time.time()

    # Check IP lockout (Brute-force protection)
    lock_until = admin_lockouts.get(client_ip, 0)
    if lock_until > now_ts:
        wait_sec = int(lock_until - now_ts)
        return JSONResponse(
            status_code=429,
            content={"ok": False, "error": f"Too many failed login attempts. Try again in {wait_sec}s."}
        )

    body = await request.json() if (await request.body()) else {}
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    pin = str(body.get("pin") or "").strip()
    totp_code = str(body.get("totp_code") or "").strip()

    stored_user = admin_security.get("username", "admin")
    stored_salt = admin_security.get("password_salt", "")
    stored_hash = admin_security.get("password_hash", "")
    candidate_hash = hash_admin_secret(password, stored_salt)

    if not hmac.compare_digest(username, stored_user) or not hmac.compare_digest(candidate_hash, stored_hash):
        attempts = [t for t in admin_failed_attempts.get(client_ip, []) if now_ts - t < 900]
        attempts.append(now_ts)
        admin_failed_attempts[client_ip] = attempts
        remaining = max(0, 5 - len(attempts))
        if len(attempts) >= 5:
            admin_lockouts[client_ip] = now_ts + 900
            admin_failed_attempts[client_ip] = []
            log_admin_security_event("IP Locked Out", client_ip, username or "unknown", "locked", "5 consecutive failed attempts (15 min ban)")
            asyncio.create_task(send_admin_security_telegram(
                f"<b>[SECURITY ALERT] Admin Brute-Force Blocked</b>\nIP Address: <code>{client_ip}</code>\nAttempted User: <code>{username}</code>\nStatus: Locked out for 15 minutes."
            ))
            total_failed = admin_security.setdefault("failed_attempts_total", {})
            total_failed[client_ip] = total_failed.get(client_ip, 0) + len(attempts)
            if total_failed[client_ip] >= 10:
                b_ips = blacklist.setdefault("blocked_ips", [])
                if client_ip not in b_ips:
                    b_ips.append(client_ip)
                    save_blacklist()
                asyncio.create_task(send_admin_security_telegram(
                    f"<b>[CRITICAL SECURITY ALERT] IP Permanently Blacklisted</b>\nIP Address: <code>{client_ip}</code>\nReason: 10+ repeated failed admin login attempts."
                ))
            return JSONResponse(status_code=429, content={"ok": False, "error": "Account temporarily locked for 15 minutes due to repeated failed attempts."})
        log_admin_security_event("Failed Login", client_ip, username or "unknown", "failed", f"Invalid credentials ({remaining} attempts left)")
        return JSONResponse(status_code=401, content={"ok": False, "error": f"Invalid username or password. ({remaining} attempts remaining)"})

    # Optional 2FA Security PIN check
    if admin_security.get("pin_enabled"):
        if not pin:
            return {"ok": False, "require_pin": True, "require_totp": bool(admin_security.get("totp_enabled")), "message": "Enter your 2FA Security PIN"}
        pin_salt = admin_security.get("pin_salt", "")
        pin_hash = admin_security.get("pin_hash", "")
        if not hmac.compare_digest(hash_admin_secret(pin, pin_salt), pin_hash):
            attempts = [t for t in admin_failed_attempts.get(client_ip, []) if now_ts - t < 900]
            attempts.append(now_ts)
            admin_failed_attempts[client_ip] = attempts
            log_admin_security_event("Failed 2FA PIN", client_ip, username, "failed", "Incorrect Security PIN")
            return JSONResponse(status_code=401, content={"ok": False, "error": "Incorrect 2FA Security PIN."})

    # Optional Google Authenticator (TOTP) 2FA check
    if admin_security.get("totp_enabled"):
        if not totp_code:
            return {"ok": False, "require_totp": True, "require_pin": bool(admin_security.get("pin_enabled")), "message": "Enter your 6-digit Authenticator (TOTP) code"}
        totp_sec = _decrypt_secret(admin_security.get("totp_secret_enc", ""))
        if not _verify_totp_code(totp_sec, totp_code):
            attempts = [t for t in admin_failed_attempts.get(client_ip, []) if now_ts - t < 900]
            attempts.append(now_ts)
            admin_failed_attempts[client_ip] = attempts
            log_admin_security_event("Failed 2FA TOTP", client_ip, username, "failed", "Incorrect Authenticator TOTP code")
            return JSONResponse(status_code=401, content={"ok": False, "error": "Incorrect Authenticator (TOTP) code."})

    # Success: reset failed attempts & create cryptographic session
    admin_failed_attempts.pop(client_ip, None)
    admin_lockouts.pop(client_ip, None)
    cleanup_expired_admin_sessions()

    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_session_token(raw_token)
    timeout_hours = int(admin_security.get("session_timeout_hours", 24))
    expires_ms = int((now_ts + timeout_hours * 3600) * 1000)

    sessions_map = admin_security.setdefault("sessions", {})
    sessions_map[token_hash] = {
        "token_id": token_hash[:10],
        "ip": client_ip,
        "user_agent": str(request.headers.get("user-agent", "Unknown"))[:90],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": expires_ms
    }
    if len(sessions_map) > 20:
        sorted_s = sorted(sessions_map.items(), key=lambda kv: str(kv[1].get("created_at") or ""))
        for old_k, _ in sorted_s[:len(sessions_map) - 20]:
            sessions_map.pop(old_k, None)
    log_admin_security_event("Login Success", client_ip, username, "success", "Authenticated session issued")
    save_admin_security()

    asyncio.create_task(send_admin_security_telegram(
        f"<b>[ADMIN LOGIN] New Admin Session Started</b>\nUsername: <code>{username}</code>\nIP Address: <code>{client_ip}</code>"
    ))

    resp = JSONResponse(content={
        "ok": True,
        "token": raw_token,
        "is_default_password": bool(admin_security.get("is_default_password", False))
    })
    resp.set_cookie(
        key="rolea_admin_token",
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
        max_age=timeout_hours * 3600
    )
    return resp

@app.post("/api/admin/logout")
async def admin_logout(request: Request):
    token_hash = verify_admin_session(request)
    if token_hash and token_hash in admin_security.get("sessions", {}):
        admin_security["sessions"].pop(token_hash, None)
        save_admin_security()
    resp = JSONResponse(content={"ok": True})
    resp.delete_cookie("rolea_admin_token", path="/")
    return resp

admin_reset_otp_state: Dict[str, Any] = {}

@app.post("/api/admin/forgot-password")
async def admin_forgot_password(request: Request):
    client_ip = get_admin_effective_ip(request) or "unknown"
    now_ts = time.time()
    if admin_lockouts.get(client_ip, 0) > now_ts:
        wait_sec = int(admin_lockouts[client_ip] - now_ts)
        return JSONResponse(status_code=429, content={"ok": False, "error": f"Temporarily locked. Try again in {wait_sec}s."})

    if admin_reset_otp_state.get("last_sent", 0) + 20 > now_ts:
        wait_s = int(admin_reset_otp_state["last_sent"] + 20 - now_ts)
        return JSONResponse(status_code=429, content={"ok": False, "error": f"Please wait {wait_s}s before requesting another code."})

    body = await request.json() if (await request.body()) else {}
    req_email = str(body.get("email") or "").strip().lower()

    configured_admin_email = str(settings.get("admin_recovery_email") or settings.get("smtp_email") or "").strip().lower()
    smtp_ready = bool(settings.get("smtp_email") and settings.get("smtp_password"))
    tg_token = get_telegram_bot_token()
    tg_chat = settings.get("telegram_chat_id")

    if req_email:
        if not smtp_ready:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Gmail SMTP is not configured yet! Add Sender Email & Gmail App Password in Admin Store Settings first."})
        if configured_admin_email and req_email != configured_admin_email:
            return JSONResponse(status_code=400, content={"ok": False, "error": "This email does not match the configured Admin Recovery Email."})

    if not smtp_ready and (not tg_token or not tg_chat):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Neither SMTP Email nor Telegram Bot is configured."})

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    otp_salt = secrets.token_hex(12)
    admin_reset_otp_state.clear()
    admin_reset_otp_state.update({
        "salt": otp_salt,
        "hash": hash_admin_secret(otp_code, otp_salt),
        "expires_at": now_ts + 600,
        "attempts": 0,
        "last_sent": now_ts
    })

    sent_channels = []
    target_email = req_email or configured_admin_email
    if smtp_ready and target_email:
        store_name = settings.get("store_name", "Rolea Topup")
        subj = f"{store_name} Admin Password Reset Code: {otp_code}"
        html_body = build_password_reset_email_html(store_name, admin_security.get("username", "admin"), otp_code, client_ip)
        txt_body = f"{store_name} Password Reset Code: {otp_code}\nHello admin, a password reset code was requested from IP {client_ip}."
        ok_mail, mail_err = await send_smtp_email(target_email, subj, html_body, txt_body)
        if ok_mail:
            sent_channels.append(f"Email ({target_email})")
        else:
            if req_email:
                admin_reset_otp_state.clear()
                return JSONResponse(status_code=500, content={"ok": False, "error": f"Failed to send email: {mail_err}"})

    if tg_token and tg_chat:
        msg = (
            f"<b>[ADMIN PASSWORD RESET] {settings.get('store_name', 'Rolea Topup')}</b>\n\n"
            f"Password Reset Code: <code>{otp_code}</code>\n"
            f"Requested from IP: <code>{client_ip}</code>\n"
            f"Valid for 10 minutes."
        )
        asyncio.create_task(send_telegram_direct_message(tg_token, tg_chat, msg))
        sent_channels.append("Telegram")

    log_admin_security_event("Reset Code Sent", client_ip, admin_security.get("username", "admin"), "success", f"Sent via {', '.join(sent_channels)}")
    return {"ok": True, "message": f"6-digit Password Reset Code sent to {' & '.join(sent_channels)}!"}

@app.post("/api/admin/verify-reset-code")
async def admin_verify_reset_code(request: Request):
    client_ip = get_admin_effective_ip(request) or "unknown"
    now_ts = time.time()
    if admin_lockouts.get(client_ip, 0) > now_ts:
        wait_sec = int(admin_lockouts[client_ip] - now_ts)
        return JSONResponse(status_code=429, content={"ok": False, "error": f"Temporarily locked. Try again in {wait_sec}s."})

    body = await request.json() if (await request.body()) else {}
    code = str(body.get("code") or "").strip()
    if not code:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter the 6-digit Password Reset Code."})

    if not admin_reset_otp_state.get("hash") or now_ts > admin_reset_otp_state.get("expires_at", 0):
        admin_reset_otp_state.clear()
        return JSONResponse(status_code=400, content={"ok": False, "error": "Recovery code expired or not requested. Send a new code."})

    admin_reset_otp_state["attempts"] = admin_reset_otp_state.get("attempts", 0) + 1
    if admin_reset_otp_state["attempts"] > 5:
        admin_reset_otp_state.clear()
        admin_lockouts[client_ip] = now_ts + 300
        log_admin_security_event("Reset OTP Failed", client_ip, admin_security.get("username", "admin"), "locked", "Too many wrong OTP attempts")
        return JSONResponse(status_code=429, content={"ok": False, "error": "Too many wrong OTP attempts. Locked for 5 minutes."})

    cand_hash = hash_admin_secret(code, admin_reset_otp_state["salt"])
    if not hmac.compare_digest(cand_hash, admin_reset_otp_state["hash"]):
        log_admin_security_event("Reset OTP Failed", client_ip, admin_security.get("username", "admin"), "failed", "Incorrect recovery OTP")
        return JSONResponse(status_code=401, content={"ok": False, "error": "Incorrect 6-digit recovery code."})

    reset_token = secrets.token_urlsafe(24)
    admin_reset_otp_state["verified"] = True
    admin_reset_otp_state["reset_token"] = reset_token
    return {"ok": True, "reset_token": reset_token, "message": "Code verified! Enter your new Admin password."}

@app.post("/api/admin/reset-password")
async def admin_reset_password(request: Request):
    client_ip = get_admin_effective_ip(request) or "unknown"
    now_ts = time.time()
    if admin_lockouts.get(client_ip, 0) > now_ts:
        wait_sec = int(admin_lockouts[client_ip] - now_ts)
        return JSONResponse(status_code=429, content={"ok": False, "error": f"Temporarily locked. Try again in {wait_sec}s."})

    body = await request.json() if (await request.body()) else {}
    reset_token = str(body.get("reset_token") or "").strip()
    new_pw = str(body.get("new_password") or "")
    confirm_pw = str(body.get("confirm_password") or "")

    if not reset_token or not admin_reset_otp_state.get("verified") or now_ts > admin_reset_otp_state.get("expires_at", 0):
        return JSONResponse(status_code=403, content={"ok": False, "error": "Please verify the 6-digit Password Reset Code first."})

    if not hmac.compare_digest(admin_reset_otp_state.get("reset_token", ""), reset_token):
        return JSONResponse(status_code=403, content={"ok": False, "error": "Invalid verification session."})

    if len(new_pw) < 6:
        return JSONResponse(status_code=400, content={"ok": False, "error": "New password must be at least 6 characters."})
    if new_pw != confirm_pw:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Passwords do not match."})

    new_salt = secrets.token_hex(16)
    admin_security["password_salt"] = new_salt
    admin_security["password_hash"] = hash_admin_secret(new_pw, new_salt)
    admin_security["is_default_password"] = False
    admin_security["sessions"] = {}
    admin_reset_otp_state.clear()
    log_admin_security_event("Password Reset", client_ip, admin_security.get("username", "admin"), "success", "Admin password recovered via verified OTP")
    save_admin_security()
    return {"ok": True, "message": "Admin password updated! You can now sign in."}

@app.get("/api/admin/security")
async def admin_get_security(request: Request):
    cleanup_expired_admin_sessions()
    current_hash = verify_admin_session(request)
    sessions_list = []
    for k, s in admin_security.get("sessions", {}).items():
        sessions_list.append({
            "token_id": s.get("token_id", k[:10]),
            "ip": s.get("ip", "unknown"),
            "user_agent": s.get("user_agent", "Browser"),
            "created_at": s.get("created_at", ""),
            "is_current": (k == current_hash)
        })
    now_utc = datetime.now(timezone.utc)
    logs = admin_security.get("login_logs", [])
    failed_24h = 0
    for l in logs:
        if l.get("status") in ("failed", "locked"):
            try:
                t = datetime.fromisoformat(l["time"].replace("Z", "+00:00"))
                if (now_utc - t).total_seconds() <= 86400:
                    failed_24h += 1
            except Exception:
                pass
    return {
        "ok": True,
        "username": admin_security.get("username", "admin"),
        "is_default_password": bool(admin_security.get("is_default_password", False)),
        "pin_enabled": bool(admin_security.get("pin_enabled", False)),
        "totp_enabled": bool(admin_security.get("totp_enabled", False)),
        "wallet_daily_limit_usd": float(admin_security.get("wallet_daily_limit_usd", 100.0)),
        "wallet_velocity_max_tx_5m": int(admin_security.get("wallet_velocity_max_tx_5m", 8)),
        "session_timeout_hours": int(admin_security.get("session_timeout_hours", 24)),
        "telegram_login_alert": bool(admin_security.get("telegram_login_alert", True)),
        "active_sessions": sessions_list,
        "login_logs": logs[:20],
        "audit_logs": admin_security.get("audit_logs", [])[:40],
        "failed_24h": failed_24h
    }

@app.post("/api/admin/security/password")
async def admin_change_password(request: Request):
    body = await request.json() if (await request.body()) else {}
    current_pw = str(body.get("current_password") or "")
    new_user = str(body.get("new_username") or admin_security.get("username", "admin")).strip()
    new_pw = str(body.get("new_password") or "")
    confirm_pw = str(body.get("confirm_password") or "")

    stored_salt = admin_security.get("password_salt", "")
    stored_hash = admin_security.get("password_hash", "")
    if not hmac.compare_digest(hash_admin_secret(current_pw, stored_salt), stored_hash):
        return JSONResponse(status_code=403, content={"ok": False, "error": "Current password is incorrect."})

    if not new_user or len(new_user) < 3:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Username must be at least 3 characters."})
    if len(new_pw) < 6:
        return JSONResponse(status_code=400, content={"ok": False, "error": "New password must be at least 6 characters."})
    if new_pw != confirm_pw:
        return JSONResponse(status_code=400, content={"ok": False, "error": "New password and confirmation do not match."})

    new_salt = secrets.token_hex(16)
    admin_security["username"] = new_user
    admin_security["password_salt"] = new_salt
    admin_security["password_hash"] = hash_admin_secret(new_pw, new_salt)
    admin_security["is_default_password"] = False

    # Revoke all other sessions except current
    current_hash = verify_admin_session(request)
    if current_hash and current_hash in admin_security.get("sessions", {}):
        curr = admin_security["sessions"][current_hash]
        admin_security["sessions"] = {current_hash: curr}

    client_ip = get_admin_effective_ip(request) or "unknown"
    log_admin_security_event("Credentials Updated", client_ip, new_user, "success", "Admin password & username updated; other sessions revoked")
    _record_admin_audit(request, "Admin Credentials Changed", new_user, "Username/password rotated; other sessions revoked")
    save_admin_security()
    return {"ok": True, "message": "Admin credentials updated securely!"}

@app.post("/api/admin/security/policy")
async def admin_update_security_policy(request: Request):
    body = await request.json() if (await request.body()) else {}
    pin_enabled = bool(body.get("pin_enabled", False))
    new_pin = str(body.get("new_pin") or "").strip()
    timeout_hours = int(body.get("session_timeout_hours", 24))
    telegram_alert = bool(body.get("telegram_login_alert", True))

    if pin_enabled:
        if new_pin:
            if not new_pin.isdigit() or not (4 <= len(new_pin) <= 8):
                return JSONResponse(status_code=400, content={"ok": False, "error": "Security PIN must be 4 to 8 digits."})
            pin_salt = secrets.token_hex(16)
            admin_security["pin_salt"] = pin_salt
            admin_security["pin_hash"] = hash_admin_secret(new_pin, pin_salt)
        elif not admin_security.get("pin_hash"):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter a 4-8 digit Security PIN to enable 2FA."})

    admin_security["pin_enabled"] = pin_enabled
    admin_security["session_timeout_hours"] = max(1, min(168, timeout_hours))
    admin_security["telegram_login_alert"] = telegram_alert
    if "wallet_daily_limit_usd" in body and body["wallet_daily_limit_usd"] is not None:
        try:
            admin_security["wallet_daily_limit_usd"] = max(0.0, round(float(body["wallet_daily_limit_usd"]), 2))
        except (ValueError, TypeError):
            pass
    if "wallet_velocity_max_tx_5m" in body and body["wallet_velocity_max_tx_5m"] is not None:
        try:
            admin_security["wallet_velocity_max_tx_5m"] = max(2, min(100, int(body["wallet_velocity_max_tx_5m"])))
        except (ValueError, TypeError):
            pass

    client_ip = get_admin_effective_ip(request) or "unknown"
    log_admin_security_event("Policy Updated", client_ip, admin_security.get("username", "admin"), "success", f"2FA PIN: {'ON' if pin_enabled else 'OFF'}, WalletLimit: ${admin_security['wallet_daily_limit_usd']}")
    _record_admin_audit(request, "Security Policy Updated", "policy", f"PIN={'ON' if pin_enabled else 'OFF'}, DailyWalletLimit=${admin_security['wallet_daily_limit_usd']}")
    save_admin_security()
    return {"ok": True, "message": "Security policies saved!"}

@app.post("/api/admin/security/totp/setup")
async def admin_totp_setup(request: Request):
    secret_b32 = _generate_totp_secret()
    admin_security["totp_pending_secret_enc"] = _encrypt_secret(secret_b32)
    save_admin_security()
    qr_url, uri = _totp_qr_data_url(secret_b32, admin_security.get("username", "admin"))
    return {
        "ok": True,
        "qr_data_url": qr_url,
        "manual_secret": secret_b32,
        "otpauth_uri": uri
    }

@app.post("/api/admin/security/totp/verify")
async def admin_totp_verify(request: Request):
    body = await request.json() if (await request.body()) else {}
    code = str(body.get("code") or "").strip()
    pending_enc = admin_security.get("totp_pending_secret_enc", "")
    secret_b32 = _decrypt_secret(pending_enc)
    if not secret_b32:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please click Generate Authenticator QR first."})
    if not _verify_totp_code(secret_b32, code):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid 6-digit code. Check phone time & try again."})
    admin_security["totp_secret_enc"] = _encrypt_secret(secret_b32)
    admin_security["totp_pending_secret_enc"] = ""
    admin_security["totp_enabled"] = True
    save_admin_security()
    _record_admin_audit(request, "TOTP 2FA Enabled", admin_security.get("username", "admin"), "Google Authenticator TOTP activated")
    return {"ok": True, "message": "Google Authenticator (TOTP) 2FA enabled!"}

@app.post("/api/admin/security/totp/disable")
async def admin_totp_disable(request: Request):
    body = await request.json() if (await request.body()) else {}
    pw = str(body.get("current_password") or "")
    code = str(body.get("code") or "").strip()
    pw_ok = bool(pw) and hmac.compare_digest(hash_admin_secret(pw, admin_security.get("password_salt", "")), admin_security.get("password_hash", ""))
    totp_sec = _decrypt_secret(admin_security.get("totp_secret_enc", ""))
    code_ok = bool(code) and _verify_totp_code(totp_sec, code)
    if not (pw_ok or code_ok):
        return JSONResponse(status_code=403, content={"ok": False, "error": "Enter your current password or current TOTP code to disable TOTP."})
    admin_security["totp_enabled"] = False
    admin_security["totp_secret_enc"] = ""
    admin_security["totp_pending_secret_enc"] = ""
    save_admin_security()
    _record_admin_audit(request, "TOTP 2FA Disabled", admin_security.get("username", "admin"), "Authenticator 2FA turned off")
    return {"ok": True, "message": "Authenticator (TOTP) 2FA disabled."}

@app.post("/api/admin/security/revoke-sessions")
async def admin_revoke_sessions(request: Request):
    current_hash = verify_admin_session(request)
    if current_hash and current_hash in admin_security.get("sessions", {}):
        curr = admin_security["sessions"][current_hash]
        admin_security["sessions"] = {current_hash: curr}
    else:
        admin_security["sessions"] = {}
    client_ip = get_admin_effective_ip(request) or "unknown"
    log_admin_security_event("Sessions Revoked", client_ip, admin_security.get("username", "admin"), "success", "All other active devices signed out")
    save_admin_security()
    return {"ok": True, "message": "All other sessions revoked."}

@app.get("/api/admin/stats")
async def admin_stats():
    product_orders = [
        o for o in orders 
        if o.get("type") != "wallet_topup" 
        and o.get("product_type") != "wallet" 
        and not str(o.get("order_id", "")).startswith("WLT")
    ]
    revenue = sum(float(o.get("amount", 0)) for o in product_orders if o.get("paid"))
    robux_del = sum(float(o.get("robux_amount", 0)) for o in product_orders if o.get("delivered"))
    pending = len([o for o in product_orders if not o.get("paid") and o.get("status") not in ["failed", "expired"]])
    return {
        "ok": True,
        "stats": {
            "revenue": round(revenue, 2),
            "total_orders": len(product_orders),
            "robux_delivered": robux_del,
            "pending_orders": pending
        }
    }

@app.get("/api/admin/bootstrap")
async def admin_bootstrap(request: Request):
    if not verify_admin_session(request):
        return JSONResponse(status_code=401, content={"ok": False, "error": "Unauthorized"})

    product_orders = [
        {k: v for k, v in o.items() if k != "qr_url"}
        for o in orders 
        if o.get("type") != "wallet_topup" 
        and o.get("product_type") != "wallet" 
        and not str(o.get("order_id", "")).startswith("WLT")
    ]
    revenue = sum(float(o.get("amount", 0)) for o in product_orders if o.get("paid"))
    robux_del = sum(float(o.get("robux_amount", 0)) for o in product_orders if o.get("delivered"))
    pending = len([o for o in product_orders if not o.get("paid") and o.get("status") not in ["failed", "expired"]])

    safe_users = [
        {
            "id": u.get("id"),
            "username": u.get("username"),
            "email": u.get("email"),
            "balance": u.get("balance", 0.0),
            "created_at": u.get("created_at"),
            "wallet_frozen": bool(u.get("wallet_frozen", False)),
            "telegram_chat_id": u.get("telegram_chat_id")
        }
        for u in users
    ]

    return {
        "ok": True,
        "orders": product_orders,
        "stats": {
            "revenue": round(revenue, 2),
            "total_orders": len(product_orders),
            "robux_delivered": robux_del,
            "pending_orders": pending
        },
        "packages": packages,
        "settings": {k: ("••••••••" if k in _SETTINGS_SECRET_KEYS and v else v) for k, v in settings.items()},
        "games": games,
        "promos": coupons,
        "users": safe_users
    }

@app.get("/api/admin/bay2game/games")
async def admin_bay2game_get_games():
    cats = list(bay2game_data.get("categories", []))
    enabled_map = dict(bay2game_data.get("enabled_games", {}))
    # Include TopupFoxBot games in API 2 catalog
    fox_games = bay2game_data.get("fox_games") or []
    if not fox_games:
        try:
            fg_res = await _fox_request("GET", "/games")
            fg_list = fg_res.get("games") or fg_res.get("data") or (fg_res if isinstance(fg_res, list) else [])
            if isinstance(fg_list, list) and fg_list:
                fox_games = fg_list
                bay2game_data["fox_games"] = fg_list
                save_bay2game()
        except Exception:
            fox_games = []
    for fg in fox_games:
        fc = str((fg or {}).get("code") or (fg or {}).get("game_code") or "").strip()
        if not fc:
            continue
        b2g_logo_map = {str(c.get("game_code") or "").lower(): c.get("image_url") for c in cats if c.get("image_url")}
        if not any(c.get("game_code") == f"fox_{fc}" for c in cats):
            fg_img = str((fg or {}).get("image_url") or (fg or {}).get("logo") or (fg or {}).get("image") or (fg or {}).get("icon") or (fg or {}).get("thumbnail") or "").strip()
            if not fg_img:
                fg_img = b2g_logo_map.get(fc.lower()) or next((v for k, v in b2g_logo_map.items() if k and (k in fc.lower() or fc.lower() in k)), "") or "/media/robux-coin.svg"
            cats.append({
                "game_code": f"fox_{fc}",
                "name": str((fg or {}).get("name") or fc),
                "image_url": fg_img,
                "api_source": "vngzz",
                "game_fields": ["player_id"]
            })
    return {
        "ok": True,
        "has_api_key": bool(_get_bay2game_api_key()),
        "categories": cats,
        "products": bay2game_data.get("products", []),
        "enabled_games": enabled_map,
        "last_sync": bay2game_data.get("last_sync"),
    }

@app.post("/api/admin/bay2game/config")
async def admin_bay2game_save_config(request: Request):
    body = await request.json() if (await request.body()) else {}
    api_key = str(body.get("bay2game_api_key") or "").strip()
    if api_key and api_key != "••••••••":
        settings["bay2game_api_key"] = api_key
        _undecryptable_settings.pop("bay2game_api_key", None)
        save_settings()
    return {"ok": True, "has_api_key": bool(_get_bay2game_api_key())}

@app.post("/api/admin/bay2game/sync")
async def admin_bay2game_sync():
    if not _get_bay2game_api_key():
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter and save your Bay2Game API Key first."})

    cat_res = await _bay2game_request("categories", {}, method="GET")
    if str(cat_res.get("status") or "").lower() == "error" and "method" in str(cat_res.get("message") or "").lower():
        cat_res = await _bay2game_request("categories", {}, method="POST")

    prod_res = await _bay2game_request("products", {}, method="GET")
    if str(prod_res.get("status") or "").lower() == "error" and "method" in str(prod_res.get("message") or "").lower():
        prod_res = await _bay2game_request("products", {}, method="POST")

    if str(cat_res.get("status") or "").lower() == "error":
        return JSONResponse(status_code=400, content={"ok": False, "error": str(cat_res.get("message") or "Failed to fetch categories from Bay2Game")})

    cats = cat_res.get("data") if isinstance(cat_res.get("data"), list) else (cat_res.get("categories") if isinstance(cat_res.get("categories"), list) else [])
    prods = prod_res.get("data") if isinstance(prod_res.get("data"), list) else (prod_res.get("products") if isinstance(prod_res.get("products"), list) else [])

    bay2game_data["categories"] = cats
    bay2game_data["products"] = prods
    bay2game_data["last_sync"] = datetime.now(timezone.utc).isoformat()
    enabled_map = bay2game_data.setdefault("enabled_games", {})

    # Sync categories into games dict
    for c in cats:
        cid = str(c.get("game_code") or c.get("id") or c.get("category_id") or c.get("slug") or c.get("name") or "").strip()
        if not cid:
            continue
        gkey = f"b2g_{re.sub(r'[^a-z0-9_]+', '_', cid.lower()).strip('_')}"
        if gkey not in enabled_map:
            enabled_map[gkey] = False
        is_en = bool(enabled_map.get(gkey, False))
        gfields = c.get("game_fields") if isinstance(c.get("game_fields"), list) else []
        games[gkey] = {
            "id": gkey,
            "name": str(c.get("name") or c.get("title") or cid),
            "unit": str(c.get("unit") or "Diamonds"),
            "category": "Games",
            "logo": str(c.get("image_url") or c.get("image") or c.get("logo") or c.get("icon") or "/media/rolea-logo.webp"),
            "enabled": is_en,
            "provider": "bay2game",
            "bay2game_game_code": cid,
            "game_fields": gfields,
            "requires_zone": any("zone" in str(f).lower() or "server" in str(f).lower() for f in gfields),
        }

    # Sync products into packages list
    existing_b2g_ids = {p.get("id"): i for i, p in enumerate(packages) if p.get("provider") == "bay2game"}
    for p in prods:
        pid = str(p.get("id") or p.get("product_id") or "").strip()
        if not pid:
            continue
        cid = str(p.get("category_id") or p.get("category") or p.get("game_id") or "").strip()
        gkey = f"b2g_{re.sub(r'[^a-z0-9_]+', '_', cid.lower()).strip('_')}" if cid else "b2g_general"
        pkg_id = f"b2g_pkg_{pid}"
        price_val = round(float(p.get("price") or p.get("amount") or 0), 2)
        pkg_obj = {
            "id": pkg_id,
            "game": gkey,
            "name": str(p.get("name") or p.get("title") or f"Package {pid}"),
            "price": price_val,
            "ok": 1,
            "in_stock": p.get("in_stock", True) is not False,
            "provider": "bay2game",
            "bay2game_product_id": pid,
        }
        if pkg_id in existing_b2g_ids:
            packages[existing_b2g_ids[pkg_id]] = pkg_obj
        else:
            packages.append(pkg_obj)

    save_bay2game()
    save_games()
    save_packages()
    return {
        "ok": True,
        "categories_count": len(cats),
        "products_count": len(prods),
        "categories": cats,
        "enabled_games": enabled_map,
        "last_sync": bay2game_data["last_sync"],
    }

@app.post("/api/admin/bay2game/toggle")
async def admin_bay2game_toggle(request: Request):
    body = await request.json() if (await request.body()) else {}
    gkey = str(body.get("game_key") or "").strip()
    enabled = bool(body.get("enabled", False))
    if not gkey:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Missing game_key"})
    bay2game_data.setdefault("enabled_games", {})[gkey] = enabled
    if gkey == "b2g_vngzz_freefire_like" and gkey not in games:
        games[gkey] = {
            "id": gkey,
            "name": "Free Fire Like",
            "unit": "Likes",
            "category": "Games",
            "logo": "/media/freefire-thumb.svg",
            "enabled": enabled,
            "provider": "vngzz",
            "bay2game_game_code": "fflikes",
        }
    elif gkey == "b2g_vngzz_robux_send" and gkey not in games:
        games[gkey] = {
            "id": gkey,
            "name": "Robux Send (API)",
            "unit": "Robux",
            "category": "Games",
            "logo": "/media/robux-send-api.png",
            "enabled": enabled,
            "provider": "vngzz",
            "bay2game_game_code": "robux_send",
        }
    if gkey in games:
        games[gkey]["enabled"] = enabled
        # When turning ON, fetch products for this game_code if not yet loaded
        game_code = games[gkey].get("bay2game_game_code")
        if enabled and game_code and not any(p.get("game") == gkey for p in packages):
            prod_res = await _bay2game_request("products", {"game_code": game_code}, method="GET")
            prods = prod_res.get("data") if isinstance(prod_res.get("data"), list) else (prod_res.get("products") if isinstance(prod_res.get("products"), list) else [])
            for p in prods:
                pid = str(p.get("id") or p.get("product_id") or p.get("code") or "").strip()
                if not pid:
                    continue
                pkg_id = f"b2g_pkg_{gkey}_{pid}"
                api_p = round(float(p.get("sell_price") or p.get("price") or p.get("amount") or 0), 2)
                custom_p = bay2game_data.get("custom_prices", {}).get(pkg_id)
                price_val = round(float(custom_p), 2) if custom_p is not None else api_p
                packages.append({
                    "id": pkg_id,
                    "game": gkey,
                    "name": str(p.get("name") or p.get("title") or f"Package {pid}"),
                    "price": price_val,
                    "api_price": api_p,
                    "custom_price": custom_p is not None,
                    "ok": 1,
                    "in_stock": p.get("in_stock", True) is not False,
                    "provider": "bay2game",
                    "bay2game_product_id": pid,
                    "bay2game_game_code": game_code,
                })
            save_packages()
        save_games()
    save_bay2game()
    return {"ok": True, "game_key": gkey, "enabled": enabled}

@app.get("/api/admin/bay2game/packages/{game_key}")
async def admin_bay2game_get_packages(game_key: str):
    g_pkgs = [p for p in packages if p.get("game") == game_key]
    if not g_pkgs and (game_key.startswith("b2g_fox_") or game_key in ("b2g_vngzz_robux_send", "b2g_vngzz_freefire_like")):
        v_code = game_key[8:] if game_key.startswith("b2g_fox_") else ("robux_send" if "robux" in game_key else "fflikes")
        v_key = _get_vngzz_api_key()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await _fox_request("GET", f"/games/{v_code}")
                prods = r.get("items") or r.get("products") or (r.get("data") if isinstance(r.get("data"), list) else [])
                for p in prods:
                    pid = str(p.get("product_code") or p.get("id") or "").strip()
                    if not pid:
                        continue
                    price_val = round(float(p.get("price") or 0), 2)
                    packages.append({
                        "id": f"b2g_pkg_{game_key}_{pid}",
                        "game": game_key,
                        "name": str(p.get("name") or pid),
                        "price": price_val,
                        "api_price": price_val,
                        "ok": 1,
                        "in_stock": True,
                        "provider": "vngzz",
                        "bay2game_product_id": pid,
                    })
                if prods:
                    save_packages()
                    g_pkgs = [p for p in packages if p.get("game") == game_key]
        except Exception as e:
            print(f"[Vngzz] Admin packages fetch error: {e}")
    if g_pkgs and any(float(p.get("api_price") or 0) == 0 for p in g_pkgs) and game_key in games:
        game_code = games[game_key].get("bay2game_game_code") or game_key[4:]
        prod_res = await _bay2game_request("products", {"game_code": game_code}, method="GET")
        prods = prod_res.get("data") if isinstance(prod_res.get("data"), list) else (prod_res.get("products") if isinstance(prod_res.get("products"), list) else [])
        price_map = {str(p.get("id") or p.get("product_id") or p.get("code") or "").strip(): round(float(p.get("sell_price") or p.get("price") or p.get("amount") or 0), 2) for p in prods}
        changed = False
        for gp in g_pkgs:
            bpid = str(gp.get("bay2game_product_id") or "")
            if bpid in price_map and price_map[bpid] > 0:
                gp["api_price"] = price_map[bpid]
                if not gp.get("custom_price") and float(gp.get("price") or 0) == 0:
                    gp["price"] = price_map[bpid]
                changed = True
        if changed:
            save_packages()
    return {"ok": True, "packages": g_pkgs}

@app.post("/api/admin/bay2game/price")
async def admin_bay2game_update_price(request: Request):
    body = await request.json() if (await request.body()) else {}
    pkg_id = str(body.get("package_id") or "").strip()
    try:
        new_price = round(float(body.get("price") or 0), 2)
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid price"})
    if new_price < 0.01:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Price must be at least $0.01"})
    pkg = next((p for p in packages if p.get("id") == pkg_id), None)
    if not pkg:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Package not found"})
    pkg["price"] = new_price
    pkg["custom_price"] = True
    bay2game_data.setdefault("custom_prices", {})[pkg_id] = new_price
    save_bay2game()
    save_packages()
    return {"ok": True, "package_id": pkg_id, "price": new_price}

@app.post("/api/admin/bay2game/prices-batch")
async def admin_bay2game_update_prices_batch(request: Request):
    body = await request.json() if (await request.body()) else {}
    items = body.get("items") or []
    if not isinstance(items, list) or not items:
        return JSONResponse(status_code=400, content={"ok": False, "error": "No items provided"})
    pkg_map = {p.get("id"): p for p in packages if p.get("id")}
    updated = 0
    cp_map = bay2game_data.setdefault("custom_prices", {})
    for it in items:
        pid = str((it or {}).get("package_id") or "").strip()
        try:
            np = round(float((it or {}).get("price") or 0), 2)
        except Exception:
            continue
        if not pid or np < 0.01 or pid not in pkg_map:
            continue
        pkg_map[pid]["price"] = np
        pkg_map[pid]["custom_price"] = True
        cp_map[pid] = np
        updated += 1
    if updated > 0:
        save_bay2game()
        save_packages()
    return {"ok": True, "updated": updated}

@app.post("/api/admin/bay2game/product-toggle")
async def admin_bay2game_toggle_product(request: Request):
    body = await request.json() if (await request.body()) else {}
    pkg_id = str(body.get("package_id") or "").strip()
    enabled = bool(body.get("enabled", True))
    pkg = next((p for p in packages if p.get("id") == pkg_id), None)
    if not pkg:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Package not found"})
    pkg["ok"] = 1 if enabled else 0
    save_packages()
    return {"ok": True, "package_id": pkg_id, "enabled": enabled}

@app.post("/api/admin/orders/{order_id}/reorder")
async def admin_bay2game_reorder(order_id: str):
    clean_id = str(order_id or "").strip()
    order = next((o for o in orders if str(o.get("order_id") or "") == clean_id), None)
    if not order:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found"})
    if order.get("provider") == "vngzz" or str(order.get("game") or "") in ("b2g_vngzz_robux_send", "b2g_vngzz_freefire_like"):
        res = await fulfill_vngzz_robux_order(order)
    else:
        res = await fulfill_bay2game_order(order, is_reorder=True)
    if not res.get("ok"):
        status_code = 409 if res.get("duplicate") else 400
        return JSONResponse(status_code=status_code, content=res)
    order["delivered"] = True
    order["status"] = "delivered"
    save_orders()
    return res

@app.post("/api/admin/orders/{order_id}/check-bay2game")
async def admin_bay2game_check_order(order_id: str):
    clean_id = str(order_id or "").strip()
    order = next((o for o in orders if str(o.get("order_id") or "") == clean_id), None)
    if not order:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found"})
    b2g_oid = order.get("bay2game_order_id")
    if not b2g_oid:
        return JSONResponse(status_code=400, content={"ok": False, "error": "No Bay2Game order ID on this order yet."})
    res = await _bay2game_request("check_order", {"order_id": b2g_oid, "reference_id": clean_id}, method="POST")
    return {"ok": True, "bay2game_response": res}

async def _auto_fulfill_api_order_if_needed(o: Dict[str, Any]):
    """Trigger Game API fulfillment when an order transitions to Paid via Check Payment or Webhook."""
    if not o or not o.get("paid") or o.get("delivered"):
        return
    g = str(o.get("game") or "")
    prov = str(o.get("provider") or "")
    if prov == "vngzz" or g in ("b2g_vngzz_robux_send", "b2g_vngzz_freefire_like"):
        if not o.get("vngzz_ordered"):
            await fulfill_vngzz_robux_order(o)
    elif prov == "bay2game" or g.startswith("b2g_"):
        if not o.get("bay2game_ordered"):
            await fulfill_bay2game_order(o)

@app.post("/api/admin/orders/{order_id}/check-payment")
async def admin_check_order_payment(order_id: str, request: Request):
    clean_id = str(order_id or "").strip()
    o = next((x for x in orders if str(x.get("order_id") or "") == clean_id), None)
    if not o:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found"})
    if o.get("paid"):
        await _auto_fulfill_api_order_if_needed(o)
        return JSONResponse(status_code=200, content={"ok": True, "paid": True, "message": "Order is already Paid"})
    pid = str(o.get("khqrpay_id") or o.get("payment_id") or "").strip()
    if not pid:
        return JSONResponse(status_code=400, content={"ok": False, "error": "No KHQRPay payment_id on this order"})
    p = await check_khqrpay_status(pid)
    st = str((p or {}).get("status") or "").lower()
    if p and st in ("paid", "completed", "success", "settled"):
        o["paid"] = True
        if o.get("status") in ("pending", "waiting_payment", None, ""):
            o["status"] = "paid"
        save_orders()
        await _auto_fulfill_api_order_if_needed(o)
        return JSONResponse(status_code=200, content={"ok": True, "paid": True, "message": "Payment verified! Order marked as Paid."})
    return JSONResponse(status_code=200, content={"ok": True, "paid": False, "status": st or "pending", "message": f"KHQRPay status: {st or 'pending'}"})

@app.post("/api/khqrpay/webhook")
async def khqrpay_webhook(request: Request):
    try:
        body = await request.json() if (await request.body()) else {}
    except Exception:
        body = {}
    data = body.get("payment") or body.get("data") or body
    pid = str(data.get("id") or data.get("payment_id") or "").strip()
    oid = str(data.get("order_id") or data.get("reference_id") or "").strip()
    st = str(data.get("status") or "").lower()
    target_order = next((x for x in orders if str(x.get("order_id") or "") == oid), None) if oid else None
    if not target_order and pid:
        target_order = next((x for x in orders if str(x.get("khqrpay_id") or x.get("payment_id") or "").strip() == pid), None)
    if target_order and st in ("paid", "completed", "success", "settled"):
        if not target_order.get("paid"):
            target_order["paid"] = True
            if target_order.get("status") in ("pending", "waiting_payment", None, ""):
                target_order["status"] = "paid"
            save_orders()
        await _auto_fulfill_api_order_if_needed(target_order)
        return JSONResponse(status_code=200, content={"ok": True, "updated": True})
    return JSONResponse(status_code=200, content={"ok": True, "updated": False})

@app.post("/api/admin/orders/{order_id}/delete")
async def admin_delete_order(order_id: str):
    clean_id = str(order_id or "").strip()
    idx = next((i for i, o in enumerate(orders) if str(o.get("order_id") or "") == clean_id), None)
    if idx is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found"})
    orders.pop(idx)
    save_orders()
    return {"ok": True, "deleted": clean_id}

@app.get("/api/admin/orders")
async def admin_get_orders():
    global orders
    refreshed = load_json(DB_PATH, orders)
    if isinstance(refreshed, list):
        orders[:] = refreshed
    # Only show product orders that need fulfillment, NOT wallet deposits (strip large qr_url)
    product_orders = [
        {k: v for k, v in o.items() if k != "qr_url"}
        for o in orders 
        if o.get("type") != "wallet_topup" 
        and o.get("product_type") != "wallet" 
        and not str(o.get("order_id", "")).startswith("WLT")
    ]
    return {"ok": True, "orders": product_orders}

@app.post("/api/admin/order-action")
async def admin_order_action(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    order_id = body.get("order_id")
    action = body.get("action")

    async with _tx_lock:
        idx = next((i for i, o in enumerate(orders) if o.get("order_id") == order_id), -1)
        if idx == -1:
            return JSONResponse(status_code=404, content={"ok": False, "error": "Order not found"})

        order = orders[idx]

        if action == "delete":
            orders.pop(idx)
            save_orders()
            return {"ok": True, "message": "Order deleted"}

        if action == "mark_paid":
            order["paid"] = True
            order["status"] = "paid"
            order["step"] = "sending"
            order["label"] = "Payment verified by Admin"
            if order.get("type") == "wallet_topup" and not order.get("wallet_credited"):
                order["wallet_credited"] = True
                u = next((usr for usr in users if usr.get("id") == order.get("user_id") or (order.get("buyer_account") and str(usr.get("username", "")).lower() == str(order.get("buyer_account", "")).lower())), None)
                if u:
                    u["balance"] = round(float(u.get("balance", 0.0)) + float(order["amount"]), 2)
                    save_users()
                    wallet_transactions.insert(0, {
                        "id": "wtx_" + secrets.token_hex(4),
                        "user_id": u["id"],
                        "type": "deposit",
                        "amount": float(order["amount"]),
                        "order_id": order["order_id"],
                        "product": "Wallet Top-up (Admin Action)",
                        "date": datetime.now(timezone.utc).isoformat()
                    })
                    save_wallet_tx()

            save_orders()
            asyncio.create_task(send_telegram_paid_alert(order))

            if settings.get("auto_deliver"):
                async def auto_del_task(tgt_id):
                    await asyncio.sleep(3.5)
                    live = next((o for o in orders if o.get("order_id") == tgt_id), None)
                    if live and live.get("paid"):
                        live["status"] = "completed"
                        live["delivered"] = True
                        live["step"] = "delivered"
                        live["label"] = "Delivery confirmed!"
                        save_orders()
                asyncio.create_task(auto_del_task(order_id))

        elif action == "deliver":
            order["paid"] = True
            order["delivered"] = True
            order["status"] = "completed"
            order["step"] = "delivered"
            order["label"] = "Order fulfilled successfully!"
            try:
                deduct_inventory_on_deliver(order)
            except Exception as eInv:
                print("Inventory deduction error:", eInv)
            asyncio.create_task(notify_customer_order_completed(order))
            if order.get("type") == "wallet_topup" and not order.get("wallet_credited"):
                order["wallet_credited"] = True
                u = next((usr for usr in users if usr.get("id") == order.get("user_id") or (order.get("buyer_account") and str(usr.get("username", "")).lower() == str(order.get("buyer_account", "")).lower())), None)
                if u:
                    u["balance"] = round(float(u.get("balance", 0.0)) + float(order["amount"]), 2)
                    save_users()
                    wallet_transactions.insert(0, {
                        "id": "wtx_" + secrets.token_hex(4),
                        "user_id": u["id"],
                        "type": "deposit",
                        "amount": float(order["amount"]),
                        "order_id": order["order_id"],
                        "product": "Wallet Top-up (Admin Action)",
                        "date": datetime.now(timezone.utc).isoformat()
                    })
                    save_wallet_tx()
            save_orders()
            asyncio.create_task(send_telegram_paid_alert(order))

        elif action in ("refund", "reject"):
            ok_ref, ref_msg, ref_user = process_order_refund(order)
            if not ok_ref:
                return JSONResponse(status_code=400, content={"ok": False, "error": ref_msg})
            asyncio.create_task(notify_customer_order_refunded(order))
            return {"ok": True, "order": order, "user": ref_user, "message": f"Order refunded. Credited ${float(order.get('amount') or 0):.2f} USD to wallet."}

        elif action == "hold":
            order["step"] = "hold"
            order["label"] = "Order on hold (manual review)"
            save_orders()
        elif action == "failed":
            order["status"] = "failed"
            order["step"] = "failed"
            order["label"] = "Order marked failed by Admin"
            save_orders()

    return {"ok": True, "order": order}

# Games Admin
@app.get("/api/admin/games")
async def admin_get_games():
    return {"ok": True, "games": games}

@app.post("/api/admin/games/edit")
async def admin_edit_game(request: Request):
    body = await request.json() if (await request.body()) else {}
    gid = body.get("id")
    if not gid or gid not in games:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Game not found"})
    g = games[gid]
    for field in ["name", "category", "kicker", "unit", "logo", "banner", "badge"]:
        if field in body and body[field] is not None:
            g[field] = body[field]
    if "enabled" in body:
        g["enabled"] = bool(body["enabled"])
    save_games()
    return {"ok": True, "game": g}

@app.post("/api/admin/games/add")
async def admin_add_game(request: Request):
    body = await request.json() if (await request.body()) else {}
    name = (body.get("name") or "").strip()
    if not name:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Game name is required"})

    gid = (body.get("id") or "").strip().lower()
    if not gid:
        gid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    else:
        gid = re.sub(r"[^a-z0-9_-]+", "", gid)

    if not gid:
        gid = "game_" + str(int(time.time()))
    if gid in games:
        gid = f"{gid}_{secrets.token_hex(2)}"

    unit = (body.get("unit") or "Units").strip()
    logo = (body.get("logo") or "/media/rolea-logo.webp").strip()
    banner = (body.get("banner") or "/media/banner1.webp").strip()

    new_game = {
        "id": gid,
        "name": name,
        "category": (body.get("category") or "Topup & Game Services").strip(),
        "kicker": (body.get("kicker") or f"{name.upper()} • TOPUP").strip(),
        "unit": unit,
        "type": gid,
        "enabled": bool(body.get("enabled", True)),
        "logo": logo,
        "banner": banner,
        "badge": body.get("badge") or "NEW"
    }
    games[gid] = new_game
    save_games()

    packages.extend([
        {
            "id": f"pkg_{gid}_1",
            "game": gid,
            "name": f"100 {unit}",
            "robux": 100,
            "price": 1.00,
            "badge": "STARTER",
            "icon": logo,
            "ok": 1
        },
        {
            "id": f"pkg_{gid}_2",
            "game": gid,
            "name": f"500 {unit}",
            "robux": 500,
            "price": 4.50,
            "badge": "POPULAR",
            "icon": logo,
            "ok": 1
        }
    ])
    save_packages()

    return {"ok": True, "game": new_game, "id": gid}

@app.post("/api/admin/games/delete")
async def admin_delete_game(request: Request):
    global packages
    body = await request.json() if (await request.body()) else {}
    gid = body.get("id")
    if not gid or gid not in games:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Game not found"})

    if len(games) <= 1:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Cannot delete the only remaining game."})

    del_name = games[gid]["name"]
    del games[gid]
    save_games()

    packages = [p for p in packages if p.get("game", "roblox") != gid]
    save_packages()

    return {"ok": True, "message": f"Game {del_name} deleted", "remainingGames": list(games.keys())}

@app.post("/api/admin/games/toggle")
async def admin_toggle_game(request: Request):
    body = await request.json() if (await request.body()) else {}
    gid = body.get("id")
    if not gid or gid not in games:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Game not found"})
    games[gid]["enabled"] = not games[gid].get("enabled", True)
    save_games()
    return {"ok": True, "game": games[gid]}

@app.post("/api/admin/games/upload-logo")
async def admin_upload_game_logo(request: Request):
    body = await request.json() if (await request.body()) else {}
    gid = body.get("id")
    image_url = body.get("image_url")
    image_base64 = body.get("image_base64")

    if image_url:
        url = str(image_url).strip()
        if not _is_safe_url(url):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid image URL"})
        if gid and gid in games:
            games[gid]["logo"] = url
            save_games()
        return {"ok": True, "logo": url}

    if image_base64:
        try:
            m = re.match(r"^data:image/([a-zA-Z0-9+]+);base64,(.+)$", str(image_base64).strip())
            data = m.group(2) if m else str(image_base64).strip()
            buf = base64.b64decode(data, validate=True)
            ext = _validate_image_magic(buf)
            if not ext:
                return JSONResponse(status_code=400, content={"ok": False, "error": "Unsupported or invalid image format (PNG, JPG, WEBP, GIF only)"})
            safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(gid or "game"))[:32] or "game"
            filename = f"logo_{safe_id}_{int(time.time() * 1000)}.{ext}"
            with open(MEDIA_DIR / filename, "wb") as f:
                f.write(buf)
            final_logo_url = f"/media/{filename}"
            if gid and gid in games:
                games[gid]["logo"] = final_logo_url
                save_games()
            return {"ok": True, "logo": final_logo_url}
        except Exception:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid image upload payload"})

    return JSONResponse(status_code=400, content={"ok": False, "error": "No image provided"})

@app.post("/api/admin/upload-store-logo")
async def admin_upload_store_logo(request: Request):
    body = await request.json() if (await request.body()) else {}
    image_url = body.get("image_url")
    image_base64 = body.get("image_base64")

    if image_url:
        url = str(image_url).strip()
        if not _is_safe_url(url):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid image URL"})
        settings["store_logo"] = url
        save_settings()
        return {"ok": True, "logo": url}

    if image_base64:
        try:
            m = re.match(r"^data:image/([a-zA-Z0-9+]+);base64,(.+)$", str(image_base64).strip())
            data = m.group(2) if m else str(image_base64).strip()
            buf = base64.b64decode(data, validate=True)
            ext = _validate_image_magic(buf)
            if not ext:
                return JSONResponse(status_code=400, content={"ok": False, "error": "Unsupported or invalid image format (PNG, JPG, WEBP, GIF only)"})
            filename = f"logo_store_{int(time.time() * 1000)}.{ext}"
            with open(MEDIA_DIR / filename, "wb") as f:
                f.write(buf)
            final_logo_url = f"/media/{filename}"
            settings["store_logo"] = final_logo_url
            save_settings()
            return {"ok": True, "logo": final_logo_url}
        except Exception:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid image upload payload"})

    return JSONResponse(status_code=400, content={"ok": False, "error": "No image provided"})

# Packages Admin
@app.get("/api/admin/packages")
async def admin_get_packages(game: Optional[str] = None):
    if game:
        return {"ok": True, "packages": [p for p in packages if p.get("game", "roblox") == game]}
    return {"ok": True, "packages": packages}

@app.post("/api/admin/packages/add")
async def admin_add_package(request: Request):
    body = await request.json() if (await request.body()) else {}
    name = body.get("name")
    robux = body.get("robux")
    price = body.get("price")
    if not name or robux is None or price is None:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Missing package fields"})

    game_key = body.get("game") or "roblox"
    default_icon = games.get(game_key, {}).get("logo") or "/media/rolea-logo.webp"
    new_pkg = {
        "id": "pkg_" + secrets.token_hex(4),
        "game": game_key,
        "name": name,
        "robux": float(robux),
        "price": float(price),
        "badge": str(body.get("badge") or "").strip().upper(),
        "ok": 1,
        "in_stock": bool(body.get("in_stock", True)),
        "icon": body.get("icon") or default_icon
    }
    packages.append(new_pkg)
    save_packages()
    return {"ok": True, "package": new_pkg}

@app.post("/api/admin/packages/edit")
async def admin_edit_package(request: Request):
    body = await request.json() if (await request.body()) else {}
    pid = body.get("id")
    pkg = next((p for p in packages if p.get("id") == pid), None)
    if not pkg:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Package not found"})

    if "name" in body: pkg["name"] = body["name"]
    if "robux" in body: pkg["robux"] = float(body["robux"])
    if "price" in body: pkg["price"] = float(body["price"])
    if "badge" in body: pkg["badge"] = str(body["badge"]).strip().upper()
    if "ok" in body: pkg["ok"] = 1 if body["ok"] else 0
    if "icon" in body: pkg["icon"] = body["icon"]
    if "game" in body: pkg["game"] = body["game"]
    if "in_stock" in body: pkg["in_stock"] = bool(body["in_stock"])

    save_packages()
    return {"ok": True, "package": pkg}

@app.post("/api/admin/packages/toggle")
async def admin_toggle_package(request: Request):
    body = await request.json() if (await request.body()) else {}
    pid = body.get("id")
    pkg = next((p for p in packages if p.get("id") == pid), None)
    if not pkg:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Package not found"})
    pkg["ok"] = 0 if pkg.get("ok") == 1 else 1
    save_packages()
    return {"ok": True, "package": pkg}

@app.post("/api/admin/packages/delete")
async def admin_delete_package(request: Request):
    global packages
    body = await request.json() if (await request.body()) else {}
    pid = body.get("id")
    packages = [p for p in packages if p.get("id") != pid]
    save_packages()
    return {"ok": True}

# Settings Admin
@app.get("/api/admin/traffic")
async def admin_get_traffic():
    top_ips = sorted(_traffic_ip_counts.items(), key=lambda kv: kv[1], reverse=True)[:15]
    return {
        "ok": True,
        "total_requests": _traffic_total_count,
        "top_ips": [{"ip": ip, "count": cnt, "ddos_risk": cnt >= 60} for ip, cnt in top_ips],
        "recent_requests": list(_traffic_log)[:50],
    }

@app.get("/api/admin/settings")
async def admin_get_settings():
    masked = dict(settings)
    for _sk in _SETTINGS_SECRET_KEYS:
        if masked.get(_sk):
            masked[_sk] = "••••••••"
    return {"ok": True, "settings": masked}

@app.post("/api/admin/settings")
async def admin_save_settings(request: Request):
    body = await request.json() if (await request.body()) else {}
    for key in ["store_name", "store_logo", "telegram_handle", "khqr_merchant_name", "khqr_account", "khqrpay_base_url", "home_banner", "home_banner_2", "home_banner_3", "roblox_banner", "google_client_id", "turnstile_site_key"]:
        if key in body and body[key] is not None:
            settings[key] = str(body[key]).strip()
    for sk_key in _SETTINGS_SECRET_KEYS:
        if sk_key in body and body[sk_key] is not None:
            val = str(body[sk_key]).strip()
            if val and val != "••••••••":
                settings[sk_key] = val
                _undecryptable_settings.pop(sk_key, None)
    if "telegram_chat_id" in body and body["telegram_chat_id"] is not None:
        settings["telegram_chat_id"] = str(body["telegram_chat_id"]).strip()
    if "bug_alert_chat_id" in body and body["bug_alert_chat_id"] is not None:
        settings["bug_alert_chat_id"] = str(body["bug_alert_chat_id"]).strip()
    if "bug_alert_enabled" in body and isinstance(body["bug_alert_enabled"], bool):
        settings["bug_alert_enabled"] = body["bug_alert_enabled"]
    if "support_widget_enabled" in body and isinstance(body["support_widget_enabled"], bool):
        settings["support_widget_enabled"] = body["support_widget_enabled"]
    if "bgm_enabled" in body and isinstance(body["bgm_enabled"], bool):
        settings["bgm_enabled"] = body["bgm_enabled"]
    if "bgm_url" in body and body["bgm_url"] is not None:
        settings["bgm_url"] = str(body["bgm_url"]).strip()
    if "bgm_volume" in body and body["bgm_volume"] is not None:
        try:
            settings["bgm_volume"] = min(1.0, max(0.05, float(body["bgm_volume"])))
        except Exception:
            settings["bgm_volume"] = 0.25
    for sm_key in ["smtp_host", "smtp_email", "admin_recovery_email"]:
        if sm_key in body and body[sm_key] is not None:
            settings[sm_key] = str(body[sm_key]).strip()
    if "smtp_port" in body and body["smtp_port"] is not None:
        try:
            settings["smtp_port"] = int(body["smtp_port"])
        except Exception:
            settings["smtp_port"] = 587
    if "auto_deliver" in body and isinstance(body["auto_deliver"], bool):
        settings["auto_deliver"] = body["auto_deliver"]

    save_settings()
    _record_admin_audit(request, "Store Settings Updated", settings.get("store_name", "store"), "Gateway/Telegram/Turnstile/SMTP settings saved (encrypted at rest)")
    masked = dict(settings)
    for _sk in _SETTINGS_SECRET_KEYS:
        if masked.get(_sk):
            masked[_sk] = "••••••••"
    return {"ok": True, "settings": masked}

@app.post("/api/admin/email/test")
async def admin_test_email(request: Request):
    body = await request.json() if (await request.body()) else {}
    target = str(body.get("to_email") or settings.get("admin_recovery_email") or settings.get("smtp_email") or "").strip()
    if not target:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter Sender Email & Admin Recovery Email first, then Save Settings."})
    store_name = settings.get("store_name", "Rolea Topup")
    sample_code = "570929"
    client_ip = request.client.host if request.client else "127.0.0.1"
    html_body = build_password_reset_email_html(store_name, admin_security.get("username", "admin"), sample_code, client_ip)
    txt_body = f"{store_name} Test Password Reset Code: {sample_code}"
    ok_mail, err = await send_smtp_email(target, f"{store_name} Password Reset Code: {sample_code}", html_body, txt_body)
    if ok_mail:
        return {"ok": True, "message": f"Test Password Reset email sent to {target}! Check your Gmail inbox."}
    return JSONResponse(status_code=400, content={"ok": False, "error": f"SMTP Error: {err}"})



# ==========================================
# PROFIT CALCULATOR & TELEGRAM BROADCAST API
# ==========================================

@app.get("/api/admin/profit-analytics")
async def admin_profit_analytics():
    total_rev = 0.0
    total_cost = 0.0
    today_rev = 0.0
    today_cost = 0.0
    
    now_date = datetime.now().strftime("%Y-%m-%d")
    
    # Track package sales and profit
    pkg_stats = {}
    
    for o in orders:
        # Ignore unconfirmed / failed orders
        status = str(o.get("status", "")).lower()
        if status in ["failed", "cancelled"]:
            continue
        # Only count product sales (not wallet balance topups)
        if o.get("type") == "wallet_topup" or str(o.get("order_id", "")).startswith("WLT"):
            continue
            
        price = float(o.get("amount") or o.get("price") or 0.0)
        # Check if package has custom cost_price, else default to 75% of retail price (25% margin)
        cost = float(o.get("cost_price") or o.get("cost") or round(price * 0.75, 2))
        profit = round(price - cost, 2)
        
        total_rev += price
        total_cost += cost
        
        o_date = str(o.get("created_at") or o.get("date") or "")
        if now_date in o_date:
            today_rev += price
            today_cost += cost
            
        pkg_name = o.get("package") or o.get("tier_title") or f"{o.get('robux_amount', '')} Units".strip()
        if not pkg_name or pkg_name == "Units":
            pkg_name = "General Package"
            
        if pkg_name not in pkg_stats:
            pkg_stats[pkg_name] = {
                "name": pkg_name,
                "sold_count": 0,
                "revenue": 0.0,
                "cost": 0.0,
                "profit": 0.0
            }
        pkg_stats[pkg_name]["sold_count"] += 1
        pkg_stats[pkg_name]["revenue"] = round(pkg_stats[pkg_name]["revenue"] + price, 2)
        pkg_stats[pkg_name]["cost"] = round(pkg_stats[pkg_name]["cost"] + cost, 2)
        pkg_stats[pkg_name]["profit"] = round(pkg_stats[pkg_name]["profit"] + profit, 2)

    net_profit = round(total_rev - total_cost, 2)
    margin_pct = round((net_profit / total_rev * 100), 1) if total_rev > 0 else 25.0
    today_profit = round(today_rev - today_cost, 2)
    
    breakdown = list(pkg_stats.values())
    breakdown.sort(key=lambda x: x["profit"], reverse=True)
    for b in breakdown:
        b["margin_pct"] = round((b["profit"] / b["revenue"] * 100), 1) if b["revenue"] > 0 else 0.0
        
    return {
        "ok": True,
        "total_revenue": round(total_rev, 2),
        "total_cost": round(total_cost, 2),
        "net_profit": net_profit,
        "margin_pct": margin_pct,
        "today_revenue": round(today_rev, 2),
        "today_cost": round(today_cost, 2),
        "today_profit": today_profit,
        "packages": breakdown
    }

@app.post("/api/admin/telegram/broadcast")
async def admin_telegram_broadcast(request: Request):
    body = await request.json() if (await request.body()) else {}
    title = body.get("title", "").strip() or "Special Promo Announcement"
    message = body.get("message", "").strip()
    button_text = body.get("button_text", "").strip() or "🔥 Shop Offers Now"
    button_url = body.get("button_url", "").strip() or "http://localhost:3000"
    
    if not message:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Message content cannot be empty"})
        
    token = get_telegram_bot_token()
    admin_chat = settings.get("telegram_chat_id") or "-5315869838"
    
    if not token:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Telegram Bot Token is not configured"})
        
    # Gather target chat IDs
    targets = set()
    if admin_chat:
        targets.add(str(admin_chat).strip())
        
    for u in users:
        c_id = u.get("telegram_chat_id")
        if c_id:
            targets.add(str(c_id).strip())
            
    # Compose Telegram HTML Broadcast
    tg_text = (
        f"📢 <b>{title}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n\n"
        f"{message}\n\n"
        f"🎮 <b>Rolea Topup</b> — Fast & Reliable"
    )
    
    reply_markup = None
    if button_url:
        reply_markup = {
            "inline_keyboard": [
                [{"text": button_text, "url": button_url}]
            ]
        }
        
    sent_count = 0
    errors = []
    
    for cid in targets:
        try:
            await send_telegram_direct_message(token, cid, tg_text, reply_markup)
            sent_count += 1
        except Exception as e:
            errors.append(str(e))
            
    return {
        "ok": True,
        "sent_count": sent_count,
        "total_targets": len(targets),
        "errors": errors[:3]
    }

@app.post("/api/admin/telegram/test")
async def admin_telegram_test(request: Request):
    if not verify_admin_session(request):
        return JSONResponse(status_code=401, content={"ok": False, "error": "Unauthorized. Admin session required."})
    token = get_telegram_bot_token()
    chat_id = settings.get("telegram_chat_id") or "-5315869838"
    if not token:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Telegram Bot Token is not configured. Please enter bot token in Settings."})
    now_ict = datetime.now(timezone(timedelta(hours=7))).strftime("%m/%d/%Y, %I:%M:%S %p")
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        client = _get_tg_client()
        resp = await client.post(
            url,
            json={
                "chat_id": chat_id,
                "text": f"🔔 <b>[TEST NOTIFICATION]</b>\n✨ <b>Rolea Topup:</b> Telegram Order Alert bot is connected successfully.\n🕒 <b>Time:</b> {now_ict}",
                "parse_mode": "HTML"
            },
            timeout=10.0
        )
        j = resp.json()
        if j and j.get("ok"):
            return {"ok": True, "message": "Test message sent to Telegram!"}
        return JSONResponse(status_code=400, content={"ok": False, "error": j.get("description", "Telegram rejected message")})
    except Exception as err:
        return JSONResponse(status_code=500, content={"ok": False, "error": str(err)})

@app.post("/api/admin/telegram/test-bug")
async def admin_telegram_test_bug():
    ok = await send_bug_alert_telegram(
        title="Manual Test Bug Alert",
        error_msg="Testing website bug alert dispatch to Monitor log Rolea group (-1004361070205).",
        path="/api/admin/telegram/test-bug",
        method="POST",
        severity="WARNING"
    )
    if ok:
        return {"ok": True, "message": "Test bug alert sent to group -1004361070205 successfully!"}
    return JSONResponse(status_code=400, content={"ok": False, "error": "Failed to send bug alert to Telegram"})


# ==========================================
# FEATURE 1: ROBUX INVENTORY & BOT POOL SYSTEM
# ==========================================


def is_blacklisted(player_id: str = "", username: str = "", email: str = "", ip: str = "") -> tuple[bool, str]:
    global blacklist
    b_users = [str(u).lower().strip() for u in blacklist.get("blocked_users", [])]
    b_ips = [str(i).strip() for i in blacklist.get("blocked_ips", [])]
    b_emails = [str(e).lower().strip() for e in blacklist.get("blocked_emails", [])]

    if player_id and str(player_id).lower().strip() in b_users:
        return True, f"Username/Player '{player_id}' is blacklisted."
    if username and str(username).lower().strip() in b_users:
        return True, f"Username '{username}' is blacklisted."
    if email and str(email).lower().strip() in b_emails:
        return True, f"Email '{email}' is blocked from placing orders."
    if ip and str(ip).strip() in b_ips:
        return True, f"IP address ({ip}) has been blacklisted."
    return False, ""

# (get_total_inventory_stock & sync_package_stock_with_inventory defined above)

async def check_and_send_low_stock_alert():
    global inventory, settings
    sync_package_stock_with_inventory()
    if not inventory.get("telegram_alert_enabled", True):
        return
    current_stock = get_total_inventory_stock()
    threshold = int(inventory.get("low_stock_threshold", 500))

    # If stock is refilled back above threshold, reset dispatched flag
    if current_stock > threshold:
        if inventory.get("low_stock_alert_dispatched"):
            inventory["low_stock_alert_dispatched"] = False
            save_inventory()
        return

    # Anti-spam guard: Do NOT send again if already alerted for this low stock event
    if inventory.get("low_stock_alert_dispatched"):
        return

    # Strict cooldown of at least 6 hours (21600 seconds)
    last_alert = float(inventory.get("last_alert_sent_at") or 0)
    now_ts = time.time()
    if (now_ts - last_alert) < 21600:
        return

    inventory["low_stock_alert_dispatched"] = True
    inventory["last_alert_sent_at"] = now_ts
    save_inventory()

    token = get_telegram_bot_token()
    if token:
        store_name = html.escape(str(settings.get("store_name", "Rolea Topup")), quote=False)
        msg = (
            f"🚨 <b>[{store_name} — ការដាស់តឿនស្តុក ROBUX]</b>\n\n"
            f"⚠️ <b>ស្តុក Robux ក្នុង Bot ជិតអស់ហើយ!</b>\n"
            f"• ស្តុកជាក់ស្តែងបច្ចុប្បន្ន៖ <code>{current_stock:,} R$</code>\n"
            f"• កម្រិតកំណត់ដាស់តឿន៖ <code>{threshold:,} R$</code>\n\n"
            f"👉 សូមបញ្ចូល Group Funds ឬដាក់ Cookie បន្ថែមដើម្បីកុំឱ្យដាច់ស្តុកពេលភ្ញៀវកុម្ម៉ង់!\n"
            f"<i>(សារដាស់តឿននេះផ្ញើជូនតែ Admin ឯកជនប៉ុណ្ណោះ មិនផ្ញើចូល Group ឡើយ)</i>"
        )
        markup = {
            "inline_keyboard": [
                [{"text": "📦 ឆែកស្តុកក្នុង Bot ឥឡូវនេះ", "callback_data": "adm:bot"}],
                [{"text": "🔕 បិទការដាស់តឿននេះ (Mute Alert)", "callback_data": "adm:mute_stock_alert"}],
                [{"text": "🏠 ម៉ឺនុយដើម", "callback_data": "adm:home"}]
            ]
        }
        for apc in get_admin_private_chat_ids():
            await send_telegram_direct_message(token, apc, msg, markup)

def deduct_inventory_on_deliver(order: dict):
    global inventory
    if order.get("inventory_deducted"):
        return
    game = (order.get("game") or "roblox").lower()
    if "roblox" not in game and not order.get("robux_amount"):
        return
    amount = int(float(order.get("robux_amount") or 0))
    if amount <= 0:
        return

    order["inventory_deducted"] = True
    current_stock = get_total_inventory_stock()
    new_stock = max(0, current_stock - amount)

    if inventory.get("manual_stock_enabled", True):
        inventory["manual_stock_robux"] = new_stock
    else:
        bots = inventory.get("bots", [])
        if bots:
            active_bots = [b for b in bots if b.get("enabled", True)]
            target_bot = next((b for b in active_bots if int(b.get("group_funds", 0)) >= amount), None)
            if not target_bot and active_bots:
                target_bot = max(active_bots, key=lambda b: int(b.get("group_funds", 0)))
            if target_bot:
                target_bot["group_funds"] = max(0, int(target_bot.get("group_funds", 0)) - amount)
            elif bots:
                bots[0]["group_funds"] = max(0, int(bots[0].get("group_funds", 0)) - amount)

    if "history" not in inventory:
        inventory["history"] = []
    
    player_id = order.get("player_id") or order.get("roblox_username") or order.get("buyer_account") or "Customer"
    history_item = {
        "id": "inv_" + str(int(time.time() * 1000)),
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "type": "deduct",
        "amount": amount,
        "balance": get_total_inventory_stock(),
        "order_id": order.get("order_id", "-"),
        "note": f"Delivered {amount:,} Robux to {player_id}"
    }
    inventory["history"].insert(0, history_item)
    if len(inventory["history"]) > 100:
        inventory["history"] = inventory["history"][:100]

    save_inventory()
    save_orders()
    asyncio.create_task(check_and_send_low_stock_alert())

def _mask_bot_public(b: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(b)
    has_c = bool(out.get("cookie"))
    out["has_cookie"] = has_c
    if has_c:
        out["cookie"] = "••••••••"
    return out

@app.get("/api/admin/inventory")
async def admin_get_inventory():
    global inventory
    bots = inventory.get("bots", [])
    if bots and bots[0].get("cookie"):
        last_s = str(bots[0].get("last_synced") or "")
        should_sync = False
        if not last_s:
            should_sync = True
        else:
            try:
                dt = datetime.strptime(last_s, "%Y-%m-%d %H:%M:%S")
                if (datetime.now() - dt).total_seconds() > 25:
                    should_sync = True
            except Exception:
                should_sync = True
        if should_sync:
            try:
                await sync_primary_bot_balance()
            except Exception:
                pass

    total_stock = get_total_inventory_stock()
    threshold = int(inventory.get("low_stock_threshold", 5000))
    is_low = total_stock <= threshold
    avg_pkg_size = 400
    orders_covered = round(total_stock / avg_pkg_size) if total_stock > 0 else 0

    return {
        "ok": True,
        "total_stock": total_stock,
        "low_stock_threshold": threshold,
        "is_low_stock": is_low,
        "orders_covered": orders_covered,
        "manual_stock_enabled": bool(inventory.get("manual_stock_enabled", True)),
        "manual_stock_robux": int(inventory.get("manual_stock_robux", 0)),
        "telegram_alert_enabled": bool(inventory.get("telegram_alert_enabled", True)),
        "bots": [_mask_bot_public(b) for b in inventory.get("bots", [])],
        "history": inventory.get("history", [])[:50]
    }

@app.post("/api/admin/inventory/settings")
async def admin_inventory_settings(request: Request):
    global inventory
    body = await request.json() if (await request.body()) else {}
    if "manual_stock_enabled" in body:
        inventory["manual_stock_enabled"] = bool(body["manual_stock_enabled"])
    if "manual_stock_robux" in body:
        inventory["manual_stock_robux"] = int(float(body["manual_stock_robux"]))
    if "low_stock_threshold" in body:
        inventory["low_stock_threshold"] = int(float(body["low_stock_threshold"]))
    if "telegram_alert_enabled" in body:
        inventory["telegram_alert_enabled"] = bool(body["telegram_alert_enabled"])
    save_inventory()
    return {"ok": True, "total_stock": get_total_inventory_stock(), "settings": inventory}

@app.post("/api/admin/inventory/adjust")
async def admin_inventory_adjust(request: Request):
    global inventory
    body = await request.json() if (await request.body()) else {}
    adj_type = str(body.get("type", "restock")).lower() # restock (+) or deduct (-)
    amount = int(float(body.get("amount", 0)))
    note = str(body.get("note", "")).strip() or ("Stock Adjustment" if adj_type == "restock" else "Manual Deduction")

    if amount <= 0:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Amount must be greater than 0"})

    current_stock = get_total_inventory_stock()
    if adj_type == "restock":
        new_stock = current_stock + amount
    else:
        new_stock = max(0, current_stock - amount)

    if inventory.get("manual_stock_enabled", True):
        inventory["manual_stock_robux"] = new_stock
    else:
        bots = inventory.get("bots", [])
        if bots:
            if adj_type == "restock":
                bots[0]["group_funds"] = int(bots[0].get("group_funds", 0)) + amount
            else:
                bots[0]["group_funds"] = max(0, int(bots[0].get("group_funds", 0)) - amount)
        else:
            inventory["manual_stock_robux"] = new_stock

    if "history" not in inventory:
        inventory["history"] = []
    
    history_item = {
        "id": "inv_" + str(int(time.time() * 1000)),
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "type": adj_type,
        "amount": amount,
        "balance": get_total_inventory_stock(),
        "order_id": "-",
        "note": note
    }
    inventory["history"].insert(0, history_item)
    if len(inventory["history"]) > 100:
        inventory["history"] = inventory["history"][:100]

    save_inventory()
    return {"ok": True, "total_stock": get_total_inventory_stock(), "history_item": history_item}

@app.post("/api/admin/inventory/bot/add")
async def admin_inventory_add_bot(request: Request):
    global inventory
    body = await request.json() if (await request.body()) else {}
    name = str(body.get("name", "")).strip() or "Payout Bot"
    group_id = str(body.get("group_id", "")).strip()
    cookie = str(body.get("cookie", "")).strip()
    initial_funds = int(float(body.get("group_funds", 0)))
    notes = str(body.get("notes", "")).strip()

    if not group_id and not cookie and initial_funds <= 0:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter a Group ID, Cookie, or initial funds balance"})

    bot_id = "bot_" + str(int(time.time() * 1000))
    group_name = f"Group #{group_id}" if group_id else "Roblox Payout Group"

    # Attempt public Roblox group info lookup if group_id provided
    if group_id:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(f"https://groups.roblox.com/v1/groups/{group_id}")
                if r.status_code == 200:
                    g_json = r.json()
                    group_name = g_json.get("name", group_name)
        except Exception:
            pass

    # If cookie is provided, test cookie and group currency
    funds_found = initial_funds
    status_bot = "active"
    if cookie and group_id:
        try:
            clean_c = cookie if cookie.startswith(".ROBLOSECURITY=") else f".ROBLOSECURITY={cookie}"
            async with httpx.AsyncClient(timeout=6.0) as client:
                r_c = await client.get(
                    f"https://economy.roblox.com/v1/groups/{group_id}/currency",
                    headers={"Cookie": clean_c}
                )
                if r_c.status_code == 200:
                    funds_found = int(r_c.json().get("robux", funds_found))
                    status_bot = "active"
                elif r_c.status_code == 401:
                    status_bot = "error"
        except Exception:
            pass

    new_bot = {
        "id": bot_id,
        "name": name,
        "group_id": group_id,
        "group_name": group_name,
        "cookie": _encrypt_secret(cookie),
        "group_funds": funds_found,
        "status": status_bot,
        "last_synced": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "notes": notes
    }

    if "bots" not in inventory:
        inventory["bots"] = []
    inventory["bots"].append(new_bot)
    save_inventory()
    _record_admin_audit(request, "Payout Bot Added", name, f"Group #{group_id or '-'} ({funds_found} R$)")

    return {"ok": True, "bot": _mask_bot_public(new_bot), "total_stock": get_total_inventory_stock()}

@app.post("/api/admin/inventory/bot/sync")
async def admin_inventory_sync_bot(request: Request):
    global inventory
    body = await request.json() if (await request.body()) else {}
    bot_id = body.get("bot_id")
    bots = inventory.get("bots", [])

    synced_count = 0
    errors = []

    for b in bots:
        if bot_id and b.get("id") != bot_id:
            continue
        g_id = b.get("group_id")
        cookie = _get_bot_cookie(b)
        b["last_synced"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        
        if cookie and g_id:
            try:
                clean_c = cookie if cookie.startswith(".ROBLOSECURITY=") else f".ROBLOSECURITY={cookie}"
                async with httpx.AsyncClient(timeout=6.0) as client:
                    r_c = await client.get(
                        f"https://economy.roblox.com/v1/groups/{g_id}/currency",
                        headers={"Cookie": clean_c}
                    )
                    if r_c.status_code == 200:
                        b["group_funds"] = int(r_c.json().get("robux", b.get("group_funds", 0)))
                        b["status"] = "active"
                        synced_count += 1
                    else:
                        b["status"] = "error"
                        errors.append(f"Bot {b.get('name')}: HTTP {r_c.status_code}")
            except Exception as e:
                b["status"] = "warning"
                errors.append(f"Bot {b.get('name')}: {e}")
        else:
            b["status"] = "active"
            synced_count += 1

    save_inventory()
    return {
        "ok": True,
        "synced_count": synced_count,
        "errors": errors,
        "total_stock": get_total_inventory_stock(),
        "bots": [_mask_bot_public(b) for b in bots]
    }

@app.post("/api/admin/inventory/bot/delete")
async def admin_inventory_delete_bot(request: Request):
    global inventory
    body = await request.json() if (await request.body()) else {}
    bot_id = body.get("bot_id")
    if not bot_id:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Bot ID is required"})

    inventory["bots"] = [b for b in inventory.get("bots", []) if b.get("id") != bot_id]
    save_inventory()
    return {"ok": True, "total_stock": get_total_inventory_stock()}



@app.post("/api/admin/inventory/cookie/save")
async def admin_inventory_cookie_save(request: Request):
    global inventory
    body = await request.json() if (await request.body()) else {}
    cookie = str(body.get("cookie", "")).strip()
    group_id = str(body.get("group_id", "")).strip()
    name = str(body.get("name", "")).strip() or "Payout Bot"

    if not cookie:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter your Roblox .ROBLOSECURITY cookie"})

    # Clean cookie prefix
    clean_c = cookie
    if clean_c.startswith(".ROBLOSECURITY="):
        clean_c = clean_c[len(".ROBLOSECURITY="):].strip()
    header_cookie = f".ROBLOSECURITY={clean_c}"

    # Verify cookie with Roblox
    try:
        async with httpx.AsyncClient(timeout=9.0) as client:
            r_auth = await client.get(
                "https://users.roblox.com/v1/users/authenticated",
                headers={"Cookie": header_cookie, "User-Agent": "Mozilla/5.0"}
            )
            if r_auth.status_code != 200:
                return JSONResponse(status_code=400, content={
                    "ok": False,
                    "error": f"Roblox Cookie verification failed (HTTP {r_auth.status_code}). Cookie is invalid or expired."
                })
            user_data = r_auth.json()
            roblox_user_id = user_data.get("id")
            roblox_username = user_data.get("name")
            display_name = user_data.get("displayName")
    except Exception as e:
        return JSONResponse(status_code=500, content={"ok": False, "error": f"Failed to reach Roblox API: {e}"})

    # Fetch Avatar
    avatar_url = "/media/rolea-logo.webp"
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r_thumb = await client.get(
                f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={roblox_user_id}&size=150x150&format=Png&isCircular=true"
            )
            if r_thumb.status_code == 200:
                t_arr = r_thumb.json().get("data", [])
                if t_arr and t_arr[0].get("imageUrl"):
                    avatar_url = t_arr[0]["imageUrl"]
    except Exception:
        pass

    # Fetch Real Funds (Group or Personal)
    funds = 0
    group_name = ""
    if group_id:
        group_name = f"Group #{group_id}"
        try:
            async with httpx.AsyncClient(timeout=7.0) as client:
                rg = await client.get(f"https://groups.roblox.com/v1/groups/{group_id}")
                if rg.status_code == 200:
                    group_name = rg.json().get("name", group_name)
                rc = await client.get(
                    f"https://economy.roblox.com/v1/groups/{group_id}/currency",
                    headers={"Cookie": header_cookie, "User-Agent": "Mozilla/5.0"}
                )
                if rc.status_code == 200:
                    funds = int(rc.json().get("robux", 0))
        except Exception:
            pass
    else:
        try:
            async with httpx.AsyncClient(timeout=7.0) as client:
                rc = await client.get(
                    f"https://economy.roblox.com/v1/users/{roblox_user_id}/currency",
                    headers={"Cookie": header_cookie, "User-Agent": "Mozilla/5.0"}
                )
                if rc.status_code == 200:
                    funds = int(rc.json().get("robux", 0))
        except Exception:
            pass

    bot_item = {
        "id": "bot_" + str(int(time.time() * 1000)),
        "name": name,
        "enabled": True,
        "roblox_user_id": roblox_user_id,
        "roblox_username": roblox_username,
        "display_name": display_name,
        "avatar_url": avatar_url,
        "group_id": group_id,
        "group_name": group_name,
        "cookie": _encrypt_secret(clean_c),
        "group_funds": funds,
        "status": "active",
        "last_synced": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

    bots = inventory.get("bots", [])
    existing_idx = next((i for i, b in enumerate(bots) if b.get("roblox_user_id") == roblox_user_id), None)
    if existing_idx is not None:
        bot_item["id"] = bots[existing_idx].get("id") or bot_item["id"]
        bot_item["name"] = name if name != "Payout Bot" else (bots[existing_idx].get("name") or name)
        bot_item["enabled"] = bots[existing_idx].get("enabled", True)
        bots[existing_idx] = bot_item
    else:
        if name == "Payout Bot":
            bot_item["name"] = f"Bot {chr(65 + len(bots))}"
        bots.append(bot_item)

    inventory["bots"] = bots
    inventory["manual_stock_enabled"] = False
    save_inventory()
    sync_package_stock_with_inventory()
    _record_admin_audit(request, "Roblox Bot Cookie Connected", roblox_username or name, f"Funds: {funds} R$ (cookie encrypted at rest)")

    return {"ok": True, "bot": _mask_bot_public(bot_item), "total_stock": get_total_inventory_stock()}

async def sync_single_bot(b: Dict[str, Any]) -> Dict[str, Any]:
    cookie = _get_bot_cookie(b)
    group_id = str(b.get("group_id") or "").strip()
    cached_uid = b.get("roblox_user_id")
    if not cookie:
        b["status"] = "error"
        return {"ok": False, "error": "Empty bot cookie", "bot": b}

    header_cookie = f".ROBLOSECURITY={cookie}" if not cookie.startswith(".ROBLOSECURITY=") else cookie
    req_headers = {
        "Cookie": header_cookie,
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json"
    }

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            synced_funds = None

            # 1. Fast-Path: Query currency directly if we already know target ID
            if not group_id and cached_uid:
                try:
                    rc = await client.get(
                        f"https://economy.roblox.com/v1/users/{cached_uid}/currency",
                        headers=req_headers
                    )
                    if rc.status_code == 200:
                        synced_funds = int(rc.json().get("robux", 0))
                except Exception:
                    pass
            elif group_id:
                try:
                    rc = await client.get(
                        f"https://economy.roblox.com/v1/groups/{group_id}/currency",
                        headers=req_headers
                    )
                    if rc.status_code == 200:
                        synced_funds = int(rc.json().get("robux", 0))
                except Exception:
                    pass

            # 2. Fallback: Authenticate first
            if synced_funds is None:
                r_auth = await client.get(
                    "https://users.roblox.com/v1/users/authenticated",
                    headers=req_headers
                )
                if r_auth.status_code != 200:
                    b["status"] = "error"
                    bname = b.get("name") or "Roblox Bot"
                    buname = b.get("roblox_username") or "Unknown"
                    asyncio.create_task(send_bug_alert_telegram(
                        title=f"Roblox Bot Cookie Expired ({bname})",
                        error_msg=f"Bot @{buname} ({bname}) cookie returned HTTP {r_auth.status_code} from Roblox. Payouts and balance sync will fail until updated.",
                        path="/sync-bots",
                        severity="ERROR"
                    ))
                    return {"ok": False, "error": "Cookie expired or invalid on Roblox", "bot": b}

                user_data = r_auth.json()
                b["roblox_username"] = user_data.get("name", b.get("roblox_username"))
                b["roblox_user_id"] = user_data.get("id", b.get("roblox_user_id"))
                b["status"] = "active"

                if group_id:
                    rc = await client.get(
                        f"https://economy.roblox.com/v1/groups/{group_id}/currency",
                        headers=req_headers
                    )
                    if rc.status_code == 200:
                        synced_funds = int(rc.json().get("robux", 0))
                else:
                    rc = await client.get(
                        f"https://economy.roblox.com/v1/users/{b.get('roblox_user_id')}/currency",
                        headers=req_headers
                    )
                    if rc.status_code == 200:
                        synced_funds = int(rc.json().get("robux", 0))

            if synced_funds is not None:
                b["group_funds"] = synced_funds
                b["status"] = "active"
                b["last_synced"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                return {"ok": True, "bot": b, "funds": synced_funds}
            else:
                return {"ok": False, "error": "Could not read Robux balance from Roblox API", "bot": b}
    except Exception as e:
        return {"ok": False, "error": f"Sync failed: {e}", "bot": b}

async def sync_all_bots_balance() -> Dict[str, Any]:
    global inventory
    bots = inventory.get("bots", [])
    if not bots:
        return {"ok": False, "status_code": 400, "error": "No bot cookies configured to sync"}

    tasks = [sync_single_bot(b) for b in bots if isinstance(b, dict)]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    save_inventory()
    sync_package_stock_with_inventory()
    asyncio.create_task(check_and_send_low_stock_alert())
    total_stock = get_total_inventory_stock()
    any_ok = any(isinstance(r, dict) and r.get("ok") for r in results)
    return {
        "ok": any_ok,
        "total_stock": total_stock,
        "bots": bots,
        "results": [r if isinstance(r, dict) else {"ok": False, "error": str(r)} for r in results]
    }

async def sync_primary_bot_balance() -> Dict[str, Any]:
    res = await sync_all_bots_balance()
    bots = inventory.get("bots", [])
    primary = bots[0] if bots else {}
    return {
        "ok": res.get("ok", False),
        "bot": primary,
        "total_stock": res.get("total_stock", 0),
        "error": res.get("error")
    }

async def robux_balance_auto_sync_loop():
    await asyncio.sleep(2)
    while True:
        try:
            bots = inventory.get("bots", [])
            if bots and any(b.get("cookie") for b in bots):
                await sync_all_bots_balance()
        except Exception as e:
            print(f"[Robux AutoSync] Error: {e}")
        await asyncio.sleep(20)

@app.post("/api/admin/inventory/cookie/sync")
async def admin_inventory_cookie_sync():
    res = await sync_all_bots_balance()
    return {"ok": True, "bots": [_mask_bot_public(b) for b in inventory.get("bots", [])], "total_stock": res.get("total_stock", 0)}

@app.post("/api/admin/inventory/bot/toggle")
async def admin_inventory_bot_toggle(request: Request):
    global inventory
    body = await request.json() if (await request.body()) else {}
    bot_id = str(body.get("bot_id", "")).strip()
    if not bot_id:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Bot ID is required"})

    bots = inventory.get("bots", [])
    target = next((b for b in bots if str(b.get("id")) == bot_id), None)
    if not target:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Bot not found"})

    target["enabled"] = not target.get("enabled", True)
    save_inventory()
    sync_package_stock_with_inventory()
    return {"ok": True, "bot": _mask_bot_public(target), "total_stock": get_total_inventory_stock()}

@app.post("/api/admin/inventory/cookie/delete")
async def admin_inventory_cookie_delete(request: Request):
    global inventory
    body = await request.json() if (await request.body()) else {}
    bot_id = body.get("bot_id")
    if bot_id:
        inventory["bots"] = [b for b in inventory.get("bots", []) if str(b.get("id")) != str(bot_id)]
    else:
        inventory["bots"] = []
    inventory["manual_stock_enabled"] = False
    inventory["manual_stock_robux"] = 0
    save_inventory()
    sync_package_stock_with_inventory()
    return {"ok": True, "total_stock": get_total_inventory_stock(), "bots": [_mask_bot_public(b) for b in inventory.get("bots", [])]}
    return {"ok": True, "total_stock": 0}


# ==========================================
# FRAUD PREVENTION & BLACKLIST APIS
# ==========================================
@app.get("/api/admin/blacklist")
async def admin_get_blacklist():
    global blacklist
    total_blocked = len(blacklist.get("blocked_users", [])) + len(blacklist.get("blocked_ips", [])) + len(blacklist.get("blocked_emails", []))
    return {
        "ok": True,
        "blacklist": blacklist,
        "total_blocked": total_blocked,
        "blocked_users": blacklist.get("blocked_users", []),
        "blocked_ips": blacklist.get("blocked_ips", []),
        "blocked_emails": blacklist.get("blocked_emails", []),
        "rules": blacklist.get("rules", {}),
        "logs": blacklist.get("logs", [])[:50]
    }

@app.post("/api/admin/blacklist/add")
async def admin_add_blacklist(request: Request):
    global blacklist
    body = await request.json() if (await request.body()) else {}
    target = str(body.get("target", "")).strip()
    btype = str(body.get("type", "username")).lower().strip() # username, ip, email
    reason = str(body.get("reason", "")).strip() or "Suspected fraudulent activity"

    if not target:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Target to block is required"})

    key = "blocked_users" if btype == "username" else ("blocked_ips" if btype == "ip" else "blocked_emails")
    if key not in blacklist:
        blacklist[key] = []

    clean_target = target.lower() if btype in ["username", "email"] else target
    if clean_target not in blacklist[key]:
        blacklist[key].append(clean_target)

    log_item = {
        "id": "blk_" + str(int(time.time() * 1000)),
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "target": target,
        "type": btype,
        "reason": reason,
        "blocked_by": "Admin"
    }
    if "logs" not in blacklist:
        blacklist["logs"] = []
    blacklist["logs"].insert(0, log_item)
    if len(blacklist["logs"]) > 100:
        blacklist["logs"] = blacklist["logs"][:100]

    save_blacklist()
    _record_admin_audit(request, "Blacklist Added", f"{btype}:{clean_target}", reason)
    return {"ok": True, "message": f"{target} added to {btype} blacklist", "blacklist": blacklist}

@app.post("/api/admin/blacklist/remove")
async def admin_remove_blacklist(request: Request):
    global blacklist
    body = await request.json() if (await request.body()) else {}
    target = str(body.get("target", "")).strip()
    btype = str(body.get("type", "username")).lower().strip()

    if not target:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Target is required"})

    key = "blocked_users" if btype == "username" else ("blocked_ips" if btype == "ip" else "blocked_emails")
    clean_target = target.lower() if btype in ["username", "email"] else target

    if key in blacklist and clean_target in blacklist[key]:
        blacklist[key].remove(clean_target)

    save_blacklist()
    _record_admin_audit(request, "Blacklist Removed", f"{btype}:{clean_target}", "Target unblocked by admin")
    return {"ok": True, "message": f"{target} removed from blacklist", "blacklist": blacklist}

@app.post("/api/admin/blacklist/rules")
async def admin_update_blacklist_rules(request: Request):
    global blacklist
    body = await request.json() if (await request.body()) else {}
    if "rules" not in blacklist:
        blacklist["rules"] = {}
    for k in ["block_duplicate_unpaid_orders", "auto_flag_suspicious"]:
        if k in body:
            blacklist["rules"][k] = bool(body[k])
    if "max_unpaid_orders_per_ip" in body:
        blacklist["rules"]["max_unpaid_orders_per_ip"] = int(body["max_unpaid_orders_per_ip"])

    save_blacklist()
    return {"ok": True, "rules": blacklist["rules"]}

@app.get("/api/admin/waf")
async def admin_get_waf_status():
    _sync_waf_bans_from_blacklist()
    now_ts = time.time()
    persisted = blacklist.setdefault("waf_bans", {})
    active_bans = []
    dirty = False
    for ip_k, until_ts in list(_scanner_bans.items()):
        if until_ts <= now_ts:
            _scanner_bans.pop(ip_k, None)
            if ip_k in persisted:
                persisted.pop(ip_k, None)
                dirty = True
            continue
        meta = persisted.get(ip_k) or {}
        active_bans.append({
            "ip": ip_k,
            "remaining_sec": max(1, int(until_ts - now_ts)),
            "banned_until": datetime.fromtimestamp(until_ts, tz=timezone.utc).isoformat(),
            "reason": meta.get("reason") or "Automated hacker/WAF scanner detection",
            "strikes": int(meta.get("strikes", 3)),
            "last_seen": meta.get("last_seen", "")
        })
    if dirty:
        save_blacklist()
    active_bans.sort(key=lambda x: x["remaining_sec"], reverse=True)
    waf_logs = [l for l in blacklist.get("logs", []) if l.get("game") == "waf"][:30]
    return {
        "ok": True,
        "active_bans": active_bans,
        "active_ban_count": len(active_bans),
        "tracked_strike_ips": len(_scanner_strikes),
        "recent_waf_logs": waf_logs
    }

@app.post("/api/admin/waf/unban")
async def admin_waf_unban(request: Request):
    body = await request.json() if (await request.body()) else {}
    ip = str(body.get("ip") or "").strip()
    if not ip:
        return JSONResponse(status_code=400, content={"ok": False, "error": "IP address is required"})
    _scanner_bans.pop(ip, None)
    _scanner_strikes.pop(ip, None)
    if isinstance(blacklist.get("waf_bans"), dict):
        blacklist["waf_bans"].pop(ip, None)
        save_blacklist()
    _record_admin_audit(request, "WAF IP Unbanned", ip, "Temporary WAF ban lifted by admin")
    return {"ok": True, "message": f"IP {ip} unbanned from WAF"}

@app.post("/api/admin/waf/ban-permanent")
async def admin_waf_permanent_ban(request: Request):
    body = await request.json() if (await request.body()) else {}
    ip = str(body.get("ip") or "").strip()
    reason = str(body.get("reason") or "Escalated from WAF attack logs").strip()[:140]
    if not ip:
        return JSONResponse(status_code=400, content={"ok": False, "error": "IP address is required"})
    _scanner_bans.pop(ip, None)
    _scanner_strikes.pop(ip, None)
    if isinstance(blacklist.get("waf_bans"), dict):
        blacklist["waf_bans"].pop(ip, None)
    b_ips = blacklist.setdefault("blocked_ips", [])
    if ip not in b_ips:
        b_ips.append(ip)
    blacklist.setdefault("logs", []).insert(0, {
        "id": "blk_" + str(int(time.time() * 1000)),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "target": ip,
        "type": "ip",
        "reason": reason,
        "blocked_by": "Admin (WAF Escalation)"
    })
    save_blacklist()
    _record_admin_audit(request, "WAF IP Permanently Blocked", ip, reason)
    return {"ok": True, "message": f"IP {ip} permanently blacklisted"}

# ==========================================
# TOGGLE PACKAGE STOCK API (IN STOCK / OUT OF STOCK)
# ==========================================
@app.post("/api/admin/packages/toggle-stock")
async def admin_toggle_package_stock(request: Request):
    global packages
    body = await request.json() if (await request.body()) else {}
    pid = body.get("id")
    pkg = next((p for p in packages if p.get("id") == pid), None)
    if not pkg:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Package not found"})

    current_stock = bool(pkg.get("in_stock", True))
    pkg["in_stock"] = not current_stock
    save_packages()
    return {"ok": True, "package": pkg, "in_stock": pkg["in_stock"]}

# ==========================================
# EXPORT ORDERS CSV (EXCEL COMPATIBLE WITH UTF-8 BOM)
# ==========================================
@app.get("/api/admin/orders/export-csv")
async def admin_export_orders_csv(date_filter: Optional[str] = "all"):
    global orders
    items = [
        o for o in orders
        if o.get("type") != "wallet_topup" and not str(o.get("order_id", "")).startswith("WLT")
    ]

    now_date = datetime.now().strftime("%Y-%m-%d")
    now_month = datetime.now().strftime("%Y-%m")

    if date_filter == "today":
        items = [o for o in items if now_date in str(o.get("created_at") or o.get("date") or "")]
    elif date_filter == "month":
        items = [o for o in items if now_month in str(o.get("created_at") or o.get("date") or "")]

    import io, csv
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Order ID", "Date & Time", "Customer / Player", "Game", "Package",
        "Units / Robux", "Amount ($ USD)", "Payment Method", "Status", "Delivery Step"
    ])

    for o in items:
        writer.writerow([
            _sanitize_csv_cell(o.get("order_id", "")),
            _sanitize_csv_cell(o.get("created_at") or o.get("date") or ""),
            _sanitize_csv_cell(o.get("player_id") or o.get("roblox_username") or o.get("buyer_account") or ""),
            _sanitize_csv_cell(o.get("product_name") or o.get("game") or "Roblox"),
            _sanitize_csv_cell(o.get("package") or ""),
            o.get("robux_amount") or 0,
            f"{float(o.get('amount') or 0):.2f}",
            _sanitize_csv_cell(o.get("payment_method") or "KHQR"),
            _sanitize_csv_cell(o.get("status") or "pending"),
            _sanitize_csv_cell(o.get("step") or "")
        ])

    csv_data = "﻿" + output.getvalue()
    filename = f"Rolea_Topup_Orders_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        content=csv_data.encode("utf-8"),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

@app.post("/api/admin/upload-banner")
async def admin_upload_banner(request: Request):
    body = await request.json() if (await request.body()) else {}
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON payload"})
    btype = body.get("type")
    game_id = body.get("game_id")
    image_base64 = body.get("image_base64")
    image_url = body.get("image_url")
    target_game = game_id or (btype if btype and btype != "home" else None)

    # Home banner
    if not target_game or btype == "home":
        if image_url:
            clean_url = str(image_url).strip()
            if not _is_safe_url(clean_url):
                return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid banner URL"})
            settings["home_banner"] = clean_url
            save_settings()
            return {"ok": True, "banner_url": settings["home_banner"], "type": "home"}
        if image_base64:
            try:
                m = re.match(r"^data:image/([a-zA-Z0-9+]+);base64,(.+)$", str(image_base64).strip())
                data = m.group(2) if m else str(image_base64).strip()
                buf = base64.b64decode(data, validate=True)
                ext = _validate_image_magic(buf)
                if not ext:
                    return JSONResponse(status_code=400, content={"ok": False, "error": "Unsupported or invalid image format (PNG, JPG, WEBP, GIF only)"})
                filename = f"banner_home_{int(time.time() * 1000)}.{ext}"
                with open(MEDIA_DIR / filename, "wb") as f:
                    f.write(buf)
                saved_url = f"/media/{filename}"
                settings["home_banner"] = saved_url
                save_settings()
                return {"ok": True, "banner_url": saved_url, "type": "home"}
            except Exception:
                return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid banner image payload"})
        return JSONResponse(status_code=400, content={"ok": False, "error": "No image data or URL provided"})

    # Game banner
    if target_game not in games:
        return JSONResponse(status_code=404, content={"ok": False, "error": f"Game {target_game} not found"})

    if image_url:
        clean_url = str(image_url).strip()
        if not _is_safe_url(clean_url):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid banner URL"})
        games[target_game]["banner"] = clean_url
        save_games()
        if target_game == "roblox":
            settings["roblox_banner"] = games[target_game]["banner"]
            save_settings()
        return {"ok": True, "banner_url": games[target_game]["banner"], "game_id": target_game}

    if image_base64:
        try:
            m = re.match(r"^data:image/([a-zA-Z0-9+]+);base64,(.+)$", str(image_base64).strip())
            data = m.group(2) if m else str(image_base64).strip()
            buf = base64.b64decode(data, validate=True)
            ext = _validate_image_magic(buf)
            if not ext:
                return JSONResponse(status_code=400, content={"ok": False, "error": "Unsupported or invalid image format (PNG, JPG, WEBP, GIF only)"})
            safe_gid = re.sub(r"[^a-zA-Z0-9_-]", "", str(target_game))[:32] or "game"
            filename = f"banner_{safe_gid}_{int(time.time() * 1000)}.{ext}"
            with open(MEDIA_DIR / filename, "wb") as f:
                f.write(buf)
            saved_url = f"/media/{filename}"
            games[target_game]["banner"] = saved_url
            save_games()
            if target_game == "roblox":
                settings["roblox_banner"] = saved_url
                save_settings()
            return {"ok": True, "banner_url": saved_url, "game_id": target_game}
        except Exception:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid banner image payload"})

    return JSONResponse(status_code=400, content={"ok": False, "error": "No image data or URL provided"})

def generate_unique_promo_code(prefix: str = "ROLEA") -> str:
    """Generate a clean, unambiguous uppercase promo code."""
    clean_p = re.sub(r"[^A-Z0-9]", "", str(prefix or "ROLEA").upper())[:8] or "ROLEA"
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    existing = set(c.get("code", "").upper() for c in coupons)
    for _ in range(100):
        suffix = "".join(secrets.choice(alphabet) for _ in range(4))
        cand = f"{clean_p}-{suffix}"
        if cand not in existing:
            return cand
    return f"{clean_p}-{secrets.token_hex(3).upper()}"


# Promos Admin
@app.get("/api/admin/promos")
async def admin_get_promos():
    return {"ok": True, "promos": coupons}

@app.post("/api/admin/promos/generate")
async def admin_auto_generate_promo(request: Request):
    """Automatically generate and register a new promo code."""
    body = await request.json() if (await request.body()) else {}
    prefix = (body.get("prefix") or "ROLEA").strip().upper()
    ptype = "fixed" if body.get("type") == "fixed" else "percentage"
    try:
        val = float(body.get("value", 10.0))
    except Exception:
        val = 10.0
    if val <= 0:
        val = 10.0 if ptype == "percentage" else 1.0

    min_spend = float(body.get("min_spend", 0) or 0)
    max_uses = int(body.get("max_uses", 50) or 50)

    code = generate_unique_promo_code(prefix)
    desc = (body.get("description") or f"{val}{'$' if ptype == 'fixed' else '%'} Auto Discount").strip()

    new_promo = {
        "id": "cpn_" + secrets.token_hex(4),
        "code": code,
        "type": ptype,
        "value": val,
        "min_spend": min_spend,
        "max_uses": max_uses,
        "used_count": 0,
        "enabled": True,
        "description": desc
    }
    coupons.insert(0, new_promo)
    save_coupons()
    return {"ok": True, "promo": new_promo}

@app.post("/api/admin/promos/add")
async def admin_add_promo(request: Request):
    body = await request.json() if (await request.body()) else {}
    code = body.get("code")
    if not code or not isinstance(code, str):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Promo code is required"})

    clean_code = code.strip().upper()
    if any(c.get("code", "").upper() == clean_code for c in coupons):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Promo code already exists"})

    try:
        val = float(body.get("value", 0))
    except Exception:
        val = 0.0

    if val <= 0:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Discount value must be greater than 0"})

    ptype = "fixed" if body.get("type") == "fixed" else "percentage"
    new_promo = {
        "id": "cpn_" + secrets.token_hex(4),
        "code": clean_code,
        "type": ptype,
        "value": val,
        "min_spend": float(body.get("min_spend", 0) or 0),
        "max_uses": int(body.get("max_uses", 0) or 0),
        "used_count": 0,
        "enabled": True,
        "description": (body.get("description") or f"{val}{'$' if ptype == 'fixed' else '%'} Discount").strip()
    }
    coupons.insert(0, new_promo)
    save_coupons()
    return {"ok": True, "promo": new_promo}

@app.post("/api/admin/promos/toggle")
async def admin_toggle_promo(request: Request):
    body = await request.json() if (await request.body()) else {}
    pid = body.get("id")
    cp = next((c for c in coupons if c.get("id") == pid or c.get("code") == pid), None)
    if not cp:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Promo code not found"})
    cp["enabled"] = not cp.get("enabled", True)
    save_coupons()
    return {"ok": True, "promo": cp}

@app.post("/api/admin/promos/delete")
async def admin_delete_promo(request: Request):
    body = await request.json() if (await request.body()) else {}
    pid = body.get("id")
    idx = next((i for i, c in enumerate(coupons) if c.get("id") == pid or c.get("code") == pid), -1)
    if idx == -1:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Promo code not found"})
    deleted = coupons.pop(idx)
    save_coupons()
    return {"ok": True, "message": f"Promo code {deleted.get('code')} deleted"}


# ==========================================
# FLASH SALE ADMIN & PUBLIC ENDPOINTS
# ==========================================

@app.get("/api/flash-sale")
async def get_public_flash_sale_endpoint():
    active = is_flash_sale_active()
    return {
        "ok": True,
        "active": active,
        "title": flash_sale.get("title") if active else "",
        "subtitle": flash_sale.get("subtitle") if active else "",
        "end_time": flash_sale.get("end_time") if active else "",
        "remaining_seconds": get_flash_sale_remaining_seconds() if active else 0,
        "deals_count": len(flash_sale.get("deals", {})) if active else 0
    }

@app.get("/api/admin/flash-sale")
async def admin_get_flash_sale():
    return {
        "ok": True,
        "flash_sale": flash_sale,
        "is_active": is_flash_sale_active(),
        "remaining_seconds": get_flash_sale_remaining_seconds()
    }

@app.post("/api/admin/flash-sale/save")
async def admin_save_flash_sale_endpoint(request: Request):
    body = await request.json() if (await request.body()) else {}
    flash_sale["enabled"] = bool(body.get("enabled", False))
    if "title" in body:
        flash_sale["title"] = str(body.get("title") or "FLASH SALE").strip()
    if "subtitle" in body:
        flash_sale["subtitle"] = str(body.get("subtitle") or "").strip()
    if "end_time" in body:
        flash_sale["end_time"] = str(body.get("end_time") or "").strip()
    if "deals" in body and isinstance(body.get("deals"), dict):
        flash_sale["deals"] = body["deals"]
    save_flash_sale()
    return {
        "ok": True,
        "flash_sale": flash_sale,
        "is_active": is_flash_sale_active(),
        "remaining_seconds": get_flash_sale_remaining_seconds()
    }

@app.post("/api/admin/flash-sale/toggle")
async def admin_toggle_flash_sale_endpoint():
    flash_sale["enabled"] = not flash_sale.get("enabled", False)
    if flash_sale["enabled"]:
        rem = get_flash_sale_remaining_seconds()
        if rem <= 0:
            next_24h = datetime.now(timezone(timedelta(hours=7))) + timedelta(hours=24)
            flash_sale["end_time"] = next_24h.isoformat()
    save_flash_sale()
    return {
        "ok": True,
        "enabled": flash_sale["enabled"],
        "is_active": is_flash_sale_active(),
        "remaining_seconds": get_flash_sale_remaining_seconds()
    }

# Reviews Admin
@app.get("/api/admin/reviews")
async def admin_get_reviews():
    return {"ok": True, "reviews": reviews}

@app.post("/api/admin/reviews/toggle")
async def admin_toggle_review(request: Request):
    body = await request.json() if (await request.body()) else {}
    rid = body.get("id")
    r = next((item for item in reviews if item.get("id") == rid), None)
    if not r:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Review not found"})
    r["approved"] = not r.get("approved", True)
    save_reviews()
    return {"ok": True, "review": r}

@app.post("/api/admin/reviews/delete")
async def admin_delete_review(request: Request):
    body = await request.json() if (await request.body()) else {}
    rid = body.get("id")
    idx = next((i for i, item in enumerate(reviews) if item.get("id") == rid), -1)
    if idx == -1:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Review not found"})
    reviews.pop(idx)
    save_reviews()
    return {"ok": True, "message": "Review deleted"}

@app.post("/api/admin/reviews/add")
async def admin_add_review(request: Request):
    body = await request.json() if (await request.body()) else {}
    comment = body.get("comment", "")
    if not comment or not isinstance(comment, str):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Comment required"})

    game_key = body.get("game", "roblox")
    g = games.get(game_key, {})
    try:
        rating = max(1, min(5, int(body.get("rating", 5))))
    except Exception:
        rating = 5

    new_rev = {
        "id": "rev_" + secrets.token_hex(4),
        "order_id": "ADMIN_" + secrets.token_hex(4).upper(),
        "game": game_key,
        "game_name": g.get("name") or "Rolea Topup",
        "username": (body.get("username") or "Verified Buyer").strip(),
        "rating": rating,
        "comment": comment.strip(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "approved": True
    }
    reviews.insert(0, new_rev)
    save_reviews()
    return {"ok": True, "review": new_rev}

# Users & Wallets Admin
@app.get("/api/admin/users")
async def admin_get_users():
    safe_users = [
        {
            "id": u.get("id"),
            "username": u.get("username"),
            "email": u.get("email"),
            "balance": u.get("balance", 0.0),
            "wallet_frozen": bool(u.get("wallet_frozen", False)),
            "wallet_freeze_reason": u.get("wallet_freeze_reason", ""),
            "created_at": u.get("created_at"),
            "total_orders": len([o for o in orders if o.get("user_id") == u.get("id")])
        }
        for u in users
    ]
    return {"ok": True, "users": safe_users}

@app.post("/api/admin/users/edit")
async def admin_edit_user(request: Request):
    body = await request.json() if (await request.body()) else {}
    user_id = body.get("user_id")
    user = next((u for u in users if u.get("id") == user_id or u.get("username") == user_id), None)
    if not user:
        return JSONResponse(status_code=404, content={"ok": False, "error": "User not found"})

    username = body.get("username")
    if username and isinstance(username, str) and len(username.strip()) >= 3:
        clean_uname = username.strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", clean_uname):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Username must be 3-32 characters (letters, numbers, _, ., - only)"})
        conflict = next((u for u in users if u.get("id") != user.get("id") and u.get("username", "").lower() == clean_uname.lower()), None)
        if conflict:
            return JSONResponse(status_code=400, content={"ok": False, "error": "Username already taken by another account"})
        user["username"] = clean_uname

    if "email" in body:
        clean_em = str(body.get("email") or "").strip().lower()
        if clean_em and not _is_valid_email(clean_em):
            return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid email address"})
        user["email"] = clean_em

    password = body.get("password")
    if password and isinstance(password, str) and len(password.strip()) >= 6:
        user["password_hash"] = hash_password(password.strip())
        user.pop("password_plain", None)
        for tok in [t for t, s in sessions.items() if s.get("userId") == user.get("id")]:
            sessions.pop(tok, None)
        save_sessions()

    save_users()
    return {
        "ok": True,
        "message": f"Account {user['username']} updated successfully",
        "user": {
            "id": user.get("id"),
            "username": user.get("username"),
            "email": user.get("email"),
            "balance": user.get("balance")
        }
    }

@app.post("/api/admin/users/delete")
async def admin_delete_user(request: Request):
    body = await request.json() if (await request.body()) else {}
    user_id = body.get("user_id")
    idx = next((i for i, u in enumerate(users) if u.get("id") == user_id or u.get("username") == user_id), -1)
    if idx == -1:
        return JSONResponse(status_code=404, content={"ok": False, "error": "User not found"})
    deleted = users.pop(idx)
    save_users()
    del_uid = deleted.get("id")
    del_uname = str(deleted.get("username") or "").strip().lower()

    # 1. Invalidate all active sessions of the deleted user
    stale_tokens = [tok for tok, s in list(sessions.items()) if s.get("userId") == del_uid]
    for tok in stale_tokens:
        sessions.pop(tok, None)
    if stale_tokens:
        save_sessions()

    # 2. Flag and disconnect any orders associated with this deleted user so they cannot resurrect the account
    for o in orders:
        if o.get("user_id") == del_uid or (del_uname and str(o.get("roblox_username") or o.get("player_id") or "").strip().lower() == del_uname):
            o["user_id"] = None
            o["user_deleted_by_admin"] = True
    save_orders()

    _record_admin_audit(request, "Customer Account Deleted", str(deleted.get("username") or user_id), f"User ID: {deleted.get('id')}")
    return {"ok": True, "message": f"Account {deleted.get('username')} deleted"}

@app.post("/api/admin/users/toggle-wallet-freeze")
async def admin_toggle_wallet_freeze(request: Request):
    body = await request.json() if (await request.body()) else {}
    user_id = body.get("user_id")
    user = next((u for u in users if u.get("id") == user_id or u.get("username") == user_id), None)
    if not user:
        return JSONResponse(status_code=404, content={"ok": False, "error": "User not found"})
    new_state = not bool(user.get("wallet_frozen", False)) if "frozen" not in body else bool(body["frozen"])
    user["wallet_frozen"] = new_state
    user["wallet_freeze_reason"] = str(body.get("reason") or ("Frozen by Admin" if new_state else "")).strip() if new_state else ""
    save_users()
    _record_admin_audit(request, "Wallet Freeze Toggled", str(user.get("username") or user_id), f"Frozen={new_state}")
    return {"ok": True, "wallet_frozen": new_state, "message": f"Wallet {'frozen' if new_state else 'unfrozen'} for {user.get('username')}"}

@app.post("/api/admin/users/adjust-balance")
async def admin_adjust_balance(request: Request):
    body = await request.json() if (await request.body()) else {}
    user_id = body.get("user_id")
    action = body.get("action")
    amount = body.get("amount")
    reason = body.get("reason", "")

    user = next((u for u in users if u.get("id") == user_id or u.get("username") == user_id), None)
    if not user:
        return JSONResponse(status_code=404, content={"ok": False, "error": "User not found"})

    try:
        num = abs(float(amount))
    except (ValueError, TypeError):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid amount"})

    if action == "deduct":
        num = -num

    current_bal = float(user.get("balance", 0.0))
    user["balance"] = max(0.0, round(current_bal + num, 2))
    save_users()

    wallet_transactions.insert(0, {
        "id": "wtx_" + secrets.token_hex(4),
        "user_id": user["id"],
        "type": "admin_credit" if num >= 0 else "admin_debit",
        "amount": num,
        "order_id": "ADMIN",
        "product": reason or ("Admin Deposit" if num >= 0 else "Admin Deduction"),
        "date": datetime.now(timezone.utc).isoformat()
    })
    save_wallet_tx()
    _record_admin_audit(request, "Wallet Balance Adjusted", str(user.get("username") or user_id), f"{num:+.2f} USD -> New Bal: ${user['balance']:.2f} ({reason or 'no reason'})")

    return {"ok": True, "message": f"Balance updated for {user.get('username')}", "balance": user["balance"]}

# ==========================================
# PAGE WEB ROUTES
# ==========================================

@app.get("/")
async def page_index():
    return FileResponse(PUBLIC_DIR / "index.html")

@app.post("/api/minigame/play")
async def minigame_play(request: Request):
    u = get_user_from_req(request)
    if not u:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Please sign in to play!"})
    body = await request.json() if (await request.body()) else {}
    try:
        bet = round(float(body.get("bet") or 0), 2)
        mult = max(0.0, min(50.0, float(body.get("multiplier") or 0)))
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid bet or multiplier"})
    if bet < 0.10:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Minimum bet is $0.10"})
    bal = round(float(u.get("balance") or 0), 2)
    if bal < bet:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Insufficient Rolea Wallet balance"})
    u["balance"] = round(bal - bet, 2)
    save_users()
    robux_won = max(1, round(bet * mult * 100)) if mult > 0 else 0
    order_id = None
    if robux_won > 0:
        rbx_user = _sanitize_plain(body.get("roblox_username") or u.get("username") or "Player", 60).lstrip("@")
        order_id = "MG" + secrets.token_hex(6).upper()
        orders.insert(0, {
            "order_id": order_id,
            "game": "roblox",
            "product_name": "Roblox Robux Send",
            "package": f"Mini-Game Win: {robux_won} Robux",
            "package_id": "minigame_reward",
            "robux_amount": robux_won,
            "amount": bet,
            "player_id": rbx_user,
            "roblox_username": rbx_user,
            "display_name": rbx_user,
            "user_id": u.get("id"),
            "username": u.get("username"),
            "email": u.get("email"),
            "payment_method": "wallet",
            "paid": True,
            "delivered": False,
            "status": "paid",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        save_orders()
    return {"ok": True, "balance": u["balance"], "robux_won": robux_won, "order_id": order_id}

@app.get("/mines")
async def serve_mines():
    return FileResponse(os.path.join(PUBLIC_DIR, "mines.html"))

@app.get("/plinko")
async def serve_plinko():
    return FileResponse(os.path.join(PUBLIC_DIR, "plinko.html"))

@app.get("/games")
async def page_games():
    return FileResponse(PUBLIC_DIR / "index.html")

@app.get("/game/{game_name}")
async def page_game(game_name: str):
    return FileResponse(PUBLIC_DIR / "roblox.html")

@app.get("/spin")
async def page_spin():
    return FileResponse(PUBLIC_DIR / "spin.html")

@app.get("/scratch")
async def page_scratch():
    return FileResponse(PUBLIC_DIR / "scratch.html")

@app.get("/crash")
async def page_crash():
    p = PUBLIC_DIR / "crash.html"
    if p.exists():
        return FileResponse(p, media_type="text/html")
    return JSONResponse(status_code=404, content={"error": "crash.html not found"})

@app.get("/box")
async def page_box():
    return FileResponse(PUBLIC_DIR / "box.html")

@app.get("/check-order")
async def page_check_order():
    return FileResponse(PUBLIC_DIR / "check_order.html")

@app.get("/my-account")
@app.get("/profile")
async def page_my_account():
    return FileResponse(PUBLIC_DIR / "my_account.html")

@app.get("/api/auth/google/callback")
async def google_oauth_callback(code: str = "", error: str = ""):
    html = """<!DOCTYPE html>
<html>
<head><title>Google Authenticated</title></head>
<body style="font-family:sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;background:#f8fafc">
  <div style="text-align:center;background:#fff;padding:30px;border-radius:16px;box-shadow:0 4px 20px rgba(0,0,0,0.08)">
    <h3>Redirecting to your account...</h3>
  </div>
  <script>
    const h = window.location.hash || '';
    const s = window.location.search || '';
    if (window.opener) {
      try {
        window.opener.postMessage({ type: 'GOOGLE_AUTH_CALLBACK', hash: h, search: s }, window.location.origin);
      } catch (e) {}
      window.close();
    } else {
      window.location.replace('/signin' + s + h);
    }
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)

@app.get("/signin")
@app.get("/login")
@app.get("/register")
async def page_signin():
    return FileResponse(PUBLIC_DIR / "signin.html")

@app.get("/order/success/{order_id}")
async def page_receipt(order_id: str):
    return FileResponse(PUBLIC_DIR / "receipt.html")

@app.get("/admin")
async def page_admin():
    return FileResponse(
        PUBLIC_DIR / "admin.html",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )

@app.get("/admin/login")
async def page_admin_login():
    return FileResponse(PUBLIC_DIR / "admin_login.html")

# Mount public directory for CSS, JS, Media, SVGs with aggressive client-side caching
app.mount("/", CachedStaticFiles(directory=str(PUBLIC_DIR)), name="public")

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("SERVER_PORT") or os.environ.get("PORT") or os.environ.get("APP_PORT") or 3000)
    print(f"===============================================")
    print(f"ROLEA TOPUP FastAPI Server running at:")
    print(f"- http://localhost:{port}")
    print(f"- http://localhost:{port}/game/roblox")
    print(f"- http://localhost:{port}/check-order")
    print(f"- http://localhost:{port}/admin (Admin Console Protected)")
    print(f"===============================================")
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False, proxy_headers=True, forwarded_allow_ips="*")
