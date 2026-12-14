import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ================== НАСТРОЙКИ ==================
BOT_TOKEN = "9210710917:AAE1Zq2uBS4gt0scDoWa73gZqzOArZUvm8s"
OWNER_ID = 9210710917
ADMIN_PASSWORD = "676269"
STATE_FILE = "state.json"

# Защищённые юзернеймы (без @, в lower) — на них команды НЕ действуют
PROTECTED_USERNAMES = {"itzrealdeadly", "cepbepc"}
# ===============================================

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

STATE = {
    "muted_users": {},
    "admin_authenticated": set(),
}


# ================== ЗАГРУЗКА/СОХРАНЕНИЕ ==================

def load_state():
    global STATE
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                STATE["muted_users"] = {
                    int(k): v for k, v in data.get("muted_users", {}).items()
                }
        except Exception as e:
            logger.error(f"state load error: {e}")


def save_state():
    try:
        data = {
            "muted_users": {str(k): v for k, v in STATE["muted_users"].items()},
        }
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"state save error: {e}")


def is_owner(update: Update) -> bool:
    return update.effective_user and update.effective_user.id == OWNER_ID


def is_admin(update: Update) -> bool:
    if not update.effective_user:
        return False
    if update.effective_user.id == OWNER_ID:
        return True
    return update.effective_user.id in STATE["admin_authenticated"]


def is_protected_user(user) -> bool:
    """True, если пользователь защищён (на него нельзя действовать)."""
    if not user:
        return False
    username = (getattr(user, "username", None) or "").lower()
    return username in PROTECTED_USERNAMES


def is_protected_id(user_id: int) -> bool:
    """Проверка по ID — ищем в замьюченных/кэше username."""
    info = STATE["muted_users"].get(user_id)
    if info:
        uname = (info.get("username") or "").lower()
        if uname in PROTECTED_USERNAMES:
            return True
    return False


PROTECTED_TEXT = "⛩️🥶 аккаунт не прдлежит этой команде🥶⛩️"


async def deny_if_protected(update: Update, target_user=None, target_id: int | None = None) -> bool:
    """Если цель защищена — отвечает отказом и возвращает True."""
    if target_user and is_protected_user(target_user):
        try:
            await update.message.reply_text(PROTECTED_TEXT)
        except Exception:
            pass
        return True
    if target_id and is_protected_id(target_id):
        try:
            await update.message.reply_text(PROTECTED_TEXT)
        except Exception:
            pass
        return True
    return False


def parse_duration(text: str) -> timedelta | None:
    m = re.fullmatch(r"(\d+)([smhd])", text.lower())
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2)
    return {
        "s": timedelta(seconds=n),
        "m": timedelta(minutes=n),
        "h": timedelta(hours=n),
        "d": timedelta(days=n),
    }[unit]


def is_muted_after(user_id: int, msg_date: datetime) -> bool:
    info = STATE["muted_users"].get(user_id)
    if not info:
        return False

    muted_at_str = info.get("muted_at")
    if not muted_at_str:
        return True

    try:
        muted_at = datetime.fromisoformat(muted_at_str)
    except Exception:
        return True

    msg_naive = msg_date.replace(tzinfo=None) if msg_date.tzinfo else msg_date
    muted_naive = muted_at.replace(tzinfo=None) if muted_at.tzinfo else muted_at
    return msg_naive > muted_naive


# ================== АДМИН-ПАНЕЛЬ ==================

def admin_panel_keyboard() -> InlineKeyboardMarkup:
    kb = [
        [InlineKeyboardButton("📋 Список замьюченных", callback_data="admin_mutelist")],
        [InlineKeyboardButton("🔊 Снять все муты", callback_data="admin_nomute")],
        [InlineKeyboardButton("🔥 Огонёк", callback_data="admin_ogonek")],
        [InlineKeyboardButton("🤬 Троллинг", callback_data="admin_troll")],
        [InlineKeyboardButton("🐺 Ауфф", callback_data="admin_ayff")],
        [InlineKeyboardButton("💥 Снос", callback_data="admin_snos")],
        [InlineKeyboardButton("🚪 Выйти из админки", callback_data="admin_logout")],
    ]
    return InlineKeyboardMarkup(kb)


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if is_owner(update) or is_admin(update):
        await update.message.reply_text(
            "🛠 <b>Админ-панель</b>\nВыбери действие:",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(),
        )
        return

    await update.message.reply_text("🔒 Введите пароль для доступа к админ-панели:")
    context.user_data["awaiting_admin_password"] = True


async def on_admin_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get("awaiting_admin_password"):
        return

    text = (update.message.text or "").strip()
    context.user_data["awaiting_admin_password"] = False

    if text == ADMIN_PASSWORD:
        STATE["admin_authenticated"].add(update.effective_user.id)
        await update.message.reply_text(
            "✅ Пароль верный. Добро пожаловать в <b>Админ-панель</b>!",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(),
        )
    else:
        await update.message.reply_text("❌ Неверный пароль.")


async def on_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if not is_admin(update):
        await query.edit_message_text("🔒 Нет доступа. Введите /admin")
        return

    data = query.data
    chat_id = update.effective_chat.id

    if data == "admin_mutelist":
        if not STATE["muted_users"]:
            await query.edit_message_text("📭 Список замьюченных пуст.")
            return
        lines = ["🔇 <b>Замьюченные:</b>"]
        for uid, info in STATE["muted_users"].items():
            name = info.get("full_name") or "—"
            uname = info.get("username")
            uname_str = f"@{uname}" if uname else "—"
            unmute_at = info.get("unmute_at")
            extra = f"\n  ⏰ до {unmute_at}" if unmute_at else ""
            lines.append(f"• <code>{uid}</code> — {name} ({uname_str}){extra}")
        await query.edit_message_text(
            "\n".join(lines),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(),
        )

    elif data == "admin_nomute":
        removed = len(STATE["muted_users"])
        STATE["muted_users"].clear()
        save_state()
        await query.edit_message_text(
            f"🔊 Снято мутов: <b>{removed}</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(),
        )

    elif data == "admin_ogonek":
        await query.edit_message_text("🔥 Запускаю атаку огнём...")
        await fire_attack(context, chat_id)

    elif data == "admin_troll":
        await query.edit_message_text("🤬 Троллинг запущен (10 сообщений)...")
        await troll_attack(context, chat_id, 10)

    elif data == "admin_ayff":
        await query.edit_message_text("🐺 Ауфф запущен...")
        await ayff_attack(context, chat_id)

    elif data == "admin_snos":
        await query.edit_message_text("💥 Запускаю снос...")
        await snos_attack(context, chat_id, count=10)

    elif data == "admin_logout":
        STATE["admin_authenticated"].discard(update.effective_user.id)
        await query.edit_message_text("🚪 Вы вышли из админ-панели.")


# ================== АТАКИ ==================

async def fire_attack(context: ContextTypes.DEFAULT_TYPE, chat_id: int):
    try:
        await context.bot.send_message(chat_id=chat_id, text="🔥🔥🔥 ОГОНЬ 🔥🔥🔥")
        await asyncio.sleep(0.2)
        await context.bot.send_message(chat_id=chat_id, text="🔥 Пылай! 🔥")
        await asyncio.sleep(0.2)
        await context.bot.send_message(chat_id=chat_id, text="🔥🔥🔥🔥🔥🔥🔥🔥")
    except Exception as e:
        logger.error(f"fire_attack error: {e}")


async def troll_attack(context: ContextTypes.DEFAULT_TYPE, chat_id: int, count: int = 10):
    count = max(1, min(count, 50))
    try:
        for i in range(count):
            await context.bot.send_message(
                chat_id=chat_id,
                text="🤬 мать твою так! 🤬",
            )
            await asyncio.sleep(0.3)
    except Exception as e:
        logger.error(f"troll_attack error: {e}")


async def ayff_attack(context: ContextTypes.DEFAULT_TYPE, chat_id: int):
    try:
        for i in range(100):
            await context.bot.send_message(
                chat_id=chat_id,
                text="ауфф👆🐺😈",
            )
            await asyncio.sleep(0.15)
    except Exception as e:
        logger.error(f"ayff_attack error: {e}")


async def snos_attack(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    count: int = 10,
    target_user_id: int | None = None,
):
    count = max(1, min(count, 50))

    try:
        await context.bot.send_message(chat_id=chat_id, text="💥💥💥 СНОС 💥💥💥")
        await asyncio.sleep(0.2)
        await context.bot.send_message(chat_id=chat_id, text="🧹 Удаляю сообщения...")
        await asyncio.sleep(0.2)
    except Exception as e:
        logger.error(f"snos visual error: {e}")

    deleted = 0
    try:
        for i in range(count):
            msg = await context.bot.send_message(
                chat_id=chat_id, text=f"💥 снос {i+1}/{count}"
            )
            await asyncio.sleep(0.1)
            try:
                await msg.delete()
                deleted += 1
            except Exception:
                pass
    except Exception as e:
        logger.error(f"snos delete error: {e}")

    if target_user_id:
        try:
            await context.bot.ban_chat_member(chat_id=chat_id, user_id=target_user_id)
            await asyncio.sleep(0.3)
            await context.bot.unban_chat_member(chat_id=chat_id, user_id=target_user_id)
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"👢 Пользователь <code>{target_user_id}</code> снесён (кик).",
                parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            logger.error(f"snos kick error: {e}")
            await context.bot.send_message(
                chat_id=chat_id, text=f"⚠️ Не удалось кикнуть: {e}"
            )

    await context.bot.send_message(
        chat_id=chat_id,
        text=f"💥 <b>СНОС завершён.</b> Удалено: <b>{deleted}</b>",
        parse_mode=ParseMode.HTML,
    )


# ================== .ogonek ==================

async def cmd_ogonek(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("🔒 Требуется пароль. Введите /admin")
        return
    chat_id = update.effective_chat.id
    await fire_attack(context, chat_id)


# ================== .troll ==================

async def cmd_troll(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("🔒 Требуется пароль. Введите /admin")
        return
    args = context.args or []
    count = 10
    if args:
        try:
            count = int(args[0])
        except ValueError:
            await update.message.reply_text("❌ Количество должно быть числом.")
            return
    chat_id = update.effective_chat.id
    await troll_attack(context, chat_id, count)


# ================== .ayff ==================

async def cmd_ayff(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("🔒 Требуется пароль. Введите /admin")
        return
    chat_id = update.effective_chat.id
    await ayff_attack(context, chat_id)


# ================== .snos ==================

async def cmd_snos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("🔒 Требуется пароль. Введите /admin")
        return

    args = context.args or []
    count = 10
    target_id = None

    for a in args:
        if a.isdigit():
            if count == 10:
                count = int(a)
            else:
                target_id = int(a)

    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        target_id = update.message.reply_to_message.from_user.id

    # Проверка защиты цели
    if target_id:
        if await deny_if_protected(update, target_id=target_id):
            return

    chat_id = update.effective_chat.id
    await snos_attack(context, chat_id, count=count, target_user_id=target_id)


# ================== .mute ==================

async def cmd_mute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message

    target = None
    duration = None
    args = context.args or []

    for a in args:
        d = parse_duration(a)
        if d:
            duration = d

    if message.reply_to_message and message.reply_to_message.from_user:
        target = message.reply_to_message.from_user
    elif args and args[0].startswith("@"):
        username = args[0].lstrip("@").lower()
        try:
            target = await context.bot.get_chat(f"@{username}")
        except Exception:
            await message.reply_text(f"❌ Не могу найти @{username}")
            return
    elif args and args[0].lower() == "id" and len(args) >= 2:
        try:
            uid = int(args[1])
            target = await context.bot.get_chat(uid)
        except Exception:
            await message.reply_text("❌ Не могу найти пользователя по ID")
            return
    else:
        await message.reply_text(
            "⚠️ Ответь на сообщение пользователя и напиши <code>.mute</code>\n"
            "или <code>.mute @username</code>\n"
            "Можно с длительностью: <code>.mute @username 10m</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    # Проверка защиты цели
    if await deny_if_protected(update, target_user=target):
        return

    if target.id == OWNER_ID:
        await message.reply_text("❌ Нельзя замьютить владельца.")
        return

    muted_at = datetime.utcnow()
    unmute_at = muted_at + duration if duration else None

    STATE["muted_users"][target.id] = {
        "username": getattr(target, "username", None),
        "full_name": getattr(target, "full_name", None),
        "muted_at": muted_at.isoformat(),
        "unmute_at": unmute_at.isoformat() if unmute_at else None,
    }
    save_state()

    if message.reply_to_message:
        try:
            await message.reply_to_message.delete()
        except Exception:
            pass

    try:
        await message.delete()
    except Exception:
        pass

    until_str = (
        f"\n⏰ Авторазмут: <code>{unmute_at.strftime('%H:%M:%S %d.%m.%Y')} UTC</code>"
        if unmute_at
        else ""
    )
    await context.bot.send_message(
        chat_id=message.chat.id,
        text=(
            f"🔇 <b>{target.full_name}</b> замьючен.\n"
            f"🗑 Все его сообщения <b>после этого момента</b> будут удаляться."
            f"{until_str}"
        ),
        parse_mode=ParseMode.HTML,
    )


# ================== .unmute ==================

async def cmd_unmute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    target = None

    if message.reply_to_message and message.reply_to_message.from_user:
        target = message.reply_to_message.from_user
    elif context.args and context.args[0].startswith("@"):
        username = context.args[0].lstrip("@").lower()
        for uid, info in STATE["muted_users"].items():
            if (info.get("username") or "").lower() == username:
                target = await context.bot.get_chat(uid)
                break
    elif context.args and context.args[0].lower() == "id" and len(context.args) >= 2:
        try:
            uid = int(context.args[1])
            target = await context.bot.get_chat(uid)
        except Exception:
            pass

    if not target:
        await message.reply_text(
            "⚠️ Ответь на сообщение или укажи <code>.unmute @username</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    if target.id in STATE["muted_users"]:
        STATE["muted_users"].pop(target.id)
        save_state()
        await context.bot.send_message(
            chat_id=message.chat.id,
            text=f"🔊 <b>{target.full_name}</b> размьючен.",
            parse_mode=ParseMode.HTML,
        )
    else:
        await message.reply_text("ℹ️ Пользователь не был замьючен.")

    try:
        await message.delete()
    except Exception:
        pass


# ================== .nomute ==================

async def cmd_nomute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    removed = len(STATE["muted_users"])
    STATE["muted_users"].clear()
    save_state()

    await update.message.reply_text(
        f"🔊 Снято мутов: <b>{removed}</b>",
        parse_mode=ParseMode.HTML,
    )


# ================== .spam ==================

async def cmd_spam(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "⚠️ Использование: <code>.spam текст количество</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    try:
        count = int(args[-1])
    except ValueError:
        await update.message.reply_text("❌ Количество должно быть числом.")
        return

    count = max(1, min(count, 50))
    text_body = " ".join(args[:-1])
    chat_id = update.effective_chat.id

    try:
        await update.message.delete()
    except Exception:
        pass

    for i in range(count):
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"{text_body} ({i+1}/{count})" if count > 1 else text_body,
        )
        await asyncio.sleep(0.3)


# ================== /mutelist ==================

async def cmd_mutelist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not STATE["muted_users"]:
        await update.message.reply_text("📭 Список замьюченных пуст.")
        return

    lines = ["🔇 <b>Замьюченные:</b>"]
    for uid, info in STATE["muted_users"].items():
        name = info.get("full_name") or "—"
        uname = info.get("username")
        uname_str = f"@{uname}" if uname else "—"
        unmute_at = info.get("unmute_at")
        extra = f"\n  ⏰ до {unmute_at}" if unmute_at else ""
        lines.append(f"• <code>{uid}</code> — {name} ({uname_str}){extra}")

    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


# ================== ФОНОВЫЙ АВТОРАЗМУТ ==================

async def auto_unmute_job(context: ContextTypes.DEFAULT_TYPE):
    now = datetime.utcnow()
    changed = False

    for uid in list(STATE["muted_users"].keys()):
        info = STATE["muted_users"][uid]
        unmute_at_str = info.get("unmute_at")
        if not unmute_at_str:
            continue
        try:
            unmute_at = datetime.fromisoformat(unmute_at_str)
        except Exception:
            continue

        if now >= unmute_at.replace(tzinfo=None):
            name = info.get("full_name") or str(uid)
            STATE["muted_users"].pop(uid)
            changed = True
            try:
                await context.bot.send_message(
                    chat_id=OWNER_ID,
                    text=f"🔊 <b>Авторазмут:</b> {name} (<code>{uid}</code>)",
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                pass

    if changed:
        save_state()


# ================== АВТОУДАЛЕНИЕ ==================

async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or not msg.from_user:
        return

    if context.user_data.get("awaiting_admin_password"):
        await on_admin_password(update, context)
        return

    user_id = msg.from_user.id

    if not is_owner(update):
        if is_muted_after(user_id, msg.date) and not is_protected_user(msg.from_user):
            try:
                await msg.delete()
                logger.info(f"Удалено сообщение от замьюченного {user_id}")
            except Exception as e:
                logger.error(f"delete error: {e}")
            return

        try:
            await context.bot.send_message(
                chat_id=OWNER_ID,
                text=(
                    f"📩 <b>Новое сообщение от {msg.from_user.mention_html()}</b>\n"
                    f"🆔 <code>{user_id}</code>\n"
                    f"💬 <code>{msg.text or msg.caption or '<медиа>'}</code>"
                ),
                parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            logger.error(f"forward error: {e}")
        return


async def on_edited(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.edited_message
    if not msg or not msg.from_user:
        return

    if (
        not is_owner(update)
        and is_muted_after(msg.from_user.id, msg.date)
        and not is_protected_user(msg.from_user)
    ):
        try:
            await msg.delete()
        except Exception:
            pass


# ================== /start ==================

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 <b>ЛС-бот автоматизации</b>\n\n"
        "<b>Команды (всем):</b>\n"
        ".mute — ответом → замьютить\n"
        ".mute @username — по юзернейму\n"
        ".mute @username 10m — на 10 минут\n"
        ".unmute — ответом / @username\n"
        ".nomute — снять все муты\n"
        ".spam текст N — спам\n"
        "/mutelist — список замьюченных\n\n"
        "<b>Команды с паролем:</b>\n"
        ".ogonek — атака огнём\n"
        ".troll N — маты N раз\n"
        ".ayff — 100× ауфф\n"
        ".snos N [id] — визуальный снос + удаление + кик\n\n"
        "<b>Админ-панель:</b>\n"
        "/admin — вход по паролю\n",
        parse_mode=ParseMode.HTML,
    )


# ================== ЗАПУСК ==================

def main():
    load_state()

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CommandHandler("mutelist", cmd_mutelist))
    app.add_handler(CommandHandler("mute", cmd_mute))
    app.add_handler(CommandHandler("unmute", cmd_unmute))
    app.add_handler(CommandHandler("nomute", cmd_nomute))
    app.add_handler(CommandHandler("spam", cmd_spam))
    app.add_handler(CommandHandler("ogonek", cmd_ogonek))
    app.add_handler(CommandHandler("troll", cmd_troll))
    app.add_handler(CommandHandler("ayff", cmd_ayff))
    app.add_handler(CommandHandler("snos", cmd_snos))

    app.add_handler(CallbackQueryHandler(on_admin_callback, pattern="^admin_"))
    app.add_handler(MessageHandler(filters.UpdateType.EDITED_MESSAGE, on_edited))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, on_message))

    app.job_queue.run_repeating(auto_unmute_job, interval=30, first=10)

    print("🚀 Бот запущен. Ctrl+C — стоп.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
