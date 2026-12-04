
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
    PreCheckoutQuery,
    ReplyKeyboardMarkup,
    KeyboardButton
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
DAILY_FREE_LIMIT = 3
SUBSCRIPTION_PRICE_STARS = 50
SUBSCRIPTION_PAYLOAD = "english_school_subscription_50_stars"


def main_reply_keyboard(user_id: int) -> ReplyKeyboardMarkup:
    """Постоянная клавиатура главного меню с учётом наличия ошибок."""
    user = db.get_user(user_id)
    has_mistakes = bool(
        db.get_latest_mistake(user_id, level=user["level"])
    )
    mistakes_button = (
        "🔥 Мои ошибки" if has_mistakes else "Ошибок нет"
    )

    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="📚 Уроки"),
                KeyboardButton(text="👤 Профиль")
            ],
            [KeyboardButton(text=mistakes_button)]
        ],
        resize_keyboard=True,
        is_persistent=True
    )


async def show_main_reply_keyboard(message: Message, user_id: int):
    """Показывает/обновляет постоянную клавиатуру в чате."""
    await message.answer(
        "⌨️ Главное меню",
        reply_markup=main_reply_keyboard(user_id)
    )

AUDIO_DIR = Path(__file__).parent / "audio"
AUDIO_DIR.mkdir(exist_ok=True)

# Сообщения с текущей фразой: user_id -> aiogram Message.
# Используется, чтобы редактировать фразу вместо отправки новой.
active_prompt_messages = {}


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
    try:
        await callback.message.delete()
    except Exception as e:
        print(f"Не удалось удалить меню перед оплатой: {e}")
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
            "Ответь на вопрос:",
            reply_markup=main_reply_keyboard(message.from_user.id)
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
        await show_main_reply_keyboard(message, message.from_user.id)
        await show_lessons(message, user["level"])


# ==========================================
# МОЙ ПРОФИЛЬ И СМЕНА УРОВНЯ
# ==========================================
async def show_profile(message: Message, user_id: int):
    """Показывает профиль; user_id передаём отдельно для callback-сообщений."""
    stats = db.get_profile_stats(user_id)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="Сменить уровень",
                callback_data="change_level"
            )],
            [InlineKeyboardButton(
                text="⬅️ К урокам",
                callback_data="back_to_menu"
            )]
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


@dp.message(Command("profile"))
async def profile_handler(message: Message):
    await show_main_reply_keyboard(message, message.from_user.id)
    await show_profile(message, message.from_user.id)


@dp.message(F.text == "📚 Уроки")
async def reply_lessons_handler(message: Message):
    user = db.get_user(message.from_user.id)
    await show_main_reply_keyboard(message, message.from_user.id)
    await show_lessons(message, user["level"])


@dp.message(F.text == "👤 Профиль")
async def reply_profile_handler(message: Message):
    await show_main_reply_keyboard(message, message.from_user.id)
    await show_profile(message, message.from_user.id)


@dp.message(F.text == "Ошибок нет")
async def no_mistakes_handler(message: Message):
    await message.answer(
        "🎉 У тебя пока нет сохранённых ошибок. Продолжай заниматься!",
        reply_markup=main_reply_keyboard(message.from_user.id)
    )


@dp.callback_query(F.data == "show_profile")
async def show_profile_callback(callback: CallbackQuery):
    await callback.answer()
    try:
        await callback.message.delete()
    except Exception as e:
        print(f"Не удалось удалить старое меню профиля: {e}")
    await show_profile(callback.message, callback.from_user.id)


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
    try:
        await callback.message.delete()
    except Exception as e:
        print(f"Не удалось удалить старое меню смены уровня: {e}")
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
    active_prompt_messages.pop(callback.from_user.id, None)

    await callback.answer("Уровень обновлён!")
    try:
        await callback.message.delete()
    except Exception as e:
        print(f"Не удалось удалить старое меню уровня: {e}")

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
# ДЕРЕВО УРОКОВ И КНОПКИ НАВИГАЦИИ
# ==========================================
def lesson_navigation_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(
            text="⬅️ Назад к урокам",
            callback_data="back_to_menu"
        )]]
    )


def make_lesson_progress(level: str, lesson_id: int, phrase_order: int) -> str:
    """Создаёт текстовый прогресс-бар по фактическому числу фраз в уроке."""
    total = db.get_lesson_phrase_count(level, lesson_id)
    if total <= 0:
        return f"🎯 Урок {lesson_id}"

    current = max(1, min(phrase_order, total))
    bar = "■" * current + "□" * (total - current)
    return (
        f"🎯 Урок {lesson_id}. Фраза {current} из {total}:\n"
        f"[{bar}] {current}/{total}"
    )


async def show_lessons(message: Message, level: str):

    lessons = db.get_lessons(level)
    user_id = message.chat.id
    user = db.get_user(user_id)

    if not lessons:
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="Сменить уровень",
                    callback_data="change_level"
                )],
                [InlineKeyboardButton(
                    text="🏆 Мой прогресс",
                    callback_data="show_profile"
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

    keyboard.append([InlineKeyboardButton(
        text="🏆 Мой прогресс",
        callback_data="show_profile"
    )])

    # Показываем повторение ошибок только если они есть на текущем уровне.
    if db.get_latest_mistake(user_id, level=level):
        keyboard.append([InlineKeyboardButton(
            text="🔥 Повторить мои ошибки",
            callback_data="repeat_mistakes"
        )])

    await message.answer(
        f"📚 Твой уровень: {level}\n"
        f"⭐ XP: {user['xp']}\n\n"
        f"Выбери урок:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=keyboard
        )
    )


@dp.callback_query(F.data == "back_to_menu")
async def back_to_menu_handler(callback: CallbackQuery):
    # Сбрасываем текущую тренировку, не затрагивая общий прогресс и XP.
    db.clear_active_lesson(callback.from_user.id)
    user = db.get_user(callback.from_user.id)
    await callback.answer("Возвращаемся к списку уроков")
    try:
        await callback.message.delete()
    except Exception as e:
        print(f"Не удалось удалить сообщение перед возвратом в меню: {e}")
    active_prompt_messages.pop(callback.from_user.id, None)
    await show_lessons(callback.message, user["level"])


async def start_mistake_review(message: Message, user_id: int):
    """Запускает тренировку последней ошибки из inline- или Reply-кнопки."""
    user = db.get_user(user_id)
    mistake = db.get_latest_mistake(user_id, level=user["level"])

    if not mistake:
        await message.answer(
            "🎉 Ошибок нет, ты молодец!",
            reply_markup=main_reply_keyboard(user_id)
        )
        return

    phrase_data = db.get_lesson_phrase(
        mistake["level"],
        mistake["lesson_id"],
        mistake["phrase_order"]
    )
    russian = phrase_data[1] if phrase_data else "Повтори эту фразу"

    db.start_mistake_review(
        user_id,
        mistake["id"],
        mistake["lesson_id"],
        mistake["phrase_order"]
    )

    prompt = await message.answer(
        "🔥 Повторение ошибки\n"
        f"🗣️ {mistake['phrase_english']} ({russian})\n"
        "🎧 Послушай и повтори\n"
        "🎤 Жду твою запись! Говори громко и чётко.",
        reply_markup=lesson_navigation_keyboard()
    )
    active_prompt_messages[user_id] = prompt
    await send_voice(message, mistake["phrase_english"])


@dp.callback_query(F.data == "repeat_mistakes")
async def repeat_mistakes_handler(callback: CallbackQuery):
    await callback.answer("Начинаем повторение ошибок")
    try:
        await callback.message.delete()
    except Exception as e:
        print(f"Не удалось удалить меню повторения ошибок: {e}")

    await start_mistake_review(callback.message, callback.from_user.id)


@dp.message(F.text == "🔥 Мои ошибки")
async def reply_mistakes_handler(message: Message):
    await show_main_reply_keyboard(message, message.from_user.id)
    await start_mistake_review(message, message.from_user.id)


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
        "Тест пройден! Твой уровень: Beginner.",
        reply_markup=main_reply_keyboard(callback.from_user.id)
    )

    user = db.get_user(callback.from_user.id)

    await show_lessons(
        callback.message,
        user["level"]
    )


# ==========================================
# НАЧАЛО УРОКА
# ==========================================
async def launch_lesson(callback: CallbackQuery, lesson_id: int):
    """Запускает урок после проверки доступа; вызывается и из меню, и из подтверждения."""
    user_id = callback.from_user.id
    user = db.get_user(user_id)
    lessons = db.get_lessons(user["level"])

    completed = (
        json.loads(user["completed_lessons"])
        if user["completed_lessons"]
        else []
    )
    completed = [int(x) for x in completed]

    selected_index = next(
        (i for i, lesson in enumerate(lessons)
         if int(lesson["lesson_id"]) == lesson_id),
        None
    )

    if selected_index is None:
        await callback.answer("Этот урок недоступен.", show_alert=True)
        return

    for previous in lessons[:selected_index]:
        previous_id = int(previous["lesson_id"])
        if previous_id not in completed:
            await callback.answer(
                f"Сначала пройди Урок {previous_id}!",
                show_alert=True
            )
            return

    if (
        not db.get_user_is_subscribed(user_id)
        and db.get_daily_phrases_count(user_id) >= DAILY_FREE_LIMIT
    ):
        await callback.answer()
        try:
            await callback.message.delete()
        except Exception as e:
            print(f"Не удалось удалить меню перед лимитом: {e}")
        await send_daily_limit_message(callback.message)
        return

    phrase_data = db.get_lesson_phrase(user["level"], lesson_id, 1)
    if not phrase_data:
        await callback.answer("Фразы для этого урока закончились.", show_alert=True)
        return

    english, russian = phrase_data
    active_prompt_messages.pop(user_id, None)
    db.clear_active_lesson(user_id)
    db.update_progress(user_id, lesson_id=lesson_id, phrase_order=1)

    await callback.answer()
    try:
        await callback.message.delete()
    except Exception as e:
        print(f"Не удалось удалить старое меню уроков: {e}")

    progress_text = make_lesson_progress(user["level"], lesson_id, 1)
    prompt = await callback.message.answer(
        f"{progress_text}\n\n"
        f"🗣️ {english} ({russian})\n"
        "🎧 Послушай пример и повтори.\n"
        "🎤 Жду твою запись! Говори громко и чётко.",
        reply_markup=lesson_navigation_keyboard()
    )
    active_prompt_messages[user_id] = prompt
    await send_voice(callback.message, english)


@dp.callback_query(F.data.startswith("lesson_"))
async def lesson_start(callback: CallbackQuery):
    lesson_id = int(callback.data.split("_")[1])
    user = db.get_user(callback.from_user.id)
    completed = (
        json.loads(user["completed_lessons"])
        if user["completed_lessons"]
        else []
    )
    completed = [int(x) for x in completed]

    if lesson_id in completed:
        await callback.answer(
            "Ты уже проходил этот урок. Хочешь пройти его заново?",
            show_alert=True
        )
        try:
            await callback.message.delete()
        except Exception as e:
            print(f"Не удалось удалить меню перед подтверждением: {e}")

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="Да, заново",
                callback_data=f"replay_lesson:{lesson_id}"
            )],
            [InlineKeyboardButton(
                text="Нет, в меню",
                callback_data="cancel_replay"
            )]
        ])
        await callback.message.answer(
            f"🔁 Урок {lesson_id} уже пройден.\n"
            "Хочешь повторить его с первой фразы?",
            reply_markup=keyboard
        )
        return

    await launch_lesson(callback, lesson_id)


@dp.callback_query(F.data.startswith("replay_lesson:"))
async def replay_lesson_handler(callback: CallbackQuery):
    lesson_id = int(callback.data.split(":", 1)[1])
    await launch_lesson(callback, lesson_id)


@dp.callback_query(F.data == "cancel_replay")
async def cancel_replay_handler(callback: CallbackQuery):
    user = db.get_user(callback.from_user.id)
    await callback.answer("Возвращаемся к урокам")
    try:
        await callback.message.delete()
    except Exception as e:
        print(f"Не удалось удалить подтверждение повтора: {e}")
    await show_lessons(callback.message, user["level"])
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

    active_mistake_id = user["active_mistake_id"]
    active_mistake = (
        db.get_mistake_by_id(message.from_user.id, active_mistake_id)
        if active_mistake_id else None
    )

    if active_mistake_id and not active_mistake:
        db.clear_active_lesson(message.from_user.id)
        await message.answer(
            "Эта ошибка уже удалена. Выбери тренировку в меню."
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

        # 3. Получаем ожидаемую фразу: из урока или из списка ошибок.
        if active_mistake:
            current_level = active_mistake["level"]
            current_lesson_id = active_mistake["lesson_id"]
            current_phrase_order = active_mistake["phrase_order"]
            english = active_mistake["phrase_english"]
            phrase_data = db.get_lesson_phrase(
                current_level,
                current_lesson_id,
                current_phrase_order
            )
            russian = phrase_data[1] if phrase_data else ""
        else:
            current_level = user["level"]
            current_lesson_id = user["active_lesson_id"]
            current_phrase_order = user["phrase_order"]
            phrase_data = db.get_lesson_phrase(
                current_level,
                current_lesson_id,
                current_phrase_order
            )

            if not phrase_data:
                await message.answer(
                    "Не удалось найти текущую фразу."
                )
                return

            english, russian = phrase_data

        # 4. Проверяем произношение. check_pronunciation возвращает score
        # и список ошибок; список передаётся ИИ, а фраза сохраняется в mistakes.
        score, json_errors = await check_pronunciation(
            str(wav_path),
            english
        )

        # ======================================
        # ВЕТКА 1: УСПЕШНОЕ ПРОИЗНОШЕНИЕ
        # ======================================
        if score >= 70:

            # Успешное повторение ошибки: удаляем только эту запись и
            # не двигаем обычный урок на следующую фразу.
            if active_mistake:
                daily_count = None
                if not user["is_subscribed"]:
                    daily_count = db.increment_daily_phrases(
                        message.from_user.id,
                        DAILY_FREE_LIMIT
                    )
                    if daily_count is None:
                        await send_daily_limit_message(message)
                        return

                db.delete_mistake(
                    message.from_user.id,
                    active_mistake["id"]
                )
                db.add_xp(message.from_user.id, 50)
                db.clear_active_lesson(message.from_user.id)
                old_prompt = active_prompt_messages.pop(message.from_user.id, None)

                praise = (
                    "🔥 ОГОНЬ! Идеальное произношение!\n"
                    if score >= 90
                    else "🎉 Отлично! Ошибка исправлена!\n"
                )
                result_text = (
                    f"{praise}"
                    f"📊 Оценка: {score}/100\n"
                    "⭐ +50 XP! Фраза удалена из списка ошибок."
                )
                if old_prompt:
                    try:
                        await old_prompt.edit_text(result_text)
                    except Exception as e:
                        print(f"Не удалось обновить сообщение ошибки: {e}")
                        await message.answer(result_text)
                else:
                    await message.answer(result_text)

                # После удаления ошибки обновляем текст постоянной кнопки:
                # если ошибок больше нет, она станет «Ошибок нет».
                await show_main_reply_keyboard(message, message.from_user.id)
                await show_lessons(message, user["level"])
                if daily_count == DAILY_FREE_LIMIT:
                    await send_daily_limit_message(message)
                return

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

            next_phrase_order = current_phrase_order + 1

            db.update_progress(
                message.from_user.id,
                lesson_id=current_lesson_id,
                phrase_order=next_phrase_order,
                xp_add=50
            )

            next_phrase_data = db.get_lesson_phrase(
                current_level,
                current_lesson_id,
                next_phrase_order
            )

            praise = (
                "🔥 ОГОНЬ! Идеальное произношение!\n"
                if score >= 90
                else "🎉 Отлично! Ты прошёл эту фразу!\n"
            )
            await message.answer(
                f"{praise}"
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
                    await show_lessons(message, current_level)

                await send_daily_limit_message(message)
                return

            # Переходим к следующей фразе
            if next_phrase_data:
                next_english, next_russian = next_phrase_data

                progress_text = make_lesson_progress(
                    current_level,
                    current_lesson_id,
                    next_phrase_order
                )
                next_prompt_text = (
                    f"{progress_text}\n\n"
                    f"➡️ Следующая фраза:\n"
                    f"🗣️ {next_english} ({next_russian})\n"
                    "🎧 Послушай пример и повтори.\n"
                    "🎤 Жду твою запись! Говори громко и чётко."
                )
                previous_prompt = active_prompt_messages.get(message.from_user.id)
                if previous_prompt:
                    try:
                        await previous_prompt.edit_text(
                            next_prompt_text,
                            reply_markup=lesson_navigation_keyboard()
                        )
                        active_prompt_messages[message.from_user.id] = previous_prompt
                    except Exception as e:
                        print(f"Не удалось отредактировать фразу, отправляю новую: {e}")
                        new_prompt = await message.answer(
                            next_prompt_text,
                            reply_markup=lesson_navigation_keyboard()
                        )
                        active_prompt_messages[message.from_user.id] = new_prompt
                else:
                    new_prompt = await message.answer(
                        next_prompt_text,
                        reply_markup=lesson_navigation_keyboard()
                    )
                    active_prompt_messages[message.from_user.id] = new_prompt

                await send_voice(message, next_english)

            else:
                completion_text = (
                    "🏆 Урок полностью пройден!\n"
                    "Следующий урок теперь доступен."
                )
                previous_prompt = active_prompt_messages.pop(message.from_user.id, None)
                if previous_prompt:
                    try:
                        await previous_prompt.edit_text(completion_text)
                    except Exception as e:
                        print(f"Не удалось обновить сообщение урока: {e}")
                        await message.answer(completion_text)
                else:
                    await message.answer(completion_text)

                await show_lessons(message, current_level)

            # ВАЖНО:
            # При оценке >= 70 объяснение от ИИ не запрашиваем.
            return

        # ======================================
        # ВЕТКА 2: ОЦЕНКА НИЖЕ 70
        # ======================================
        db.save_mistake(
            telegram_id=message.from_user.id,
            level=current_level,
            lesson_id=current_lesson_id,
            phrase_order=current_phrase_order,
            phrase_english=english
        )

        await message.answer(
            f"📉 Оценка: {score}/100.\n"
            "💪 Пока не получилось пройти фразу. Не сдавайся — попробуем ещё раз!",
            reply_markup=main_reply_keyboard(message.from_user.id)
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
                f"📊 Оценка: {score}/100.\n"
                "🐢 Попробуй произнести фразу медленнее и чётче."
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
