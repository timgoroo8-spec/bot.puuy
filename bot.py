import os
import logging
import asyncio
import sqlite3
from datetime import datetime
from dotenv import load_dotenv
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
    InputMediaPhoto,
    Bot
)
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters
)
from catalog import Catalog
import random
from typing import Optional
import requests

from texts import TEXTS  # Ваш словарь текстов в отдельном файле

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN") or "your_bot_token_here"
SUPPORT_BOT_TOKEN = os.getenv("SUPPORT_BOT_TOKEN") or "your_support_token_here"
ADMIN_IDS = os.getenv("ADMIN_IDS") or "123456789"
ADMIN_IDS = [int(x) for x in ADMIN_IDS.split(",") if x.strip()]
PRIVATE_CHANNEL_URL = "https://t.me/+RVq5kGfckE9iZjky"
MAIN_MENU_PREVIEW = "https://i.ibb.co/JW1HbZ9K/5253859324143013192.jpg"

OWNER_TELEGRAM_ID = 8071750974

base_dir = os.path.dirname(__file__)
catalog_path = os.path.join(base_dir, "catalog.json")
cities_path = os.path.join(base_dir, "russia-cities.json")
catalog = Catalog(catalog_path, cities_path)

DB_PATH = os.path.join(base_dir, "bot_data.db")

CRYPTO_PAY_API_TOKEN = "488892:AArv7iFmkKVh1Tt5WD2SUvlNI6Luk6uXCdy"

def init_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            order_count INTEGER DEFAULT 0
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            product_id INTEGER,
            product_name TEXT,
            city TEXT,
            quantity INTEGER DEFAULT 1,
            price REAL,
            discount_percent REAL,
            final_price REAL,
            status TEXT,
            created_at TEXT,
            order_number TEXT
        )
    """)
    conn.commit()
    return conn

db_conn = init_db()
db_lock = asyncio.Lock()


async def add_or_update_user_db(user):
    async with db_lock:
        cur = db_conn.cursor()
        cur.execute("SELECT user_id FROM users WHERE user_id = ?", (user.id,))
        if cur.fetchone():
            cur.execute(
                "UPDATE users SET username=?, first_name=?, last_name=? WHERE user_id=?",
                (user.username, user.first_name, user.last_name, user.id)
            )
        else:
            cur.execute(
                "INSERT INTO users (user_id, username, first_name, last_name, order_count) VALUES (?, ?, ?, ?, ?)",
                (user.id, user.username, user.first_name, user.last_name, 0)
            )
        db_conn.commit()


async def inc_user_orders(user_id: int, amount: int = 1):
    async with db_lock:
        cur = db_conn.cursor()
        cur.execute("SELECT order_count FROM users WHERE user_id = ?", (user_id,))
        row = cur.fetchone()
        if row:
            new_val = row[0] + amount
            cur.execute("UPDATE users SET order_count = ? WHERE user_id = ?", (new_val, user_id))
            db_conn.commit()
            return new_val
        else:
            cur.execute("INSERT INTO users (user_id, username, first_name, last_name, order_count) VALUES (?, ?, ?, ?, ?)",
                        (user_id, None, None, None, amount))
            db_conn.commit()
            return amount


async def get_user_order_count(user_id: int):
    async with db_lock:
        cur = db_conn.cursor()
        cur.execute("SELECT order_count FROM users WHERE user_id = ?", (user_id,))
        row = cur.fetchone()
        return row[0] if row else 0


async def create_order_record(user_id: int, product: dict, city: str, discount_percent: float, quantity: int):
    async with db_lock:
        cur = db_conn.cursor()
        price = float(product.get("price", 0))
        final_price = price * quantity * (1 - discount_percent / 100.0)
        order_number = f"C{random.randint(100000,999999)}"
        cur.execute("""
            INSERT INTO orders (user_id, product_id, product_name, city, quantity, price, discount_percent, final_price, status, created_at, order_number)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (user_id, int(product.get("id", 0)), product.get("name"), city, quantity, price, discount_percent, final_price,
              "pending", datetime.utcnow().isoformat(), order_number))
        db_conn.commit()
        return cur.lastrowid, order_number


LEVELS = [
    (0, "Newbie", 0),
    (5, "Bronze", 2),
    (15, "Silver", 5),
    (30, "Gold", 10),
    (60, "Platinum", 15),
]


def compute_level(order_count: int):
    current = LEVELS[0]
    next_level = None
    for th, name, disc in LEVELS:
        if order_count >= th:
            current = (th, name, disc)
        elif order_count < th and next_level is None:
            next_level = (th, name, disc)
    return current, next_level


async def resolve_support_url():
    try:
        support_bot = Bot(token=SUPPORT_BOT_TOKEN)
        me = await support_bot.get_me()
        username = getattr(me, "username", None)
        if username:
            return f"https://t.me/{username}"
    except Exception:
        pass
    return f"https://t.me/{SUPPORT_BOT_TOKEN.split(':')[0]}"


def build_main_menu_keyboard(support_url):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(TEXTS["catalog_button"], callback_data="menu_catalog")],
        [
            InlineKeyboardButton(TEXTS["profile_button"], callback_data="menu_profile"),
            InlineKeyboardButton(TEXTS["work_button"], callback_data="menu_work"),
        ],
        [
            InlineKeyboardButton(TEXTS["faq_button"], callback_data="menu_faq"),
            InlineKeyboardButton(TEXTS["about_button"], callback_data="menu_about"),
        ],
        [InlineKeyboardButton(TEXTS["closed_channel_button"], callback_data="closed_channel")],
        [InlineKeyboardButton(TEXTS["support_button"], url=support_url)]
    ])


def back_button_markup(support_url):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(TEXTS["back_button"], callback_data="back_main")],
        [InlineKeyboardButton(TEXTS["support_button"], url=support_url)]
    ])


async def log_owner(context: ContextTypes.DEFAULT_TYPE, message: str):
    try:
        await context.bot.send_message(chat_id=OWNER_TELEGRAM_ID, text=f"ЛОГ: {message}")
    except Exception:
        pass


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await add_or_update_user_db(user)
    support_url = context.application.bot_data.get("support_url")
    if not support_url:
        support_url = await resolve_support_url()
        context.application.bot_data["support_url"] = support_url
    keyboard = build_main_menu_keyboard(support_url)
    text = TEXTS["start_greeting"]
    if MAIN_MENU_PREVIEW:
        try:
            await update.message.reply_photo(photo=MAIN_MENU_PREVIEW, caption=text, reply_markup=keyboard)
            await log_owner(context, f"Пользователь @{user.username or user.id} запустил бота.")
            return
        except Exception:
            pass
    await update.message.reply_text(text, reply_markup=keyboard)
    await log_owner(context, f"Пользователь @{user.username or user.id} запустил бота.")


async def show_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    uid = user.id
    order_count = await get_user_order_count(uid)
    current, nxt = compute_level(order_count)
    cur_th, cur_name, cur_disc = current

    text_lines = [
        TEXTS["profile_info"].format(user_id=uid, level_name=cur_name, order_count=order_count, discount=cur_disc)
    ]
    if nxt:
        next_th, next_name, next_disc = nxt
        need = next_th - order_count
        text_lines.append(TEXTS["profile_next_level"].format(next_level_name=next_name, orders_needed=need,
                                                           next_level_discount=next_disc))
    else:
        text_lines.append(TEXTS["profile_max_level"])

    text = "\n".join(text_lines)
    support_url = context.application.bot_data.get("support_url") or await resolve_support_url()
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(TEXTS["contact_support_button"], url=support_url)],
        [InlineKeyboardButton(TEXTS["back_button"], callback_data="back_main")]
    ])
    await update.effective_message.reply_text(text, parse_mode="Markdown", reply_markup=kb)


async def profile_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_profile(update, context)


async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user = query.from_user
    await add_or_update_user_db(user)
    support_url = context.application.bot_data.get("support_url") or await resolve_support_url()
    await log_owner(context, f"Пользователь @{user.username or user.id} нажал меню: {data}")

    if data == "menu_catalog":
        await query.message.reply_text(TEXTS["enter_city"], reply_markup=back_button_markup(support_url))
    elif data == "menu_profile":
        # Просто прерываем, show_profile обрабатывается отдельным CallbackQueryHandler
        return
    elif data == "menu_work":
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(TEXTS["work_contact_button"], url=support_url)],
            [InlineKeyboardButton(TEXTS["back_button"], callback_data="back_main")]
        ])
        await query.message.reply_text(TEXTS["work_contact"], reply_markup=kb)
    elif data == "menu_faq":
        await query.message.reply_text(TEXTS["faq_text"], reply_markup=back_button_markup(support_url))
    elif data == "menu_about":
        await query.message.reply_text(TEXTS["about_text"], reply_markup=back_button_markup(support_url))
    elif data == "closed_channel":
        order_count = await get_user_order_count(user.id)
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(TEXTS["application_button"], url=PRIVATE_CHANNEL_URL)],
            [InlineKeyboardButton(TEXTS["back_button"], callback_data="back_main")]
        ])
        if order_count < 5:
            await query.message.reply_text(TEXTS["closed_channel_restricted"], reply_markup=kb)
        else:
            await query.message.reply_text(TEXTS["closed_channel_access"], reply_markup=kb)
        await log_owner(context, f"Пользователь @{user.username or user.id} запросил доступ к закрытому каналу. Заказов: {order_count}")
    elif data == "back_main":
        kb = build_main_menu_keyboard(support_url)
        await query.message.reply_text(TEXTS["main_menu_text"], reply_markup=kb)
    else:
        await query.message.reply_text(TEXTS["unknown_menu"], reply_markup=back_button_markup(support_url))


def search_cities(query: str):
    q = query.lower()
    matches = [city for city in catalog.get_cities() if q in city.lower()]
    return matches[:10]


async def city_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if text.startswith("/"):
        return
    user = update.effective_user
    await add_or_update_user_db(user)
    if len(text) < 1:
        await update.message.reply_text(TEXTS["city_enter_min_length"])
        return
    matching_cities = search_cities(text)
    support_url = context.application.bot_data.get("support_url")
    if not matching_cities:
        await update.message.reply_text(TEXTS["city_not_found"], reply_markup=back_button_markup(support_url))
        return
    if len(matching_cities) > 1:
        keyboard = [[InlineKeyboardButton(city, callback_data=f"selectcity_{city}")] for city in matching_cities]
        keyboard.append([InlineKeyboardButton(TEXTS["back_button"], callback_data="back_main")])
        await update.message.reply_text(TEXTS["choose_city"], reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        context.user_data["city"] = matching_cities[0]
        await show_products_by_city(matching_cities[0], update, context)


app = ApplicationBuilder().token(TOKEN).build()

app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("profile", profile_command))
app.add_handler(CallbackQueryHandler(show_profile, pattern=r"^menu_profile$"))
app.add_handler(CallbackQueryHandler(menu_callback, pattern=r"^menu_|^back_main$|^closed_channel$|^menu_"))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, city_search))


async def show_products_by_city(city_name: str, update_obj, context: ContextTypes.DEFAULT_TYPE):
    products = catalog.get_products_for_city(city_name)
    send_func = update_obj.message.reply_text if hasattr(update_obj, "message") else update_obj.reply_text
    support_url = context.application.bot_data.get("support_url") or await resolve_support_url()
    if not products:
        await send_func(TEXTS["no_products_city"].format(city=city_name), reply_markup=back_button_markup(support_url))
        return
    keyboard = [[InlineKeyboardButton(p["name"], callback_data=f"product_{p['id']}")] for p in products]
    keyboard.append([InlineKeyboardButton(TEXTS["back_button"], callback_data="back_main")])
    await send_func(TEXTS["products_in_city"].format(city=city_name), reply_markup=InlineKeyboardMarkup(keyboard))


async def select_city(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    city_name = query.data.replace("selectcity_", "")
    context.user_data["city"] = city_name
    await show_products_by_city(city_name, query, context)


app.add_handler(CallbackQueryHandler(select_city, pattern=r"^selectcity_"))


async def product_detail(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    try:
        product_id = int(query.data.split("_")[1])
    except Exception:
        await query.answer(TEXTS["product_not_found"], show_alert=True)
        return

    all_products = catalog.get_all_products()
    product = next((p for p in all_products if int(p.get("id", -1)) == product_id), None)
    if not product:
        await query.answer(TEXTS["product_not_found"], show_alert=True)
        return

    user = query.from_user
    order_count = await get_user_order_count(user.id)
    current, nxt = compute_level(order_count)
    cur_th, cur_name, cur_disc = current
    price = float(product.get("price", 0))
    discounted_price = price * (1 - cur_disc / 100.0)

    caption = (
        f"{product.get('name')}\n"
        f"{product.get('description', '')}\n"
        f"Цена: {price} руб.\n"
        f"{TEXTS['your_discount'].format(level=cur_name, discount=cur_disc, price=discounted_price)}"
    )
    support_url = context.application.bot_data.get("support_url") or await resolve_support_url()

    keyboard = [
        [
            InlineKeyboardButton("1 шт.", callback_data=f"buy_{product_id}_1"),
            InlineKeyboardButton("2 шт.", callback_data=f"buy_{product_id}_2"),
            InlineKeyboardButton("3 шт.", callback_data=f"buy_{product_id}_3"),
        ],
        [InlineKeyboardButton(TEXTS["support_button"], url=support_url)],
        [InlineKeyboardButton(TEXTS["back_button"], callback_data="back_main")],
    ]

    photo_url = product.get("photo_url", "")
    try:
        if photo_url:
            media = InputMediaPhoto(media=photo_url, caption=caption)
            await query.message.edit_media(media=media, reply_markup=InlineKeyboardMarkup(keyboard))
        else:
            await query.message.edit_text(caption, reply_markup=InlineKeyboardMarkup(keyboard))
    except Exception:
        await query.message.reply_text(caption, reply_markup=InlineKeyboardMarkup(keyboard))


app.add_handler(CallbackQueryHandler(product_detail, pattern=r"^product_"))


async def handle_buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    parts = query.data.split("_")
    if len(parts) < 3:
        await query.answer(TEXTS["buy_error"], show_alert=True)
        return
    product_id, quantity = int(parts[1]), int(parts[2])

    all_products = catalog.get_all_products()
    product = next((p for p in all_products if int(p.get("id", -1)) == product_id), None)
    if not product:
        await query.answer(TEXTS["buy_error"], show_alert=True)
        return

    user = query.from_user
    await add_or_update_user_db(user)
    city = context.user_data.get("city", TEXTS["city_not_specified"])
    order_count = await get_user_order_count(user.id)
    current, nxt = compute_level(order_count)
    cur_th, cur_name, cur_disc = current

    order_id, order_number = await create_order_record(user.id, product, city, cur_disc, quantity)
    await inc_user_orders(user.id, quantity)

    support_url = context.application.bot_data.get("support_url") or await resolve_support_url()
    total_price = float(product.get("price")) * quantity * (1 - cur_disc / 100.0)

    pay_url = create_invoice_request(total_price, TEXTS["payment_description"].format(order_number=order_number))

    if not pay_url:
        await query.message.reply_text(
            TEXTS["payment_invoice_error"],
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(TEXTS["support_button"], url=support_url)],
                [InlineKeyboardButton(TEXTS["back_to_menu_button"], callback_data="back_main")]
            ])
        )
        return

    text = TEXTS["order_created"].format(
        order_number=order_number,
        product_name=product.get("name"),
        quantity=quantity,
        city=city,
        total_price=total_price
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(TEXTS["pay_via_crypto"], url=pay_url)],
        [InlineKeyboardButton(TEXTS["pay_via_card"], callback_data="pay_card")],
        [InlineKeyboardButton(TEXTS["support_button"], url=support_url)],
        [InlineKeyboardButton(TEXTS["back_to_menu_button"], callback_data="back_main")]
    ])
    await query.message.reply_text(text, reply_markup=kb)

    alert = TEXTS["new_order_alert"].format(
        order_number=order_number,
        username=user.username or "без_юзернейма",
        user_id=user.id,
        product_name=product.get("name"),
        quantity=quantity,
        city=city,
        total_price=total_price,
        discount=cur_disc
    )
    keyboard_alert = InlineKeyboardMarkup([
        [InlineKeyboardButton(TEXTS["contact_user_button"], url=f"tg://user?id={user.id}")]
    ])
    for admin in ADMIN_IDS:
        try:
            await context.bot.send_message(chat_id=admin, text=alert, reply_markup=keyboard_alert, parse_mode="Markdown")
        except Exception:
            pass

app.add_handler(CallbackQueryHandler(handle_buy, pattern=r"^buy_"))


async def pay_card_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    support_url = context.application.bot_data.get("support_url") or await resolve_support_url()

    text = TEXTS["payment_card_info"]
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(TEXTS["contact_support_button"], url=support_url)],
        [InlineKeyboardButton(TEXTS["back_to_menu_button"], callback_data="back_main")]
    ])
    await query.message.edit_text(text, reply_markup=kb)

app.add_handler(CallbackQueryHandler(pay_card_handler, pattern=r"^pay_card$"))


def get_rub_to_ton_rate() -> float:
    try:
        url = "https://api.coingecko.com/api/v3/simple/price"
        params = {"ids": "toncoin", "vs_currencies": "rub"}
        response = requests.get(url, params=params, timeout=5)
        data = response.json()
        price_in_rub = data["toncoin"]["rub"]
        rate = 1 / price_in_rub
        return rate
    except Exception:
        return 0.0069


def create_invoice_request(amount_rub: float, description: str = "Оплата заказа") -> Optional[str]:
    rub_to_ton = get_rub_to_ton_rate()
    if rub_to_ton == 0:
        logger.error("Не удалось получить курс RUB→TON, создание счета невозможно")
        return None

    amount_ton = round(amount_rub * rub_to_ton, 6)
    if amount_ton <= 0:
        logger.error("Сумма для счета в TON неверна")
        return None

    data = {
        "amount": amount_ton,
        "asset": "TON",
        "description": description,
        "paid_btn_name": "openChannel",
        "paid_btn_url": PRIVATE_CHANNEL_URL,
    }
    headers = {
        "Crypto-Pay-API-Token": CRYPTO_PAY_API_TOKEN,
        "Content-Type": "application/json",
    }

    try:
        resp = requests.post(
            "https://pay.crypt.bot/api/createInvoice", json=data, headers=headers, timeout=10
        )
        response_data = resp.json()
        if resp.ok and response_data.get("ok"):
            return response_data["result"].get("pay_url")
    except Exception:
        pass
    return None


if __name__ == "__main__":
    logger.info("Shop bot starting...")

    async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        import traceback
        logger.error(msg="Exception while handling an update:", exc_info=context.error)
        tb_list = traceback.format_exception(None, context.error, context.error.__traceback__)
        tb_string = "".join(tb_list)
        message = f"Исключение при обработке обновления:\n<pre>{tb_string}</pre>"
        await context.bot.send_message(chat_id=OWNER_TELEGRAM_ID, text=message, parse_mode="HTML")

    app = ApplicationBuilder().token(TOKEN).build()

    app.add_error_handler(error_handler)

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("profile", profile_command))
    app.add_handler(CallbackQueryHandler(show_profile, pattern=r"^menu_profile$"))
    app.add_handler(CallbackQueryHandler(menu_callback, pattern=r"^menu_|^back_main$|^closed_channel$|^menu_"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, city_search))
    app.add_handler(CallbackQueryHandler(select_city, pattern=r"^selectcity_"))
    app.add_handler(CallbackQueryHandler(product_detail, pattern=r"^product_"))
    app.add_handler(CallbackQueryHandler(handle_buy, pattern=r"^buy_"))
    app.add_handler(CallbackQueryHandler(pay_card_handler, pattern=r"^pay_card$"))

    loop = asyncio.get_event_loop()
    support_url = loop.run_until_complete(resolve_support_url())
    app.bot_data["support_url"] = support_url

    app.run_polling()


