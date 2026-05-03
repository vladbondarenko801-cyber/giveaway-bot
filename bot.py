import os
import json
import random
import logging
from pathlib import Path
from datetime import datetime

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, ReplyKeyboardRemove
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler
)
from telegram.constants import ParseMode

# ── НАСТРОЙКИ ──────────────────────────────────────────────────
BOT_TOKEN = "8488559535:AAHGx-f3g3Xk5KSpxr3uXpxQhEzsrSASBi8"
OWNER_ID  = 7814917590

# ── ХРАНИЛИЩЕ ──────────────────────────────────────────────────
DATA_FILE = Path("/data/giveaways.json") if Path("/data").exists() else Path("giveaways.json")

def load_data():
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text())
    return {"giveaways": {}, "next_id": 1}

def save_data(data):
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2))

logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
log = logging.getLogger(__name__)

# ── СОСТОЯНИЯ ДЛЯ СОЗДАНИЯ РОЗЫГРЫША ───────────────────────────
WAIT_TEXT, WAIT_CHANNEL, WAIT_BUTTON = range(3)

# ── ГЛАВНОЕ МЕНЮ ───────────────────────────────────────────────
def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎁 Создать розыгрыш",   callback_data="create")],
        [InlineKeyboardButton("📊 Активные розыгрыши", callback_data="active")],
        [InlineKeyboardButton("🏆 Подвести итоги",     callback_data="finish_list")],
        [InlineKeyboardButton("📜 История",            callback_data="history")],
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        # Если кто-то посторонний пишет боту — игнор
        return
    await update.message.reply_text(
        "👋 Привет! Это бот для розыгрышей.\n\n"
        "Выбери действие:",
        reply_markup=main_menu()
    )

# ── НАЖАТИЯ В МЕНЮ ─────────────────────────────────────────────
async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.from_user.id != OWNER_ID:
        return ConversationHandler.END

    action = query.data

    # ── СОЗДАТЬ РОЗЫГРЫШ ─────────────────────────────────
    if action == "create":
        await query.message.reply_text(
            "📝 *Шаг 1 из 3*\n\n"
            "Отправь текст поста с розыгрышем.\n"
            "Можно использовать форматирование Telegram.\n\n"
            "Чтобы отменить — /cancel",
            parse_mode=ParseMode.MARKDOWN
        )
        return WAIT_TEXT

    # ── АКТИВНЫЕ ─────────────────────────────────────────
    if action == "active":
        data = load_data()
        active = {k: v for k, v in data["giveaways"].items() if v["status"] == "active"}
        if not active:
            await query.message.reply_text("Активных розыгрышей нет.", reply_markup=main_menu())
            return ConversationHandler.END
        text = "📊 *Активные розыгрыши:*\n\n"
        for gid, g in active.items():
            text += f"• #{gid} — {len(g['participants'])} участников\n"
            text += f"  Канал: {g['channel']}\n\n"
        await query.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=main_menu())
        return ConversationHandler.END

    # ── ПОДВЕСТИ ИТОГИ ───────────────────────────────────
    if action == "finish_list":
        data = load_data()
        active = {k: v for k, v in data["giveaways"].items() if v["status"] == "active"}
        if not active:
            await query.message.reply_text("Нет активных розыгрышей для завершения.", reply_markup=main_menu())
            return ConversationHandler.END
        keyboard = []
        for gid, g in active.items():
            keyboard.append([InlineKeyboardButton(
                f"#{gid} — {len(g['participants'])} уч.",
                callback_data=f"draw_{gid}"
            )])
        keyboard.append([InlineKeyboardButton("◀️ Назад", callback_data="back")])
        await query.message.reply_text(
            "Выбери розыгрыш для завершения:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return ConversationHandler.END

    # ── ИСТОРИЯ ──────────────────────────────────────────
    if action == "history":
        data = load_data()
        finished = {k: v for k, v in data["giveaways"].items() if v["status"] == "finished"}
        if not finished:
            await query.message.reply_text("История пуста.", reply_markup=main_menu())
            return ConversationHandler.END
        text = "📜 *История розыгрышей:*\n\n"
        for gid, g in list(finished.items())[-10:]:
            winner = g.get("winner", {})
            text += f"• #{gid} — {len(g['participants'])} уч.\n"
            text += f"  🏆 {winner.get('name', '—')}"
            if winner.get('username'):
                text += f" (@{winner['username']})"
            text += f"\n  📅 {g.get('finished_at', '')[:10]}\n\n"
        await query.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=main_menu())
        return ConversationHandler.END

    # ── НАЗАД ────────────────────────────────────────────
    if action == "back":
        await query.message.reply_text("Главное меню:", reply_markup=main_menu())
        return ConversationHandler.END

    # ── ВЫБРАН РОЗЫГРЫШ ДЛЯ ИТОГОВ ───────────────────────
    if action.startswith("draw_"):
        gid = action.replace("draw_", "")
        await draw_winner(query, context, gid)
        return ConversationHandler.END

    # ── ПОДТВЕРЖДЕНИЕ ПОБЕДИТЕЛЯ ─────────────────────────
    if action.startswith("confirm_"):
        gid = action.replace("confirm_", "")
        await confirm_winner(query, context, gid)
        return ConversationHandler.END

    # ── ПЕРЕВЫБОР ПОБЕДИТЕЛЯ ─────────────────────────────
    if action.startswith("reroll_"):
        gid = action.replace("reroll_", "")
        await draw_winner(query, context, gid, reroll=True)
        return ConversationHandler.END

    return ConversationHandler.END

# ── ШАГИ СОЗДАНИЯ РОЗЫГРЫША ────────────────────────────────────
async def step_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return ConversationHandler.END
    context.user_data["text"] = update.message.text or update.message.caption or ""
    if update.message.photo:
        context.user_data["photo"] = update.message.photo[-1].file_id
    else:
        context.user_data["photo"] = None
    await update.message.reply_text(
        "📝 *Шаг 2 из 3*\n\n"
        "В какой канал постить?\n"
        "Отправь @username канала (например @westnewsmusic)\n"
        "или ID канала (число с минусом).",
        parse_mode=ParseMode.MARKDOWN
    )
    return WAIT_CHANNEL

async def step_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return ConversationHandler.END
    channel = update.message.text.strip()
    context.user_data["channel"] = channel
    await update.message.reply_text(
        "📝 *Шаг 3 из 3*\n\n"
        "Текст на кнопке (без счётчика — он добавится автоматически).\n"
        "Например: «🎁 Участвовать» или «Жми сюда»",
        parse_mode=ParseMode.MARKDOWN
    )
    return WAIT_BUTTON

async def step_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return ConversationHandler.END

    btn_text = update.message.text.strip()
    text     = context.user_data["text"]
    channel  = context.user_data["channel"]
    photo    = context.user_data.get("photo")

    data = load_data()
    gid  = str(data["next_id"])
    data["next_id"] += 1

    data["giveaways"][gid] = {
        "id":            gid,
        "text":          text,
        "channel":       channel,
        "button_text":   btn_text,
        "photo":         photo,
        "participants":  [],
        "status":        "active",
        "created_at":    datetime.utcnow().isoformat(),
        "message_id":    None,
    }

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{btn_text} (0)", callback_data=f"join_{gid}")]
    ])

    try:
        if photo:
            msg = await context.bot.send_photo(
                chat_id=channel,
                photo=photo,
                caption=text,
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=keyboard,
            )
        else:
            msg = await context.bot.send_message(
                chat_id=channel,
                text=text,
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=keyboard,
            )
        data["giveaways"][gid]["message_id"] = msg.message_id
        save_data(data)
        await update.message.reply_text(
            f"✅ Розыгрыш #{gid} опубликован в {channel}!\n\n"
            f"Подвести итоги — через меню /start",
            reply_markup=main_menu()
        )
    except Exception as e:
        await update.message.reply_text(
            f"❌ Не удалось опубликовать: {e}\n\n"
            f"Проверь что бот добавлен в канал как администратор с правом публикации.",
            reply_markup=main_menu()
        )

    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отменено.", reply_markup=main_menu())
    return ConversationHandler.END

# ── НАЖАТИЕ КНОПКИ "УЧАСТВОВАТЬ" ───────────────────────────────
async def join_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user  = query.from_user

    if not query.data.startswith("join_"):
        return

    gid = query.data.replace("join_", "")
    data = load_data()
    g = data["giveaways"].get(gid)

    if not g:
        await query.answer("⚠️ Розыгрыш не найден.", show_alert=True)
        return

    if g["status"] != "active":
        await query.answer("⏰ Розыгрыш уже завершён.", show_alert=True)
        return

    # Проверка подписки на канал
    try:
        member = await context.bot.get_chat_member(g["channel"], user.id)
        if member.status in ("left", "kicked"):
            await query.answer(
                f"❗️ Сначала подпишись на {g['channel']}, потом нажми кнопку снова.",
                show_alert=True
            )
            return
    except Exception as e:
        log.warning(f"Не удалось проверить подписку: {e}")

    # Уже участвует?
    if any(p["id"] == user.id for p in g["participants"]):
        await query.answer("✅ Ты уже участвуешь!", show_alert=True)
        return

    # Добавляем
    g["participants"].append({
        "id":         user.id,
        "name":       user.full_name,
        "username":   user.username or "",
        "joined_at":  datetime.utcnow().isoformat(),
    })
    save_data(data)

    # Обновляем кнопку
    new_count = len(g["participants"])
    new_keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{g['button_text']} ({new_count})", callback_data=f"join_{gid}")]
    ])
    try:
        await context.bot.edit_message_reply_markup(
            chat_id=g["channel"],
            message_id=g["message_id"],
            reply_markup=new_keyboard,
        )
    except Exception as e:
        log.error(f"Не обновил кнопку: {e}")

    await query.answer("🎉 Ты в розыгрыше! Удачи!", show_alert=True)

# ── ВЫБОР ПОБЕДИТЕЛЯ ───────────────────────────────────────────
async def draw_winner(query, context, gid, reroll=False):
    data = load_data()
    g = data["giveaways"].get(gid)

    if not g or g["status"] != "active":
        await query.message.reply_text("⚠️ Розыгрыш не найден или уже завершён.")
        return

    if not g["participants"]:
        await query.message.reply_text("Никто не участвовал 😅")
        return

    # Исключаем уже отвергнутых при перевыборе
    excluded = g.get("rejected", [])
    candidates = [p for p in g["participants"] if p["id"] not in excluded]

    if not candidates:
        await query.message.reply_text("Все кандидаты уже отвергнуты. Подведём итоги без победителя?")
        return

    winner = random.choice(candidates)

    text = (
        f"🎲 *Случайный победитель розыгрыша #{gid}:*\n\n"
        f"👤 Имя: {winner['name']}\n"
        f"🆔 ID: `{winner['id']}`\n"
    )
    if winner['username']:
        text += f"📎 @{winner['username']}\n"
    text += f"\n👥 Всего участников: {len(g['participants'])}"

    if reroll:
        # Запоминаем что этот отвергнут
        if "rejected" not in g:
            g["rejected"] = []
        # Найти ID последнего предложенного и добавить в rejected
        last = g.get("last_proposed")
        if last and last not in g["rejected"]:
            g["rejected"].append(last)
        save_data(data)

    g["last_proposed"] = winner["id"]
    save_data(data)

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Это реальный человек, объявить",  callback_data=f"confirm_{gid}")],
        [InlineKeyboardButton("🔄 Выбрать другого",                  callback_data=f"reroll_{gid}")],
    ])

    await query.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboard)

# ── ПОДТВЕРЖДЕНИЕ ПОБЕДИТЕЛЯ ───────────────────────────────────
async def confirm_winner(query, context, gid):
    data = load_data()
    g = data["giveaways"].get(gid)

    if not g:
        await query.message.reply_text("⚠️ Розыгрыш не найден.")
        return

    winner_id = g.get("last_proposed")
    winner = next((p for p in g["participants"] if p["id"] == winner_id), None)

    if not winner:
        await query.message.reply_text("⚠️ Победитель не найден.")
        return

    g["status"]      = "finished"
    g["winner"]      = winner
    g["finished_at"] = datetime.utcnow().isoformat()
    save_data(data)

    # Объявление в канале
    winner_link = f"@{winner['username']}" if winner['username'] else winner['name']
    announcement = (
        f"🏆 *Итоги розыгрыша!*\n\n"
        f"Победитель: {winner_link}\n"
        f"Поздравляем! 🎉\n\n"
        f"Всего участников: {len(g['participants'])}"
    )

    try:
        # Отвечаем на исходное сообщение розыгрыша
        await context.bot.send_message(
            chat_id=g["channel"],
            text=announcement,
            parse_mode=ParseMode.MARKDOWN,
            reply_to_message_id=g["message_id"],
        )
        # Убираем кнопку с поста
        await context.bot.edit_message_reply_markup(
            chat_id=g["channel"],
            message_id=g["message_id"],
            reply_markup=None,
        )
        await query.message.reply_text(
            f"✅ Победитель #{gid} объявлен в канале!",
            reply_markup=main_menu()
        )
    except Exception as e:
        await query.message.reply_text(f"❌ Не удалось объявить: {e}", reply_markup=main_menu())

# ── ЗАПУСК ─────────────────────────────────────────────────────
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    # Конверсация для создания розыгрыша
    conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(menu_callback, pattern="^create$")],
        states={
            WAIT_TEXT:    [MessageHandler(filters.TEXT & ~filters.COMMAND, step_text),
                           MessageHandler(filters.PHOTO, step_text)],
            WAIT_CHANNEL: [MessageHandler(filters.TEXT & ~filters.COMMAND, step_channel)],
            WAIT_BUTTON:  [MessageHandler(filters.TEXT & ~filters.COMMAND, step_button)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(join_callback, pattern="^join_"))
    app.add_handler(CallbackQueryHandler(menu_callback))

    print("✅ Giveaway bot запущен!")
    app.run_polling()

if __name__ == "__main__":
    main()
