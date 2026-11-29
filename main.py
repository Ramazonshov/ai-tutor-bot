
import asyncio
import os
import time
import json
import subprocess

from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, FSInputFile
from dotenv import load_dotenv
from gtts import gTTS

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

        # Формируем текстовый результат на английском
        response = (
            "Your pronunciation results:\n\n"
            f"Overall score: {score} out of 100\n"
            f"Pronunciation accuracy: {accuracy}\n"
            f"Fluency: {fluency}\n"
            f"Intonation: {prosodic}\n\n"
            "Pronunciation mistakes:\n"
        )

        if errors:
            for error in errors:
                word = error.get("word", "Unknown word")
                expected = error.get("expected", "Not available")
                actual = error.get("actual") or "Not pronounced"

                response += (
                    f"\nWord: {word}\n"
                    f"Correct pronunciation: {expected}\n"
                    f"Your pronunciation: {actual}\n"
                )
        else:
            response += "No mistakes detected."

        # Проверяем надёжность оценки
        if not analysis.get("reliable", True):
            reasons = analysis.get("reasons", [])

            response += (
                "\n\nWarning: The assessment may be inaccurate."
            )

            if reasons:
                response += "\nReason: " + "; ".join(reasons)

        # Отправляем текстовый результат
        await message.answer(response)

        # Создаём путь для временного MP3-файла
        audio_response_path = AUDIO_DIR / "response.mp3"

        try:
            # Генерируем английскую озвучку
            tts = gTTS(text=response, lang="en")
            tts.save(str(audio_response_path))

            # Отправляем аудио как голосовое сообщение
            audio_file = FSInputFile(audio_response_path)

            await message.answer_voice(voice=audio_file)

        finally:
            # Удаляем MP3 после отправки
            if audio_response_path.exists():
                audio_response_path.unlink()
                print("Временный MP3-файл удалён.")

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
