# ============================================================
# Production-Ready WhatsApp AI Bot
# Stack: Flask + Twilio + OpenAI + SQLite
# For: Small Businesses in India
# ============================================================

import os
import sqlite3
from datetime import date
from flask import Flask, request
from twilio.twiml.messaging_response import MessagingResponse
from openai import OpenAI
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

app = Flask(__name__)
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

# ============================================================
# CONFIGURATION — Edit these for your business
# ============================================================
BUSINESS_NAME   = os.getenv("BUSINESS_NAME", "My Business")
DAILY_FREE_LIMIT = int(os.getenv("DAILY_FREE_LIMIT", 10))

MENU_MESSAGE = f"""
👋 Welcome to *{BUSINESS_NAME}*!

Here's what I can help you with:
1️⃣  Pricing — type *price*
2️⃣  About Us — type *about*
3️⃣  Contact — type *contact*
4️⃣  Talk to AI — just ask anything!

How can I help you today?
"""

PRICING_MESSAGE = """
💰 *Our Pricing Plans*

🟢 Basic Plan — ₹999/month
   • 5 users, core features

🔵 Standard Plan — ₹2,499/month
   • 20 users, analytics, priority support

🟣 Premium Plan — ₹4,999/month
   • Unlimited users, full features, dedicated manager

📞 For custom quotes, type *contact*
"""

ABOUT_MESSAGE = f"""
ℹ️ *About {BUSINESS_NAME}*

We help small businesses grow with smart tools and automation.

🌐 Based in India
⏰ Support: Mon–Sat, 9am–6pm IST
"""

CONTACT_MESSAGE = """
📞 *Contact Us*

📱 WhatsApp / Call: +91-XXXXXXXXXX
📧 Email: support@yourbusiness.com
🌐 Website: www.yourbusiness.com
"""

UPGRADE_MESSAGE = """
🚫 You've reached today's free message limit.

⭐ *Upgrade to Premium* for unlimited messages!

💬 Reply *contact* to speak with our team.
"""

# ============================================================
# DATABASE SETUP — SQLite (easy, no extra install needed)
# ============================================================

DB_PATH = os.getenv("DB_PATH", "bot_data.db")

def init_db():
    """Create tables if they don't exist."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # Stores user profile + lead info
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            phone       TEXT PRIMARY KEY,
            name        TEXT,
            created_at  TEXT DEFAULT (date('now'))
        )
    """)

    # Stores each message exchanged (for memory/history)
    c.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            phone       TEXT,
            role        TEXT,        -- 'user' or 'assistant'
            content     TEXT,
            msg_date    TEXT DEFAULT (date('now'))
        )
    """)

    # Tracks daily message count per user
    c.execute("""
        CREATE TABLE IF NOT EXISTS usage (
            phone       TEXT,
            msg_date    TEXT,
            count       INTEGER DEFAULT 0,
            PRIMARY KEY (phone, msg_date)
        )
    """)

    conn.commit()
    conn.close()

# ============================================================
# USER FUNCTIONS
# ============================================================

def get_user(phone):
    """Return user row or None if new user."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT phone, name FROM users WHERE phone = ?", (phone,))
    user = c.fetchone()
    conn.close()
    return user

def save_user(phone, name):
    """Save a new user's profile."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        "INSERT OR IGNORE INTO users (phone, name) VALUES (?, ?)",
        (phone, name)
    )
    conn.commit()
    conn.close()

# ============================================================
# USAGE / RATE LIMITING FUNCTIONS
# ============================================================

def get_daily_count(phone):
    """Get how many messages the user has sent today."""
    today = str(date.today())
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        "SELECT count FROM usage WHERE phone = ? AND msg_date = ?",
        (phone, today)
    )
    row = c.fetchone()
    conn.close()
    return row[0] if row else 0

def increment_usage(phone):
    """Increment today's message count for a user."""
    today = str(date.today())
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        INSERT INTO usage (phone, msg_date, count) VALUES (?, ?, 1)
        ON CONFLICT(phone, msg_date) DO UPDATE SET count = count + 1
    """, (phone, today))
    conn.commit()
    conn.close()

def is_limit_reached(phone):
    """Check if user has hit the daily free limit."""
    return get_daily_count(phone) >= DAILY_FREE_LIMIT

# ============================================================
# CONVERSATION MEMORY FUNCTIONS
# ============================================================

def save_message(phone, role, content):
    """Save a single message to the DB."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        "INSERT INTO messages (phone, role, content) VALUES (?, ?, ?)",
        (phone, role, content)
    )
    conn.commit()
    conn.close()

def get_history(phone, limit=6):
    """
    Fetch last N message pairs for context.
    Keeping history short = lower cost + faster responses.
    """
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        SELECT role, content FROM messages
        WHERE phone = ?
        ORDER BY id DESC
        LIMIT ?
    """, (phone, limit))
    rows = c.fetchall()
    conn.close()
    # Reverse so oldest message comes first (correct order for OpenAI)
    return [{"role": r, "content": m} for r, m in reversed(rows)]

# ============================================================
# AI RESPONSE FUNCTION
# ============================================================

def get_ai_response(phone, user_message, user_name):
    """Call OpenAI with conversation history for context."""
    history = get_history(phone)

    system_prompt = (
        f"You are a helpful WhatsApp assistant for {BUSINESS_NAME}, "
        f"a small business in India. The customer's name is {user_name}. "
        "Reply in a friendly, concise way. Keep answers under 100 words. "
        "Use simple English. If asked about pricing or services, mention "
        "they can type 'price' or 'contact' for details."
    )

    messages = [{"role": "system", "content": system_prompt}]
    messages += history
    messages.append({"role": "user", "content": user_message})

    try:
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",   # Cheaper than GPT-4, good for support
            messages=messages,
            max_tokens=150,          # Keep short = save cost
            temperature=0.7
        )
        return response.choices[0].message.content.strip()

    except Exception as e:
        print(f"[OpenAI Error] {e}")
        return (
            "Sorry, I couldn't process that right now. "
            "Please try again or type *contact* to reach our team."
        )

# ============================================================
# LEAD CAPTURE — Multi-step onboarding
# ============================================================

# In-memory dict to track onboarding state
# (for production, store this in DB instead)
onboarding_state = {}

def handle_onboarding(phone, message):
    """
    Guide new users through name collection.
    Returns (reply_text, is_done).
    """
    state = onboarding_state.get(phone, "ask_name")

    if state == "ask_name":
        # We just asked for their name; this message IS the name
        name = message.strip().title()
        if len(name) < 2 or len(name) > 50:
            return "Please enter a valid name (2–50 characters).", False

        save_user(phone, name)
        onboarding_state.pop(phone, None)  # Done onboarding
        reply = (
            f"Nice to meet you, *{name}*! 🎉\n\n"
            + MENU_MESSAGE
        )
        return reply, True

    # Default: ask for name
    onboarding_state[phone] = "ask_name"
    return (
        f"👋 Welcome to *{BUSINESS_NAME}*!\n\n"
        "I'm your AI assistant. Before we begin, "
        "what's your name? 😊"
    ), False

# ============================================================
# PREDEFINED KEYWORD RESPONSES
# ============================================================

def get_keyword_response(message):
    """
    Check for known keywords and return a canned reply.
    Returns None if no keyword matched.
    """
    msg = message.lower().strip()

    greetings = ["hi", "hello", "hey", "hii", "helo", "namaste", "start"]
    if any(msg == g for g in greetings):
        return MENU_MESSAGE

    if "price" in msg or "pricing" in msg or "cost" in msg or "plan" in msg:
        return PRICING_MESSAGE

    if "about" in msg:
        return ABOUT_MESSAGE

    if "contact" in msg or "support" in msg or "help" in msg:
        return CONTACT_MESSAGE

    return None  # No keyword matched → fall through to AI

# ============================================================
# MAIN WEBHOOK — Twilio sends every WhatsApp message here
# ============================================================

@app.route("/webhook", methods=["POST"])
def webhook():
    """Handle incoming WhatsApp messages from Twilio."""
    incoming_msg = request.form.get("Body", "").strip()
    sender_phone = request.form.get("From", "")   # e.g. "whatsapp:+919XXXXXXXXX"

    resp = MessagingResponse()
    msg  = resp.message()

    # ── Step 1: Check if new user (lead capture) ──────────────
    user = get_user(sender_phone)

    if not user:
        # New user — start onboarding
        reply, onboarding_done = handle_onboarding(sender_phone, incoming_msg)
        msg.body(reply)
        return str(resp)

    if sender_phone in onboarding_state:
        # User is mid-onboarding (entering their name)
        reply, _ = handle_onboarding(sender_phone, incoming_msg)
        msg.body(reply)
        return str(resp)

    user_name = user[1] or "Friend"

    # ── Step 2: Check daily usage limit ───────────────────────
    if is_limit_reached(sender_phone):
        msg.body(UPGRADE_MESSAGE)
        return str(resp)

    # ── Step 3: Try keyword match first ───────────────────────
    keyword_reply = get_keyword_response(incoming_msg)
    if keyword_reply:
        increment_usage(sender_phone)
        msg.body(keyword_reply)
        return str(resp)

    # ── Step 4: Use AI for everything else ────────────────────
    save_message(sender_phone, "user", incoming_msg)
    ai_reply = get_ai_response(sender_phone, incoming_msg, user_name)
    save_message(sender_phone, "assistant", ai_reply)

    increment_usage(sender_phone)
    msg.body(ai_reply)
    return str(resp)

# ============================================================
# APP ENTRY POINT
# ============================================================

if __name__ == "__main__":
    init_db()   # Create DB tables on first run
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=debug_mode)