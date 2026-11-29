
import asyncio
import os
import time
import json
import subprocess

from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message
from dotenv import load_dotenv

# Загружаем переменные из файла .env
load_dotenv()

# Получаем токен Telegram-бота
BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise ValueError("Не найден BOT_TOKEN в файле .env")

# Создаём бота и диспетчер
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Создаём папку audio
AUDIO_DIR = Path(__file__).parent / "audio"
AUDIO_DIR.mkdir(exist_ok=True)

# Образец текста для проверки произношения
EXPECTED_TEXT = "hi how are you"


# Обработчик команды /start
@dp.message(CommandStart())
async def start_handler(message: Message):
    await message.answer(
        "Привет! Я AI-репетитор. "
        "Отправь мне голосовое сообщение на английском, "
        "и я проверю твоё произношение."
    )


# Обработчик голосовых сообщений
@dp.message(F.voice)
async def voice_handler(message: Message):

    await message.answer(
        "Я получил твое голосовое сообщение. "
        "Сейчас я скачаю его и проверю."
    )

    # Получаем информацию о голосовом сообщении
    voice = message.voice

    # Создаём уникальное имя файла
    timestamp = int(time.time() * 1000)
    user_id = message.from_user.id

    file_name = f"{user_id}_{timestamp}.ogg"
    file_path = AUDIO_DIR / file_name

    # Скачиваем голосовое сообщение
    telegram_file = await bot.get_file(voice.file_id)

    await bot.download_file(
        telegram_file.file_path,
        destination=file_path
    )

    print(f"Голосовое сохранено: {file_path}")

    await message.answer("Начинаю проверку произношения...")

    try:
        # Копируем системные переменные окружения
        process_env = os.environ.copy()

        # Принудительно устанавливаем UTF-8
        process_env["PYTHONIOENCODING"] = "utf-8"
        process_env["PYTHONUTF8"] = "1"

        # Запускаем OpenPronounce
        result = subprocess.run(
            [
                "openpronounce",
                str(file_path),
                EXPECTED_TEXT,
                "--json"
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=process_env
        )

        # Проверяем результат выполнения программы
        if result.returncode != 0:
            print("Ошибка OpenPronounce:", result.stderr)

            await message.answer(
                "Не удалось проверить произношение. "
                "Произошла ошибка OpenPronounce."
            )
            return

        # Преобразуем JSON в словарь Python
        analysis = json.loads(result.stdout)

        # Получаем общую оценку
        score = analysis.get("score", "Нет оценки")

        # Получаем дополнительные оценки
        scores = analysis.get("scores") or {}

        accuracy = scores.get("accuracy", "Нет данных")
        fluency = scores.get("fluency", "Нет данных")
        prosodic = scores.get("prosodic", "Нет данных")

        # Получаем список ошибок
        differences = analysis.get("differences") or {}
        errors = differences.get("errors", [])

        # Формируем сообщение
        response = (
            "Результаты проверки произношения:\n\n"
            f"Общая оценка: {score}/100\n"
            f"Точность произношения: {accuracy}\n"
            f"Беглость речи: {fluency}\n"
            f"Интонация: {prosodic}\n\n"
            "Ошибки:\n"
        )

        if errors:
            for error in errors:
                word = error.get("word", "Неизвестное слово")
                expected = error.get("expected", "Нет данных")
                actual = error.get("actual") or "Не произнесено"

                response += (
                    f"\nСлово: {word}\n"
                    f"Правильно: {expected}\n"
                    f"Произнесено: {actual}\n"
                )
        else:
            response += "Ошибок не обнаружено."

        # Проверяем надёжность оценки
        if not analysis.get("reliable", True):
            reasons = analysis.get("reasons", [])

            response += (
                "\n\nВнимание: оценка может быть неточной."
            )

            if reasons:
                response += "\nПричина: " + "; ".join(reasons)

        # Отправляем результат пользователю
        await message.answer(response)

    except FileNotFoundError:
        await message.answer(
            "Ошибка: OpenPronounce не найден. "
            "Проверь установку программы и PATH."
        )

    except json.JSONDecodeError:
        await message.answer(
            "Ошибка: не удалось прочитать результат OpenPronounce."
        )

    except Exception as error:
        print("Ошибка:", error)

        await message.answer(
            "Произошла ошибка при обработке голосового сообщения."
        )


# Функция запуска бота
async def main():
    await dp.start_polling(bot)


# Точка входа в программу
if __name__ == "__main__":
    asyncio.run(main())

