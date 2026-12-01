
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
from openai import OpenAI


# Загружаем переменные из файла .env
load_dotenv()

# Получаем ключи
BOT_TOKEN = os.getenv("BOT_TOKEN")
VSEGPT_API_KEY = os.getenv("VSEGPT_API_KEY")

if not BOT_TOKEN:
    raise ValueError("Не найден BOT_TOKEN в файле .env")

if not VSEGPT_API_KEY:
    raise ValueError("Не найден VSEGPT_API_KEY в файле .env")


# Создаём Telegram-бота
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


# Создаём клиент VseGPT
client = OpenAI(
    api_key=VSEGPT_API_KEY,
    base_url="https://api.vsegpt.ru/v1"
)

MODEL = "openai/gpt-4o-mini"


# Создаём папку audio
AUDIO_DIR = Path(__file__).parent / "audio"
AUDIO_DIR.mkdir(exist_ok=True)


# Здесь храним последнюю фразу каждого пользователя
user_phrases = {}


# Генерация английской фразы через VseGPT
def generate_phrase(user_request: str) -> str:

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "Ты AI-репетитор английского языка. "
                    "Пользователь пишет тебе на русском языке. "
                    "Пойми его запрос и создай одну короткую "
                    "естественную английскую фразу для тренировки "
                    "произношения. Уровень английского A1-A2. "
                    "Фраза должна соответствовать теме запроса. "
                    "Отвечай только английской фразой. "
                    "Не добавляй перевод, объяснения и кавычки."
                )
            },
            {
                "role": "user",
                "content": user_request
            }
        ],
        temperature=0.7,
        max_tokens=100
    )

    phrase = response.choices[0].message.content

    if not phrase:
        raise ValueError("VseGPT вернул пустой ответ.")

    return phrase.strip().strip('"')


# Генерация и отправка голосового сообщения
async def send_voice(message: Message, text: str):

    # Создаём уникальное имя MP3
    timestamp = int(time.time() * 1000)
    user_id = message.from_user.id

    audio_path = AUDIO_DIR / f"response_{user_id}_{timestamp}.mp3"

    try:
        # Создаём английскую озвучку
        tts = gTTS(text=text, lang="en")

        # Сохраняем MP3
        await asyncio.to_thread(tts.save, str(audio_path))

        # Отправляем голосовое сообщение
        audio_file = FSInputFile(audio_path)

        await message.answer_voice(voice=audio_file)

    finally:
        # Удаляем временный MP3
        if audio_path.exists():
            audio_path.unlink()
            print("Временный MP3 удалён.")


# Обработчик команды /start
@dp.message(CommandStart())
async def start_handler(message: Message):

    await message.answer(
        "Привет! Я AI-репетитор английского языка.\n\n"
        "Напиши мне на русском, какую фразу хочешь потренировать.\n"
        "Например: «Дай мне фразу про путешествия».\n\n"
        "Я создам английскую фразу, озвучу её, "
        "а затем проверю твоё произношение."
    )


# Обработчик обычных текстовых сообщений
@dp.message(F.text & ~F.text.startswith("/"))
async def text_handler(message: Message):

    user_id = message.from_user.id
    user_request = message.text

    await message.answer(
        "Подбираю английскую фразу для тренировки..."
    )

    try:
        # Получаем фразу от VseGPT
        phrase = await asyncio.to_thread(
            generate_phrase,
            user_request
        )

        # Сохраняем фразу для этого пользователя
        user_phrases[user_id] = phrase

        # Отправляем фразу текстом
        await message.answer(
            f"Твоя фраза для тренировки:\n\n{phrase}"
        )

        # Озвучиваем фразу
        await send_voice(message, phrase)

    except Exception as error:
        print("Ошибка VseGPT или TTS:", error)

        await message.answer(
            "Не удалось создать или озвучить фразу. "
            "Попробуй ещё раз немного позже."
        )


# Обработчик голосовых сообщений
@dp.message(F.voice)
async def voice_handler(message: Message):

    user_id = message.from_user.id

    # Проверяем, есть ли фраза для этого пользователя
    expected_text = user_phrases.get(user_id)

    if not expected_text:
        await message.answer(
            "Сначала напиши мне на русском, "
            "какую английскую фразу ты хочешь потренировать.\n\n"
            "Например: «Дай мне фразу про путешествия»."
        )
        return

    await message.answer(
        "Я получил твоё голосовое сообщение. "
        "Сейчас проверю произношение."
    )

    # Получаем информацию о голосовом сообщении
    voice = message.voice

    # Создаём уникальное имя файла
    timestamp = int(time.time() * 1000)

    file_name = f"{user_id}_{timestamp}.ogg"
    file_path = AUDIO_DIR / file_name

    try:
        # Скачиваем голосовое сообщение
        telegram_file = await bot.get_file(voice.file_id)

        await bot.download_file(
            telegram_file.file_path,
            destination=file_path
        )

        print(f"Голосовое сохранено: {file_path}")
        print(f"Проверяемая фраза: {expected_text}")

        await message.answer(
            f"Проверяем фразу:\n{expected_text}"
        )

        # Настраиваем кодировку UTF-8
        process_env = os.environ.copy()
        process_env["PYTHONIOENCODING"] = "utf-8"
        process_env["PYTHONUTF8"] = "1"

        # Запускаем OpenPronounce с последней фразой пользователя
        result = await asyncio.to_thread(
            subprocess.run,
            [
                "openpronounce",
                str(file_path),
                expected_text,
                "--json"
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=process_env
        )

        # Проверяем результат выполнения
        if result.returncode != 0:

            print("Ошибка OpenPronounce:", result.stderr)

            await message.answer(
                "Не удалось проверить произношение. "
                "Произошла ошибка OpenPronounce."
            )
            return

        # Преобразуем JSON в словарь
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

        # Формируем результат проверки
        response = (
            "Your pronunciation results:\n\n"
            f"Practice phrase: {expected_text}\n\n"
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

        # Озвучиваем результат
        await send_voice(message, response)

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

        print("Ошибка обработки голосового сообщения:", error)

        await message.answer(
            "Произошла ошибка при обработке голосового сообщения."
        )


# Запуск бота
async def main():

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
