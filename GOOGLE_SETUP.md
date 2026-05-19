# Настройка Google Sheets API (пошагово)

## Шаг 1: Создание проекта в Google Cloud

1. Перейди на [Google Cloud Console](https://console.cloud.google.com/)
2. Нажми на селектор проекта сверху (текущий проект или "Select a project")
3. Нажми **"New Project"** (Новый проект)
4. Введи название: `school21-bot`
5. Нажми **Create**

## Шаг 2: Включение Google Sheets API

1. В поиске сверху напиши "Google Sheets API"
2. Нажми на **Google Sheets API** в результатах
3. Нажми кнопку **Enable** (Включить)

## Шаг 3: Создание Service Account

1. В поиске напиши "Service Accounts"
2. Нажми **Service Accounts** (Учетные записи служб)
3. Нажми **+ Create Service Account** (+ Создать)
4. Заполни:
   - **Service account name**: `school21-bot-sa`
   - **Description**: Bot for School 21 Magas
   - Нажми **Create and Continue**
5. На шаге "Grant this service account access..." просто нажми **Done** (Готово)

## Шаг 4: Создание ключа (JSON)

1. Найди созданный сервис-аккаунт в списке
2. Нажми на email (вида: `school21-bot-sa@...`)
3. Перейди на вкладку **Keys** (Ключи)
4. Нажми **Add Key** → **Create new key**
5. Выбери тип **JSON**
6. Нажми **Create**
7. Файл автоматически скачается - это `credentials.json`!

## Шаг 5: Дать доступ к таблице

1. Открой скачанный JSON файл
2. Найди поле `"client_email"` (вида: `school21-bot-sa@school21-bot...`)
3. Скопируй этот email
4. Открой таблицу School 21: https://docs.google.com/spreadsheets/d/1s4AKxMwLgjW9R8T27Q9zKSo6aPIMElgD8hP-BZBQNGQ/edit
5. Нажми **Share** (Поделиться) справа сверху
6. Вставь скопированный email сервис-аккаунта
7. Выдай права **Viewer** (Только просмотр)
8. Нажми **Send** (Отправить)

## Шаг 6: Подготовка к запуску

1. Перемести скачанный JSON файл в папку с ботом
2. Переименуй его в `credentials.json` (или укажи своё имя в .env)
3. Создай файл `.env`:
   ```bash
   cp .env.example .env
   ```
4. Открой `.env` и вставь токен бота от @BotFather:
   ```
   TELEGRAM_BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrsTUVwxyz
   ```

## Готово! 🎉

Теперь можно запускать:
```bash
python bot.py
```

## Проверка работы

Напиши боту в Telegram свой ник из таблицы - бот должен найти тебя!

---

**Важно:** Не коммить `credentials.json` и `.env` в git - они содержат приватные ключи!
