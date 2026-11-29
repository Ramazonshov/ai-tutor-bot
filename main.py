import asyncio
import os

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import Message
from dotenv import load_dotenv

# Загружаем переменные из файла .env
load_dotenv()

# Получаем токен Telegram-бота
BOT_TOKEN = os.getenv("BOT_TOKEN")

# Проверяем наличие токена
if not BOT_TOKEN:
    raise ValueError("Не найден BOT_TOKEN в файле .env")

# Создаём бота и диспетчер
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


# Обработчик команды /start
@dp.message(CommandStart())
async def start_handler(message: Message):
    await message.answer(
        "Привет! Я AI-репетитор. "
        "Отправь мне голосовое сообщение на английском, "
        "и я проверю твоё произношение."
    )


# Функция запуска бота
async def main():
    await dp.start_polling(bot)


# Точка входа в программу
if __name__ == "__main__":
    asyncio.run(main())
