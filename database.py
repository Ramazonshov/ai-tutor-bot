import sqlite3
import json
from datetime import date

DB_NAME = "school.db"

LEVELS = ("Beginner", "Elementary", "Pre-Intermediate")


def get_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def _add_column_if_missing(conn, table, column, definition):
    """Безопасная миграция: добавляет колонку, только если её ещё нет."""
    columns = {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                level TEXT NOT NULL DEFAULT 'Beginner',
                xp INTEGER NOT NULL DEFAULT 0,
                completed_lessons TEXT NOT NULL DEFAULT '[]',
                active_lesson_id INTEGER,
                phrase_order INTEGER NOT NULL DEFAULT 1,
                test_completed INTEGER NOT NULL DEFAULT 0
            )
        """)

        # Миграция существующей базы: старые пользователи и их XP сохраняются.
        _add_column_if_missing(
            conn, "users", "daily_phrases_count",
            "INTEGER NOT NULL DEFAULT 0"
        )
        _add_column_if_missing(
            conn, "users", "last_active_date", "TEXT"
        )
        _add_column_if_missing(
            conn, "users", "is_subscribed",
            "INTEGER NOT NULL DEFAULT 0"
        )
        # Хранит ID ошибки, которую пользователь сейчас повторяет.
        _add_column_if_missing(
            conn, "users", "active_mistake_id", "INTEGER"
        )

        conn.execute("""
            CREATE TABLE IF NOT EXISTS lessons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL,
                lesson_id INTEGER NOT NULL,
                lesson_name TEXT NOT NULL,
                phrase_english TEXT NOT NULL,
                phrase_russian TEXT NOT NULL,
                phrase_order INTEGER NOT NULL
            )
        """)

        # Храним Telegram charge ID, чтобы не активировать один платёж повторно.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS star_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                charge_id TEXT NOT NULL UNIQUE,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Слабые фразы пользователя. Одна запись на одну фразу и урок.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mistakes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                level TEXT NOT NULL,
                lesson_id INTEGER NOT NULL,
                phrase_order INTEGER NOT NULL,
                phrase_english TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (telegram_id, level, lesson_id, phrase_order)
            )
        """)

        cursor = conn.execute("SELECT COUNT(*) FROM lessons")
        if cursor.fetchone()[0] == 0:
            starter_lessons = [
                ("Beginner", 1, "Приветствие",
                 "Hello!", "Привет!", 1),
                ("Beginner", 1, "Приветствие",
                 "How are you?", "Как дела?", 2),
                ("Beginner", 1, "Приветствие",
                 "My name is Anna.", "Меня зовут Анна.", 3),
                ("Beginner", 2, "В кафе",
                 "I would like a coffee.", "Я хотел бы кофе.", 1),
                ("Beginner", 2, "В кафе",
                 "Can I have the menu?", "Можно мне меню?", 2),
                ("Beginner", 2, "В кафе",
                 "The bill, please.", "Счёт, пожалуйста.", 3),
            ]

            conn.executemany("""
                INSERT INTO lessons
                (level, lesson_id, lesson_name, phrase_english,
                 phrase_russian, phrase_order)
                VALUES (?, ?, ?, ?, ?, ?)
            """, starter_lessons)

        conn.commit()


def create_user(telegram_id):
    with get_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (telegram_id) VALUES (?)",
            (telegram_id,)
        )
        conn.commit()


def get_user(telegram_id):
    create_user(telegram_id)
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?",
            (telegram_id,)
        ).fetchone()


def set_test_completed(telegram_id, level):
    create_user(telegram_id)
    with get_connection() as conn:
        conn.execute("""
            UPDATE users
            SET test_completed = 1, level = ?
            WHERE telegram_id = ?
        """, (level, telegram_id))
        conn.commit()


def set_user_level(telegram_id, level):
    """Меняет уровень и сбрасывает прогресс уроков, сохраняя XP и подписку."""
    if level not in LEVELS:
        raise ValueError(f"Неизвестный уровень: {level}")

    create_user(telegram_id)
    with get_connection() as conn:
        user = conn.execute(
            "SELECT level FROM users WHERE telegram_id = ?",
            (telegram_id,)
        ).fetchone()

        if user["level"] == level:
            return False

        conn.execute("""
            UPDATE users
            SET level = ?, completed_lessons = '[]',
                active_lesson_id = NULL, active_mistake_id = NULL,
                phrase_order = 1, test_completed = 1
            WHERE telegram_id = ?
        """, (level, telegram_id))
        conn.commit()
        return True


def get_lessons(level):
    with get_connection() as conn:
        return conn.execute("""
            SELECT DISTINCT lesson_id, lesson_name
            FROM lessons
            WHERE level = ?
            ORDER BY lesson_id
        """, (level,)).fetchall()


def get_lesson_phrase(level, lesson_id, order):
    """Возвращает кортеж (английская фраза, русский перевод) или None."""
    with get_connection() as conn:
        row = conn.execute("""
            SELECT phrase_english, phrase_russian
            FROM lessons
            WHERE level = ? AND lesson_id = ? AND phrase_order = ?
        """, (level, lesson_id, order)).fetchone()
        if row is None:
            return None
        return row["phrase_english"], row["phrase_russian"]


def get_lesson_phrase_with_translation(level, lesson_id, order):
    return get_lesson_phrase(level, lesson_id, order)


def get_lesson_phrase_count(level, lesson_id):
    """Возвращает общее количество фраз в конкретном уроке."""
    with get_connection() as conn:
        row = conn.execute("""
            SELECT COUNT(*) AS total
            FROM lessons
            WHERE level = ? AND lesson_id = ?
        """, (level, lesson_id)).fetchone()
        return int(row["total"] or 0)


def get_lesson_count(level):
    with get_connection() as conn:
        row = conn.execute("""
            SELECT COUNT(DISTINCT lesson_id) AS total
            FROM lessons WHERE level = ?
        """, (level,)).fetchone()
        return row["total"]


def get_profile_stats(telegram_id):
    user = get_user(telegram_id)
    completed_ids = (
        json.loads(user["completed_lessons"])
        if user["completed_lessons"] else []
    )
    completed_ids = {int(item) for item in completed_ids}

    with get_connection() as conn:
        lesson_rows = conn.execute("""
            SELECT DISTINCT lesson_id FROM lessons WHERE level = ?
        """, (user["level"],)).fetchall()

    current_level_ids = {int(row["lesson_id"]) for row in lesson_rows}
    return {
        "level": user["level"],
        "xp": user["xp"],
        "completed_count": len(completed_ids & current_level_ids),
        "total_lessons": len(current_level_ids)
    }


def get_user_is_subscribed(telegram_id):
    user = get_user(telegram_id)
    return bool(user["is_subscribed"])


def activate_subscription(telegram_id, charge_id, amount, currency, payload):
    """Записывает платёж один раз и включает постоянный доступ без лимита."""
    create_user(telegram_id)
    with get_connection() as conn:
        try:
            conn.execute("""
                INSERT INTO star_payments
                (telegram_id, charge_id, amount, currency, payload)
                VALUES (?, ?, ?, ?, ?)
            """, (telegram_id, charge_id, amount, currency, payload))
        except sqlite3.IntegrityError:
            # Такой charge_id уже был обработан.
            return False

        conn.execute(
            "UPDATE users SET is_subscribed = 1 WHERE telegram_id = ?",
            (telegram_id,)
        )
        conn.commit()
        return True


def get_daily_phrases_count(telegram_id):
    """Возвращает счётчик за сегодня; при смене даты начинает новый день."""
    create_user(telegram_id)
    today = date.today().isoformat()
    with get_connection() as conn:
        user = conn.execute("""
            SELECT daily_phrases_count, last_active_date
            FROM users WHERE telegram_id = ?
        """, (telegram_id,)).fetchone()

        if user["last_active_date"] != today:
            conn.execute("""
                UPDATE users
                SET daily_phrases_count = 0, last_active_date = ?
                WHERE telegram_id = ?
            """, (today, telegram_id))
            conn.commit()
            return 0

        return int(user["daily_phrases_count"] or 0)


def increment_daily_phrases(telegram_id, daily_limit=3):
    """Атомарно учитывает одну успешно пройденную фразу.

    Возвращает новое значение счётчика или None, если лимит уже исчерпан.
    """
    create_user(telegram_id)
    today = date.today().isoformat()
    with get_connection() as conn:
        # BEGIN IMMEDIATE не даёт двум параллельным обработчикам
        # одновременно превысить лимит бесплатных фраз.
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            UPDATE users
            SET daily_phrases_count = 0, last_active_date = ?
            WHERE telegram_id = ? AND
                  (last_active_date IS NULL OR last_active_date != ?)
        """, (today, telegram_id, today))

        cursor = conn.execute("""
            UPDATE users
            SET daily_phrases_count = daily_phrases_count + 1
            WHERE telegram_id = ? AND daily_phrases_count < ?
        """, (telegram_id, daily_limit))

        if cursor.rowcount == 0:
            conn.commit()
            return None

        row = conn.execute(
            "SELECT daily_phrases_count FROM users WHERE telegram_id = ?",
            (telegram_id,)
        ).fetchone()
        conn.commit()
        return int(row["daily_phrases_count"])



def save_mistake(telegram_id, level, lesson_id, phrase_order, phrase_english):
    """Сохраняет неудачно произнесённую фразу (без дубликатов одной позиции)."""
    create_user(telegram_id)
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO mistakes
                (telegram_id, level, lesson_id, phrase_order, phrase_english)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(telegram_id, level, lesson_id, phrase_order)
            DO UPDATE SET
                phrase_english = excluded.phrase_english,
                created_at = CURRENT_TIMESTAMP
        """, (telegram_id, level, lesson_id, phrase_order, phrase_english))
        conn.commit()


def get_latest_mistake(telegram_id, level=None):
    """Возвращает последнюю ошибку; при level ищет только в выбранном уровне."""
    with get_connection() as conn:
        if level is None:
            return conn.execute("""
                SELECT * FROM mistakes
                WHERE telegram_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT 1
            """, (telegram_id,)).fetchone()
        return conn.execute("""
            SELECT * FROM mistakes
            WHERE telegram_id = ? AND level = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 1
        """, (telegram_id, level)).fetchone()


def get_mistake_by_id(telegram_id, mistake_id):
    with get_connection() as conn:
        return conn.execute("""
            SELECT * FROM mistakes
            WHERE telegram_id = ? AND id = ?
        """, (telegram_id, mistake_id)).fetchone()


def delete_mistake(telegram_id, mistake_id):
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM mistakes WHERE telegram_id = ? AND id = ?",
            (telegram_id, mistake_id)
        )
        conn.commit()


def start_mistake_review(telegram_id, mistake_id, lesson_id, phrase_order):
    """Активирует режим повторения ошибки, не меняя общий прогресс уроков."""
    create_user(telegram_id)
    with get_connection() as conn:
        conn.execute("""
            UPDATE users
            SET active_lesson_id = ?, phrase_order = ?, active_mistake_id = ?
            WHERE telegram_id = ?
        """, (lesson_id, phrase_order, mistake_id, telegram_id))
        conn.commit()


def clear_active_lesson(telegram_id):
    """Завершает текущую тренировку/повторение, не меняя XP и прогресс."""
    create_user(telegram_id)
    with get_connection() as conn:
        conn.execute("""
            UPDATE users
            SET active_lesson_id = NULL,
                active_mistake_id = NULL,
                phrase_order = 1
            WHERE telegram_id = ?
        """, (telegram_id,))
        conn.commit()


def add_xp(telegram_id, amount):
    create_user(telegram_id)
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET xp = xp + ? WHERE telegram_id = ?",
            (amount, telegram_id)
        )
        conn.commit()


def update_progress(telegram_id, lesson_id=None, phrase_order=None, xp_add=0):
    create_user(telegram_id)
    with get_connection() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?",
            (telegram_id,)
        ).fetchone()

        current_xp = user["xp"] + xp_add
        completed = json.loads(user["completed_lessons"])

        if lesson_id is not None:
            conn.execute("""
                UPDATE users
                SET xp = ?, active_lesson_id = ?, phrase_order = ?
                WHERE telegram_id = ?
            """, (current_xp, lesson_id, phrase_order, telegram_id))
        else:
            conn.execute(
                "UPDATE users SET xp = ? WHERE telegram_id = ?",
                (current_xp, telegram_id)
            )

        if phrase_order is not None and lesson_id is not None:
            total_row = conn.execute("""
                SELECT COUNT(*) AS total
                FROM lessons
                WHERE level = ? AND lesson_id = ?
            """, (user["level"], lesson_id)).fetchone()
            total_phrases = int(total_row["total"] or 0)

            # phrase_order становится total + 1 после прохождения
            # последней фразы, поэтому урок завершается автоматически.
            if total_phrases > 0 and phrase_order > total_phrases:
                if lesson_id not in completed:
                    completed.append(lesson_id)
                conn.execute("""
                    UPDATE users
                    SET completed_lessons = ?, active_lesson_id = NULL,
                        phrase_order = 1
                    WHERE telegram_id = ?
                """, (json.dumps(completed), telegram_id))

        conn.commit()
