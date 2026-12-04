import sqlite3
import json

DB_NAME = "school.db"

def get_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_connection() as conn:
        # Таблица пользователей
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
        
        # Таблица уроков (фразы)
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
        
        # Если уроков нет, добавляем базовые (Уровень: Beginner)
        cursor = conn.execute("SELECT COUNT(*) FROM lessons")
        if cursor.fetchone()[0] == 0:
            # Урок 1: Приветствие
            conn.execute("INSERT INTO lessons (level, lesson_id, lesson_name, phrase_english, phrase_russian, phrase_order) VALUES (?, ?, ?, ?, ?, ?)", 
                         ('Beginner', 1, 'Приветствие', 'Hello!', 'Привет!', 1))
            conn.execute("INSERT INTO lessons (level, lesson_id, lesson_name, phrase_english, phrase_russian, phrase_order) VALUES (?, ?, ?, ?, ?, ?)", 
                         ('Beginner', 1, 'Приветствие', 'How are you?', 'Как дела?', 2))
            conn.execute("INSERT INTO lessons (level, lesson_id, lesson_name, phrase_english, phrase_russian, phrase_order) VALUES (?, ?, ?, ?, ?, ?)", 
                         ('Beginner', 1, 'Приветствие', 'My name is Anna.', 'Меня зовут Анна.', 3))
            
            # Урок 2: В кафе
            conn.execute("INSERT INTO lessons (level, lesson_id, lesson_name, phrase_english, phrase_russian, phrase_order) VALUES (?, ?, ?, ?, ?, ?)", 
                         ('Beginner', 2, 'В кафе', 'I would like a coffee.', 'Я хотел бы кофе.', 1))
            conn.execute("INSERT INTO lessons (level, lesson_id, lesson_name, phrase_english, phrase_russian, phrase_order) VALUES (?, ?, ?, ?, ?, ?)", 
                         ('Beginner', 2, 'В кафе', 'Can I have the menu?', 'Можно мне меню?', 2))
            conn.execute("INSERT INTO lessons (level, lesson_id, lesson_name, phrase_english, phrase_russian, phrase_order) VALUES (?, ?, ?, ?, ?, ?)", 
                         ('Beginner', 2, 'В кафе', 'The bill, please.', 'Счет, пожалуйста.', 3))
        conn.commit()

def get_user(telegram_id):
    with get_connection() as conn:
        user = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        if user is None:
            create_user(telegram_id)
            user = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        return user
def create_user(telegram_id):
    with get_connection() as conn:
        conn.execute("INSERT OR IGNORE INTO users (telegram_id) VALUES (?)", (telegram_id,))
        conn.commit()

def set_test_completed(telegram_id, level):
    with get_connection() as conn:
        conn.execute("UPDATE users SET test_completed = 1, level = ? WHERE telegram_id = ?", (level, telegram_id))
        conn.commit()

def get_lessons(level):
    with get_connection() as conn:
        rows = conn.execute("SELECT DISTINCT lesson_id, lesson_name FROM lessons WHERE level = ? ORDER BY lesson_id", (level,)).fetchall()
        return rows

def get_lesson_phrase(level, lesson_id, order):
    with get_connection() as conn:
        row = conn.execute("SELECT phrase_english FROM lessons WHERE level = ? AND lesson_id = ? AND phrase_order = ?", (level, lesson_id, order)).fetchone()
        return row['phrase_english'] if row else None

def update_progress(telegram_id, lesson_id=None, phrase_order=None, xp_add=0):
    with get_connection() as conn:
        user = get_user(telegram_id)
        current_xp = user['xp'] + xp_add
        completed = json.loads(user['completed_lessons'])
        
        if lesson_id is not None:
            conn.execute("UPDATE users SET xp = ?, active_lesson_id = ?, phrase_order = ? WHERE telegram_id = ?", 
                         (current_xp, lesson_id, phrase_order, telegram_id))
        else:
            conn.execute("UPDATE users SET xp = ? WHERE telegram_id = ?", (current_xp, telegram_id))
            
        if phrase_order == 4 and lesson_id is not None: # Если прошли все 3 фразы
            if lesson_id not in completed:
                completed.append(lesson_id)
            conn.execute("UPDATE users SET completed_lessons = ?, active_lesson_id = NULL, phrase_order = 1 WHERE telegram_id = ?", 
                         (json.dumps(completed), telegram_id))
        conn.commit()