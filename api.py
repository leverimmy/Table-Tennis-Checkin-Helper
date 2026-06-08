"""Tsinghua Sports Venue Reservation API wrapper."""

import hashlib
import json
import os
import random
import re
import shutil
import string
import time
from base64 import b64encode, urlsafe_b64decode
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import requests
from playwright.sync_api import sync_playwright

BASE_URL = "https://www.sports.tsinghua.edu.cn/venue/site/api"
APP_ID = "1497016617475903488"
SECRET_KEY = "57325972627c40bd8c77296d39293705"

COMMON_HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Language-Set": "CN",
    "Content-Type": "application/json",
    "x-api-version": "2.0.0",
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) "
        "Version/18.5 Mobile/15E148 Safari/604.1"
    ),
}

FRONTEND_URL = "https://www.sports.tsinghua.edu.cn/venue/mobile/index.html#/"
AUTH_URL = (
    "https://www.sports.tsinghua.edu.cn/venue/site/authcenter/toLoginPage"
    f"?redirectUrl={quote(FRONTEND_URL, safe='')}"
    f"&queryParam={b64encode(FRONTEND_URL.encode()).decode()}"
    "&typeCode="
)

BROWSER_STATE_ROOT = Path(__file__).parent / ".browser_profiles"
STATE_DIR = BROWSER_STATE_ROOT
TEMP_LOGIN_PROFILE_ID = "_login"
PROFILE_LOCKS = ("SingletonLock", "SingletonCookie", "SingletonSocket")
LOCK_PID_RE = re.compile(r"-(\d+)$")
PROFILE_ID_RE = re.compile(r"[^0-9A-Za-z_.-]+")


def generate_sign_params() -> dict:
    timestamp = str(int(time.time() * 1000))
    nonce = "".join(random.choices(string.ascii_letters + string.digits, k=32))
    raw = f"appId={APP_ID}&nonce={nonce}&timeStamp={timestamp}&key={SECRET_KEY}"
    sign = hashlib.md5(raw.encode()).hexdigest()
    return {"appId": APP_ID, "timeStamp": timestamp, "nonce": nonce, "sign": sign}


def get_reservation_list(token: str, page: int = 1, page_size: int = 10) -> dict:
    params = generate_sign_params()
    headers = {**COMMON_HEADERS, "token": token}
    body = {
        "pageNum": page, "pageSize": page_size,
        "resvCheckStatus": "", "resvExtendStatus": "", "resvStatus": "",
        "orderItems": "gmtCreate", "orderRule": "desc", "containsActivity": False,
    }
    resp = requests.post(
        f"{BASE_URL}/reserve/reserveRecord", params=params, headers=headers, json=body, timeout=10
    )
    resp.raise_for_status()
    return resp.json()


def get_qr_code(token: str) -> dict:
    params = generate_sign_params()
    headers = {**COMMON_HEADERS, "token": token}
    resp = requests.get(
        f"{BASE_URL}/reserve/user/qr", params=params, headers=headers, timeout=10
    )
    resp.raise_for_status()
    return resp.json()


def normalize_profile_id(profile_id: str) -> str:
    profile_id = PROFILE_ID_RE.sub("_", str(profile_id or "").strip())
    return profile_id.strip("._-") or "default"


def get_browser_state_dir(profile_id: str) -> Path:
    return BROWSER_STATE_ROOT / normalize_profile_id(profile_id)


def sanitize_token(token: str) -> str:
    token = str(token or "").strip()
    try:
        decoded = json.loads(token)
        if isinstance(decoded, str):
            token = decoded.strip()
    except json.JSONDecodeError:
        pass
    return token.strip().strip("'\"")


def decode_token_payload(token: str) -> dict:
    token = sanitize_token(token)
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    payload = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
    try:
        decoded = urlsafe_b64decode(payload.encode())
        data = json.loads(decoded)
    except (ValueError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def get_token_username(token: str) -> str:
    return str(decode_token_payload(token).get("username") or "")


def extract_token_from_url(url: str) -> str:
    parsed = urlparse(url)
    candidates = [parsed.query]
    if parsed.fragment:
        candidates.append(parsed.fragment)
        if "?" in parsed.fragment:
            candidates.append(parsed.fragment.split("?", 1)[1])

    for raw_params in candidates:
        params = parse_qs(raw_params.lstrip("#"))
        for key in ("token", "access_token", "jwt"):
            values = params.get(key)
            if values and values[0]:
                return sanitize_token(values[0])
    return ""


def has_saved_browser_state(profile_id: str) -> bool:
    state_dir = get_browser_state_dir(profile_id)
    return state_dir.exists() and any(state_dir.iterdir())


def get_profile_lock_pid(profile_id: str) -> int | None:
    lock = get_browser_state_dir(profile_id) / "SingletonLock"
    if not lock.exists():
        return None
    try:
        target = os.readlink(lock)
    except OSError:
        target = lock.name
    match = LOCK_PID_RE.search(target)
    if not match:
        return None
    return int(match.group(1))


def is_browser_profile_in_use(profile_id: str) -> bool:
    state_dir = get_browser_state_dir(profile_id)
    pid = get_profile_lock_pid(profile_id)
    if pid is None:
        return any((state_dir / name).exists() for name in PROFILE_LOCKS)
    try:
        os.kill(pid, 0)
    except OSError as exc:
        if getattr(exc, "errno", None) == 1:
            return True
        return False
    return True


def clear_stale_profile_locks(profile_id: str) -> None:
    if is_browser_profile_in_use(profile_id):
        return
    state_dir = get_browser_state_dir(profile_id)
    for name in PROFILE_LOCKS:
        lock = state_dir / name
        if lock.exists() or lock.is_symlink():
            lock.unlink(missing_ok=True)


def clear_browser_state(profile_id: str) -> None:
    if is_browser_profile_in_use(profile_id):
        raise RuntimeError("登录浏览器窗口还开着，请先关闭后再清除。")
    state_dir = get_browser_state_dir(profile_id)
    if state_dir.exists():
        shutil.rmtree(state_dir)


def migrate_browser_state(source_profile_id: str, target_profile_id: str) -> None:
    source_profile_id = normalize_profile_id(source_profile_id)
    target_profile_id = normalize_profile_id(target_profile_id)
    if source_profile_id == target_profile_id:
        return
    if is_browser_profile_in_use(source_profile_id):
        raise RuntimeError(f"{source_profile_id} 的登录浏览器窗口还开着，请先关闭后再迁移。")
    if is_browser_profile_in_use(target_profile_id):
        raise RuntimeError(f"{target_profile_id} 的登录浏览器窗口还开着，请先关闭后再迁移。")

    source_dir = get_browser_state_dir(source_profile_id)
    target_dir = get_browser_state_dir(target_profile_id)
    if not source_dir.exists():
        return

    clear_stale_profile_locks(source_profile_id)
    if target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source_dir), str(target_dir))


def login_via_browser(profile_id: str, timeout_seconds: int = 360) -> dict:
    """
    Open a headed browser to the official login page.
    The user logs in manually and handles captcha / 2FA in that browser.
    The persistent profile for profile_id preserves cookies, localStorage, and
    trusted-browser flags such as "next time do not verify this browser".

    Returns a dict with status:
    - {"status": "success", "token": "...", "name": "..."}
    - {"status": "timeout"}
    - {"status": "error", "error": "..."}
    """
    pw = None
    context = None
    profile_id = normalize_profile_id(profile_id)
    state_dir = get_browser_state_dir(profile_id)
    try:
        if is_browser_profile_in_use(profile_id):
            return {
                "status": "profile_in_use",
                "error": f"{profile_id} 的登录浏览器窗口还开着，请先关闭弹出的 Chromium 窗口后再试。",
            }
        clear_stale_profile_locks(profile_id)

        pw = sync_playwright().start()
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(state_dir),
            headless=False,
            viewport={"width": 390, "height": 844},
            user_agent=(
                "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1"
            ),
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(AUTH_URL, timeout=30000)

        for _ in range(timeout_seconds):
            time.sleep(1)
            try:
                token = extract_token_from_url(page.url)
                if token:
                    return {
                        "status": "success",
                        "token": token,
                        "name": "",
                        "username": get_token_username(token),
                        "profile_id": profile_id,
                    }

                token = page.evaluate(
                    """
                    () => {
                        try {
                            return localStorage.getItem('token')
                                || sessionStorage.getItem('token')
                                || ''
                        } catch {
                            return ''
                        }
                    }
                    """
                )
                token = sanitize_token(token)
                if token:
                    name = page.evaluate(
                        """
                        () => {
                            try {
                                const raw = localStorage.getItem('userInfo')
                                    || sessionStorage.getItem('userInfo')
                                    || '{}'
                                const user = JSON.parse(raw)
                                return user.nickName
                                    || user.name
                                    || user.userName
                                    || user.realName
                                    || ''
                            } catch {
                                return ''
                            }
                        }
                        """
                    )
                    return {
                        "status": "success",
                        "token": token,
                        "name": name,
                        "username": get_token_username(token),
                        "profile_id": profile_id,
                    }
            except Exception:
                pass

        return {"status": "timeout"}
    except Exception as exc:
        message = str(exc)
        if "ProcessSingleton" in message or "SingletonLock" in message:
            return {
                "status": "profile_in_use",
                "error": f"{profile_id} 的登录浏览器窗口还开着，请先关闭弹出的 Chromium 窗口后再试。",
            }
        return {"status": "error", "error": str(exc)}
    finally:
        if context is not None:
            context.close()
        if pw is not None:
            pw.stop()
