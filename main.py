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


def set_setting(key, value):
    with db() as c:
        c.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value)
        )


def is_owner(user_id):
    return OWNER_ID != 0 and user_id == OWNER_ID


async def is_group_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat:
        return False
    if is_owner(user.id):
        return True
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
        return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    except Exception:
        return False


async def owner_only(update, context):
    if not update.effective_user or not is_owner(update.effective_user.id):
        if update.effective_message:
            await update.effective_message.reply_text("⛔ این بخش فقط برای مالک اصلی ربات است.")
        return False
    return True


def parse_date(value):
    return datetime.strptime(value, "%Y-%m-%d").date()


def help_text():
    return (
        "🎓 <b>راهنمای ClassMate</b>\n\n"
        "<b>عمومی</b>\n"
        "/start - معرفی ربات\n/rules - قوانین گروه\n"
        "/homework - تکالیف ثبت‌شده\n/exams - امتحانات پیش‌رو\n"
        "/birthday - ثبت تولد (اختیاری)\n"
        "/lottery - راهنمای قرعه‌کشی\n\n"
        "<b>مدیریت گروه</b> (ادمین گروه)\n"
        "/setrules متن قوانین\n/setwelcome متن خوش‌آمد\n"
        "/addhomework درس | توضیح | YYYY-MM-DD\n"
        "/addexam درس | YYYY-MM-DD | توضیحات اختیاری\n"
        "/warn با ریپلای به پیام کاربر\n/mute با ریپلای و مدت دقیقه\n"
        "/unmute با ریپلای به پیام کاربر\n\n"
        "<b>مالک ربات</b>\n/admin - پنل مالک\n/broadcast متن - پیام به گروه‌های ثبت‌شده\n"
        "/stats - آمار کلی ربات"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if update.effective_chat.type == "private":
        await msg.reply_text(
            "سلام! من ClassMate هستم 🎓\n"
            "برای فعال‌سازی، من را به گروه کلاس اضافه کن و دسترسی‌های لازم را بده.\n\n"
            "برای راهنما /help را بزن."
        )
    else:
        await msg.reply_text("سلام! من ClassMate هستم 🎓\nبرای دیدن امکانات /help را بزن.")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(help_text(), parse_mode=ParseMode.HTML)


async def welcome(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    template = setting(f"welcome:{chat_id}", WELCOME_DEFAULT)
    for member in update.effective_message.new_chat_members:
        if member.is_bot:
            continue
        safe_name = member.first_name.replace("<", "").replace(">", "")
        text = template.replace("{name}", safe_name)
        await update.effective_message.reply_text(text)


async def rules(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await update.effective_message.reply_text(
        setting(f"rules:{chat_id}", RULES_DEFAULT)
    )


async def setrules(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update, context):
        return await update.effective_message.reply_text("⛔ فقط مدیران گروه می‌توانند قوانین را تغییر دهند.")
    text = " ".join(context.args).strip()
    if not text:
        return await update.effective_message.reply_text("روش استفاده:\n/setrules متن قوانین")
    set_setting(f"rules:{update.effective_chat.id}", text[:3500])
    await update.effective_message.reply_text("✅ قوانین گروه به‌روزرسانی شد.")


async def setwelcome(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update, context):
        return await update.effective_message.reply_text("⛔ فقط مدیران گروه می‌توانند پیام خوش‌آمد را تغییر دهند.")
    text = " ".join(context.args).strip()
    if not text:
        return await update.effective_message.reply_text(
            "روش استفاده:\n/setwelcome سلام {name} عزیز! به کلاس خوش اومدی 🎓"
        )
    set_setting(f"welcome:{update.effective_chat.id}", text[:1500])
    await update.effective_message.reply_text("✅ پیام خوش‌آمد تغییر کرد.\nبرای نام کاربر از {name} استفاده کن.")


async def addhomework(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update, context):
        return await update.effective_message.reply_text("⛔ فقط مدیران گروه.")
    raw = " ".join(context.args)
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) != 3:
        return await update.effective_message.reply_text(
            "روش استفاده:\n/addhomework ریاضی | حل تمرین صفحه ۲۰ | 2026-12-10"
        )
    subject, description, due = parts
    try:
        due_date = parse_date(due)
    except ValueError:
        return await update.effective_message.reply_text("❌ تاریخ باید به شکل YYYY-MM-DD باشد.")
    with db() as c:
        c.execute(
            "INSERT INTO homework(chat_id,subject,description,due_date,created_at) VALUES(?,?,?,?,?)",
            (update.effective_chat.id, subject, description, due_date.isoformat(), datetime.now().isoformat())
        )
    await update.effective_message.reply_text(f"✅ تکلیف «{subject}» برای {due} ثبت شد.")


async def homework(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with db() as c:
        rows = c.execute(
            "SELECT * FROM homework WHERE chat_id=? AND due_date>=? ORDER BY due_date LIMIT 20",
            (update.effective_chat.id, date.today().isoformat())
        ).fetchall()
    if not rows:
        return await update.effective_message.reply_text("📚 تکلیف ثبت‌شده‌ای وجود ندارد.")
    lines = ["📚 <b>تکالیف پیش‌رو</b>\n"]
    for r in rows:
        lines.append(f"• <b>{r['subject']}</b> — {r['description']}\n  📅 {r['due_date']}")
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def addexam(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update, context):
        return await update.effective_message.reply_text("⛔ فقط مدیران گروه.")
    parts = [p.strip() for p in " ".join(context.args).split("|")]
    if len(parts) < 2 or len(parts) > 3:
        return await update.effective_message.reply_text(
            "روش استفاده:\n/addexam ریاضی | 2026-12-15 | فصل ۱ تا ۴"
        )
    subject, exam_date = parts[0], parts[1]
    details = parts[2] if len(parts) == 3 else ""
    try:
        d = parse_date(exam_date)
    except ValueError:
        return await update.effective_message.reply_text("❌ تاریخ باید به شکل YYYY-MM-DD باشد.")
    with db() as c:
        c.execute(
            "INSERT INTO exams(chat_id,subject,exam_date,details) VALUES(?,?,?,?)",
            (update.effective_chat.id, subject, d.isoformat(), details)
        )
    await update.effective_message.reply_text(f"✅ امتحان «{subject}» در تاریخ {exam_date} ثبت شد.")


async def exams(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with db() as c:
        rows = c.execute(
            "SELECT * FROM exams WHERE chat_id=? AND exam_date>=? ORDER BY exam_date LIMIT 20",
            (update.effective_chat.id, date.today().isoformat())
        ).fetchall()
    if not rows:
        return await update.effective_message.reply_text("🗓 امتحان پیش‌رویی ثبت نشده.")
    today = date.today()
    lines = ["🗓 <b>تقویم امتحانات</b>\n"]
    for r in rows:
        days = (parse_date(r["exam_date"]) - today).days
        when = "امروز" if days == 0 else f"{days} روز دیگر"
        extra = f"\n  📝 {r['details']}" if r["details"] else ""
        lines.append(f"• <b>{r['subject']}</b>\n  📅 {r['exam_date']} — ⏳ {when}{extra}")
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def birthday(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if len(args) != 1 or not re.fullmatch(r"\d{2}-\d{2}", args[0]):
        return await update.effective_message.reply_text(
            "🎂 ثبت تولد اختیاری:\n/birthday DD-MM\nمثال: /birthday 16-09\n"
            "ماه و روز را به تقویم میلادی و با قالب DD-MM وارد کن."
        )
    day, month = map(int, args[0].split("-"))
    try:
        date(2024, month, day)
    except ValueError:
        return await update.effective_message.reply_text("❌ تاریخ معتبر نیست.")
    user = update.effective_user
    with db() as c:
        c.execute(
            "INSERT INTO birthdays(chat_id,user_id,name,month,day) VALUES(?,?,?,?,?) "
            "ON CONFLICT(chat_id,user_id) DO UPDATE SET name=excluded.name,month=excluded.month,day=excluded.day",
            (update.effective_chat.id, user.id, user.first_name[:80], month, day)
        )
    await update.effective_message.reply_text("✅ تولدت ثبت شد! ثبت تاریخ تولد کاملاً اختیاری است.")


async def lottery(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update, context):
        return await update.effective_message.reply_text("⛔ اجرای قرعه‌کشی فقط برای مدیران گروه است.")
    if not context.args or not context.args[0].isdigit():
        return await update.effective_message.reply_text("روش استفاده: /lottery تعداد_برنده\nمثال: /lottery 2\nشرکت‌کنندگان: اعضایی هستند که در ۳۰ روز گذشته در گروه پیام داده‌اند.")
    count = int(context.args[0])
    if not 1 <= count <= 10:
        return await update.effective_message.reply_text("تعداد برنده باید بین ۱ تا ۱۰ باشد.")
    chat_id = update.effective_chat.id
    with db() as c:
        rows = c.execute(
            "SELECT user_id, MAX(messages) AS messages FROM stats WHERE chat_id=? GROUP BY user_id HAVING messages>0",
            (chat_id,)
        ).fetchall()
    participants = [r["user_id"] for r in rows]
    if len(participants) < count:
        return await update.effective_message.reply_text("تعداد شرکت‌کنندگان فعال برای این قرعه‌کشی کافی نیست.")
    winners = random.SystemRandom().sample(participants, count)
    names = []
    for uid in winners:
        try:
            member = await context.bot.get_chat_member(chat_id, uid)
            names.append(f"🏆 {member.user.full_name}")
        except Exception:
            names.append(f"🏆 عضو با شناسه {uid}")
    await update.effective_message.reply_text(
        "🎉 <b>نتیجه قرعه‌کشی</b>\n\n" + "\n".join(names),
        parse_mode=ParseMode.HTML
    )


async def warn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update, context):
        return
    msg = update.effective_message
    if not msg.reply_to_message or not msg.reply_to_message.from_user:
        return await msg.reply_text("برای اخطار، روی پیام کاربر ریپلای کن و /warn بزن.")
    target = msg.reply_to_message.from_user
    if target.is_bot or is_owner(target.id):
        return await msg.reply_text("این کاربر قابل اخطار نیست.")
    with db() as c:
        c.execute(
            "INSERT INTO warnings(chat_id,user_id,count) VALUES(?,?,1) "
            "ON CONFLICT(chat_id,user_id) DO UPDATE SET count=count+1",
            (update.effective_chat.id, target.id)
        )
        count = c.execute(
            "SELECT count FROM warnings WHERE chat_id=? AND user_id=?",
            (update.effective_chat.id, target.id)
        ).fetchone()["count"]
    await msg.reply_text(f"⚠️ به {target.full_name} اخطار داده شد. ({count}/3)")
    if count >= 3:
        await msg.reply_text("این کاربر به ۳ اخطار رسیده است. مدیران می‌توانند درباره محدودیت او تصمیم بگیرند.")


async def mute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update, context):
        return
    msg = update.effective_message
    if not msg.reply_to_message or not msg.reply_to_message.from_user:
        return await msg.reply_text("روی پیام کاربر ریپلای کن: /mute 10")
    if not context.args or not context.args[0].isdigit():
        return await msg.reply_text("مدت را به دقیقه وارد کن؛ مثال /mute 10")
    minutes = min(int(context.args[0]), 10080)
    target = msg.reply_to_message.from_user
    if is_owner(target.id):
        return await msg.reply_text("مالک ربات قابل محدودسازی نیست.")
    until = datetime.now(ZoneInfo(TIMEZONE)) + timedelta(minutes=minutes)
    try:
        await context.bot.restrict_chat_member(
            update.effective_chat.id, target.id,
            permissions=ChatPermissions(can_send_messages=False),
            until_date=until
        )
        await msg.reply_text(f"🔇 {target.full_name} به مدت {minutes} دقیقه محدود شد.")
    except Exception as e:
        log.warning("mute failed: %s", e)
        await msg.reply_text("❌ نتونستم کاربر رو محدود کنم. مطمئن شو ربات دسترسی ادمین دارد.")


async def unmute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_group_admin(update, context):
        return
    msg = update.effective_message
    if not msg.reply_to_message or not msg.reply_to_message.from_user:
        return await msg.reply_text("برای رفع محدودیت روی پیام کاربر ریپلای کن و /unmute بزن.")
    target = msg.reply_to_message.from_user
    try:
        await context.bot.restrict_chat_member(
            update.effective_chat.id, target.id,
            permissions=ChatPermissions(
                can_send_messages=True, can_send_audios=True,
                can_send_documents=True, can_send_photos=True,
                can_send_videos=True, can_send_video_notes=True,
                can_send_voice_notes=True, can_send_polls=True,
                can_send_other_messages=True, can_add_web_page_previews=True
            )
        )
        await msg.reply_text(f"🔊 محدودیت {target.full_name} برداشته شد.")
    except Exception:
        await msg.reply_text("❌ عملیات ناموفق بود؛ دسترسی ادمین ربات را بررسی کن.")


def panel_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 داشبورد", callback_data="owner:dashboard")],
        [InlineKeyboardButton("👥 گروه‌های ثبت‌شده", callback_data="owner:groups"),
         InlineKeyboardButton("📚 امور آموزشی", callback_data="owner:education")],
        [InlineKeyboardButton("🛡 مدیریت و تنظیمات", callback_data="owner:management"),
         InlineKeyboardButton("🎂 تولدها و قرعه‌کشی", callback_data="owner:community")],
        [InlineKeyboardButton("📣 پیام همگانی", callback_data="owner:broadcast_help"),
         InlineKeyboardButton("⚙️ وضعیت ربات", callback_data="owner:status")],
        [InlineKeyboardButton("📖 راهنمای دستورات", callback_data="owner:help")],
    ])


async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await owner_only(update, context):
        return
    await update.effective_message.reply_text(
        "👑 پنل مدیریت ClassMate\n\n"
        "تمام بخش‌های این پنل فقط برای مالک اصلی ربات در دسترس هستند.\n"
        "برای شروع یکی از بخش‌ها را انتخاب کن:",
        reply_markup=panel_keyboard()
    )


async def panel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_owner(q.from_user.id):
        return await q.edit_message_text("⛔ این پنل فقط برای مالک اصلی ربات است.")

    data = q.data
    if data == "owner:home":
        return await q.edit_message_text(
            "👑 پنل مدیریت ClassMate\n\nیک بخش را انتخاب کن:",
            reply_markup=panel_keyboard()
        )

    if data == "owner:dashboard":
        with db() as c:
            groups = c.execute("SELECT COUNT(DISTINCT chat_id) n FROM stats").fetchone()["n"]
            users = c.execute("SELECT COUNT(DISTINCT user_id) n FROM stats").fetchone()["n"]
            messages = c.execute("SELECT COALESCE(SUM(messages),0) n FROM stats").fetchone()["n"]
            homework_count = c.execute("SELECT COUNT(*) n FROM homework").fetchone()["n"]
            exam_count = c.execute("SELECT COUNT(*) n FROM exams").fetchone()["n"]
        text = (
            "📊 داشبورد ClassMate\n\n"
            f"👥 گروه‌های دارای فعالیت: {groups}\n"
            f"🙋 کاربران ثبت‌شده: {users}\n"
            f"💬 پیام‌های ثبت‌شده: {messages}\n"
            f"📚 تکالیف ثبت‌شده: {homework_count}\n"
            f"📝 امتحانات ثبت‌شده: {exam_count}\n\n"
            "توجه: آمار پیام‌ها از زمان فعال‌شدن قابلیت ثبت آمار محاسبه می‌شود."
        )
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 به‌روزرسانی", callback_data="owner:dashboard")],
            [InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")]
        ]))

    if data == "owner:groups":
        with db() as c:
            rows = c.execute("SELECT DISTINCT chat_id FROM stats ORDER BY chat_id DESC LIMIT 30").fetchall()
        if not rows:
            text = "👥 هنوز گروهی در آمار ربات ثبت نشده است.\nبرای ثبت گروه، ربات باید در آن گروه پیام دریافت کند."
            keyboard = [[InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")]]
        else:
            text = "👥 گروه‌های دارای فعالیت\nیک گروه را برای مشاهده اطلاعات انتخاب کن:"
            keyboard = []
            for row in rows:
                chat_id = row["chat_id"]
                try:
                    chat = await context.bot.get_chat(chat_id)
                    title = chat.title or str(chat_id)
                except Exception:
                    title = f"گروه {chat_id}"
                keyboard.append([InlineKeyboardButton(title[:45], callback_data=f"owner:group:{chat_id}")])
            keyboard.append([InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")])
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))

    if data.startswith("owner:group:"):
        try:
            chat_id = int(data.rsplit(":", 1)[1])
        except ValueError:
            return await q.edit_message_text("شناسه گروه معتبر نیست.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 گروه‌ها", callback_data="owner:groups")]]))
        with db() as c:
            members = c.execute("SELECT COUNT(*) n FROM stats WHERE chat_id=?", (chat_id,)).fetchone()["n"]
            messages = c.execute("SELECT COALESCE(SUM(messages),0) n FROM stats WHERE chat_id=?", (chat_id,)).fetchone()["n"]
            hw = c.execute("SELECT COUNT(*) n FROM homework WHERE chat_id=?", (chat_id,)).fetchone()["n"]
            exams_count = c.execute("SELECT COUNT(*) n FROM exams WHERE chat_id=?", (chat_id,)).fetchone()["n"]
            warnings_count = c.execute("SELECT COUNT(*) n FROM warnings WHERE chat_id=?", (chat_id,)).fetchone()["n"]
        try:
            chat = await context.bot.get_chat(chat_id)
            title = chat.title or str(chat_id)
        except Exception:
            title = str(chat_id)
        text = (f"👥 اطلاعات گروه: {title}\nشناسه: {chat_id}\n\n"
                f"🙋 کاربران ثبت‌شده: {members}\n💬 پیام‌ها: {messages}\n"
                f"📚 تکالیف: {hw}\n📝 امتحانات: {exams_count}\n⚠️ کاربران دارای اخطار: {warnings_count}\n\n"
                "برای تغییر قوانین و پیام خوش‌آمد، از دستورات مدیریتی داخل همان گروه استفاده کن.")
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📚 تکالیف گروه", callback_data=f"owner:group_homework:{chat_id}"),
             InlineKeyboardButton("📝 امتحانات گروه", callback_data=f"owner:group_exams:{chat_id}")],
            [InlineKeyboardButton("🔙 فهرست گروه‌ها", callback_data="owner:groups")],
            [InlineKeyboardButton("🏠 منوی اصلی", callback_data="owner:home")]
        ]))

    if data.startswith("owner:group_homework:") or data.startswith("owner:group_exams:"):
        kind, chat_id_text = data.split(":")[1], data.rsplit(":", 1)[1]
        try:
            chat_id = int(chat_id_text)
        except ValueError:
            return await q.edit_message_text("شناسه گروه معتبر نیست.")
        table = "homework" if kind == "group_homework" else "exams"
        date_col = "due_date" if table == "homework" else "exam_date"
        with db() as c:
            rows = c.execute(f"SELECT * FROM {table} WHERE chat_id=? ORDER BY {date_col} LIMIT 15", (chat_id,)).fetchall()
        heading = "📚 تکالیف گروه" if table == "homework" else "📝 امتحانات گروه"
        if not rows:
            body = "موردی برای نمایش ثبت نشده است."
        elif table == "homework":
            body = "\n\n".join(f"#{r['id']} | {r['subject']}\n{r['description']}\n📅 {r['due_date']}" for r in rows)
        else:
            body = "\n\n".join(f"#{r['id']} | {r['subject']}\n📅 {r['exam_date']}\n{r['details']}" for r in rows)
        return await q.edit_message_text(f"{heading}\nگروه: {chat_id}\n\n{body}", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 اطلاعات گروه", callback_data=f"owner:group:{chat_id}")],
            [InlineKeyboardButton("🏠 منوی اصلی", callback_data="owner:home")]
        ]))

    if data == "owner:education":
        with db() as c:
            hw = c.execute("SELECT COUNT(*) n FROM homework").fetchone()["n"]
            exams_count = c.execute("SELECT COUNT(*) n FROM exams").fetchone()["n"]
            upcoming_hw = c.execute("SELECT COUNT(*) n FROM homework WHERE due_date>=?", (date.today().isoformat(),)).fetchone()["n"]
            upcoming_exams = c.execute("SELECT COUNT(*) n FROM exams WHERE exam_date>=?", (date.today().isoformat(),)).fetchone()["n"]
        text = ("📚 امور آموزشی\n\n" f"کل تکالیف: {hw} | پیش‌رو: {upcoming_hw}\n"
                f"کل امتحانات: {exams_count} | پیش‌رو: {upcoming_exams}\n\n"
                "برای ثبت مورد جدید از دستورات /addhomework و /addexam در گروه استفاده کن.")
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("👥 انتخاب گروه", callback_data="owner:groups")],
            [InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")]
        ]))

    if data == "owner:management":
        text = ("🛡 مدیریت و تنظیمات\n\n"
                "دستورات مدیریتی موجود: /setrules ، /setwelcome ، /warn ، /mute و /unmute\n\n"
                "این دستورات باید در گروه هدف اجرا شوند. این پنل فقط در اختیار مالک ربات است؛ مجوزهای مدیران گروه برای دستورات گروهی همچنان طبق وضعیت ادمین تلگرام بررسی می‌شود.")
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("👥 گروه‌ها", callback_data="owner:groups")],
            [InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")]
        ]))

    if data == "owner:community":
        with db() as c:
            birthdays = c.execute("SELECT COUNT(*) n FROM birthdays").fetchone()["n"]
            warned = c.execute("SELECT COUNT(*) n FROM warnings WHERE count>0").fetchone()["n"]
        text = ("🎂 تولدها و قرعه‌کشی\n\n" f"تولدهای ثبت‌شده: {birthdays}\n"
                f"کاربران دارای اخطار: {warned}\n\n"
                "قرعه‌کشی با دستور /lottery تعداد_برنده در گروه اجرا می‌شود. شرکت‌کنندگان فعلی بر اساس آمار ذخیره‌شده انتخاب می‌شوند.")
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("👥 گروه‌ها", callback_data="owner:groups")],
            [InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")]
        ]))

    if data == "owner:broadcast_help":
        return await q.edit_message_text(
            "📣 ارسال پیام همگانی\n\nبرای ارسال پیام به گروه‌هایی که در آمار ثبت شده‌اند، دستور زیر را بفرست:\n/broadcast متن پیام\n\nقبل از ارسال، متن را بررسی کن؛ این پیام برای همه گروه‌های ثبت‌شده فرستاده می‌شود.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")]])
        )

    if data == "owner:help":
        return await q.edit_message_text(help_text(), parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")]]))

    if data == "owner:status":
        db_ok = True
        try:
            with db() as c:
                c.execute("SELECT 1").fetchone()
        except Exception:
            db_ok = False
        job_queue = context.application.job_queue is not None
        text = ("⚙️ وضعیت ربات\n\n"
                f"پایگاه داده SQLite: {'✅ در دسترس' if db_ok else '❌ خطا'}\n"
                f"زمان‌بندی یادآورها: {'✅ فعال' if job_queue else '⚠️ غیرفعال (JobQueue نصب نیست)'}\n"
                f"منطقه زمانی: {TIMEZONE}\n"
                f"شناسه مالک تنظیم‌شده: {'✅' if OWNER_ID > 0 else '❌'}")
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 به‌روزرسانی", callback_data="owner:status")],
            [InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")]
        ]))

    return await q.edit_message_text("این گزینه شناخته نشد.", reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 منوی اصلی", callback_data="owner:home")]
    ]))


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await owner_only(update, context):
        return
    text = " ".join(context.args).strip()
    if not text:
        return await update.effective_message.reply_text("روش استفاده: /broadcast متن پیام")
    with db() as c:
        chats = [r["chat_id"] for r in c.execute("SELECT DISTINCT chat_id FROM stats").fetchall()]
    success, failed = 0, 0
    for chat_id in chats:
        try:
            await context.bot.send_message(chat_id, text)
            success += 1
        except Exception:
            failed += 1
    await update.effective_message.reply_text(f"📣 ارسال تمام شد.\nموفق: {success}\nناموفق: {failed}")


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await owner_only(update, context):
        return
    with db() as c:
        users = c.execute("SELECT COUNT(DISTINCT user_id) n FROM stats").fetchone()["n"]
        groups = c.execute("SELECT COUNT(DISTINCT chat_id) n FROM stats").fetchone()["n"]
        messages = c.execute("SELECT COALESCE(SUM(messages),0) n FROM stats").fetchone()["n"]
    await update.effective_message.reply_text(
        f"📊 آمار کلی\nگروه‌ها: {groups}\nکاربران: {users}\nپیام‌های ثبت‌شده: {messages}"
    )


async def track_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    user = update.effective_user
    chat = update.effective_chat
    if not msg or not user or user.is_bot or chat.type == "private":
        return
    with db() as c:
        c.execute(
            "INSERT INTO stats(chat_id,user_id,messages) VALUES(?,?,1) "
            "ON CONFLICT(chat_id,user_id) DO UPDATE SET messages=messages+1",
            (chat.id, user.id)
        )


async def daily_reminders(context: ContextTypes.DEFAULT_TYPE):
    now = datetime.now(ZoneInfo(TIMEZONE)).date()
    with db() as c:
        exams_rows = c.execute(
            "SELECT * FROM exams WHERE exam_date>=? AND exam_date<=?",
            (now.isoformat(), (now + timedelta(days=7)).isoformat())
        ).fetchall()
        birthday_rows = c.execute(
            "SELECT * FROM birthdays WHERE month=? AND day=?",
            (now.month, now.day)
        ).fetchall()

    for exam in exams_rows:
        exam_day = parse_date(exam["exam_date"])
        days = (exam_day - now).days
        if days not in (0, 1, 7):
            continue
        key = f"exam:{exam['id']}:{now.isoformat()}"
        with db() as c:
            already = c.execute("SELECT 1 FROM notified WHERE item_key=?", (key,)).fetchone()
            if already:
                continue
            c.execute("INSERT INTO notified(item_key,sent_at) VALUES(?,?)", (key, datetime.now().isoformat()))
        when = "امروز" if days == 0 else f"{days} روز دیگر"
        try:
            await context.bot.send_message(
                exam["chat_id"],
                f"⏰ یادآوری امتحان\nدرس: {exam['subject']}\nزمان: {when}\nتاریخ: {exam['exam_date']}\n{exam['details']}"
            )
        except Exception as e:
            log.warning("exam reminder failed: %s", e)

    for b in birthday_rows:
        key = f"birthday:{b['chat_id']}:{b['user_id']}:{now.year}"
        with db() as c:
            already = c.execute("SELECT 1 FROM notified WHERE item_key=?", (key,)).fetchone()
            if already:
                continue
            c.execute("INSERT INTO notified(item_key,sent_at) VALUES(?,?)", (key, datetime.now().isoformat()))
        try:
            await context.bot.send_message(b["chat_id"], f"🎂 تولدت مبارک {b['name']} عزیز! 🥳\nبرات سالی پر از اتفاق‌های خوب آرزو می‌کنیم.")
        except Exception as e:
            log.warning("birthday message failed: %s", e)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.exception("Unhandled exception", exc_info=context.error)


def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN is missing. Set it in Railway Variables.")
    if OWNER_ID <= 0:
        raise RuntimeError("OWNER_ID is missing or invalid. Set your numeric Telegram user ID.")
    init_db()

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("rules", rules))
    app.add_handler(CommandHandler("setrules", setrules))
    app.add_handler(CommandHandler("setwelcome", setwelcome))
    app.add_handler(CommandHandler("addhomework", addhomework))
    app.add_handler(CommandHandler("homework", homework))
    app.add_handler(CommandHandler("addexam", addexam))
    app.add_handler(CommandHandler("exams", exams))
    app.add_handler(CommandHandler("birthday", birthday))
    app.add_handler(CommandHandler("lottery", lottery))
    app.add_handler(CommandHandler("warn", warn))
    app.add_handler(CommandHandler("mute", mute))
    app.add_handler(CommandHandler("unmute", unmute))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("broadcast", broadcast))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CallbackQueryHandler(panel_callback, pattern=r"^owner:"))

    app.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome))
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & ~filters.COMMAND, track_messages))
    app.add_error_handler(error_handler)

    if app.job_queue:
        app.job_queue.run_daily(
            daily_reminders,
            time=time(hour=8, minute=0, tzinfo=ZoneInfo(TIMEZONE)),
            name="daily_reminders"
        )
    else:
        log.warning("JobQueue unavailable; install python-telegram-bot[job-queue].")

    log.info("ClassMate Bot started.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
