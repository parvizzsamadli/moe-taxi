import asyncio
import os
import re
import asyncpg

from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "8102873737").split(",")
    if x.strip().isdigit()
}
ADMIN_PHONE = os.getenv("ADMIN_PHONE", "").strip()

if not TOKEN:
    raise RuntimeError("BOT_TOKEN не найден")

if not ADMIN_IDS:
    raise RuntimeError("ADMIN_IDS не настроен")

bot = Bot(token=TOKEN)
dp = Dispatcher()
db_pool = None

orders = {}
drivers = {}
driver_requests = {}

# Ожидаемые ответы водителей с ценой
driver_price_states = {}

# Состояния создания рекламных рассылок администраторами
broadcast_states = {}


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def is_valid_phone(phone: str) -> bool:
    phone = phone.strip()

    if not re.fullmatch(r"[0-9+()\-\s]+", phone):
        return False

    digits = re.sub(r"\D", "", phone)
    return 7 <= len(digits) <= 15


def admin_call_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📞 Позвонить администратору",
                    callback_data="call_admin",
                )
            ]
        ]
    )


def admin_menu_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👥 Статистика пользователей",
                    callback_data="admin_stats",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📢 Рекламная рассылка",
                    callback_data="broadcast_start",
                )
            ],
        ]
    )


def broadcast_audience_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👥 Все пассажиры",
                    callback_data="broadcast_passengers",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🚕 Все водители",
                    callback_data="broadcast_drivers",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📢 Пассажиры и водители",
                    callback_data="broadcast_all",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data="broadcast_cancel",
                )
            ],
        ]
    )


def broadcast_confirm_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить рассылку",
                    callback_data="broadcast_confirm",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отменить",
                    callback_data="broadcast_cancel",
                )
            ],
        ]
    )


def driver_keyboard(user_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Одобрить",
                    callback_data=f"approve_{user_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Отклонить",
                    callback_data=f"reject_{user_id}",
                ),
            ]
        ]
    )


def activation_keyboard(user_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🟢 Активировать",
                    callback_data=f"activate_{user_id}",
                )
            ]
        ]
    )


def accept_order_keyboard(order_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚕 Предложить цену",
                    callback_data=f"order_accept_{order_id}",
                )
            ]
        ]
    )


def driver_cancel_keyboard(order_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="❌ Отказаться от заказа",
                    callback_data=f"order_cancel_{order_id}",
                )
            ]
        ]
    )


def passenger_price_keyboard(order_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Согласиться",
                    callback_data=f"passenger_accept_{order_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отказаться",
                    callback_data=f"passenger_reject_{order_id}",
                ),
            ],
        ]
    )


async def connect_db():
    global db_pool

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL не найден")

    db_pool = await asyncpg.create_pool(database_url)
    print("PostgreSQL подключён!")

    await db_pool.execute("""
        CREATE TABLE IF NOT EXISTS taxi_orders (
            id BIGSERIAL PRIMARY KEY,
            passenger_id BIGINT NOT NULL,
            from_address TEXT NOT NULL,
            to_address TEXT NOT NULL,
            passenger_phone TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            accepted_by BIGINT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    await db_pool.execute("""
        ALTER TABLE taxi_orders
        ADD COLUMN IF NOT EXISTS passenger_count INTEGER DEFAULT 1
    """)

    await db_pool.execute("""
        ALTER TABLE taxi_orders
        ADD COLUMN IF NOT EXISTS proposed_price TEXT
    """)

    await db_pool.execute("""
        CREATE TABLE IF NOT EXISTS taxi_order_rejections (
            order_id BIGINT NOT NULL,
            driver_id BIGINT NOT NULL,
            PRIMARY KEY (order_id, driver_id)
        )
    """)

    driver_rows = await db_pool.fetch("SELECT * FROM drivers")

    for row in driver_rows:
        drivers[row["user_id"]] = {
            "name": row["name"],
            "phone": row["phone"],
            "car": row["car"],
            "number": row["car_number"],
            "status": row["status"],
        }

    request_rows = await db_pool.fetch(
        "SELECT * FROM driver_requests"
    )

    for row in request_rows:
        driver_requests[row["user_id"]] = {
            "name": row["name"],
            "phone": row["phone"],
            "car": row["car"],
            "number": row["car_number"],
            "step": "pending",
        }

    print("Данные водителей загружены!")


async def send_order_to_drivers(
    order_id: int,
    from_address: str,
    to_address: str,
):
    order_status = await db_pool.fetchval(
        "SELECT status FROM taxi_orders WHERE id = $1",
        order_id,
    )

    if order_status != "pending":
        return 0

    active_drivers = await db_pool.fetch(
        """
        SELECT d.user_id
        FROM drivers d
        WHERE d.status = 'active'
          AND NOT EXISTS (
              SELECT 1
              FROM taxi_order_rejections r
              WHERE r.order_id = $1
                AND r.driver_id = d.user_id
          )
        """,
        order_id,
    )

    order = await db_pool.fetchrow(
        """
        SELECT passenger_count
        FROM taxi_orders
        WHERE id = $1
        """,
        order_id,
    )

    sent_count = 0

    for driver in active_drivers:
        try:
            await bot.send_message(
                driver["user_id"],
                "🚕 НОВЫЙ ЗАКАЗ MOE TAXI!\n\n"
                f"📍 Откуда: {from_address}\n"
                f"🏁 Куда: {to_address}\n"
                f"👥 Пассажиров: {order['passenger_count']}\n\n"
                "Нажмите кнопку, чтобы предложить свою цену.",
                reply_markup=accept_order_keyboard(order_id),
            )
            sent_count += 1

        except Exception as error:
            print(
                f"Не удалось отправить заказ водителю "
                f"{driver['user_id']}: {error}"
            )

    return sent_count


# =========================
# ЗВОНОК АДМИНИСТРАТОРУ
# =========================

@dp.callback_query(
    lambda callback: callback.data == "call_admin"
)
async def call_admin_handler(callback: CallbackQuery):

    if not ADMIN_PHONE:
        await callback.answer(
            "Номер администратора пока не настроен.",
            show_alert=True,
        )
        return

    await bot.send_contact(
        chat_id=callback.from_user.id,
        phone_number=ADMIN_PHONE,
        first_name="Администратор MOE TAXI",
    )

    await callback.answer("Контакт администратора отправлен.")


# =========================
# ГЛАВНОЕ МЕНЮ
# =========================

@dp.message(CommandStart())
async def start_handler(message: Message):
    await message.answer(
        "🚕 Добро пожаловать в MOE TAXI!\n\n"
        "Сервис заказа такси в городе Облучье.\n\n"
        "/order — заказать такси\n"
        "/cancel — отменить заказ\n"
        "/driver — стать водителем",
        reply_markup=admin_call_keyboard(),
    )


# =========================
# ЗАКАЗ ТАКСИ
# =========================

@dp.message(Command("order"))
async def order_handler(message: Message):
    orders[message.from_user.id] = {"step": "from"}

    await message.answer(
        "🚕 Напишите адрес, откуда вас забрать.",
        reply_markup=admin_call_keyboard(),
    )


@dp.message(Command("cancel"))
async def cancel_handler(message: Message):
    user_id = message.from_user.id

    if user_id in orders:
        del orders[user_id]
        await message.answer("❌ Заполнение заказа отменено.")
        return

    row = await db_pool.fetchrow(
        """
        UPDATE taxi_orders
        SET status = 'cancelled'
        WHERE passenger_id = $1
          AND status IN ('pending', 'pricing', 'offered')
        RETURNING id, accepted_by
        """,
        user_id,
    )

    if row:
        if row["accepted_by"]:
            driver_price_states.pop(row["accepted_by"], None)

            try:
                await bot.send_message(
                    row["accepted_by"],
                    f"❌ Пассажир отменил заказ №{row['id']}.",
                )
            except Exception:
                pass

        await message.answer("❌ Ваш заказ отменён.")
    else:
        await message.answer("У вас нет активного заказа.")


# =========================
# РЕГИСТРАЦИЯ ВОДИТЕЛЯ
# =========================

@dp.message(Command("driver"))
async def driver_handler(message: Message):
    user_id = message.from_user.id

    if user_id in drivers:
        status = drivers[user_id]["status"]

        if status == "active":
            await message.answer(
                "🟢 Вы уже активированы как водитель MOE TAXI.",
                reply_markup=admin_call_keyboard(),
            )
        else:
            await message.answer(
                "✅ Ваша регистрация одобрена.\n\n"
                "Ожидайте активации администратора.",
                reply_markup=admin_call_keyboard(),
            )
        return

    if user_id in driver_requests:
        await message.answer(
            "Ваша заявка уже заполняется или ожидает проверки.",
            reply_markup=admin_call_keyboard(),
        )
        return

    driver_requests[user_id] = {"step": "name"}

    await message.answer(
        "🚕 Регистрация водителя MOE TAXI\n\n"
        "Напишите ваше ФИО.",
        reply_markup=admin_call_keyboard(),
    )


# =========================
# СПИСОК ВОДИТЕЛЕЙ ДЛЯ АКТИВАЦИИ
# =========================

@dp.message(Command("activate_list"))
async def activate_list_handler(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ У вас нет прав администратора.")
        return

    rows = await db_pool.fetch(
        """
        SELECT user_id, name, phone, car, car_number, status
        FROM drivers
        WHERE status IN ('approved', 'pending_activation')
        ORDER BY name
        """
    )

    if not rows:
        await message.answer(
            "Нет водителей, ожидающих активации."
        )
        return

    await message.answer(
        f"🚕 Водители, ожидающие активации: {len(rows)}"
    )

    for row in rows:
        await message.answer(
            "👤 Водитель MOE TAXI\n\n"
            f"ФИО: {row['name']}\n"
            f"Телефон: {row['phone']}\n"
            f"Автомобиль: {row['car']}\n"
            f"Номер: {row['car_number']}\n"
            f"Telegram ID: {row['user_id']}\n"
            f"Статус: {row['status']}",
            reply_markup=activation_keyboard(row["user_id"]),
        )


# =========================
# ЗАПОЛНЕНИЕ ЗАЯВКИ ВОДИТЕЛЯ
# =========================

@dp.message(
    lambda message: message.from_user.id in driver_requests
)
async def driver_registration(message: Message):
    user_id = message.from_user.id
    text = message.text

    if not text:
        await message.answer("Отправьте данные текстом.")
        return

    data = driver_requests[user_id]

    if data["step"] == "pending":
        await message.answer(
            "Ваша заявка уже отправлена. Ожидайте проверки.",
            reply_markup=admin_call_keyboard(),
        )
        return

    if data["step"] == "name":
        data["name"] = text
        data["step"] = "phone"
        await message.answer("📱 Отправьте номер телефона.")
        return

    if data["step"] == "phone":
        if not is_valid_phone(text):
            await message.answer(
                "⚠️ Некорректный номер. Попробуйте ещё раз."
            )
            return

        data["phone"] = text
        data["step"] = "car"
        await message.answer(
            "🚗 Укажите марку и модель автомобиля."
        )
        return

    if data["step"] == "car":
        data["car"] = text
        data["step"] = "number"
        await message.answer(
            "🔢 Укажите государственный номер автомобиля."
        )
        return

    if data["step"] == "number":
        data["number"] = text

        await db_pool.execute(
            """
            INSERT INTO driver_requests
            (user_id, name, phone, car, car_number, status)
            VALUES ($1, $2, $3, $4, $5, 'pending')
            ON CONFLICT (user_id) DO UPDATE SET
                name = EXCLUDED.name,
                phone = EXCLUDED.phone,
                car = EXCLUDED.car,
                car_number = EXCLUDED.car_number,
                status = 'pending'
            """,
            user_id,
            data["name"],
            data["phone"],
            data["car"],
            data["number"],
        )

        data["step"] = "pending"

        for admin_id in ADMIN_IDS:
            try:
                await bot.send_message(
                    admin_id,
                    "🚕 Новая заявка водителя MOE TAXI!\n\n"
                    f"ФИО: {data['name']}\n"
                    f"Телефон: {data['phone']}\n"
                    f"Автомобиль: {data['car']}\n"
                    f"Номер: {data['number']}\n"
                    f"Telegram ID: {user_id}",
                    reply_markup=driver_keyboard(user_id),
                )
            except Exception as error:
                print(
                    f"Не удалось уведомить администратора "
                    f"{admin_id}: {error}"
                )

        await message.answer(
            "✅ Заявка отправлена администраторам!\n"
            "Ожидайте подтверждения.",
            reply_markup=admin_call_keyboard(),
        )


# =========================
# ОДОБРЕНИЕ И ОТКЛОНЕНИЕ ЗАЯВОК
# =========================

@dp.callback_query(
    lambda callback: callback.data
    and callback.data.startswith(("approve_", "reject_"))
)
async def driver_decision(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer(
            "У вас нет прав администратора.",
            show_alert=True,
        )
        return

    action, user_id_text = callback.data.split("_", 1)
    user_id = int(user_id_text)

    data = driver_requests.get(user_id)

    if data is None:
        row = await db_pool.fetchrow(
            "SELECT * FROM driver_requests WHERE user_id = $1",
            user_id,
        )

        if row is None:
            await callback.answer("Заявка уже обработана.")
            return

        data = {
            "name": row["name"],
            "phone": row["phone"],
            "car": row["car"],
            "number": row["car_number"],
        }

    if action == "approve":
        await db_pool.execute(
            """
            INSERT INTO drivers
            (user_id, name, phone, car, car_number, status)
            VALUES ($1, $2, $3, $4, $5, 'pending_activation')
            ON CONFLICT (user_id) DO UPDATE SET
                name = EXCLUDED.name,
                phone = EXCLUDED.phone,
                car = EXCLUDED.car,
                car_number = EXCLUDED.car_number,
                status = 'pending_activation'
            """,
            user_id,
            data["name"],
            data["phone"],
            data["car"],
            data["number"],
        )

        drivers[user_id] = {
            "name": data["name"],
            "phone": data["phone"],
            "car": data["car"],
            "number": data["number"],
            "status": "pending_activation",
        }

        await db_pool.execute(
            "DELETE FROM driver_requests WHERE user_id = $1",
            user_id,
        )

        await bot.send_message(
            user_id,
            "✅ Ваша регистрация в MOE TAXI одобрена!\n\n"
            "⏳ Ожидайте активации администратором.",
            reply_markup=admin_call_keyboard(),
        )

        await callback.message.edit_reply_markup(
            reply_markup=None
        )
        await callback.message.answer(
            "✅ Водитель одобрен. Ожидает активации."
        )

    elif action == "reject":
        await db_pool.execute(
            "DELETE FROM driver_requests WHERE user_id = $1",
            user_id,
        )

        await bot.send_message(
            user_id,
            "❌ Ваша заявка на регистрацию отклонена."
        )

        await callback.message.edit_reply_markup(
            reply_markup=None
        )
        await callback.message.answer("❌ Заявка отклонена.")

    driver_requests.pop(user_id, None)
    await callback.answer()


# =========================
# АКТИВАЦИЯ ВОДИТЕЛЯ
# =========================

@dp.callback_query(
    lambda callback: callback.data
    and callback.data.startswith("activate_")
)
async def activate_driver(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer(
            "У вас нет прав администратора.",
            show_alert=True,
        )
        return

    user_id = int(callback.data.split("_", 1)[1])

    row = await db_pool.fetchrow(
        """
        UPDATE drivers
        SET status = 'active'
        WHERE user_id = $1
          AND status IN ('approved', 'pending_activation')
        RETURNING user_id, name, phone, car, car_number, status
        """,
        user_id,
    )

    if row is None:
        await callback.answer(
            "Водитель уже активирован или не найден.",
            show_alert=True,
        )
        return

    drivers[user_id] = {
        "name": row["name"],
        "phone": row["phone"],
        "car": row["car"],
        "number": row["car_number"],
        "status": "active",
    }

    await bot.send_message(
        user_id,
        "🟢 Ваш доступ к MOE TAXI активирован!\n\n"
        "Теперь вы можете выходить на линию.",
        reply_markup=admin_call_keyboard(),
    )

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        f"✅ Водитель {row['name']} активирован."
    )

    await callback.answer("Водитель активирован!")


# =========================
# ПРОВЕРКА ЗАКАЗОВ
# =========================

@dp.message(Command("check"))
async def check_order_handler(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ Нет доступа.")
        return

    order = await db_pool.fetchrow(
        """
        SELECT id, status
        FROM taxi_orders
        WHERE status IN ('pending', 'pricing', 'offered')
        ORDER BY id DESC
        LIMIT 1
        """
    )

    if order is None:
        await message.answer("Нет активных заказов для проверки.")
        return

    active_count = await db_pool.fetchval(
        "SELECT COUNT(*) FROM drivers WHERE status = 'active'"
    )

    rejected_count = await db_pool.fetchval(
        """
        SELECT COUNT(*)
        FROM taxi_order_rejections
        WHERE order_id = $1
        """,
        order["id"],
    )

    available = await db_pool.fetch(
        """
        SELECT d.user_id
        FROM drivers d
        WHERE d.status = 'active'
          AND NOT EXISTS (
              SELECT 1
              FROM taxi_order_rejections r
              WHERE r.order_id = $1
                AND r.driver_id = d.user_id
          )
        """,
        order["id"],
    )

    await message.answer(
        "🔎 ПРОВЕРКА ЗАКАЗОВ\n\n"
        f"Заказ: №{order['id']}\n"
        f"Статус: {order['status']}\n"
        f"Активных водителей: {active_count}\n"
        f"Отказавшихся водителей: {rejected_count}\n"
        f"Доступных для рассылки: {len(available)}"
    )


# =========================
# ПОДТВЕРЖДЕНИЕ ЗАКАЗА ПАССАЖИРОМ
# =========================

@dp.message(Command("confirm"))
async def confirm_handler(message: Message):
    user_id = message.from_user.id

    if user_id not in orders:
        await message.answer("У вас нет оформляемого заказа.")
        return

    data = orders[user_id]

    if data["step"] != "confirm":
        await message.answer(
            "Сначала укажите адреса, количество пассажиров "
            "и номер телефона."
        )
        return

    if not is_valid_phone(data["phone"]):
        data["step"] = "phone"
        await message.answer(
            "⚠️ В заказе указан некорректный номер.\n"
            "Отправьте номер телефона ещё раз."
        )
        return

    order_id = await db_pool.fetchval(
        """
        INSERT INTO taxi_orders
        (passenger_id, from_address, to_address,
         passenger_phone, passenger_count)
        VALUES ($1, $2, $3, $4, $5)
        RETURNING id
        """,
        user_id,
        data["from"],
        data["to"],
        data["phone"],
        data["passenger_count"],
    )

    del orders[user_id]

    await message.answer(
        "✅ Ваш заказ отправлен водителям MOE TAXI!\n\n"
        f"📍 Откуда: {data['from']}\n"
        f"🏁 Куда: {data['to']}\n"
        f"👥 Пассажиров: {data['passenger_count']}\n\n"
        "Когда водитель предложит стоимость, "
        "вы получите уведомление от бота.\n\n"
        "Вы сможете согласиться или отказаться.",
        reply_markup=admin_call_keyboard(),
    )

    sent_count = await send_order_to_drivers(
        order_id,
        data["from"],
        data["to"],
    )

    if sent_count == 0:
        await message.answer(
            "⚠️ Сейчас нет доступных водителей. "
            "Ваш заказ сохранён и ожидает водителя.",
            reply_markup=admin_call_keyboard(),
        )


# =========================
# ВОДИТЕЛЬ ВЫБИРАЕТ ЗАКАЗ
# =========================

@dp.callback_query(
    lambda callback: callback.data
    and callback.data.startswith("order_accept_")
)
async def accept_order(callback: CallbackQuery):
    driver_id = callback.from_user.id

    driver = await db_pool.fetchrow(
        """
        SELECT name, phone, car, car_number
        FROM drivers
        WHERE user_id = $1 AND status = 'active'
        """,
        driver_id,
    )

    if driver is None:
        await callback.answer(
            "Вы не активированы как водитель.",
            show_alert=True,
        )
        return

    order_id = int(callback.data.split("_")[-1])

    order = await db_pool.fetchrow(
        """
        UPDATE taxi_orders
        SET status = 'pricing',
            accepted_by = $2
        WHERE id = $1
          AND status = 'pending'
          AND NOT EXISTS (
              SELECT 1
              FROM taxi_order_rejections r
              WHERE r.order_id = $1
                AND r.driver_id = $2
          )
        RETURNING passenger_id, from_address, to_address,
                  passenger_phone, passenger_count
        """,
        order_id,
        driver_id,
    )

    if order is None:
        await callback.answer(
            "❌ Этот заказ уже занят или недоступен.",
            show_alert=True,
        )
        await callback.message.edit_reply_markup(
            reply_markup=None
        )
        return

    driver_price_states[driver_id] = order_id

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        "🚕 Вы выбрали заказ!\n\n"
        f"📍 Откуда: {order['from_address']}\n"
        f"🏁 Куда: {order['to_address']}\n"
        f"👥 Пассажиров: {order['passenger_count']}\n\n"
        f"📱 Телефон пассажира: {order['passenger_phone']}\n\n"
        "Если адрес или детали неясны, можете позвонить "
        "пассажиру и уточнить информацию.\n\n"
        "Теперь напишите стоимость поездки в рублях.\n"
        "Например: 500",
        reply_markup=driver_cancel_keyboard(order_id),
    )

    try:
        await bot.send_contact(
            chat_id=driver_id,
            phone_number=order["passenger_phone"],
            first_name="Пассажир MOE TAXI",
        )
    except Exception as error:
        print(f"Не удалось отправить контакт пассажира: {error}")

    await callback.answer(
        "Теперь укажите стоимость поездки."
    )


# =========================
# ВОДИТЕЛЬ ОТПРАВЛЯЕТ ЦЕНУ
# =========================

@dp.message(
    lambda message: message.from_user.id in driver_price_states
)
async def driver_send_price(message: Message):
    driver_id = message.from_user.id
    order_id = driver_price_states.get(driver_id)

    if not message.text:
        await message.answer(
            "Напишите стоимость поездки цифрами. Например: 500"
        )
        return

    price = message.text.strip()
    price_digits = re.sub(r"\s+", "", price)

    if not price_digits.isdigit() or not (1 <= int(price_digits) <= 1000000):
        await message.answer(
            "⚠️ Укажите корректную стоимость цифрами.\n"
            "Например: 500"
        )
        return

    driver = await db_pool.fetchrow(
        """
        SELECT name, phone, car, car_number
        FROM drivers
        WHERE user_id = $1 AND status = 'active'
        """,
        driver_id,
    )

    order = await db_pool.fetchrow(
        """
        UPDATE taxi_orders
        SET status = 'offered',
            proposed_price = $3
        WHERE id = $1
          AND accepted_by = $2
          AND status = 'pricing'
        RETURNING passenger_id, from_address, to_address,
                  passenger_phone, passenger_count
        """,
        order_id,
        driver_id,
        price_digits,
    )

    if order is None:
        driver_price_states.pop(driver_id, None)
        await message.answer(
            "Этот заказ уже отменён или больше недоступен."
        )
        return

    driver_price_states.pop(driver_id, None)

    await message.answer(
        "✅ Ваша цена отправлена пассажиру!\n\n"
        f"💰 Предложенная стоимость: {price_digits} ₽\n\n"
        "Ожидайте ответа пассажира.",
        reply_markup=driver_cancel_keyboard(order_id),
    )

    try:
        await bot.send_message(
            order["passenger_id"],
            "🚕 Водитель предложил стоимость поездки!\n\n"
            f"📍 Откуда: {order['from_address']}\n"
            f"🏁 Куда: {order['to_address']}\n"
            f"👥 Пассажиров: {order['passenger_count']}\n\n"
            f"👤 Водитель: {driver['name']}\n"
            f"🚗 Автомобиль: {driver['car']}\n"
            f"Номер автомобиля: {driver['car_number']}\n\n"
            f"💰 Стоимость поездки: {price_digits} ₽\n\n"
            "Вы можете согласиться с ценой или отказаться.\n"
            "Если нужно уточнить детали, свяжитесь с водителем.",
            reply_markup=passenger_price_keyboard(order_id),
        )

        await bot.send_contact(
            chat_id=order["passenger_id"],
            phone_number=driver["phone"],
            first_name=driver["name"],
        )

    except Exception as error:
        print(
            f"Не удалось отправить предложение пассажиру: {error}"
        )


# =========================
# ПАССАЖИР СОГЛАШАЕТСЯ С ЦЕНОЙ
# =========================

@dp.callback_query(
    lambda callback: callback.data
    and callback.data.startswith("passenger_accept_")
)
async def passenger_accept_price(callback: CallbackQuery):
    order_id = int(callback.data.split("_")[-1])
    passenger_id = callback.from_user.id

    order = await db_pool.fetchrow(
        """
        UPDATE taxi_orders
        SET status = 'confirmed'
        WHERE id = $1
          AND passenger_id = $2
          AND status = 'offered'
        RETURNING accepted_by, proposed_price
        """,
        order_id,
        passenger_id,
    )

    if order is None:
        await callback.answer(
            "Предложение уже недоступно.",
            show_alert=True,
        )
        return

    driver_id = order["accepted_by"]
    driver_price_states.pop(driver_id, None)

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        "✅ Вы согласились с предложенной стоимостью!\n\n"
        f"💰 Стоимость поездки: {order['proposed_price']} ₽\n\n"
        "Водитель получил подтверждение вашего согласия."
    )

    try:
        await bot.send_message(
            driver_id,
            "✅ Пассажир согласился с вашей ценой!\n\n"
            f"🚕 Заказ №{order_id} закреплён за вами.\n"
            f"💰 Стоимость: {order['proposed_price']} ₽\n\n"
            "Свяжитесь с пассажиром при необходимости.",
        )

        passenger = await db_pool.fetchrow(
            """
            SELECT passenger_phone
            FROM taxi_orders
            WHERE id = $1
            """,
            order_id,
        )

        if passenger:
            await bot.send_contact(
                chat_id=driver_id,
                phone_number=passenger["passenger_phone"],
                first_name="Пассажир MOE TAXI",
            )

    except Exception as error:
        print(f"Не удалось уведомить водителя: {error}")

    await callback.answer("Заказ подтверждён!")


# =========================
# ПАССАЖИР ОТКАЗЫВАЕТСЯ ОТ ЦЕНЫ
# =========================

@dp.callback_query(
    lambda callback: callback.data
    and callback.data.startswith("passenger_reject_")
)
async def passenger_reject_price(callback: CallbackQuery):
    order_id = int(callback.data.split("_")[-1])
    passenger_id = callback.from_user.id

    async with db_pool.acquire() as connection:
        async with connection.transaction():
            order = await connection.fetchrow(
                """
                SELECT accepted_by, from_address, to_address
                FROM taxi_orders
                WHERE id = $1
                  AND passenger_id = $2
                  AND status = 'offered'
                FOR UPDATE
                """,
                order_id,
                passenger_id,
            )

            if order is not None:
                await connection.execute(
                    """
                    UPDATE taxi_orders
                    SET status = 'pending',
                        accepted_by = NULL,
                        proposed_price = NULL
                    WHERE id = $1
                    """,
                    order_id,
                )

                if order["accepted_by"] is not None:
                    await connection.execute(
                        """
                        INSERT INTO taxi_order_rejections
                        (order_id, driver_id)
                        VALUES ($1, $2)
                        ON CONFLICT DO NOTHING
                        """,
                        order_id,
                        order["accepted_by"],
                    )

    if order is None:
        await callback.answer(
            "Предложение уже недоступно.",
            show_alert=True,
        )
        return

    if order["accepted_by"] is not None:
        driver_price_states.pop(order["accepted_by"], None)
        try:
            await bot.send_message(
                order["accepted_by"],
                f"❌ Пассажир отказался от вашей цены по заказу №{order_id}.",
            )
        except Exception as error:
            print(f"Не удалось уведомить водителя: {error}")

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        "❌ Вы отказались от предложенной стоимости.\n\n"
        "Мы снова ищем другого водителя."
    )

    await callback.answer("Ищем другого водителя.")

    sent_count = await send_order_to_drivers(
        order_id,
        order["from_address"],
        order["to_address"],
    )

    if sent_count == 0:
        await bot.send_message(
            passenger_id,
            "⚠️ Пока нет других доступных водителей.\n"
            "Ваш заказ остаётся активным.",
            reply_markup=admin_call_keyboard(),
        )


# =========================
# ОТМЕНА ЗАКАЗА ВОДИТЕЛЕМ
# =========================

@dp.callback_query(
    lambda callback: callback.data
    and callback.data.startswith("order_cancel_")
)
async def cancel_accepted_order(callback: CallbackQuery):
    driver_id = callback.from_user.id
    order_id = int(callback.data.split("_")[-1])

    async with db_pool.acquire() as connection:
        async with connection.transaction():
            order = await connection.fetchrow(
                """
                UPDATE taxi_orders
                SET status = 'pending',
                    accepted_by = NULL,
                    proposed_price = NULL
                WHERE id = $1
                  AND accepted_by = $2
                  AND status IN ('pricing', 'offered')
                RETURNING passenger_id, from_address, to_address
                """,
                order_id,
                driver_id,
            )

            if order is not None:
                await connection.execute(
                    """
                    INSERT INTO taxi_order_rejections
                    (order_id, driver_id)
                    VALUES ($1, $2)
                    ON CONFLICT DO NOTHING
                    """,
                    order_id,
                    driver_id,
                )

    if order is None:
        await callback.answer(
            "Этот заказ уже не закреплён за вами.",
            show_alert=True,
        )
        return

    driver_price_states.pop(driver_id, None)

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        "❌ Вы отказались от заказа.",
        reply_markup=admin_call_keyboard(),
    )

    try:
        await bot.send_message(
            order["passenger_id"],
            "⚠️ Водитель отказался от заказа.\n\n"
            "Мы снова ищем другого водителя.",
            reply_markup=admin_call_keyboard(),
        )
    except Exception as error:
        print(f"Ошибка уведомления пассажира: {error}")

    sent_count = await send_order_to_drivers(
        order_id,
        order["from_address"],
        order["to_address"],
    )

    if sent_count == 0:
        await bot.send_message(
            order["passenger_id"],
            "⚠️ Пока нет других доступных водителей.\n"
            "Ваш заказ остаётся активным.",
            reply_markup=admin_call_keyboard(),
        )

    await callback.answer("Заказ отменён. Ищем другого водителя.")


# =========================
# АДМИН-ПАНЕЛЬ И РЕКЛАМНЫЕ РАССЫЛКИ
# =========================

@dp.message(Command("admin"))
async def admin_handler(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ У вас нет прав администратора.")
        return

    await message.answer(
        "⚙️ АДМИН-ПАНЕЛЬ MOE TAXI\n\n"
        "Выберите раздел:",
        reply_markup=admin_menu_keyboard(),
    )


@dp.callback_query(lambda callback: callback.data == "admin_stats")
async def admin_stats_handler(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("У вас нет прав администратора.", show_alert=True)
        return

    stats = await db_pool.fetchrow(
        """
        WITH local_day AS (
            SELECT
                (
                    date_trunc('day', NOW() AT TIME ZONE 'Asia/Vladivostok')
                    AT TIME ZONE 'Asia/Vladivostok'
                ) AT TIME ZONE 'UTC' AS day_start,
                (
                    date_trunc('day', NOW() AT TIME ZONE 'Asia/Vladivostok')
                    + INTERVAL '1 day'
                ) AT TIME ZONE 'Asia/Vladivostok' AT TIME ZONE 'UTC' AS day_end
        )
        SELECT
            (SELECT COUNT(DISTINCT passenger_id) FROM taxi_orders) AS passengers,
            (SELECT COUNT(DISTINCT user_id) FROM drivers) AS drivers,
            (SELECT COUNT(*) FROM taxi_orders) AS total_orders,
            (
                SELECT COUNT(*)
                FROM taxi_orders, local_day
                WHERE created_at >= local_day.day_start
                  AND created_at < local_day.day_end
            ) AS today_orders,
            (
                SELECT COUNT(*)
                FROM (
                    SELECT passenger_id AS user_id FROM taxi_orders
                    UNION
                    SELECT user_id FROM drivers
                ) AS all_users
            ) AS total_users
        """
    )

    await callback.message.answer(
        "📊 СТАТИСТИКА MOE TAXI\n\n"
        f"👥 Всего пользователей: {stats['total_users']}\n"
        f"🧍 Заказчиков: {stats['passengers']}\n"
        f"🚕 Зарегистрированных водителей: {stats['drivers']}\n\n"
        f"📅 Заказов сегодня: {stats['today_orders']}\n"
        f"📦 Всего заказов за всё время: {stats['total_orders']}"
    )
    await callback.answer()


@dp.callback_query(lambda callback: callback.data == "broadcast_start")
async def broadcast_start(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("У вас нет прав администратора.", show_alert=True)
        return

    await callback.message.answer(
        "📢 РЕКЛАМНАЯ РАССЫЛКА\n\nВыберите получателей:",
        reply_markup=broadcast_audience_keyboard(),
    )
    await callback.answer()


@dp.callback_query(
    lambda callback: callback.data in (
        "broadcast_passengers",
        "broadcast_drivers",
        "broadcast_all",
    )
)
async def broadcast_choose_audience(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("У вас нет прав администратора.", show_alert=True)
        return

    audience_map = {
        "broadcast_passengers": "passengers",
        "broadcast_drivers": "drivers",
        "broadcast_all": "all",
    }
    broadcast_states[callback.from_user.id] = {
        "step": "text",
        "audience": audience_map[callback.data],
    }

    await callback.message.answer(
        "✍️ Отправьте текст рекламного сообщения.\n\n"
        "Для отмены используйте команду /cancel_broadcast."
    )
    await callback.answer()


@dp.message(Command("cancel_broadcast"))
async def broadcast_cancel_command(message: Message):
    if not is_admin(message.from_user.id):
        return

    broadcast_states.pop(message.from_user.id, None)
    await message.answer("❌ Создание рассылки отменено.")


@dp.callback_query(lambda callback: callback.data == "broadcast_cancel")
async def broadcast_cancel(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("У вас нет прав администратора.", show_alert=True)
        return

    broadcast_states.pop(callback.from_user.id, None)
    await callback.message.answer("❌ Рассылка отменена.")
    await callback.answer()


@dp.message(
    lambda message: message.from_user.id in broadcast_states
    and broadcast_states[message.from_user.id].get("step") == "text"
)
async def broadcast_receive_text(message: Message):
    admin_id = message.from_user.id

    if not is_admin(admin_id):
        return

    if not message.text or not message.text.strip():
        await message.answer("Пожалуйста, отправьте рекламный текст сообщением.")
        return

    state = broadcast_states.get(admin_id)
    if not state or state.get("step") != "text":
        return

    state["text"] = message.text.strip()
    state["step"] = "confirm"

    audience_names = {
        "passengers": "Все пассажиры, оформившие заказ",
        "drivers": "Все зарегистрированные водители",
        "all": "Пассажиры и водители",
    }

    await message.answer(
        "👁 ПРЕДПРОСМОТР РАССЫЛКИ\n\n"
        f"👥 Получатели: {audience_names[state['audience']]}\n\n"
        "──────────────\n"
        f"{state['text']}\n"
        "──────────────\n\n"
        "Проверьте текст. Отправить рассылку?",
        reply_markup=broadcast_confirm_keyboard(),
    )


@dp.callback_query(lambda callback: callback.data == "broadcast_confirm")
async def broadcast_confirm(callback: CallbackQuery):
    admin_id = callback.from_user.id

    if not is_admin(admin_id):
        await callback.answer("У вас нет прав администратора.", show_alert=True)
        return

    state = broadcast_states.get(admin_id)
    if not state or state.get("step") != "confirm":
        await callback.answer(
            "Эта рассылка уже обработана или отменена.",
            show_alert=True,
        )
        return

    # Блокируем повторное нажатие до завершения отправки.
    state["step"] = "sending"
    audience = state["audience"]
    advertising_text = state["text"]

    if audience == "passengers":
        recipients = await db_pool.fetch(
            """
            SELECT DISTINCT passenger_id AS user_id
            FROM taxi_orders
            """
        )
    elif audience == "drivers":
        recipients = await db_pool.fetch(
            """
            SELECT user_id
            FROM drivers
            """
        )
    else:
        recipients = await db_pool.fetch(
            """
            SELECT passenger_id AS user_id
            FROM taxi_orders
            UNION
            SELECT user_id
            FROM drivers
            """
        )

    recipient_ids = list(dict.fromkeys(row["user_id"] for row in recipients))

    await callback.message.edit_reply_markup(reply_markup=None)
    progress_message = await callback.message.answer(
        "📢 Рассылка началась.\n"
        f"Получателей: {len(recipient_ids)}\n\n"
        "Пожалуйста, дождитесь итоговой статистики."
    )
    await callback.answer("Рассылка запущена.")

    success = 0
    failed = 0

    for user_id in recipient_ids:
        try:
            await bot.send_message(
                chat_id=user_id,
                text=advertising_text,
            )
            success += 1
        except Exception as error:
            failed += 1
            print(f"Ошибка рассылки пользователю {user_id}: {error}")

        # Небольшая пауза, чтобы не превышать ограничения Telegram.
        await asyncio.sleep(0.05)

    broadcast_states.pop(admin_id, None)

    result_text = (
        "✅ РАССЫЛКА ЗАВЕРШЕНА!\n\n"
        f"👥 Всего получателей: {len(recipient_ids)}\n"
        f"✅ Успешно отправлено: {success}\n"
        f"❌ Не доставлено: {failed}"
    )

    await progress_message.edit_text(result_text)
    await callback.message.answer(
        "Вы можете начать новую рассылку через админ-панель.",
        reply_markup=admin_menu_keyboard(),
    )


# =========================
# ОБРАБОТКА АДРЕСОВ, ПАССАЖИРОВ И ТЕЛЕФОНА
# =========================

@dp.message()
async def get_address(message: Message):
    user_id = message.from_user.id
    text = message.text

    if user_id not in orders:
        await message.answer(
            "Чтобы заказать такси, напишите /order.",
            reply_markup=admin_call_keyboard(),
        )
        return

    if not text:
        await message.answer(
            "Пожалуйста, отправьте данные текстом."
        )
        return

    data = orders[user_id]

    if data["step"] == "from":
        data["from"] = text
        data["step"] = "to"

        await message.answer(
            "📍 Адрес отправления сохранён!\n\n"
            "Теперь напишите адрес назначения."
        )
        return

    if data["step"] == "to":
        data["to"] = text
        data["step"] = "passenger_count"

        await message.answer(
            "👥 Сколько пассажиров поедет?\n\n"
            "Напишите количество цифрой."
        )
        return

    if data["step"] == "passenger_count":
        if not text.isdigit() or not (1 <= int(text) <= 8):
            await message.answer(
                "⚠️ Укажите количество пассажиров от 1 до 8."
            )
            return

        data["passenger_count"] = int(text)
        data["step"] = "phone"

        await message.answer(
            "📱 Теперь отправьте свой номер телефона.\n\n"
            "Например: +7 900 123-45-67"
        )
        return

    if data["step"] == "phone":
        if not is_valid_phone(text):
            await message.answer(
                "⚠️ Это не похоже на номер телефона.\n\n"
                "Введите номер ещё раз, например:\n"
                "+7 900 123-45-67"
            )
            return

        data["phone"] = text.strip()
        data["step"] = "confirm"

        await message.answer(
            "🚕 ПРОВЕРЬТЕ ВАШ ЗАКАЗ:\n\n"
            f"📍 Откуда: {data['from']}\n"
            f"🏁 Куда: {data['to']}\n"
            f"👥 Пассажиров: {data['passenger_count']}\n"
            f"📱 Телефон: {data['phone']}\n\n"
            "Напишите /confirm для отправки заказа водителям\n"
            "или /cancel для отмены.",
            reply_markup=admin_call_keyboard(),
        )
        return


# =========================
# ЗАПУСК БОТА
# =========================

async def main():
    await connect_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
