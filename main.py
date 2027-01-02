
import asyncio
import os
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

if not TOKEN:
    raise RuntimeError("BOT_TOKEN не найден")

bot = Bot(token=TOKEN)
dp = Dispatcher()
db_pool = None

orders = {}
drivers = {}
driver_requests = {}


async def connect_db():
    global db_pool

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL не найден")

    db_pool = await asyncpg.create_pool(database_url)
    print("PostgreSQL подключён!")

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


@dp.message(CommandStart())
async def start_handler(message: Message):
    await message.answer(
        "🚕 Добро пожаловать в MOE TAXI!\n\n"
        "Сервис заказа такси в городе Облучье.\n\n"
        "/order — заказать такси\n"
        "/cancel — отменить заказ\n"
        "/driver — стать водителем"
    )


@dp.message(Command("order"))
async def order_handler(message: Message):
    orders[message.from_user.id] = {"step": "from"}

    await message.answer(
        "🚕 Напишите адрес, откуда вас забрать."
    )


@dp.message(Command("cancel"))
async def cancel_handler(message: Message):
    user_id = message.from_user.id

    if user_id in orders:
        del orders[user_id]
        await message.answer("❌ Заказ отменён.")
    else:
        await message.answer("У вас нет активного заказа.")


@dp.message(Command("driver"))
async def driver_handler(message: Message):
    user_id = message.from_user.id

    if user_id in drivers:
        status = drivers[user_id]["status"]

        if status == "active":
            await message.answer(
                "🟢 Вы уже активированы как водитель MOE TAXI."
            )
        else:
            await message.answer(
                "✅ Ваша регистрация одобрена.\n\n"
                "Ожидайте активации администратора."
            )
        return

    if user_id in driver_requests:
        await message.answer(
            "Ваша заявка уже заполняется или ожидает проверки."
        )
        return

    driver_requests[user_id] = {"step": "name"}

    await message.answer(
        "🚕 Регистрация водителя MOE TAXI\n\n"
        "Напишите ваше ФИО."
    )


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
            "Ваша заявка уже отправлена. Ожидайте проверки."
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
            "Ожидайте подтверждения."
        )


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
            "⏳ Ожидайте активации администратором."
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
        "Теперь вы можете выходить на линию."
    )

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        f"✅ Водитель {row['name']} активирован."
    )

    await callback.answer("Водитель активирован!")


@dp.message(Command("confirm"))
async def confirm_handler(message: Message):
    user_id = message.from_user.id

    if user_id not in orders:
        await message.answer("У вас нет активного заказа.")
        return

    if orders[user_id]["step"] != "confirm":
        await message.answer(
            "Сначала укажите оба адреса."
        )
        return

    await message.answer(
        "✅ Маршрут подтверждён!\n\n"
        f"Откуда: {orders[user_id]['from']}\n"
        f"Куда: {orders[user_id]['to']}\n\n"
        "Пока заказ записан только в боте."
    )

    del orders[user_id]


@dp.message()
async def get_address(message: Message):
    user_id = message.from_user.id
    text = message.text

    if user_id not in orders:
        await message.answer(
            "Чтобы заказать такси, напишите /order."
        )
        return

    if not text:
        await message.answer(
            "Пожалуйста, отправьте адрес текстом."
        )
        return

    if orders[user_id]["step"] == "from":
        orders[user_id]["from"] = text
        orders[user_id]["step"] = "to"

        await message.answer(
            "📍 Адрес отправления сохранён!\n\n"
            "Теперь напишите адрес назначения."
        )
        return

    if orders[user_id]["step"] == "to":
        orders[user_id]["to"] = text
        orders[user_id]["step"] = "confirm"

        await message.answer(
            "🚕 Проверьте маршрут:\n\n"
            f"Откуда: {orders[user_id]['from']}\n"
            f"Куда: {orders[user_id]['to']}\n\n"
            "Напишите /confirm для подтверждения\n"
            "или /cancel для отмены."
        )


async def main():
    await connect_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
