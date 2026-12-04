import asyncio
import os
import time
import subprocess
import json
from pathlib import Path
import pyttsx3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (
    Message, CallbackQuery, FSInputFile, InlineKeyboardMarkup, InlineKeyboardButton
)
from dotenv import load_dotenv

import database as db

# ==========================================
# НАСТРОЙКИ
# ==========================================
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

AUDIO_DIR = Path(__file__).parent / "audio"
AUDIO_DIR.mkdir(exist_ok=True)

# ==========================================
# ГЕНЕРАЦИЯ ГОЛОСА (pyttsx3)
# ==========================================
def create_voice_message(text: str, filename: str):
    engine = pyttsx3.init()
    voices = engine.getProperty('voices')
    is_russian = any('а' <= c <= 'я' for c in text.lower())
    
    for voice in voices:
        if is_russian and 'ru' in voice.id.lower():
            engine.setProperty('voice', voice.id)
            break
        elif not is_russian and 'en' in voice.id.lower():
            engine.setProperty('voice', voice.id)
            break
            
    engine.setProperty('rate', 150)
    filepath = AUDIO_DIR / filename
    engine.save_to_file(text, str(filepath))
    engine.runAndWait()
    return filepath

async def send_voice(message: Message, text: str):
    filename = f"voice_{message.from_user.id}_{int(time.time())}.wav"
    try:
        filepath = await asyncio.to_thread(create_voice_message, text, filename)
        await message.answer_voice(voice=FSInputFile(filepath))
        os.remove(filepath)
    except Exception as e:
        print(f"Ошибка озвучки: {e}")

# ==========================================
# ПРОВЕРКА ПРОИЗНОШЕНИЯ (OpenPronounce)
# ==========================================
async def check_pronunciation(audio_path: str, expected_text: str) -> int:
    process_env = os.environ.copy()
    process_env["PYTHONIOENCODING"] = "utf-8"
    process_env["PYTHONUTF8"] = "1"

    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["openpronounce", audio_path, expected_text, "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=process_env
        )
        
        if result.returncode == 0:
            analysis = json.loads(result.stdout)
            return int(analysis.get("score", 0))
        else:
            print(f"Ошибка OpenPronounce: {result.stderr}")
            return 0
    except Exception as e:
        print(f"Ошибка проверки: {e}")
        return 0

# ==========================================
# ОБРАБОТКА /start
# ==========================================
@dp.message(CommandStart())
async def start_handler(message: Message):
    db.create_user(message.from_user.id)
    user = db.get_user(message.from_user.id)
    
    if user['test_completed'] == 0:
        await message.answer("Привет! Давай определим твой уровень. Ответь на вопрос:")
        await message.answer("Как переводится 'Hello'?", 
                             reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                 [InlineKeyboardButton(text="Привет", callback_data="q1_correct")],
                                 [InlineKeyboardButton(text="Пока", callback_data="q1_wrong")]
                             ]))
    else:
        await show_lessons(message, user['level'])

# ==========================================
# ДЕРЕВО УРОКОВ
# ==========================================
async def show_lessons(message: Message, level: str):
    lessons = db.get_lessons(level)
    user = db.get_user(message.from_user.id)
    completed = json.loads(user['completed_lessons']) if user['completed_lessons'] else []
    
    keyboard = []
    for lesson in lessons:
        is_completed = "✅" if lesson['lesson_id'] in completed else ""
        keyboard.append([InlineKeyboardButton(text=f"Урок {lesson['lesson_id']}: {lesson['lesson_name']} {is_completed}", 
                                              callback_data=f"lesson_{lesson['lesson_id']}")])
    
    await message.answer(f"📚 Твой уровень: {level}\nXP: {user['xp']}\n\nВыбери урок:", 
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))

# ==========================================
# ОБРАБОТКА КНОПОК
# ==========================================
@dp.callback_query(F.data.startswith("q1_"))
async def test_handler(callback: CallbackQuery):
    db.set_test_completed(callback.from_user.id, "Beginner")
    await callback.message.delete()
    await callback.message.answer("Тест пройден! Твой уровень: Beginner.")
    user = db.get_user(callback.from_user.id)
    await show_lessons(callback.message, user['level'])

@dp.callback_query(F.data.startswith("lesson_"))
async def lesson_start(callback: CallbackQuery):
    lesson_id = int(callback.data.split("_")[1])
    user_id = callback.from_user.id
    user = db.get_user(user_id)
    
    phrase = db.get_lesson_phrase(user['level'], lesson_id, 1)
    
    if not phrase:
        await callback.message.answer("Фразы для этого урока закончились.")
        return
        
    db.update_progress(user_id, lesson_id=lesson_id, phrase_order=1)
    await callback.message.answer(f"🎯 Урок {lesson_id}. Фраза:\n\n{phrase}\n\nПослушай и повтори:")
    await send_voice(callback.message, phrase)
    await callback.message.answer("Отправь мне голосовое сообщение с этой фразой.")

# ==========================================
# ОБРАБОТКА ГОЛОСОВЫХ (С РЕАЛЬНОЙ ПРОВЕРКОЙ)
# ==========================================
@dp.message(F.voice)
async def voice_handler(message: Message):
    user = db.get_user(message.from_user.id)
    if not user['active_lesson_id']:
        await message.answer("Сначала выбери урок из дерева.")
        return

    await message.answer("🎧 Слушаю твоё произношение...")
    
    # Скачиваем голосовое
    timestamp = int(time.time() * 1000)
    file_path = AUDIO_DIR / f"{message.from_user.id}_{timestamp}.ogg"
    
    try:
        telegram_file = await bot.get_file(message.voice.file_id)
        await bot.download_file(telegram_file.file_path, destination=file_path)
        
        # Получаем текущую фразу из БД
        expected_phrase = db.get_lesson_phrase(user['level'], user['active_lesson_id'], user['phrase_order'])
        
        # ПРОВЕРКА
        score = await check_pronunciation(str(file_path), expected_phrase)
        
        if score >= 70: # Снизил порог до 70, чтобы не было слишком сложно
            next_phrase_order = user['phrase_order'] + 1
            db.update_progress(message.from_user.id, lesson_id=user['active_lesson_id'], phrase_order=next_phrase_order, xp_add=50)
            
            new_phrase = db.get_lesson_phrase(user['level'], user['active_lesson_id'], next_phrase_order)
            
            await message.answer(f"🎉 Отлично! Оценка: {score}/100. +50 XP.")
            
            if new_phrase:
                await message.answer(f"Следующая фраза:\n\n{new_phrase}")
                await send_voice(message, new_phrase)
            else:
                await message.answer("🏆 Урок полностью пройден! Возвращайся в меню.")
                await show_lessons(message, user['level'])
        else:
            await message.answer(f"📉 Оценка: {score}/100. Попробуй произнести фразу ещё раз, четче!")
            
    except Exception as e:
        print(f"Ошибка: {e}")
        await message.answer("Произошла ошибка при проверке. Попробуй еще раз.")
    finally:
        if file_path.exists():
            file_path.unlink()

# ==========================================
# ЗАПУСК
# ==========================================
async def main():
    db.init_db()
    print("Бот-школа запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())