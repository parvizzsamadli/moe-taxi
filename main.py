import asyncio
import os

from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 8102873737

bot = Bot(token=TOKEN)
dp = Dispatcher()

orders = {}
drivers = {}
driver_requests = {}

@dp.message(CommandStart())
async def start_handler(message: Message):
    await message.answer(
        "🚕 Добро пожаловать в «Моё Такси»!\n\n"
        "Сервис заказа такси в городе Облучье.\n\n"
        "Команды:\n"
        "/order — заказать такси\n"
        "/cancel — отменить заказ"
    )


@dp.message(Command("order"))
async def order_handler(message: Message):
    orders[message.from_user.id] = {"step": "from"}

    await message.answer(
        "🚕 Заказ такси\n\n"
        "Напишите адрес, откуда вас забрать."
    )


@dp.message(Command("cancel"))
async def cancel_handler(message: Message):
    user_id = message.from_user.id

    if user_id in orders:
        del orders[user_id]
        await message.answer("❌ Заказ отменён.")
    else:
        await message.answer("У вас нет активного заказа.")

@dp.message()
@dp.message(lambda message: message.from_user.id in driver_requests)
    user_id = message.from_user.id
    
    if user_id not in driver_requests:
    return
    
    text = message.text
    
    if not text:
    await message.answer("Отправьте данные текстом.")
    return
    
    if driver_requests[user_id]["step"] == "name":
    driver_requests[user_id]["name"] = text
    driver_requests[user_id]["step"] = "phone"
    
    await message.answer(
    "📱 Теперь отправьте ваш номер телефона."
    )
    return

@dp.message()
async def get_address(message: Message):
    @dp.message(Command("driver"))
        async def driver_handler(message: Message):
        user_id = message.from_user.id
        
        if user_id in drivers:
        await message.answer("Вы уже зарегистрированы как водитель.")
        return
        
        driver_requests[user_id] = {"step": "name"}
        
        await message.answer(
        "🚕 Регистрация водителя MOE TAXI\n\n"
        "Для начала напишите ваше ФИО."
        )
    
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
        return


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


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
