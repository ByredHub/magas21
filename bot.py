import os
import re
import logging
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters
import gspread
from google.oauth2.service_account import Credentials

load_dotenv()

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly']

class School21Bot:
    def __init__(self):
        self.bot_token = os.getenv('TELEGRAM_BOT_TOKEN')
        self.spreadsheet_id = os.getenv('SPREADSHEET_ID')
        self.credentials_file = os.getenv('GOOGLE_CREDENTIALS_FILE', 'credentials.json')
        self.gc = None
        self.sheet = None
        self.users_data = []
        self._init_google_sheets()
        self._load_data()

    def _init_google_sheets(self):
        try:
            creds = Credentials.from_service_account_file(
                self.credentials_file, scopes=SCOPES
            )
            self.gc = gspread.authorize(creds)
            self.sheet = self.gc.open_by_key(self.spreadsheet_id).sheet1
            logger.info("Google Sheets подключен успешно")
        except Exception as e:
            logger.error(f"Ошибка подключения к Google Sheets: {e}")
            raise

    def _load_data(self):
        try:
            self.users_data = self.sheet.get_all_records()
            logger.info(f"Загружено {len(self.users_data)} записей")
        except Exception as e:
            logger.error(f"Ошибка загрузки данных: {e}")

    def refresh_data(self):
        self._load_data()
        return len(self.users_data)

    def find_user(self, query: str) -> list:
        query = query.lower().strip()
        results = []

        for row in self.users_data:
            # Ищем по нику (обычно колонка 'ник', 'nickname', 'login', 'id', 'никнейм')
            nickname = str(row.get('ник', row.get('nickname', row.get('login', row.get('id', ''))))).lower()
            name = str(row.get('имя', row.get('name', row.get('фио', ''))))
            tg_username = str(row.get('тг', row.get('telegram', row.get('username', row.get('tg', '')))))

            if query in nickname:
                results.append({
                    'nickname': nickname,
                    'name': name,
                    'telegram': tg_username
                })

        return results


bot_instance = School21Bot()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Привет! Я бот для поиска студентов Школы 21 Магас.\n\n"
        "Отправь мне ник (login) человека, и я найду его контакты.\n"
        "Также работаю в группах - просто напиши @ник или ник.\n\n"
        "Команды:\n"
        "/refresh - обновить данные из таблицы\n"
        "/help - справка"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🔍 *Как использовать:\n\n"
        "*В личных сообщениях:*\n"
        "Просто отправь ник (например: `john_doe`)\n\n"
        "*В группе:*\n"
        "Напиши ник или @ник - бот ответит\n\n"
        "*Команды:*\n"
        "/refresh - обновить данные из Google Sheets\n"
        "/start - начать работу с ботом\n\n"
        "Данные берутся из таблицы School 21 Магас"
    )


async def refresh(update: Update, context: ContextTypes.DEFAULT_TYPE):
    count = bot_instance.refresh_data()
    await update.message.reply_text(f"✅ Данные обновлены! Загружено {count} записей.")


async def search_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text

    # Убираем @ если есть
    if text.startswith('@'):
        query = text[1:]
    else:
        query = text

    # Игнорируем команды
    if query.startswith('/'):
        return

    results = bot_instance.find_user(query)

    if not results:
        await update.message.reply_text(f"❌ Ник `{query}` не найден. Проверь написание.")
        return

    if len(results) == 1:
        user = results[0]
        tg = user['telegram']
        tg_link = f"[@{tg}](https://t.me/{tg})" if tg and not tg.startswith('@') else tg

        message = (
            f"✅ *Найден:*\n\n"
            f"📋 *Ник:* `{user['nickname']}`\n"
            f"👤 *Имя:* {user['name']}\n"
            f"📱 *Telegram:* {tg_link}"
        )
        await update.message.reply_text(message, parse_mode='Markdown')
    else:
        message = f"🔍 Найдено {len(results)} совпадений:\n\n"
        for i, user in enumerate(results[:10], 1):  # Лимит 10 результатов
            tg = user['telegram']
            message += f"{i}. `{user['nickname']}` - {user['name']}"
            if tg:
                message += f" - @{tg}"
            message += "\n"

        if len(results) > 10:
            message += f"\n_и ещё {len(results) - 10} записей..._"

        await update.message.reply_text(message, parse_mode='Markdown')


async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Update {update} caused error {context.error}")
    if update and update.message:
        await update.message.reply_text("⚠️ Произошла ошибка. Попробуй позже.")


def main():
    if not bot_instance.bot_token:
        logger.error("TELEGRAM_BOT_TOKEN не установлен!")
        return

    application = Application.builder().token(bot_instance.bot_token).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("refresh", refresh))

    # Обработка сообщений с никами
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, search_user))

    application.add_error_handler(error_handler)

    logger.info("Бот запущен!")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
