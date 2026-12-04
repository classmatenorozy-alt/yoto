import os
import re
import json
import random
import logging
import sqlite3
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ChatPermissions
)
from telegram.constants import ChatMemberStatus, ParseMode
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters
)

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
DB_PATH = os.getenv("DB_PATH", "/data/classmate.db")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Tehran")
WELCOME_DEFAULT = (
    "سلام {name} عزیز! 👋\n"
    "به گروه کلاس خوش اومدی 🎓\n"
    "قوانین رو از /rules بخون و امیدواریم کنار هم سال خوبی داشته باشیم."
)
RULES_DEFAULT = (
    "📌 قوانین گروه:\n"
    "۱) احترام به همه اعضا الزامی است.\n"
    "۲) از ارسال تبلیغات و پیام‌های تکراری خودداری کنید.\n"
    "۳) مطالب درسی را در موضوع مرتبط ارسال کنید.\n"
    "۴) اطلاعات شخصی دیگران را منتشر نکنید."
)

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO
)
log = logging.getLogger("ClassMate")


def db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY, value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS homework (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL, subject TEXT NOT NULL,
            description TEXT NOT NULL, due_date TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL, subject TEXT NOT NULL,
            exam_date TEXT NOT NULL, details TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS birthdays (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            name TEXT NOT NULL, month INTEGER NOT NULL, day INTEGER NOT NULL,
            UNIQUE(chat_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS warnings (
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS notified (
            item_key TEXT PRIMARY KEY, sent_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS stats (
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            messages INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_id, user_id)
        );
        """)


def setting(key, default=None):
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default
