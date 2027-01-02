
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
ADMIN_ID = 8102873737
ADMIN_PHONE = os.getenv("ADMIN_PHONE", "").strip()

if not TOKEN:
    raise RuntimeError("BOT_TOKEN не найден")

bot = Bot(token=TOKEN)
dp = Dispatcher()
db_pool = None

orders = {}
drivers = {}
driver_requests = {}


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


def driver_keyboard(user_id: int) -> InlineKeyboardMarkup:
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


def activation_keyboard(user_id: int) -> InlineKeyboardMarkup:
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


def accept_order_keyboard(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚕 Принять заказ",
                    callback_data=f"order_accept_{order_id}",
                )
            ]
        ]
    )


def accepted_order_keyboard(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="❌ Отменить заказ",
                    callback_data=f"order_cancel_{order_id}",
                )
            ]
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
) -> int:

    order_status = await db_pool.fetchval(
        """
        SELECT status
        FROM taxi_orders
        WHERE id = $1
        """,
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

    sent_count = 0

    for driver in active_drivers:
        try:
            await bot.send_message(
                driver["user_id"],
                "🚕 НОВЫЙ ЗАКАЗ MOE TAXI!\n\n"
                f"📍 Откуда: {from_address}\n"
                f"🏁 Куда: {to_address}\n\n"
                "Нажмите кнопку, чтобы принять заказ.",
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
# КНОПКА ЗВОНКА АДМИНИСТРАТОРУ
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
          AND status = 'pending'
        RETURNING id
        """,
        user_id,
    )

    if row:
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
    if message.from_user.id != ADMIN_ID:
        await message.answer(
            "⛔ У вас нет прав администратора."
        )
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

        await bot.send_message(
            ADMIN_ID,
            "🚕 Новая заявка водителя MOE TAXI!\n\n"
            f"ФИО: {data['name']}\n"
            f"Телефон: {data['phone']}\n"
            f"Автомобиль: {data['car']}\n"
            f"Номер: {data['number']}\n"
            f"Telegram ID: {user_id}",
            reply_markup=driver_keyboard(user_id),
        )

        await message.answer(
            "✅ Заявка отправлена администратору!\n"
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
    if callback.from_user.id != ADMIN_ID:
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
    if callback.from_user.id != ADMIN_ID:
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
    if message.from_user.id != ADMIN_ID:
        await message.answer("⛔ Нет доступа.")
        return

    order = await db_pool.fetchrow(
        """
        SELECT id, status
        FROM taxi_orders
        WHERE status = 'pending'
        ORDER BY id DESC
        LIMIT 1
        """
    )

    if order is None:
        await message.answer("Нет активных заказов для проверки.")
        return

    active_count = await db_pool.fetchval(
        """
        SELECT COUNT(*)
        FROM drivers
        WHERE status = 'active'
        """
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
        "🔎 ПРОВЕРКА ПОВТОРНОЙ РАССЫЛКИ\n\n"
        f"Заказ: №{order['id']}\n"
        f"Статус: {order['status']}\n"
        f"Активных водителей: {active_count}\n"
        f"Отказавшихся водителей: {rejected_count}\n"
        f"Доступных для рассылки: {len(available)}"
    )


# =========================
# ПОДТВЕРЖДЕНИЕ ЗАКАЗА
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
            "Сначала укажите адреса и номер телефона."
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
        (passenger_id, from_address, to_address, passenger_phone)
        VALUES ($1, $2, $3, $4)
        RETURNING id
        """,
        user_id,
        data["from"],
        data["to"],
        data["phone"],
    )

    del orders[user_id]

    await message.answer(
        "✅ Ваш заказ отправлен водителям MOE TAXI!\n\n"
        f"Откуда: {data['from']}\n"
        f"Куда: {data['to']}\n\n"
        "Когда водитель примет заказ, вы получите его "
        "имя и номер телефона.\n\n"
        "Стоимость поездки вы обсудите напрямую с водителем.",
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
# ПРИНЯТИЕ ЗАКАЗА ВОДИТЕЛЕМ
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
        SET status = 'accepted',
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
                  passenger_phone
        """,
        order_id,
        driver_id,
    )

    if order is None:
        await callback.answer(
            "❌ Этот заказ уже принят другим водителем, "
            "отменён или недоступен вам.",
            show_alert=True,
        )
        await callback.message.edit_reply_markup(
            reply_markup=None
        )
        return

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        "✅ Вы приняли заказ!\n\n"
        f"Откуда: {order['from_address']}\n"
        f"Куда: {order['to_address']}\n\n"
        f"📱 Телефон пассажира: {order['passenger_phone']}\n\n"
        "Свяжитесь с пассажиром и договоритесь о стоимости поездки.\n\n"
        "Если вы не можете выполнить заказ, нажмите кнопку отмены.",
        reply_markup=accepted_order_keyboard(order_id),
    )

    try:
        await bot.send_message(
            order["passenger_id"],
            "🚕 Ваш заказ принят!\n\n"
            f"Водитель: {driver['name']}\n"
            f"Телефон водителя: {driver['phone']}\n"
            f"Автомобиль: {driver['car']}\n"
            f"Номер автомобиля: {driver['car_number']}\n\n"
            "Свяжитесь с водителем, чтобы договориться "
            "о стоимости поездки.",
            reply_markup=admin_call_keyboard(),
        )
    except Exception as error:
        print(
            f"Не удалось уведомить пассажира "
            f"{order['passenger_id']}: {error}"
        )

    await callback.answer("Заказ закреплён за вами!")


# =========================
# ОТМЕНА ПРИНЯТОГО ЗАКАЗА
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
                    accepted_by = NULL
                WHERE id = $1
                  AND accepted_by = $2
                  AND status = 'accepted'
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

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        "❌ Вы отменили принятый заказ.\n"
        "Этот заказ больше не будет отправляться вам.",
        reply_markup=admin_call_keyboard(),
    )

    try:
        await bot.send_message(
            order["passenger_id"],
            "⚠️ Водитель отменил ваш заказ.\n\n"
            "Мы снова ищем другого водителя. "
            "Пожалуйста, ожидайте.",
            reply_markup=admin_call_keyboard(),
        )
    except Exception as error:
        print(
            f"Не удалось уведомить пассажира "
            f"{order['passenger_id']}: {error}"
        )

    sent_count = await send_order_to_drivers(
        order_id,
        order["from_address"],
        order["to_address"],
    )

    if sent_count == 0:
        try:
            await bot.send_message(
                order["passenger_id"],
                "⚠️ Пока нет других доступных водителей.\n\n"
                "Ваш заказ остаётся активным и ожидает водителя.",
                reply_markup=admin_call_keyboard(),
            )
        except Exception as error:
            print(
                f"Не удалось отправить сообщение пассажиру: {error}"
            )

    await callback.answer("Заказ отменён. Ищем другого водителя.")


# =========================
# ОБРАБОТКА АДРЕСОВ И ТЕЛЕФОНА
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
            "🚕 Проверьте ваш заказ:\n\n"
            f"📍 Откуда: {data['from']}\n"
            f"🏁 Куда: {data['to']}\n"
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
