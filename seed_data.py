
import sqlite3
import database as db


# ==========================================
# ДАННЫЕ УРОКОВ
# ==========================================

lessons_data = [

    # ======================================
    # BEGINNER
    # ======================================

    # Урок 3: Знакомство
    ("Beginner", 3, "Знакомство",
     "What is your name?", "Как тебя зовут?", 1),

    ("Beginner", 3, "Знакомство",
     "I am from Russia.", "Я из России.", 2),

    ("Beginner", 3, "Знакомство",
     "Nice to meet you.", "Приятно познакомиться.", 3),

    # Урок 4: Семья
    ("Beginner", 4, "Семья",
     "This is my mother.", "Это моя мама.", 1),

    ("Beginner", 4, "Семья",
     "I have a brother.", "У меня есть брат.", 2),

    ("Beginner", 4, "Семья",
     "My family is big.", "Моя семья большая.", 3),

    # Урок 5: В магазине
    ("Beginner", 5, "В магазине",
     "How much is it?", "Сколько это стоит?", 1),

    ("Beginner", 5, "В магазине",
     "I want this one.", "Я хочу вот это.", 2),

    ("Beginner", 5, "В магазине",
     "Can I pay by card?", "Можно оплатить картой?", 3),

    # Урок 6: В отеле
    ("Beginner", 6, "В отеле",
     "I have a reservation.", "У меня есть бронь.", 1),

    ("Beginner", 6, "В отеле",
     "Where is my room?", "Где находится мой номер?", 2),

    ("Beginner", 6, "В отеле",
     "What time is breakfast?", "Во сколько завтрак?", 3),

    # Урок 7: Транспорт
    ("Beginner", 7, "Транспорт",
     "Where is the bus stop?", "Где автобусная остановка?", 1),

    ("Beginner", 7, "Транспорт",
     "I need a taxi.", "Мне нужно такси.", 2),

    ("Beginner", 7, "Транспорт",
     "How can I get there?", "Как мне туда добраться?", 3),


    # ======================================
    # ELEMENTARY
    # ======================================

    # Урок 1: В ресторане
    ("Elementary", 1, "В ресторане",
     "Could I see the menu, please?",
     "Можно посмотреть меню, пожалуйста?", 1),

    ("Elementary", 1, "В ресторане",
     "I would like some water.",
     "Я хотел бы немного воды.", 2),

    ("Elementary", 1, "В ресторане",
     "Could we have the bill?",
     "Можно нам счёт?", 3),

    # Урок 2: Мои хобби
    ("Elementary", 2, "Мои хобби",
     "I enjoy reading books.",
     "Мне нравится читать книги.", 1),

    ("Elementary", 2, "Мои хобби",
     "I play football on weekends.",
     "Я играю в футбол по выходным.", 2),

    ("Elementary", 2, "Мои хобби",
     "I like learning languages.",
     "Мне нравится изучать языки.", 3),

    # Урок 3: Путешествия
    ("Elementary", 3, "Путешествия",
     "I love travelling.",
     "Я люблю путешествовать.", 1),

    ("Elementary", 3, "Путешествия",
     "Where can I buy a ticket?",
     "Где я могу купить билет?", 2),

    ("Elementary", 3, "Путешествия",
     "When does the train leave?",
     "Когда отправляется поезд?", 3),

    # Урок 4: На работе
    ("Elementary", 4, "На работе",
     "I start work at nine.",
     "Я начинаю работу в девять.", 1),

    ("Elementary", 4, "На работе",
     "I have a meeting today.",
     "Сегодня у меня встреча.", 2),

    ("Elementary", 4, "На работе",
     "I work with a team.",
     "Я работаю в команде.", 3),

    # Урок 5: Погода и времена года
    ("Elementary", 5, "Погода и времена года",
     "It is raining outside.",
     "На улице идёт дождь.", 1),

    ("Elementary", 5, "Погода и времена года",
     "Summer is my favourite season.",
     "Лето — моё любимое время года.", 2),

    ("Elementary", 5, "Погода и времена года",
     "It is cold and windy today.",
     "Сегодня холодно и ветрено.", 3),
]


# ==========================================
# ДОБАВЛЕНИЕ ДАННЫХ В БАЗУ
# ==========================================

def seed_database():

    # Создаём таблицы и выполняем миграции,
    # если база ещё не инициализирована.
    db.init_db()

    added = 0
    skipped = 0

    with db.get_connection() as conn:

        for lesson in lessons_data:

            level, lesson_id, lesson_name, english, russian, phrase_order = lesson

            # Проверяем, существует ли уже эта фраза.
            existing = conn.execute("""
                SELECT id
                FROM lessons
                WHERE level = ?
                  AND lesson_id = ?
                  AND phrase_order = ?
            """, (
                level,
                lesson_id,
                phrase_order
            )).fetchone()

            if existing:
                skipped += 1
                continue

            # Добавляем новую фразу.
            conn.execute("""
                INSERT INTO lessons (
                    level,
                    lesson_id,
                    lesson_name,
                    phrase_english,
                    phrase_russian,
                    phrase_order
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, lesson)

            added += 1

        conn.commit()

    print("=" * 40)
    print("ЗАГРУЗКА УРОКОВ ЗАВЕРШЕНА")
    print("=" * 40)

    print(f"Добавлено фраз: {added}")
    print(f"Пропущено существующих фраз: {skipped}")

    print("\nУроки Beginner:")

    for lesson in db.get_lessons("Beginner"):
        print(
            f"Урок {lesson['lesson_id']}: "
            f"{lesson['lesson_name']}"
        )

    print("\nУроки Elementary:")

    for lesson in db.get_lessons("Elementary"):
        print(
            f"Урок {lesson['lesson_id']}: "
            f"{lesson['lesson_name']}"
        )

    print("\nГотово!")


# ==========================================
# ЗАПУСК
# ==========================================

if __name__ == "__main__":
    seed_database()
