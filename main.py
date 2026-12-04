
import asyncio
import os
import time
import subprocess
import json
from pathlib import Path

import pyttsx3
from openai import OpenAI

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    LabeledPrice,
    PreCheckoutQuery
)
from dotenv import load_dotenv

import database as db


# ==========================================
# НАСТРОЙКИ
# ==========================================
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
VSEGPT_API_KEY = os.getenv("VSEGPT_API_KEY")

if not BOT_TOKEN:
    raise ValueError("Не найден BOT_TOKEN в .env")

if not VSEGPT_API_KEY:
    raise ValueError("Не найден VSEGPT_API_KEY в .env")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

client = OpenAI(
    api_key=VSEGPT_API_KEY,
    base_url="https://api.vsegpt.ru/v1",
    timeout=30.0,
    max_retries=0
)

MODEL = "openai/gpt-4o-mini"

# Бесплатный тариф: максимум три успешно пройденные фразы за календарный день.
DAILY_FREE_LIMIT = 99999
SUBSCRIPTION_PRICE_STARS = 50
SUBSCRIPTION_PAYLOAD = "english_school_subscription_50_stars"

AUDIO_DIR = Path(__file__).parent / "audio"
AUDIO_DIR.mkdir(exist_ok=True)


# ==========================================
# ГЕНЕРАЦИЯ ГОЛОСА (pyttsx3)
# ==========================================
def create_voice_message(text: str, filename: str):
    engine = pyttsx3.init()
    voices = engine.getProperty("voices")

    is_russian = any(
        "а" <= c <= "я" for c in text.lower()
    )

    for voice in voices:
        voice_info = (
            voice.name.lower() + " " + voice.id.lower()
        )

        if is_russian and (
            "ru" in voice_info
            or "russian" in voice_info
            or "irina" in voice_info
            or "pavel" in voice_info
        ):
            engine.setProperty("voice", voice.id)
            break

        elif not is_russian and (
            "en" in voice_info
            or "english" in voice_info
            or "david" in voice_info
            or "zira" in voice_info
        ):
            engine.setProperty("voice", voice.id)
            break

    engine.setProperty("rate", 150)

    filepath = AUDIO_DIR / filename

    engine.save_to_file(text, str(filepath))
    engine.runAndWait()

    return filepath


async def send_voice(message: Message, text: str):
    filename = (
        f"voice_{message.from_user.id}_{int(time.time() * 1000)}.wav"
    )

    filepath = AUDIO_DIR / filename

    try:
        filepath = await asyncio.to_thread(
            create_voice_message,
            text,
            filename
        )

        await message.answer_voice(
            voice=FSInputFile(filepath)
        )

    except Exception as e:
        print(f"Ошибка озвучки: {e}")

    finally:
        if filepath.exists():
            filepath.unlink()


# ==========================================
# ДНЕВНОЙ ЛИМИТ И TELEGRAM STARS
# ==========================================
async def send_daily_limit_message(message: Message):
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="Купить подписку за 50 ⭐",
                callback_data="buy_subscription"
            )]
        ]
    )
    await message.answer(
        "Дневной лимит бесплатных фраз исчерпан. "
        "Купи подписку за 50 Stars ⭐",
        reply_markup=keyboard
    )


async def send_subscription_invoice(message: Message):
    # Для цифровых товаров в Telegram Stars provider_token не нужен.
    # Передаём пустую строку; токен платёжного провайдера от BotFather
    # для оплаты в XTR получать и вставлять не требуется.
    await message.answer_invoice(
        title="Подписка на онлайн-школу",
        description="Доступ к тренировкам произношения без дневного лимита.",
        payload=SUBSCRIPTION_PAYLOAD,
        provider_token="",
        currency="XTR",
        prices=[
            LabeledPrice(
                label="Доступ без дневного лимита",
                amount=SUBSCRIPTION_PRICE_STARS
            )
        ]
    )


@dp.callback_query(F.data == "buy_subscription")
async def buy_subscription_handler(callback: CallbackQuery):
    if db.get_user_is_subscribed(callback.from_user.id):
        await callback.answer("Подписка уже активна.", show_alert=True)
        return

    await callback.answer()
    await send_subscription_invoice(callback.message)


@dp.pre_checkout_query()
async def pre_checkout_handler(pre_checkout_query: PreCheckoutQuery):
    # Проверяем заказ до подтверждения оплаты.
    if pre_checkout_query.invoice_payload != SUBSCRIPTION_PAYLOAD:
        await pre_checkout_query.answer(
            ok=False,
            error_message="Неизвестный товар. Обратись в поддержку."
        )
        return

    if (
        pre_checkout_query.currency != "XTR"
        or pre_checkout_query.total_amount != SUBSCRIPTION_PRICE_STARS
    ):
        await pre_checkout_query.answer(
            ok=False,
            error_message="Неверная сумма платежа."
        )
        return

    if db.get_user_is_subscribed(pre_checkout_query.from_user.id):
        await pre_checkout_query.answer(
            ok=False,
            error_message="Подписка уже активирована."
        )
        return

    await pre_checkout_query.answer(ok=True)


@dp.message(F.successful_payment)
async def successful_payment_handler(message: Message):
    payment = message.successful_payment

    # Не активируем доступ, если параметры платежа не совпадают с нашим счётом.
    if (
        payment.invoice_payload != SUBSCRIPTION_PAYLOAD
        or payment.currency != "XTR"
        or payment.total_amount != SUBSCRIPTION_PRICE_STARS
    ):
        await message.answer(
            "Платёж получен, но его параметры не совпали с заказом. "
            "Напиши в поддержку и сообщи Telegram ID платежа."
        )
        return

    activated = db.activate_subscription(
        telegram_id=message.from_user.id,
        charge_id=payment.telegram_payment_charge_id,
        amount=payment.total_amount,
        currency=payment.currency,
        payload=payment.invoice_payload
    )

    if activated:
        await message.answer(
            "🎉 Оплата прошла успешно!\n"
            "⭐ Подписка активирована. Теперь ты можешь тренироваться "
            "без дневного лимита фраз."
        )
    else:
        # Повторный update с тем же charge_id не выдаёт повторную активацию.
        await message.answer(
            "Этот платёж уже был обработан. Подписка должна быть активна."
        )


# ==========================================
# ПРОВЕРКА ПРОИЗНОШЕНИЯ (OpenPronounce)
# ==========================================
async def check_pronunciation(
    audio_path: str,
    expected_text: str
):
    process_env = os.environ.copy()
    process_env["PYTHONIOENCODING"] = "utf-8"
    process_env["PYTHONUTF8"] = "1"

    try:
        result = await asyncio.to_thread(
            subprocess.run,
            [
                "openpronounce",
                audio_path,
                expected_text,
                "--json"
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=process_env
        )

        if result.returncode == 0:
            analysis = json.loads(result.stdout)

            score = int(analysis.get("score", 0))

            differences = analysis.get("differences", {})
            errors = differences.get("errors", [])

            if not errors:
                errors = analysis.get("errors", [])

            return score, errors

        print(f"Ошибка OpenPronounce: {result.stderr}")
        return 0, []

    except Exception as e:
        print(f"Ошибка проверки произношения: {e}")
        return 0, []


# ==========================================
# ГЕНЕРАЦИЯ ОБЪЯСНЕНИЯ ЧЕРЕЗ VseGPT
# ==========================================
def generate_explanation_sync(
    expected_phrase: str,
    score: int,
    json_errors
) -> str:

    prompt = (
        f"Пользователь пытался сказать фразу "
        f"'{expected_phrase}', но получил оценку {score}/100. "
        f"Ошибки: {json.dumps(json_errors, ensure_ascii=False)}. "
        f"Объясни на русском, как исправить эти ошибки, "
        f"простыми словами."
    )

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "Ты доброжелательный преподаватель английского языка. "
                    "Объясняй произношение на русском языке. "
                    "Используй простые слова. "
                    "Обращай внимание на конкретные звуки и слова. "
                    "Не придумывай ошибки, которых нет в результатах. "
                    "Давай короткие и понятные рекомендации."
                )
            },
            {
                "role": "user",
                "content": prompt
            }
        ],
        temperature=0.5
    )

    explanation = response.choices[0].message.content

    if not explanation:
        raise ValueError("VseGPT вернул пустой ответ")

    return explanation.strip()


async def generate_explanation(
    expected_phrase: str,
    score: int,
    json_errors
):
    try:
        explanation = await asyncio.to_thread(
            generate_explanation_sync,
            expected_phrase,
            score,
            json_errors
        )

        return explanation

    except Exception as e:
        print(f"Ошибка VseGPT: {e}")
        return None


# ==========================================
# ОБРАБОТКА /start
# ==========================================
@dp.message(CommandStart())
async def start_handler(message: Message):

    db.create_user(message.from_user.id)
    user = db.get_user(message.from_user.id)

    if user["test_completed"] == 0:

        await message.answer(
            "Привет! Давай определим твой уровень. "
            "Ответь на вопрос:"
        )

        await message.answer(
            "Как переводится 'Hello'?",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="Привет",
                            callback_data="q1_correct"
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="Пока",
                            callback_data="q1_wrong"
                        )
                    ]
                ]
            )
        )

    else:
        await show_lessons(message, user["level"])


# ==========================================
# МОЙ ПРОФИЛЬ И СМЕНА УРОВНЯ
# ==========================================
@dp.message(Command("profile"))
async def profile_handler(message: Message):
    stats = db.get_profile_stats(message.from_user.id)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Сменить уровень",
                    callback_data="change_level"
                )
            ]
        ]
    )

    await message.answer(
        "👤 Мой профиль\n\n"
        f"📘 Твой уровень: {stats['level']}\n"
        f"⭐ Твой XP: {stats['xp']}\n"
        f"📚 Пройдено уроков: "
        f"{stats['completed_count']} из {stats['total_lessons']}",
        reply_markup=keyboard
    )


@dp.callback_query(F.data == "change_level")
async def change_level_handler(callback: CallbackQuery):
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="Beginner",
                callback_data="set_level:Beginner"
            )],
            [InlineKeyboardButton(
                text="Elementary",
                callback_data="set_level:Elementary"
            )],
            [InlineKeyboardButton(
                text="Pre-Intermediate",
                callback_data="set_level:Pre-Intermediate"
            )]
        ]
    )

    await callback.answer()
    await callback.message.answer(
        "Выбери новый уровень английского:\n\n"
        "При смене уровня прогресс уроков будет сброшен. "
        "Накопленный XP сохранится.",
        reply_markup=keyboard
    )


@dp.callback_query(F.data.startswith("set_level:"))
async def set_level_handler(callback: CallbackQuery):
    level = callback.data.split(":", 1)[1]
    changed = db.set_user_level(callback.from_user.id, level)

    await callback.answer("Уровень обновлён!")

    if changed:
        await callback.message.answer(
            f"✅ Твой уровень изменён на {level}.\n"
            "Прогресс уроков сброшен, XP сохранён."
        )
    else:
        await callback.message.answer(
            f"Твой уровень уже установлен: {level}. "
            "Прогресс не изменён."
        )

    await show_lessons(callback.message, level)


# ==========================================
# ДЕРЕВО УРОКОВ
# ==========================================
async def show_lessons(message: Message, level: str):

    lessons = db.get_lessons(level)
    user = db.get_user(message.from_user.id)

    if not lessons:
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="Сменить уровень",
                    callback_data="change_level"
                )]
            ]
        )
        await message.answer(
            f"📚 Для уровня {level} пока нет добавленных уроков.\n"
            "Выбери другой уровень или добавь уроки в database.py.",
            reply_markup=keyboard
        )
        return

    completed = (
        json.loads(user["completed_lessons"])
        if user["completed_lessons"]
        else []
    )

    completed = [int(x) for x in completed]

    keyboard = []

    for index, lesson in enumerate(lessons):

        lesson_id = int(lesson["lesson_id"])
        is_completed = lesson_id in completed

        previous_lessons = lessons[:index]

        is_locked = any(
            int(previous["lesson_id"]) not in completed
            for previous in previous_lessons
        )

        if is_completed:
            button_text = (
                f"Урок {lesson_id}: "
                f"{lesson['lesson_name']} ✅"
            )

        elif is_locked:
            button_text = (
                f"Урок {lesson_id}: "
                f"{lesson['lesson_name']} 🔒"
            )

        else:
            button_text = (
                f"Урок {lesson_id}: "
                f"{lesson['lesson_name']} 🔓"
            )

        keyboard.append([
            InlineKeyboardButton(
                text=button_text,
                callback_data=f"lesson_{lesson_id}"
            )
        ])

    await message.answer(
        f"📚 Твой уровень: {level}\n"
        f"⭐ XP: {user['xp']}\n\n"
        f"Выбери урок:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=keyboard
        )
    )


# ==========================================
# ОБРАБОТКА ТЕСТА
# ==========================================
@dp.callback_query(F.data.startswith("q1_"))
async def test_handler(callback: CallbackQuery):

    db.set_test_completed(
        callback.from_user.id,
        "Beginner"
    )

    await callback.answer()
    await callback.message.delete()

    await callback.message.answer(
        "Тест пройден! Твой уровень: Beginner."
    )

    user = db.get_user(callback.from_user.id)

    await show_lessons(
        callback.message,
        user["level"]
    )


# ==========================================
# НАЧАЛО УРОКА
# ==========================================
@dp.callback_query(F.data.startswith("lesson_"))
async def lesson_start(callback: CallbackQuery):

    lesson_id = int(callback.data.split("_")[1])
    user_id = callback.from_user.id

    user = db.get_user(user_id)
    lessons = db.get_lessons(user["level"])

    completed = (
        json.loads(user["completed_lessons"])
        if user["completed_lessons"]
        else []
    )

    completed = [int(x) for x in completed]

    selected_index = None

    for index, lesson in enumerate(lessons):
        if int(lesson["lesson_id"]) == lesson_id:
            selected_index = index
            break

    if selected_index is None:
        await callback.answer(
            "Этот урок недоступен.",
            show_alert=True
        )
        return

    previous_lessons = lessons[:selected_index]

    for previous in previous_lessons:

        previous_id = int(previous["lesson_id"])

        if previous_id not in completed:
            await callback.answer(
                f"Сначала пройди Урок {previous_id}!",
                show_alert=True
            )
            return

    # Не показываем новую фразу, если бесплатный дневной лимит исчерпан.
    if (
        not db.get_user_is_subscribed(user_id)
        and db.get_daily_phrases_count(user_id) >= DAILY_FREE_LIMIT
    ):
        await callback.answer()
        await send_daily_limit_message(callback.message)
        return

    phrase_data = db.get_lesson_phrase(
        user["level"],
        lesson_id,
        1
    )

    if not phrase_data:
        await callback.answer(
            "Фразы для этого урока закончились.",
            show_alert=True
        )
        return

    english, russian = phrase_data

    db.update_progress(
        user_id,
        lesson_id=lesson_id,
        phrase_order=1
    )

    await callback.answer()

    await callback.message.answer(
        f"🎯 Урок {lesson_id}. Фраза:\n"
        f"{english} ({russian})\n"
        f"Послушай и повтори:"
    )

    await send_voice(callback.message, english)

    await callback.message.answer(
        "Отправь мне голосовое сообщение с этой фразой."
    )


# ==========================================
# ОБРАБОТКА ГОЛОСОВЫХ СООБЩЕНИЙ
# ==========================================
@dp.message(F.voice)
async def voice_handler(message: Message):

    user = db.get_user(message.from_user.id)

    if not user["active_lesson_id"]:
        await message.answer(
            "Сначала выбери урок из дерева."
        )
        return

    if (
        not user["is_subscribed"]
        and db.get_daily_phrases_count(message.from_user.id) >= DAILY_FREE_LIMIT
    ):
        await send_daily_limit_message(message)
        return

    await message.answer(
        "🎧 Слушаю твоё произношение..."
    )

    timestamp = int(time.time() * 1000)

    ogg_path = AUDIO_DIR / (
        f"{message.from_user.id}_{timestamp}.ogg"
    )

    wav_path = AUDIO_DIR / (
        f"{message.from_user.id}_{timestamp}.wav"
    )

    try:

        # 1. Скачиваем OGG
        telegram_file = await bot.get_file(
            message.voice.file_id
        )

        await bot.download_file(
            telegram_file.file_path,
            destination=ogg_path
        )

        # 2. Конвертируем OGG в WAV
        conversion = await asyncio.to_thread(
            subprocess.run,
            [
                "ffmpeg",
                "-y",
                "-i", str(ogg_path),
                str(wav_path)
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )

        if conversion.returncode != 0 or not wav_path.exists():

            print(f"Ошибка FFmpeg: {conversion.stderr}")

            await message.answer(
                "Не удалось обработать аудио. "
                "Проверь установку FFmpeg."
            )
            return

        # 3. Получаем ожидаемую фразу
        phrase_data = db.get_lesson_phrase(
            user["level"],
            user["active_lesson_id"],
            user["phrase_order"]
        )

        if not phrase_data:
            await message.answer(
                "Не удалось найти текущую фразу."
            )
            return

        english, russian = phrase_data

        # 4. Проверяем произношение только английской фразы
        score, json_errors = await check_pronunciation(
            str(wav_path),
            english
        )

        # ======================================
        # ВЕТКА 1: УСПЕШНОЕ ПРОИЗНОШЕНИЕ
        # ======================================
        if score >= 70:

            daily_count = None
            if not user["is_subscribed"]:
                daily_count = db.increment_daily_phrases(
                    message.from_user.id,
                    DAILY_FREE_LIMIT
                )

                # Atomic check also protects against two voice messages
                # arriving almost simultaneously at the daily limit.
                if daily_count is None:
                    await send_daily_limit_message(message)
                    return

            next_phrase_order = user["phrase_order"] + 1

            db.update_progress(
                message.from_user.id,
                lesson_id=user["active_lesson_id"],
                phrase_order=next_phrase_order,
                xp_add=50
            )

            next_phrase_data = db.get_lesson_phrase(
                user["level"],
                user["active_lesson_id"],
                next_phrase_order
            )

            await message.answer(
                f"🎉 Отлично! Ты прошёл эту фразу!\n"
                f"📊 Оценка: {score}/100\n"
                f"⭐ +50 XP!"
            )

            # После третьей успешно пройденной фразы за день
            # бесплатный пользователь получает предложение купить доступ.
            if daily_count == DAILY_FREE_LIMIT:
                if not next_phrase_data:
                    await message.answer(
                        "🏆 Урок полностью пройден!\n"
                        "Следующий урок теперь доступен."
                    )
                    await show_lessons(message, user["level"])

                await send_daily_limit_message(message)
                return

            # Переходим к следующей фразе
            if next_phrase_data:
                next_english, next_russian = next_phrase_data

                await message.answer(
                    f"➡️ Следующая фраза:\n"
                    f"{next_english} ({next_russian})\n"
                    f"Послушай и повтори:"
                )

                await send_voice(
                    message,
                    next_english
                )

                await message.answer(
                    "Отправь голосовое сообщение "
                    "с новой фразой."
                )

            else:

                await message.answer(
                    "🏆 Урок полностью пройден!\n"
                    "Следующий урок теперь доступен."
                )

                await show_lessons(
                    message,
                    user["level"]
                )

            # ВАЖНО:
            # При оценке >= 70 объяснение от ИИ не запрашиваем.
            return

        # ======================================
        # ВЕТКА 2: ОЦЕНКА НИЖЕ 70
        # ======================================
        await message.answer(
            f"📉 Оценка: {score}/100.\n"
            f"Пока недостаточно для прохождения."
        )

        await message.answer(
            "🧠 Анализирую ошибки произношения..."
        )

        # Запрашиваем объяснение только при score < 70
        explanation = await generate_explanation(
            english,
            score,
            json_errors
        )

        # Если VseGPT недоступен — простое сообщение
        if not explanation:

            await message.answer(
                f"Оценка {score}. "
                f"Попробуй произнести фразу четче и медленнее."
            )

            return

        # Отправляем текстовый разбор
        await message.answer(
            f"📖 Разбор твоего произношения:\n\n"
            f"{explanation}"
        )

        # Озвучиваем разбор
        await send_voice(
            message,
            explanation
        )

        # Просим повторить фразу
        await message.answer(
            "🔁 Попробуй произнести фразу ещё раз, "
            "учитывая рекомендации."
        )

    except Exception as e:

        print(f"Ошибка обработки голосового: {e}")

        await message.answer(
            "Произошла ошибка при проверке. "
            "Попробуй ещё раз."
        )

    finally:

        # Удаляем оба аудиофайла
        for audio_file in (ogg_path, wav_path):

            try:
                if audio_file.exists():
                    audio_file.unlink()
                    print(f"Удалён файл: {audio_file}")

            except Exception as e:
                print(
                    f"Не удалось удалить {audio_file}: {e}"
                )


# ==========================================
# ЗАПУСК
# ==========================================
async def main():

    db.init_db()

    print("Бот-школа запущен!")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
