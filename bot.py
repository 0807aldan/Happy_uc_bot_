import asyncio
import logging
import os
import sqlite3
from datetime import datetime
from html import escape

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
)
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
CARD_NUMBER = os.getenv("CARD_NUMBER", "Укажите номер карты в .env")
CARD_HOLDER = os.getenv("CARD_HOLDER", "Укажите имя получателя в .env")
BANK_NAME = os.getenv("BANK_NAME", "Укажите банк в .env")
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@your_support")
DB_PATH = os.getenv("DB_PATH", "shop.sqlite3")

# Измените названия и цены под свои предложения. Не указывайте ложные объёмы UC.
PRODUCTS = {
    "p1": ("60 UC", 99),
    "p2": ("325 UC", 499),
    "p3": ("660 UC", 999),
    "p4": ("1800 UC", 2499),
    "p5": ("3850 UC", 4999),
}

logging.basicConfig(level=logging.INFO)
bot = Bot(BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


class OrderForm(StatesGroup):
    player_id = State()
    receipt = State()


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                product_key TEXT NOT NULL,
                product_name TEXT NOT NULL,
                price INTEGER NOT NULL,
                player_id TEXT NOT NULL,
                receipt_file_id TEXT,
                status TEXT NOT NULL DEFAULT 'Ожидает проверки',
                created_at TEXT NOT NULL
            )
        """)


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛒 Купить UC", callback_data="catalog")],
        [InlineKeyboardButton(text="📦 Мои заказы", callback_data="my_orders")],
        [InlineKeyboardButton(text="🆘 Поддержка", callback_data="support")],
    ])


def catalog_keyboard():
    rows = []
    for key, (name, price) in PRODUCTS.items():
        rows.append([InlineKeyboardButton(
            text=f"{name} — {price:,} ₽".replace(",", " "),
            callback_data=f"buy:{key}"
        )])
    rows.append([InlineKeyboardButton(text="⬅️ Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_keyboard(order_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Подтвердить оплату", callback_data=f"approve:{order_id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{order_id}")
        ]
    ])


@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🎮 <b>PUBG UC SHOP</b>\n\n"
        "Добро пожаловать! Здесь можно оформить заказ на UC PUBG Mobile.\n"
        "Оплата проверяется администратором вручную.",
        reply_markup=main_menu(),
        parse_mode="HTML"
    )


@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=main_menu())


@dp.callback_query(F.data == "home")
async def home(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("🎮 <b>PUBG UC SHOP</b>\nВыберите действие:", reply_markup=main_menu(), parse_mode="HTML")
    await call.answer()


@dp.callback_query(F.data == "catalog")
async def catalog(call: CallbackQuery):
    await call.message.edit_text("🛒 <b>Выберите пакет UC:</b>", reply_markup=catalog_keyboard(), parse_mode="HTML")
    await call.answer()


@dp.callback_query(F.data.startswith("buy:"))
async def choose_product(call: CallbackQuery, state: FSMContext):
    key = call.data.split(":", 1)[1]
    if key not in PRODUCTS:
        await call.answer("Товар не найден.", show_alert=True)
        return
    name, price = PRODUCTS[key]
    await state.update_data(product_key=key)
    await state.set_state(OrderForm.player_id)
    await call.message.answer(
        f"Вы выбрали <b>{escape(name)}</b> за <b>{price:,} ₽</b>.\n\n"
        "Отправьте ваш PUBG Mobile Player ID одним сообщением.\n"
        "Для отмены напишите /cancel.",
        parse_mode="HTML"
    )
    await call.answer()


@dp.message(OrderForm.player_id)
async def get_player_id(message: Message, state: FSMContext):
    player_id = (message.text or "").strip()
    if not player_id or len(player_id) > 40 or not player_id.isdigit():
        await message.answer("Пожалуйста, отправьте числовой PUBG Player ID. Для отмены — /cancel.")
        return
    await state.update_data(player_id=player_id)
    data = await state.get_data()
    name, price = PRODUCTS[data["product_key"]]
    await state.set_state(OrderForm.receipt)
    await message.answer(
        "💳 <b>Реквизиты для оплаты</b>\n\n"
        f"Банк: <b>{escape(BANK_NAME)}</b>\n"
        f"Номер карты: <code>{escape(CARD_NUMBER)}</code>\n"
        f"Получатель: <b>{escape(CARD_HOLDER)}</b>\n\n"
        f"Сумма: <b>{price:,} ₽</b>\n"
        f"Пакет: <b>{escape(name)}</b>\n\n"
        "После перевода отправьте сюда <b>фото или скриншот чека</b>.\n"
        "Не отправляйте PIN, CVV/CVC, пароль или код из SMS.",
        parse_mode="HTML"
    )


@dp.message(OrderForm.receipt, F.photo)
async def get_receipt(message: Message, state: FSMContext):
    data = await state.get_data()
    key = data["product_key"]
    name, price = PRODUCTS[key]
    username = message.from_user.username or ""
    receipt_id = message.photo[-1].file_id

    with db() as con:
        cur = con.execute(
            """INSERT INTO orders
            (user_id, username, product_key, product_name, price, player_id, receipt_file_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (message.from_user.id, username, key, name, price, data["player_id"],
             receipt_id, datetime.utcnow().isoformat(timespec="seconds"))
        )
        order_id = cur.lastrowid

    await state.clear()
    await message.answer(
        f"✅ Чек получен. Заказ <b>#{order_id}</b> отправлен администратору на проверку.\n"
        "После проверки вы получите сообщение о результате.",
        parse_mode="HTML",
        reply_markup=main_menu()
    )

    if ADMIN_ID:
        admin_text = (
            f"🧾 <b>Новый заказ #{order_id}</b>\n"
            f"Покупатель: <code>{message.from_user.id}</code> "
            f"@{escape(username) if username else 'без username'}\n"
            f"Товар: <b>{escape(name)}</b>\n"
            f"Сумма: <b>{price:,} ₽</b>\n"
            f"PUBG ID: <code>{escape(data['player_id'])}</code>"
        )
        try:
            await bot.send_photo(ADMIN_ID, receipt_id, caption=admin_text,
                                 reply_markup=admin_keyboard(order_id), parse_mode="HTML")
        except Exception:
            logging.exception("Не удалось отправить заказ администратору")


@dp.message(OrderForm.receipt)
async def receipt_not_photo(message: Message):
    await message.answer("Пожалуйста, отправьте чек именно как фото. Для отмены — /cancel.")


@dp.callback_query(F.data == "my_orders")
async def my_orders(call: CallbackQuery):
    with db() as con:
        rows = con.execute(
            "SELECT id, product_name, price, status, created_at FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10",
            (call.from_user.id,)
        ).fetchall()
    if not rows:
        text = "У вас пока нет заказов."
    else:
        text = "📦 <b>Ваши последние заказы:</b>\n\n"
        for row in rows:
            text += (f"#{row['id']} — {escape(row['product_name'])}, {row['price']:,} ₽\n"
                     f"Статус: <b>{escape(row['status'])}</b>\n\n")
    await call.message.edit_text(text, reply_markup=main_menu(), parse_mode="HTML")
    await call.answer()


@dp.callback_query(F.data == "support")
async def support(call: CallbackQuery):
    await call.message.answer(f"🆘 Поддержка: {escape(SUPPORT_USERNAME)}")
    await call.answer()


async def update_order(call: CallbackQuery, approved: bool):
    if call.from_user.id != ADMIN_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    action, order_id_str = call.data.split(":")
    order_id = int(order_id_str)
    new_status = "Оплата подтверждена — ожидает пополнения" if approved else "Оплата отклонена"
    with db() as con:
        row = con.execute("SELECT user_id, status FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row:
            await call.answer("Заказ не найден.", show_alert=True)
            return
        if row["status"] != "Ожидает проверки":
            await call.answer("Этот заказ уже обработан.", show_alert=True)
            return
        con.execute("UPDATE orders SET status=? WHERE id=?", (new_status, order_id))

    try:
        if approved:
            await bot.send_message(
                row["user_id"],
                f"✅ Оплата заказа <b>#{order_id}</b> подтверждена.\n"
                "Заказ ожидает ручного пополнения UC. Мы сообщим, когда оно будет выполнено.",
                parse_mode="HTML"
            )
        else:
            await bot.send_message(
                row["user_id"],
                f"❌ Оплата заказа <b>#{order_id}</b> не подтверждена.\n"
                f"Свяжитесь с поддержкой: {escape(SUPPORT_USERNAME)}",
                parse_mode="HTML"
            )
    except Exception:
        logging.exception("Не удалось уведомить покупателя")
    await call.message.edit_reply_markup(reply_markup=None)
    await call.answer("Статус заказа обновлён.")


@dp.callback_query(F.data.startswith("approve:"))
async def approve(call: CallbackQuery):
    await update_order(call, True)


@dp.callback_query(F.data.startswith("reject:"))
async def reject(call: CallbackQuery):
    await update_order(call, False)


@dp.message(Command("admin"))
async def admin_help(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer(
        "Админ-панель: новые заказы приходят сюда с чеком и кнопками подтверждения/отклонения.\n"
        "После подтверждения оплаты выполните пополнение UC вручную и свяжитесь с покупателем."
    )


async def main():
    if not BOT_TOKEN:
        raise RuntimeError("Укажите BOT_TOKEN в файле .env")
    if not ADMIN_ID:
        raise RuntimeError("Укажите ADMIN_ID в файле .env")
    init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
