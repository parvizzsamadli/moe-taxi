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
    await message.answer(
        "🚕 Заказ такси\n\n"
        "Напишите адрес, откуда вас забрать."
    )

@dp.message()
async def other_messages(message: Message):
    await message.answer(
        "Я пока учусь работать. 🚕\n"
        "Напишите /start, чтобы открыть меню."
    )


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
