import os
import json
import requests
import logging
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from flask import Flask, request

# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════
WASENDER_API_KEY  = os.environ.get("WASENDER_API_KEY", "YOUR_WASENDER_API_KEY")
ADMIN_NUMBER      = "94763824563"   # Only this number can send commands
FLOW_SERVER_URL   = os.environ.get("FLOW_SERVER_URL", "https://flow-80.up.railway.app")
FLOW_ADMIN_SECRET = os.environ.get("FLOW_ADMIN_SECRET", "changeme123")
SL_TZ             = ZoneInfo("Asia/Colombo")

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# ═══════════════════════════════════════════════════════════════════════════════
# DEDUP
# ═══════════════════════════════════════════════════════════════════════════════
_processed_ids     = set()
_processed_lock    = threading.Lock()

def is_duplicate(msg_id):
    with _processed_lock:
        if msg_id in _processed_ids:
            return True
        _processed_ids.add(msg_id)
        if len(_processed_ids) > 300:
            oldest = list(_processed_ids)[:100]
            for m in oldest:
                _processed_ids.discard(m)
        return False

# ═══════════════════════════════════════════════════════════════════════════════
# WASENDER
# ═══════════════════════════════════════════════════════════════════════════════
def send_message(to, text):
    try:
        chat_id = to if "@" in to else to + "@s.whatsapp.net"
        resp = requests.post(
            "https://wasenderapi.com/api/send-message",
            json={"chatId": chat_id, "message": text},
            headers={
                "Authorization": f"Bearer {WASENDER_API_KEY}",
                "Content-Type": "application/json"
            },
            timeout=15
        )
        logger.info(f"Send to {to}: {resp.status_code}")
        return resp.status_code == 200
    except Exception as e:
        logger.error(f"send_message error: {e}")
        return False

# ═══════════════════════════════════════════════════════════════════════════════
# FLOW SERVER API CALLS
# ═══════════════════════════════════════════════════════════════════════════════
def flow_get(path):
    try:
        r = requests.get(
            f"{FLOW_SERVER_URL}{path}",
            params={"secret": FLOW_ADMIN_SECRET},
            timeout=10
        )
        return r.status_code, r.json()
    except Exception as e:
        return 500, {"error": str(e)}

def flow_post(path, data):
    try:
        r = requests.post(
            f"{FLOW_SERVER_URL}{path}",
            json={**data, "secret": FLOW_ADMIN_SECRET},
            timeout=10
        )
        return r.status_code, r.json()
    except Exception as e:
        return 500, {"error": str(e)}

# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════
def sl_now():
    return datetime.now(SL_TZ)

def format_date(d):
    if isinstance(d, str):
        d = datetime.strptime(d, "%Y-%m-%d").date()
    return d.strftime("%d %b %Y")

def days_left(expires_str):
    try:
        expiry = datetime.strptime(expires_str, "%Y-%m-%d").date()
        delta = (expiry - sl_now().date()).days
        return delta
    except:
        return None

def normalize_phone(phone):
    return phone.replace("+", "").replace(" ", "").replace("-", "").strip()

# ═══════════════════════════════════════════════════════════════════════════════
# COMMAND HANDLERS
# ═══════════════════════════════════════════════════════════════════════════════
def cmd_add(parts, chat_id):
    """!veo add <key> <days>"""
    if len(parts) < 3:
        return send_message(chat_id, "❌ Usage: !veo add <license_key> <days>\nExample: !veo add 94778315058 30")
    key  = parts[1].strip()
    days = parts[2].strip()
    try:
        days = int(days)
    except:
        return send_message(chat_id, "❌ Days must be a number. Example: !veo add 94778315058 30")
    expires = (sl_now().date() + timedelta(days=days)).strftime("%Y-%m-%d")
    status, resp = flow_post("/admin/add-license", {"key": key, "expires": expires, "plan": "ultra"})
    if status == 200:
        send_message(chat_id,
            f"✅ *VEO License Added*\n\n"
            f"🔑 Key: `{key}`\n"
            f"📅 Expires: {format_date(expires)}\n"
            f"⏳ Duration: {days} days"
        )
    else:
        send_message(chat_id, f"❌ Failed to add license: {resp.get('error', 'unknown error')}")

def cmd_revoke(parts, chat_id):
    """!veo revoke <key>"""
    if len(parts) < 2:
        return send_message(chat_id, "❌ Usage: !veo revoke <license_key>\nExample: !veo revoke 94778315058")
    key = parts[1].strip()
    status, resp = flow_post("/admin/revoke-license", {"key": key})
    if status == 200:
        send_message(chat_id,
            f"🚫 *VEO License Revoked*\n\n"
            f"🔑 Key: `{key}`\n"
            f"⚠️ User will be logged out within 3 minutes."
        )
    else:
        send_message(chat_id, f"❌ Failed to revoke: {resp.get('error', 'unknown error')}")

def cmd_extend(parts, chat_id):
    """!veo extend <key> <days>"""
    if len(parts) < 3:
        return send_message(chat_id, "❌ Usage: !veo extend <license_key> <days>\nExample: !veo extend 94778315058 15")
    key  = parts[1].strip()
    days = parts[2].strip()
    try:
        days = int(days)
    except:
        return send_message(chat_id, "❌ Days must be a number.")
    status, resp = flow_post("/admin/extend-license", {"key": key, "days": days})
    if status == 200:
        new_expiry = resp.get("expires", "")
        dl = days_left(new_expiry)
        send_message(chat_id,
            f"✅ *VEO License Extended*\n\n"
            f"🔑 Key: `{key}`\n"
            f"📅 New Expiry: {format_date(new_expiry)}\n"
            f"⏳ Days Remaining: {dl}"
        )
    else:
        send_message(chat_id, f"❌ Failed to extend: {resp.get('error', 'unknown error')}")

def cmd_reduce(parts, chat_id):
    """!veo reduce <key> <days>"""
    if len(parts) < 3:
        return send_message(chat_id, "❌ Usage: !veo reduce <license_key> <days>\nExample: !veo reduce 94778315058 7")
    key  = parts[1].strip()
    days = parts[2].strip()
    try:
        days = int(days)
    except:
        return send_message(chat_id, "❌ Days must be a number.")
    status, resp = flow_post("/admin/reduce-license", {"key": key, "days": days})
    if status == 200:
        new_expiry = resp.get("expires", "")
        dl = days_left(new_expiry)
        send_message(chat_id,
            f"✅ *VEO License Reduced*\n\n"
            f"🔑 Key: `{key}`\n"
            f"📅 New Expiry: {format_date(new_expiry)}\n"
            f"⏳ Days Remaining: {dl}"
        )
    else:
        send_message(chat_id, f"❌ Failed to reduce: {resp.get('error', 'unknown error')}")

def cmd_check(parts, chat_id):
    """!veo check <key>"""
    if len(parts) < 2:
        return send_message(chat_id, "❌ Usage: !veo check <license_key>\nExample: !veo check 94778315058")
    key = parts[1].strip()
    status, resp = flow_get(f"/admin/check-license?key={key}")
    if status == 200:
        entry    = resp.get("entry", {})
        expires  = entry.get("expires", "")
        plan     = entry.get("plan", "ultra")
        dl       = days_left(expires)
        device   = resp.get("device", None)
        exempt   = resp.get("exempt", False)
        if dl is None:
            status_str = "❓ Unknown"
        elif dl < 0:
            status_str = f"🔴 EXPIRED ({abs(dl)} days ago)"
        elif dl == 0:
            status_str = "🟡 Expires TODAY"
        elif dl <= 3:
            status_str = f"🟡 {dl} day(s) left"
        else:
            status_str = f"🟢 Active ({dl} days left)"
        msg = (
            f"📋 *VEO License Info*\n\n"
            f"🔑 Key: `{key}`\n"
            f"📦 Plan: {plan.upper()}\n"
            f"📅 Expires: {format_date(expires)}\n"
            f"📊 Status: {status_str}\n"
            f"💻 Device: {'Any (exempt)' if exempt else (device[:8] + '...' if device else 'Not registered')}"
        )
        send_message(chat_id, msg)
    else:
        send_message(chat_id, f"❌ License not found: `{key}`")

def cmd_resetdevice(parts, chat_id):
    """!veo resetdevice <key>"""
    if len(parts) < 2:
        return send_message(chat_id, "❌ Usage: !veo resetdevice <license_key>\nExample: !veo resetdevice 94778315058")
    key = parts[1].strip()
    status, resp = flow_get(f"/admin/reset-device?key={key}")
    if status == 200:
        send_message(chat_id,
            f"✅ *Device Reset*\n\n"
            f"🔑 Key: `{key}`\n"
            f"💻 Device lock cleared — user can activate from any device."
        )
    else:
        send_message(chat_id, f"❌ Failed: {resp.get('error', 'unknown error')}")

def cmd_list(chat_id):
    """!veo list"""
    status, resp = flow_get("/admin/licenses")
    if status != 200:
        return send_message(chat_id, f"❌ Failed to fetch licenses: {resp.get('error')}")
    licenses = resp.get("licenses", {})
    devices  = resp.get("devices", {})
    exempt   = resp.get("exempt", [])
    if not licenses:
        return send_message(chat_id, "📋 No licenses found.")
    today = sl_now().date()
    lines = ["📋 *VEO License List*\n"]
    active = expired = expiring = 0
    for key, entry in sorted(licenses.items()):
        expires = entry.get("expires", "")
        dl = days_left(expires)
        has_device = key in devices
        is_exempt  = key in exempt
        if dl is None:
            icon = "❓"
        elif dl < 0:
            icon = "🔴"
            expired += 1
        elif dl <= 3:
            icon = "🟡"
            expiring += 1
            active += 1
        else:
            icon = "🟢"
            active += 1
        device_str = "∞" if is_exempt else ("✓" if has_device else "–")
        lines.append(f"{icon} `{key}` — {format_date(expires)} ({dl}d) [{device_str}]")
    lines.append(f"\n🟢 Active: {active}  🟡 Expiring: {expiring}  🔴 Expired: {expired}")
    lines.append("💻 [∞=exempt, ✓=registered, –=none]")
    send_message(chat_id, "\n".join(lines))

def cmd_help(chat_id):
    send_message(chat_id,
        "🎬 *VEO License Manager*\n\n"
        "!veo add <key> <days> — Add new license\n"
        "!veo revoke <key> — Revoke license immediately\n"
        "!veo extend <key> <days> — Add days to expiry\n"
        "!veo reduce <key> <days> — Remove days from expiry\n"
        "!veo check <key> — Check license status\n"
        "!veo resetdevice <key> — Clear device lock\n"
        "!veo list — List all licenses\n\n"
        "_All commands only work from this admin number._"
    )

# ═══════════════════════════════════════════════════════════════════════════════
# WEBHOOK
# ═══════════════════════════════════════════════════════════════════════════════
@app.route("/webhook", methods=["POST"])
def webhook():
    try:
        data = request.get_json(force=True, silent=True) or {}

        # Extract message ID for dedup
        msg_id = (
            data.get("id") or
            data.get("data", {}).get("id") or
            data.get("message", {}).get("id") or
            ""
        )
        if msg_id and is_duplicate(msg_id):
            return "ok", 200

        # Extract sender and text
        sender = ""
        text   = ""

        # WaSenderAPI format
        if "data" in data:
            d = data["data"]
            sender = str(d.get("from", "") or d.get("sender", "") or "").replace("+", "").replace("@s.whatsapp.net", "").strip()
            text   = str(d.get("body", "") or d.get("message", "") or "").strip()
        else:
            sender = str(data.get("from", "") or data.get("sender", "") or "").replace("+", "").replace("@s.whatsapp.net", "").strip()
            text   = str(data.get("body", "") or data.get("message", "") or "").strip()

        if not sender or not text:
            return "ok", 200

        # Only respond to admin number
        if normalize_phone(sender) != normalize_phone(ADMIN_NUMBER):
            return "ok", 200

        # Only handle !veo commands
        if not text.lower().startswith("!veo"):
            return "ok", 200

        chat_id = sender + "@s.whatsapp.net"
        parts   = text.strip().split()

        if len(parts) < 2:
            return cmd_help(chat_id) or ("ok", 200)

        sub_cmd = parts[1].lower()

        if sub_cmd == "add":
            cmd_add(parts[1:], chat_id)
        elif sub_cmd == "revoke":
            cmd_revoke(parts[1:], chat_id)
        elif sub_cmd == "extend":
            cmd_extend(parts[1:], chat_id)
        elif sub_cmd == "reduce":
            cmd_reduce(parts[1:], chat_id)
        elif sub_cmd == "check":
            cmd_check(parts[1:], chat_id)
        elif sub_cmd == "resetdevice":
            cmd_resetdevice(parts[1:], chat_id)
        elif sub_cmd == "list":
            cmd_list(chat_id)
        elif sub_cmd in ("help", "?"):
            cmd_help(chat_id)
        else:
            send_message(chat_id, f"❓ Unknown command: `{sub_cmd}`\nSend *!veo help* for commands.")

    except Exception as e:
        logger.error(f"Webhook error: {e}")

    return "ok", 200

@app.route("/", methods=["GET"])
def index():
    return "VEO License Bot is running.", 200

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8081))
    app.run(host="0.0.0.0", port=port)
