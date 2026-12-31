
import asyncio
import os
import asyncpg
from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 8102873737

bot = Bot(token=TOKEN)
dp = Dispatcher()
db_pool = None

async def connect_db():
    global db_pool
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError("DATABASE_URL не найден")

    db_pool = await asyncpg.create_pool(database_url)
    print("PostgreSQL подключён!")

orders = {}
drivers = {}
driver_requests = {}
def driver_keyboard(user_id):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Одобрить",
                    callback_data=f"approve_{user_id}"
                ),
                InlineKeyboardButton(
                    text="❌ Отклонить",
                    callback_data=f"reject_{user_id}"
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
    await message.answer("🚕 Напишите адрес, откуда вас забрать.")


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
        await message.answer("Вы уже зарегистрированы как водитель.")
        return

    if user_id in driver_requests:
        await message.answer("Ваша заявка уже заполняется или ожидает проверки.")
        return

    driver_requests[user_id] = {"step": "name"}
    await message.answer("🚕 Регистрация водителя MOE TAXI\n\nНапишите ваше ФИО.")


@dp.message(lambda message: message.from_user.id in driver_requests)
async def driver_registration(message: Message):
    user_id = message.from_user.id
    text = message.text

    if not text:
        await message.answer("Отправьте данные текстом.")
        return

    data = driver_requests[user_id]

    if data["step"] == "name":
        data["name"] = text
        data["step"] = "phone"
        await message.answer("📱 Отправьте номер телефона.")
        return

    if data["step"] == "phone":
        data["phone"] = text
        data["step"] = "car"
        await message.answer("🚗 Укажите марку и модель автомобиля.")
        return

    if data["step"] == "car":
        data["car"] = text
        data["step"] = "number"
        await message.answer("🔢 Укажите государственный номер автомобиля.")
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
    data["number"]
)

        await bot.send_message(
            ADMIN_ID,
    "🚕 Новая заявка водителя MOE TAXI!\n\n"
    f"ФИО: {data['name']}\n"
    f"Телефон: {data['phone']}\n"
    f"Автомобиль: {data['car']}\n"
    f"Номер: {data['number']}\n"
    f"Telegram ID: {user_id}",
    reply_markup=driver_keyboard(user_id)
)

        data["step"] = "pending"

        await message.answer(
            "✅ Заявка отправлена администратору!\n"
            "Ожидайте подтверждения."
        )

@dp.callback_query(lambda c: c.data and c.data.startswith(("approve_", "reject_")))
async def driver_decision(callback: CallbackQuery):

if callback.from_user.id != ADMIN_ID:
await callback.answer("У вас нет прав администратора.", show_alert=True)
return

action, user_id = callback.data.split("_")
user_id = int(user_id)

if user_id not in driver_requests:
await callback.answer("Заявка уже обработана.")
return

data = driver_requests[user_id]

if action == "approve":
await db_pool.execute(
"""
INSERT INTO drivers
(user_id, name, phone, car, car_number, status)
VALUES ($1, $2, $3, $4, $5, 'approved')
ON CONFLICT (user_id) DO UPDATE SET
name = EXCLUDED.name,
phone = EXCLUDED.phone,
car = EXCLUDED.car,
car_number = EXCLUDED.car_number,
status = 'approved'
""",
user_id,
data["name"],
data["phone"],
data["car"],
data["number"]
)

drivers[user_id] = data.copy()
drivers[user_id]["status"] = "approved"

await db_pool.execute(
"DELETE FROM driver_requests WHERE user_id = $1",
user_id
)

await bot.send_message(
user_id,
"✅ Ваша регистрация в MOE TAXI одобрена!\n\n"
"Для получения заказов необходимо активировать доступ."
)

await callback.message.edit_reply_markup(reply_markup=None)
await callback.message.answer("✅ Водитель одобрен.")

elif action == "reject":
await db_pool.execute(
"DELETE FROM driver_requests WHERE user_id = $1",
user_id
)

await bot.send_message(
user_id,
"❌ Ваша заявка на регистрацию отклонена."
)

await callback.message.edit_reply_markup(reply_markup=None)
await callback.message.answer("❌ Заявка отклонена.")

del driver_requests[user_id]
await callback.answer()

@dp.message(Command("confirm"))
async def confirm_handler(message: Message):
    user_id = message.from_user.id

    if user_id not in orders:
        await message.answer("У вас нет активного заказа.")
        return

    if orders[user_id]["step"] != "confirm":
        await message.answer("Сначала укажите оба адреса.")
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
        await message.answer("Чтобы заказать такси, напишите /order.")
        return

    if not text:
        await message.answer("Пожалуйста, отправьте адрес текстом.")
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
