
import asyncio
import os

from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")

bot = Bot(token=TOKEN)
dp = Dispatcher()

orders = {}


@dp.message(CommandStart())
async def start_handler(message: Message):
    await message.answer(
        "🚕 Добро пожаловать в «Моё Такси»!\n\n"
        "Сервис заказа такси в городе Облучье.\n\n"
        "Нажмите /order, чтобы заказать поездку."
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
        await message.answer("❌ Ваш заказ отменён.")
    else:
        await message.answer("У вас нет активного заказа.")


@dp.message()
async def get_address(message: Message):
    user_id = message.from_user.id

    if user_id in orders and orders[user_id]["step"] == "from":
        orders[user_id]["from"] = message.text
        orders[user_id]["step"] = "to"

        await message.answer(
            "📍 Адрес отправления сохранён!\n\n"
            "Теперь напишите, куда вас отвезти."
        )
        return

    if user_id in orders and orders[user_id]["step"] == "to":
        orders[user_id]["to"] = message.text

        await message.answer(
            "✅ Адрес назначения сохранён!\n\n"
            f"Откуда: {orders[user_id]['from']}\n"
            f"Куда: {orders[user_id]['to']}\n\n"
            "Ваш маршрут записан."
        )

        del orders[user_id]
        return


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
