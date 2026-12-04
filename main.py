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
