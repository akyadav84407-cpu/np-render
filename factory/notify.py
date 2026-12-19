"""Owner-only approval bot (separate Telegram bot): previews with Approve / Change / Reject, reports, flagged comments.
Button presses are received by the small webhook on naukaripakki.in/vfbot/ and read back here through bot_api()."""
import hashlib
import json
import os

from .common import env, http, log


def _tok():
    return env("VF_BOT_TOKEN"), env("VF_ADMIN_ID")


def bot_url():
    return env("VF_BOT_URL") or "https://naukaripakki.in/vfbot/"


def _sig():
    return hashlib.sha256(("vfbot|" + env("VF_BOT_TOKEN")).encode()).hexdigest()


def bot_api(name, payload=None):
    """Signed call to the webhook API: decisions (GET), plan / ack (POST)."""
    if not env("VF_BOT_TOKEN"):
        return {}
    url = bot_url() + "?api=" + name
    h = {"X-VF-Sig": _sig(), "Content-Type": "application/json"}
    r = http("POST" if payload is not None else "GET", url, headers=h, data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None, timeout=30)
    try:
        return r.json()
    except ValueError:
        log("bot api bad answer:", r.status_code, r.text[:200])
        return {}


_RECIP = None


def recipients(owner_only=False):
    """Owner + approvers added by the owner in the bot (/addapprover)."""
    global _RECIP
    owner = env("VF_ADMIN_ID")
    if owner_only:
        return [owner] if owner else []
    if _RECIP is None:
        extra = (bot_api("approvers") or {}).get("approvers", {})
        _RECIP = [owner] + [str(i) for i in extra if str(i) != owner]
    return [r for r in _RECIP if r]


def text(msg, buttons=None, owner_only=False):
    tok, _ = _tok()
    if not tok or not env("VF_ADMIN_ID"):
        log("approval bot not configured:", msg[:200])
        return
    for chat in recipients(owner_only):
        data = {"chat_id": chat, "text": msg[:4000], "parse_mode": "HTML", "disable_web_page_preview": "true"}
        if buttons:
            data["reply_markup"] = json.dumps({"inline_keyboard": buttons})
        try:
            http("POST", f"https://api.telegram.org/bot{tok}/sendMessage", data=data)
        except Exception as e:  # noqa: BLE001
            log("telegram error:", e)


def approval_buttons(job_id, channel_name="", change=True):
    """Row 1: approve for the channel this kind of video always goes to. Row 2: pick another connected channel / change / reject."""
    row2 = [{"text": "🔀 Dusra channel", "callback_data": f"tc:{job_id}"}]
    if change:
        row2.append({"text": "✏️ Change", "callback_data": f"ch:{job_id}"})
    row2.append({"text": "❌ Reject", "callback_data": f"rj:{job_id}"})
    return [[{"text": f"✅ Approve – {channel_name or 'default channel'}"[:60], "callback_data": f"ap:{job_id}"}], row2]


def video(path, caption, buttons=None):
    """Sends the video itself: it plays inside Telegram (tap) and can be downloaded/saved from the same message."""
    tok, _ = _tok()
    if not tok or not env("VF_ADMIN_ID"):
        return
    if os.path.getsize(path) > 49 * 1024 * 1024:
        return text(caption + "\n(video 50 MB se bada hai, Telegram par preview nahi ja sakta)", buttons)
    file_id = None
    for chat in recipients():
        data = {"chat_id": chat, "caption": caption[:1000], "parse_mode": "HTML", "supports_streaming": "true"}
        if buttons:
            data["reply_markup"] = json.dumps({"inline_keyboard": buttons})
        try:
            if file_id:                                   # same video to other approvers without re-uploading
                data["video"] = file_id
                r = http("POST", f"https://api.telegram.org/bot{tok}/sendVideo", data=data)
            else:
                with open(path, "rb") as f:
                    r = http("POST", f"https://api.telegram.org/bot{tok}/sendVideo", data=data, files={"video": ("video.mp4", f, "video/mp4")}, timeout=300)
                file_id = ((r.json().get("result") or {}).get("video") or {}).get("file_id")
            if r.status_code >= 400:
                log("telegram video error:", r.text[:200])
        except Exception as e:  # noqa: BLE001
            log("telegram video error:", e)


_CTL = None


def paused(area=""):
    """Owner's /pause_all or /pause <area> from Telegram (youtube, instagram, facebook, plan, trends, science, ca, flow)."""
    global _CTL
    if _CTL is None:
        _CTL = (bot_api("control") or {}).get("control") or {}
    return bool(_CTL.get("pause_all") or (area and (_CTL.get("paused") or {}).get(area)))
