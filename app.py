"""Streamlit app: Tsinghua Sports Venue QR Code Helper."""

import io
import json
from datetime import datetime

import qrcode
import streamlit as st

from api import (
    STATE_DIR,
    TEMP_LOGIN_PROFILE_ID,
    clear_browser_state,
    get_qr_code,
    get_reservation_list,
    get_token_username,
    has_saved_browser_state,
    login_via_browser,
    migrate_browser_state,
    sanitize_token,
)

CONFIG_PATH = STATE_DIR / "users.json"

STATUS_LABELS = {
    "NOT_SIGN": "未签到",
    "SIGNED": "已签到",
    "CANCELLED": "已取消",
}

RESV_STATUS_LABELS = {
    "RESV_UNEFFECT": "未生效",
    "RESV_EFFECT": "生效中",
    "RESV_END": "已结束",
    "RESV_CANCEL": "已取消",
}

ENDED_RESV_STATUSES = {"RESV_END", "RESV_CANCEL"}


def load_users() -> dict[str, str]:
    if CONFIG_PATH.exists():
        data = json.loads(CONFIG_PATH.read_text())
        if isinstance(data, dict):
            users = {}
            changed = False
            for token, name in data.items():
                clean_token = sanitize_token(token)
                if not clean_token:
                    changed = True
                    continue
                users[clean_token] = name
                changed = changed or clean_token != token
            if changed:
                CONFIG_PATH.write_text(json.dumps(users, ensure_ascii=False, indent=2))
            return users
    return {}


def save_users(users: dict[str, str]):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(users, ensure_ascii=False, indent=2))


def upsert_user(users: dict[str, str], token: str, name: str) -> tuple[str, str]:
    token = sanitize_token(token)
    username = get_token_username(token)
    if username:
        for old_token in list(users.keys()):
            if get_token_username(old_token) == username:
                users.pop(old_token)
    users[token] = name
    return token, username


def finish_login(
    users: dict[str, str],
    result: dict,
    *,
    migrate_from_profile: str | None = None,
) -> bool:
    token = sanitize_token(result["token"])
    username = result.get("username") or get_token_username(token)
    if not username:
        st.error("登录成功但 token 中没有 username，无法创建账号专属 profile。")
        return False

    if migrate_from_profile:
        try:
            migrate_browser_state(migrate_from_profile, username)
        except Exception as e:
            st.error(f"迁移浏览器状态失败: {e}")
            return False

    name = result.get("name") or resolve_user_name(token)
    upsert_user(users, token, name)
    save_users(users)
    st.success(f"已添加 {name} ({username})")
    return True


def resolve_user_name(token: str, fallback: str = "未知") -> str:
    try:
        result = get_reservation_list(token, page_size=1)
        records = result.get("data", [])
        members = records[0].get("resvMemberVos", []) if records else []
        return members[0].get("userName") or fallback if members else fallback
    except Exception:
        return fallback


def get_signable_reservations(records: list[dict]) -> list[dict]:
    return [
        rec for rec in records
        if rec.get("status") == "NOT_SIGN"
        and rec.get("resvStatus") not in ENDED_RESV_STATUSES
    ]


def format_reservation_label(rec: dict) -> str:
    site = rec["siteVoList"][0] if rec.get("siteVoList") else {}
    sign_status = STATUS_LABELS.get(rec.get("status", ""), rec.get("status", ""))
    resv_status = RESV_STATUS_LABELS.get(rec.get("resvStatus", ""), rec.get("resvStatus", ""))
    time_range = f"{rec['resvTime']['startTime']} ~ {rec['resvTime']['endTime']}"
    return f"{site.get('siteName', '?')} | {time_range} | {sign_status} | {resv_status}"


def make_qr_image(data: str) -> bytes:
    img = qrcode.make(data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ── Page Config ──────────────────────────────────────────────
st.set_page_config(page_title="签到助手", page_icon="🏓", layout="wide")
st.title("🏓 北体乒乓球签到助手")

# ── Sidebar ──────────────────────────────────────────────────
with st.sidebar:
    st.header("用户管理")
    users = load_users()

    # ── Login Section ─────────────────────────────────────────
    with st.expander("🔐 网页登录添加用户", expanded=True):
        timeout_minutes = st.slider("等待登录时间", 1, 10, 6, format="%d 分钟")
        st.caption(f"浏览器状态根目录: {STATE_DIR}")

        if st.button("打开官方登录页", type="primary", key="btn_browser_login"):
            try:
                clear_browser_state(TEMP_LOGIN_PROFILE_ID)
            except Exception as e:
                st.warning(f"临时登录状态无法清理: {e}")
            else:
                with st.spinner("请在弹出的官方页面完成登录，应用正在等待 token..."):
                    result = login_via_browser(
                        profile_id=TEMP_LOGIN_PROFILE_ID,
                        timeout_seconds=timeout_minutes * 60,
                    )

                if result["status"] == "success":
                    if finish_login(
                        users,
                        result,
                        migrate_from_profile=TEMP_LOGIN_PROFILE_ID,
                    ):
                        st.rerun()
                elif result["status"] == "timeout":
                    st.warning("等待登录超时，请重新打开登录页。")
                elif result["status"] == "profile_in_use":
                    st.warning(result["error"])
                else:
                    st.error(result.get("error", "登录失败"))

    # ── Manual Token (fallback) ──────────────────────────────
    with st.expander("📝 手动添加 Token"):
        new_token = st.text_input("Token", key="new_token")
        if st.button("添加", key="btn_add_token"):
            if new_token:
                new_token = sanitize_token(new_token)
                name = resolve_user_name(new_token)
                _, username = upsert_user(users, new_token, name)
                save_users(users)
                suffix = f" ({username})" if username else ""
                st.success(f"已添加 {name}{suffix}")
                st.rerun()
            else:
                st.warning("请填写 Token")

    # ── User List ────────────────────────────────────────────
    if users:
        st.write("---")
        st.write("已有用户:")
        for i, (token, name) in enumerate(list(users.items())):
            username = get_token_username(token)
            suffix = f" ({username})" if username else ""
            state_label = "状态已保存" if username and has_saved_browser_state(username) else "无状态"
            with st.container(border=True):
                st.write(f"**{name}**{suffix}")
                st.caption(state_label)

                if st.button(
                    "🧹 清除二次验证记录",
                    key=f"clear_profile_{i}",
                    help="清除此账号在本机保存的免二次验证记录",
                    width="stretch",
                ):
                    if username:
                        st.session_state.confirm_action = {
                            "type": "clear_profile",
                            "username": username,
                            "token": token,
                        }
                        st.rerun()
                    else:
                        st.warning("此用户 token 中没有学号，无法确认。")

                action_col1, action_col2 = st.columns(2)
                if action_col1.button(
                    "🔄 重新登录",
                    key=f"refresh_{i}",
                    help="token 过期时，用此账号的浏览器状态重新登录",
                    width="stretch",
                ):
                    if not username:
                        st.warning("此用户 token 中没有学号，无法选择专属 profile。")
                    else:
                        with st.spinner(f"正在用 {username} 的浏览器状态重新登录..."):
                            result = login_via_browser(
                                profile_id=username,
                                timeout_seconds=timeout_minutes * 60,
                            )
                        if result["status"] == "success":
                            if finish_login(users, result):
                                st.rerun()
                        elif result["status"] == "timeout":
                            st.warning("等待登录超时，请重新打开登录页。")
                        elif result["status"] == "profile_in_use":
                            st.warning(result["error"])
                        else:
                            st.error(result.get("error", "登录失败"))

                if action_col2.button(
                    "🗑 删除账号",
                    key=f"del_{i}",
                    help="从列表中删除这个账号",
                    width="stretch",
                ):
                    if username:
                        st.session_state.confirm_action = {
                            "type": "delete_user",
                            "username": username,
                            "token": token,
                        }
                        st.rerun()
                    else:
                        st.warning("此用户 token 中没有学号，无法确认。")

                pending = st.session_state.get("confirm_action")
                if pending and pending.get("token") == token:
                    action_label = "清除二次验证记录" if pending["type"] == "clear_profile" else "删除账号"
                    st.warning(f"输入学号 {username} 确认{action_label}")
                    confirm_value = st.text_input(
                        "确认学号",
                        key=f"confirm_{pending['type']}_{i}",
                    )
                    c1, c2 = st.columns(2)
                    if c1.button("确认", key=f"confirm_btn_{pending['type']}_{i}", width="stretch"):
                        if confirm_value.strip() != username:
                            st.error("学号不匹配，未执行。")
                        elif pending["type"] == "clear_profile":
                            try:
                                clear_browser_state(username)
                                st.success(f"已清除 {username} 的二次验证状态")
                                st.session_state.pop("confirm_action", None)
                                st.rerun()
                            except Exception as e:
                                st.error(f"清除失败: {e}")
                        else:
                            users.pop(token, None)
                            save_users(users)
                            st.success(f"已删除 {name} ({username})")
                            st.session_state.pop("confirm_action", None)
                            st.rerun()
                    if c2.button("取消", key=f"cancel_btn_{pending['type']}_{i}", width="stretch"):
                        st.session_state.pop("confirm_action", None)
                        st.rerun()

# ── Main Content ─────────────────────────────────────────────
if not users:
    st.info("请在左侧登录或手动添加 Token 后开始使用。")
    st.stop()

tab_resv, tab_qr = st.tabs(["📋 预约列表", "📱 签到二维码"])

# ── Tab 1: Reservation List ──────────────────────────────────
with tab_resv:
    for token, name in users.items():
        st.subheader(name)
        try:
            result = get_reservation_list(token, page_size=20)
            if result.get("code") != 0:
                st.error(f"请求失败: {result.get('message')}")
                continue
            records = result.get("data", [])
            if not records:
                st.info("暂无预约记录")
                continue
            for rec in records:
                with st.expander(format_reservation_label(rec)):
                    site = rec["siteVoList"][0] if rec.get("siteVoList") else {}
                    st.write(f"- 地点: {site.get('location', '?')}")
                    st.write(f"- 订单号: {rec.get('orderNo', '?')}")
                    member = rec["resvMemberVos"][0] if rec.get("resvMemberVos") else {}
                    st.write(f"- 学号: {member.get('logonName', '?')}")
                    if member.get("signInTime"):
                        st.write(f"- 签到时间: {member['signInTime']}")
        except Exception as e:
            st.error(f"获取 {name} 的预约失败: {e}")

# ── Tab 2: QR Codes ─────────────────────────────────────────
with tab_qr:
    refresh_qr = st.button("🔄 刷新二维码", type="primary")
    qr_cols = st.columns(min(len(users), 4))
    for idx, (token, name) in enumerate(users.items()):
        with qr_cols[idx % len(qr_cols)]:
            st.write(f"**{name}**")
            try:
                resv_result = get_reservation_list(token, page_size=20)
                if resv_result.get("code") != 0:
                    st.error(f"预约请求失败: {resv_result.get('message')}")
                    continue

                signable_records = get_signable_reservations(resv_result.get("data", []))
                if not signable_records:
                    st.info("当前没有未签到且未结束的预约，不显示二维码。")
                    continue

                st.write("可签到预约:")
                for rec in signable_records:
                    st.caption(format_reservation_label(rec))

                result = get_qr_code(token)
                if result.get("code") != 0:
                    st.error(f"失败: {result.get('message')}")
                    continue
                qr_data = result.get("data", "")
                if qr_data:
                    img_bytes = make_qr_image(qr_data)
                    st.image(img_bytes, width=180)
                    now = datetime.now().strftime("%H:%M:%S")
                    st.caption(f"生成时间: {now}")
                else:
                    st.warning("二维码数据为空")
            except Exception as e:
                st.error(f"获取失败: {e}")
