import sqlite3
import json

DB_NAME = "school.db"

LEVELS = ("Beginner", "Elementary", "Pre-Intermediate")


def get_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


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
    """
    Устанавливает уровень.
    При переключении сбрасывает прогресс уроков, но сохраняет XP.
    Возвращает True, если уровень изменился.
    """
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
            SET level = ?,
                completed_lessons = '[]',
                active_lesson_id = NULL,
                phrase_order = 1,
                test_completed = 1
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
    """Совместимый псевдоним: возвращает тот же кортеж из двух строк."""
    return get_lesson_phrase(level, lesson_id, order)


def get_lesson_count(level):
    with get_connection() as conn:
        row = conn.execute("""
            SELECT COUNT(DISTINCT lesson_id) AS total
            FROM lessons
            WHERE level = ?
        """, (level,)).fetchone()

        return row["total"]


def get_profile_stats(telegram_id):
    user = get_user(telegram_id)

    completed_ids = (
        json.loads(user["completed_lessons"])
        if user["completed_lessons"]
        else []
    )
    completed_ids = {int(item) for item in completed_ids}

    with get_connection() as conn:
        lesson_rows = conn.execute("""
            SELECT DISTINCT lesson_id
            FROM lessons
            WHERE level = ?
        """, (user["level"],)).fetchall()

    current_level_ids = {int(row["lesson_id"]) for row in lesson_rows}

    return {
        "level": user["level"],
        "xp": user["xp"],
        "completed_count": len(completed_ids & current_level_ids),
        "total_lessons": len(current_level_ids)
    }


def update_progress(telegram_id, lesson_id=None, phrase_order=None, xp_add=0):
    with get_connection() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?",
            (telegram_id,)
        ).fetchone()

        if user is None:
            conn.execute(
                "INSERT OR IGNORE INTO users (telegram_id) VALUES (?)",
                (telegram_id,)
            )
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

        if phrase_order == 4 and lesson_id is not None:
            if lesson_id not in completed:
                completed.append(lesson_id)

            conn.execute("""
                UPDATE users
                SET completed_lessons = ?,
                    active_lesson_id = NULL,
                    phrase_order = 1
                WHERE telegram_id = ?
            """, (json.dumps(completed), telegram_id))

        conn.commit()
