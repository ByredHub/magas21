import os
import re
import csv
import json
import logging
import urllib.request
import urllib.parse
import urllib.error
from io import StringIO
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, CallbackQueryHandler, filters

load_dotenv()

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

try:
    import gspread
    from google.oauth2.service_account import Credentials
    GSPREAD_AVAILABLE = True
except ImportError:
    GSPREAD_AVAILABLE = False
    logger.warning("gspread не установлен. Запись в Google Sheets недоступна.")

SPREADSHEET_URL = "https://docs.google.com/spreadsheets/d/1s4AKxMwLgjW9R8T27Q9zKSo6aPIMElgD8hP-BZBQNGQ/export?format=csv"
PENDING_FILE = "pending.json"
APPROVED_FILE = "approved.json"


def load_json(filename, default=None):
    if default is None:
        default = []
    if os.path.exists(filename):
        try:
            with open(filename, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            return default
    return default

def save_json(filename, data):
    with open(filename, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


class School21BotCSV:
    SCOPES = ['https://www.googleapis.com/auth/spreadsheets']
    SPREADSHEET_ID = "1s4AKxMwLgjW9R8T27Q9zKSo6aPIMElgD8hP-BZBQNGQ"
    CREDENTIALS_FILE = "credentials.json"
    SCHOOL21_API_BASE = "https://platform.21-school.ru/services/21-school/api/v1"

    def __init__(self):
        self.bot_token = os.getenv('TELEGRAM_BOT_TOKEN')
        self.admin_ids = [int(x.strip()) for x in os.getenv('ADMIN_IDS', '').split(',') if x.strip()]
        self.school21_token = os.getenv('SCHOOL21_API_TOKEN')
        self.school21_username = os.getenv('SCHOOL21_USERNAME')
        self.school21_password = os.getenv('SCHOOL21_PASSWORD')
        self.users_data = []
        self.approved_data = load_json(APPROVED_FILE)
        self.pending_data = load_json(PENDING_FILE)
        self.gc = None
        self.sheet = None
        self._init_google_sheets()
        self._download_and_load()
        self._merge_approved()
        self._ensure_school21_token()

    def _ensure_school21_token(self):
        """Проверяем и обновляем токен School 21 если нужно"""
        if self.school21_token:
            return  # Уже есть токен
        
        if not self.school21_username or not self.school21_password:
            return  # Нет данных для OAuth
        
        try:
            self.school21_token = self._get_school21_oauth_token()
            if self.school21_token:
                logger.info("School 21 OAuth токен получен успешно")
        except Exception as e:
            logger.error(f"Не удалось получить OAuth токен: {e}")

    def _get_school21_oauth_token(self) -> str:
        """Получить токен доступа через OAuth"""
        url = "https://auth.21-school.ru/auth/realms/EduPowerKeycloak/protocol/openid-connect/token"
        
        data = {
            'client_id': 's21-open-api',
            'username': self.school21_username,
            'password': self.school21_password,
            'grant_type': 'password'
        }
        
        logger.info(f"Запрашиваем OAuth токен для пользователя: {self.school21_username}")
        
        # Кодируем данные в формат x-www-form-urlencoded
        encoded_data = urllib.parse.urlencode(data).encode('utf-8')
        
        req = urllib.request.Request(
            url,
            data=encoded_data,
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            method='POST'
        )
        
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                result = json.loads(response.read().decode('utf-8'))
                token = result.get('access_token')
                if token:
                    logger.info("OAuth токен получен успешно")
                    return token
                else:
                    logger.error(f"Нет access_token в ответе: {result}")
                    return None
        except urllib.error.HTTPError as e:
            error_body = e.read().decode('utf-8')
            logger.error(f"HTTP Error {e.code}: {error_body}")
            raise
        except Exception as e:
            logger.error(f"Ошибка запроса: {e}")
            raise

    def _refresh_school21_token(self):
        """Обновить токен если он истёк"""
        if self.school21_username and self.school21_password:
            try:
                self.school21_token = self._get_school21_oauth_token()
                return True
            except Exception as e:
                logger.error(f"Ошибка обновления токена: {e}")
        return False

    def _get_school21_headers(self):
        """Заголовки для API School 21"""
        if self.school21_token:
            return {"Authorization": f"Bearer {self.school21_token}"}
        return {}

    def get_participant_info(self, login: str) -> dict:
        """Получить информацию об участнике из API School 21"""
        if not self.school21_token:
            return None
        try:
            url = f"{self.SCHOOL21_API_BASE}/participants/{login}"
            headers = self._get_school21_headers()
            req = urllib.request.Request(url, headers=headers, method='GET')
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode('utf-8'))
                return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                logger.warning(f"Участник {login} не найден в API School 21")
            elif e.code == 401:
                logger.warning("Токен истёк, пробуем обновить...")
                if self._refresh_school21_token():
                    # Пробуем ещё раз с новым токеном
                    try:
                        headers = self._get_school21_headers()
                        req = urllib.request.Request(url, headers=headers, method='GET')
                        with urllib.request.urlopen(req, timeout=10) as response:
                            data = json.loads(response.read().decode('utf-8'))
                            return data
                    except Exception as e2:
                        logger.error(f"Повторная попытка не удалась: {e2}")
                else:
                    logger.error("Не удалось обновить токен")
            else:
                logger.error(f"Ошибка API School 21: {e.code}")
            return None
        except Exception as e:
            logger.error(f"Ошибка запроса к API School 21: {e}")
            return None

    def get_participant_coalition(self, login: str) -> dict:
        """Получить коалицию (трайб) участника"""
        if not self.school21_token:
            return None
        try:
            url = f"{self.SCHOOL21_API_BASE}/participants/{login}/coalition"
            headers = self._get_school21_headers()
            req = urllib.request.Request(url, headers=headers, method='GET')
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode('utf-8'))
                return data
        except Exception as e:
            logger.error(f"Ошибка получения коалиции: {e}")
            return None

    def get_participant_projects(self, login: str, status: str = "IN_PROGRESS") -> list:
        """Получить проекты участника по статусу"""
        if not self.school21_token:
            return []
        try:
            url = f"{self.SCHOOL21_API_BASE}/participants/{login}/projects?status={status}&limit=10"
            headers = self._get_school21_headers()
            req = urllib.request.Request(url, headers=headers, method='GET')
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode('utf-8'))
                return data.get('projects', [])
        except Exception as e:
            logger.error(f"Ошибка получения проектов: {e}")
            return []

    def find_user_location(self, login: str) -> str:
        """Найти где сидит пользователь (API кластеров требует спец. доступ)"""
        return None  # Временно недоступно (403 Forbidden)

    def _init_google_sheets(self):
        """Инициализация Google Sheets API для записи"""
        if not GSPREAD_AVAILABLE:
            return
        if not os.path.exists(self.CREDENTIALS_FILE):
            logger.warning(f"{self.CREDENTIALS_FILE} не найден. Запись в таблицу недоступна.")
            return
        try:
            creds = Credentials.from_service_account_file(
                self.CREDENTIALS_FILE, scopes=self.SCOPES
            )
            self.gc = gspread.authorize(creds)
            self.sheet = self.gc.open_by_key(self.SPREADSHEET_ID).sheet1
            logger.info("Google Sheets API подключен для записи")
        except Exception as e:
            logger.error(f"Ошибка подключения к Google Sheets API: {e}")

    def append_to_sheet(self, school21: str, telegram: str, name: str) -> bool:
        """Добавить новую строку в таблицу"""
        if not self.sheet:
            logger.warning("Google Sheets не подключен, запись невозможна")
            return False
        try:
            # Форматируем telegram как ссылку
            tg_link = f"https://t.me/{telegram.replace('@', '')}" if telegram else ""
            self.sheet.append_row([school21, tg_link, name])
            logger.info(f"Добавлена строка в таблицу: {school21}")
            return True
        except Exception as e:
            logger.error(f"Ошибка записи в таблицу: {e}")
            return False

    def update_sheet_row(self, school21: str, field: str, new_value: str) -> bool:
        """Обновить строку в таблице по нику"""
        if not self.sheet:
            logger.warning("Google Sheets не подключен, обновление невозможно")
            return False
        try:
            # Находим строку по нику (колонка A)
            cell = self.sheet.find(school21, in_column=1)
            if not cell:
                logger.warning(f"Ник {school21} не найден в таблице для обновления")
                return False

            # Определяем колонку для обновления
            if field == 'telegram':
                # Форматируем как ссылку
                new_value = f"https://t.me/{new_value.replace('@', '')}" if new_value else ""
                col = 2  # Колонка B - telegram
            elif field == 'name':
                col = 3  # Колонка C - имя
            else:
                return False

            self.sheet.update_cell(cell.row, col, new_value)
            logger.info(f"Обновлена строка {cell.row} в таблице: {school21} - {field}")
            return True
        except Exception as e:
            logger.error(f"Ошибка обновления в таблице: {e}")
            return False

    def _download_csv(self):
        try:
            req = urllib.request.Request(
                SPREADSHEET_URL,
                headers={'User-Agent': 'Mozilla/5.0'}
            )
            with urllib.request.urlopen(req, timeout=30) as response:
                data = response.read().decode('utf-8')
                return data
        except Exception as e:
            logger.error(f"Ошибка скачивания CSV: {e}")
            return None

    def _load_data_from_string(self, csv_string):
        try:
            f = StringIO(csv_string)
            reader = csv.DictReader(f)
            self.users_data = list(reader)
            logger.info(f"Загружено {len(self.users_data)} записей")
            return True
        except Exception as e:
            logger.error(f"Ошибка парсинга CSV: {e}")
            self.users_data = []
            return False

    def _download_and_load(self):
        csv_data = self._download_csv()
        if csv_data:
            return self._load_data_from_string(csv_data)
        return False

    def refresh_data(self):
        if self._download_and_load():
            self._merge_approved()
            return len(self.users_data)
        return 0

    def _merge_approved(self):
        for user in self.approved_data:
            existing = next((row for row in self.users_data if str(row.get('school21', '')).lower() == user['school21'].lower()), None)
            if existing:
                if user.get('telegram'):
                    existing['telegram'] = user['telegram']
                if user.get('Имя'):
                    existing['Имя'] = user['Имя']
            else:
                self.users_data.append(user)

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_ids

    def add_pending(self, school21: str, telegram: str, name: str, requested_by: int, requested_by_name: str) -> dict:
        # Проверяем, нет ли уже такого ника
        all_data = self.users_data + self.approved_data + self.pending_data
        for user in all_data:
            if str(user.get('school21', '')).lower() == school21.lower():
                return None

        entry = {
            'id': len(self.pending_data) + 1,
            'school21': school21,
            'telegram': telegram,
            'Имя': name,
            'requested_by': requested_by,
            'requested_by_name': requested_by_name
        }
        self.pending_data.append(entry)
        save_json(PENDING_FILE, self.pending_data)
        return entry

    def approve_entry(self, entry_id: int) -> dict:
        for entry in self.pending_data:
            if entry['id'] == entry_id and not entry.get('type'):  # Только обычные заявки (не edit)
                self.pending_data.remove(entry)
                save_json(PENDING_FILE, self.pending_data)

                # Добавляем в Google Sheets
                self.append_to_sheet(entry['school21'], entry['telegram'], entry['Имя'])

                # Добавляем в одобренные
                approved = {
                    'school21': entry['school21'],
                    'telegram': entry['telegram'],
                    'Имя': entry['Имя']
                }
                self.approved_data.append(approved)
                save_json(APPROVED_FILE, self.approved_data)

                # Обновляем основные данные
                self._merge_approved()
                return entry
        return None

    def reject_entry(self, entry_id: int) -> dict:
        for entry in self.pending_data:
            if entry['id'] == entry_id:
                self.pending_data.remove(entry)
                save_json(PENDING_FILE, self.pending_data)
                return entry
        return None

    def add_edit_pending(self, school21: str, field: str, new_value: str, requested_by: int, requested_by_name: str) -> dict:
        """Добавить заявку на редактирование"""
        entry = {
            'id': len(self.pending_data) + 1,
            'type': 'edit',
            'school21': school21,
            'field': field,  # 'name' или 'telegram'
            'new_value': new_value,
            'requested_by': requested_by,
            'requested_by_name': requested_by_name
        }
        self.pending_data.append(entry)
        save_json(PENDING_FILE, self.pending_data)
        return entry

    def approve_edit(self, entry_id: int) -> dict:
        """Одобрить заявку на редактирование"""
        for entry in self.pending_data:
            if entry['id'] == entry_id and entry.get('type') == 'edit':
                self.pending_data.remove(entry)
                save_json(PENDING_FILE, self.pending_data)

                # Обновляем в Google Sheets
                self.update_sheet_row(entry['school21'], entry['field'], entry['new_value'])

                # Обновляем в approved_data
                for user in self.approved_data:
                    if user['school21'].lower() == entry['school21'].lower():
                        if entry['field'] == 'name':
                            user['Имя'] = entry['new_value']
                        elif entry['field'] == 'telegram':
                            user['telegram'] = entry['new_value']
                        save_json(APPROVED_FILE, self.approved_data)
                        self._merge_approved()
                        return entry

                # Если не нашли в approved_data, добавляем как новое
                new_user = {
                    'school21': entry['school21'],
                    'telegram': '' if entry['field'] == 'name' else entry['new_value'],
                    'Имя': entry['new_value'] if entry['field'] == 'name' else ''
                }
                self.approved_data.append(new_user)
                save_json(APPROVED_FILE, self.approved_data)
                self._merge_approved()
                return entry
        return None

    def get_pending(self) -> list:
        return self.pending_data


    def find_user(self, query: str) -> list:
        query = query.lower().strip()
        results = []

        for row in self.users_data:
            # Структура таблицы: school21, telegram, Имя
            nickname = str(row.get('school21', '')).lower()
            name = str(row.get('Имя', ''))
            tg_link = str(row.get('telegram', ''))

            # Извлекаем username из ссылки https://t.me/username
            tg_username = ''
            if tg_link:
                if tg_link.startswith('https://t.me/'):
                    tg_username = tg_link.replace('https://t.me/', '')
                elif tg_link.startswith('@'):
                    tg_username = tg_link[1:]
                else:
                    tg_username = tg_link

            if query in nickname:
                results.append({
                    'nickname': nickname,
                    'name': name,
                    'telegram': tg_username
                })

        return results


bot_instance = School21BotCSV()


def is_admin_check(update: Update) -> bool:
    return bot_instance.is_admin(update.effective_user.id)


def get_main_inline_keyboard(user_id: int) -> InlineKeyboardMarkup:
    """Основная inline клавиатура для пользователя"""
    is_admin = user_id in bot_instance.admin_ids

    if is_admin:
        keyboard = [
            [
                InlineKeyboardButton("🔍 Поиск", callback_data="menu:search"),
                InlineKeyboardButton("➕ Добавить", callback_data="menu:add")
            ],
            [
                InlineKeyboardButton("📋 Заявки", callback_data="menu:pending"),
                InlineKeyboardButton("🔄 Обновить", callback_data="menu:refresh")
            ],
            [InlineKeyboardButton("❓ Помощь", callback_data="menu:help")]
        ]
    else:
        keyboard = [
            [
                InlineKeyboardButton("🔍 Поиск", callback_data="menu:search"),
                InlineKeyboardButton("➕ Добавить", callback_data="menu:add")
            ],
            [InlineKeyboardButton("❓ Помощь", callback_data="menu:help")]
        ]

    return InlineKeyboardMarkup(keyboard)


def get_pending_inline_keyboard(entry_id: int) -> InlineKeyboardMarkup:
    """Inline кнопки для заявки"""
    keyboard = [
        [
            InlineKeyboardButton("✅ Одобрить", callback_data=f"approve:{entry_id}"),
            InlineKeyboardButton("❌ Отклонить", callback_data=f"reject:{entry_id}")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)


def get_search_result_keyboard(nickname: str, user_id: int) -> InlineKeyboardMarkup:
    """Inline кнопки для результата поиска (только для вызвавшего)"""
    keyboard = [
        [
            InlineKeyboardButton("✏️ Изменить имя", callback_data=f"edit_name:{nickname}:{user_id}"),
            InlineKeyboardButton("✏️ Изменить username", callback_data=f"edit_tg:{nickname}:{user_id}")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = get_main_inline_keyboard(update.effective_user.id)
    await update.message.reply_text(
        "Привет! Я бот для поиска студентов Школы 21 Магас.\n\n"
        "Отправь мне ник (login) человека, и я найду его контакты.\n"
        "Используй кнопки ниже для быстрого доступа к функциям.",
        reply_markup=keyboard
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE, edit=False):
    is_admin = bot_instance.is_admin(update.effective_user.id)
    admin_commands = ""
    if is_admin:
        admin_commands = (
            "\n\n👑 *Команды админа:*\n"
            "📋 Заявки - показать ожидающие\n"
            "/approve ID - одобрить заявку\n"
            "/reject ID - отклонить заявку"
        )

    keyboard = get_main_inline_keyboard(update.effective_user.id)
    text = (
        "🔍 *Как использовать:*\n\n"
        "*Кнопки:*\n"
        "🔍 Поиск - отправь ник и я найду\n"
        "➕ Добавить - добавить нового человека\n"
        "🔄 Обновить - обновить данные из таблицы\n\n"
        "*Или пиши команды:*\n"
        "/add ник имя @тг - добавить человека\n"
        "/refresh - обновить данные\n"
        f"{admin_commands}"
    )

    if edit and update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=keyboard)
    else:
        await update.message.reply_text(text, reply_markup=keyboard)


async def refresh(update: Update, context: ContextTypes.DEFAULT_TYPE, from_callback=False):
    count = bot_instance.refresh_data()
    keyboard = get_main_inline_keyboard(update.effective_user.id)
    text = f"✅ Данные обновлены! Загружено {count} записей." if count > 0 else "❌ Ошибка загрузки данных из таблицы. Проверьте соединение с интернетом и попробуйте позже."

    if from_callback and update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=keyboard)
    else:
        await update.message.reply_text(text, reply_markup=keyboard)


async def add_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or len(context.args) < 3:
        await update.message.reply_text(
            "❌ Использование: `/add ник имя @username`\n\n"
            "Пример: `/add newuser Иван @ivan_ivanov`"
        )
        return

    school21 = context.args[0]
    name = context.args[1]
    telegram = context.args[2]

    # Убираем @ из username если есть
    telegram = telegram.replace('@', '')

    user = update.effective_user
    entry = bot_instance.add_pending(school21, telegram, name, user.id, user.full_name)

    if entry:
        # Уведомляем админов с inline кнопками
        admin_message = (
            f"📝 *Новая заявка #{entry['id']}*\n\n"
            f"Ник: `{school21}`\n"
            f"Имя: {name}\n"
            f"Telegram: @{telegram}\n"
            f"Запросил: {user.full_name} (@{user.username or 'нет'})"
        )

        inline_keyboard = get_pending_inline_keyboard(entry['id'])

        # Отправляем админам
        for admin_id in bot_instance.admin_ids:
            try:
                await context.bot.send_message(
                    admin_id,
                    admin_message,
                    parse_mode='Markdown',
                    reply_markup=inline_keyboard
                )
            except Exception as e:
                logger.error(f"Не удалось отправить уведомление админу {admin_id}: {e}")

        keyboard = get_main_inline_keyboard(update.effective_user.id)
        await update.message.reply_text(
            f"✅ Заявка #{entry['id']} создана!\n\n"
            f"Ник: `{school21}`\n"
            f"Имя: {name}\n"
            f"Telegram: @{telegram}\n\n"
            f"Ожидайте одобрения администратором.",
            reply_markup=keyboard
        )
    else:
        keyboard = get_main_inline_keyboard(update.effective_user.id)
        await update.message.reply_text(
            f"❌ Ник `{school21}` уже существует в базе!",
            reply_markup=keyboard
        )


async def pending(update: Update, context: ContextTypes.DEFAULT_TYPE, from_callback=False):
    if not is_admin_check(update):
        keyboard = get_main_inline_keyboard(update.effective_user.id)
        text = "❌ Только для администраторов!"
        if from_callback and update.callback_query:
            await update.callback_query.edit_message_text(text, reply_markup=keyboard)
        else:
            await update.message.reply_text(text, reply_markup=keyboard)
        return

    pending_list = bot_instance.get_pending()
    if not pending_list:
        keyboard = get_main_inline_keyboard(update.effective_user.id)
        text = "📭 Нет ожидающих заявок."
        if from_callback and update.callback_query:
            await update.callback_query.edit_message_text(text, reply_markup=keyboard)
        else:
            await update.message.reply_text(text, reply_markup=keyboard)
        return

    # Отправляем каждую заявку отдельным сообщением с кнопками
    for entry in pending_list:
        tg_link = entry.get('telegram', '')
        message = (
            f"📝 *Заявка #{entry['id']}*\n\n"
            f"Ник: `{entry['school21']}`\n"
            f"Имя: {entry['Имя']}\n"
            f"Telegram: @{tg_link}\n"
            f"Запросил: {entry['requested_by_name']}"
        )

        inline_keyboard = get_pending_inline_keyboard(entry['id'])
        await update.message.reply_text(message, parse_mode='Markdown', reply_markup=inline_keyboard)


async def approve(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_check(update):
        keyboard = get_main_inline_keyboard(update.effective_user.id)
        await update.message.reply_text("❌ Только для администраторов!", reply_markup=keyboard)
        return

    if not context.args:
        await update.message.reply_text("❌ Укажи ID заявки: `/approve 1`")
        return

    try:
        entry_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ ID должен быть числом!")
        return

    entry = bot_instance.approve_entry(entry_id)
    if entry:
        await update.message.reply_text(
            f"✅ Заявка #{entry_id} одобрена!\n\n"
            f"Ник: `{entry['school21']}` добавлен в базу."
        )

        # Уведомляем заявителя
        try:
            keyboard = get_main_inline_keyboard(entry['requested_by'])
            await context.bot.send_message(
                entry['requested_by'],
                f"🎉 Твоя заявка на добавление `{entry['school21']}` одобрена!\n\n"
                f"Теперь можно искать по этому нику.",
                reply_markup=keyboard
            )
        except Exception as e:
            logger.error(f"Не удалось уведомить заявителя: {e}")
    else:
        await update.message.reply_text(f"❌ Заявка #{entry_id} не найдена!")


async def reject(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_check(update):
        keyboard = get_main_inline_keyboard(update.effective_user.id)
        await update.message.reply_text("❌ Только для администраторов!", reply_markup=keyboard)
        return

    if not context.args:
        await update.message.reply_text("❌ Укажи ID заявки: `/reject 1`")
        return

    try:
        entry_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ ID должен быть числом!")
        return

    entry = bot_instance.reject_entry(entry_id)
    if entry:
        await update.message.reply_text(f"❌ Заявка #{entry_id} отклонена.")

        # Уведомляем заявителя
        try:
            keyboard = get_main_inline_keyboard(entry['requested_by'])
            await context.bot.send_message(
                entry['requested_by'],
                f"❌ Твоя заявка на добавление `{entry['school21']}` отклонена.",
                reply_markup=keyboard
            )
        except Exception as e:
            logger.error(f"Не удалось уведомить заявителя: {e}")
    else:
        await update.message.reply_text(f"❌ Заявка #{entry_id} не найдена!")


async def search_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /search - переходит в режим ожидания ника"""
    context.user_data['awaiting_search'] = True
    await update.message.reply_text(
        "Введи ник (login) для поиска:\n\n"
        "Примеры: `adellaet`, `@adellaet`"
    )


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
        keyboard = get_main_inline_keyboard(update.effective_user.id)
        await update.message.reply_text(
            f"❌ Ник `{query}` не найден. Проверь написание.",
            reply_markup=keyboard
        )
        return

    if len(results) == 1:
        user = results[0]
        tg = user['telegram']
        nickname = user['nickname']

        # Формируем ссылку на Telegram
        tg_display = "не указан"
        if tg:
            tg_clean = tg.replace('@', '').strip()
            if tg_clean:
                tg_display = f"[@{tg_clean}](https://t.me/{tg_clean})"

        # Получаем данные из School21 API
        api_info = bot_instance.get_participant_info(nickname)
        
        if api_info:
            # Полный профиль как в /profile
            status_map = {
                'ACTIVE': 'Активен',
                'TEMPORARY_BLOCKING': 'Временная блокировка',
                'EXPELLED': 'Отчислен',
                'BLOCKED': 'Заблокирован',
                'FROZEN': 'Заморожен',
                'STUDY_COMPLETED': 'Обучение завершено'
            }
            status = status_map.get(api_info.get('status'), api_info.get('status', 'Неизвестно'))
            
            exp_to_next = api_info.get('expToNextLevel', 0)
            
            # Получаем трайб
            coalition = bot_instance.get_participant_coalition(nickname)
            tribe = coalition.get('name', 'N/A') if coalition else 'N/A'
            
            user_name = user['name'] or 'не указано'
            message = (
                f"📊 Профиль School 21\n\n"
                f"👤 Имя: {user_name}\n"
                f"📋 Ник: {nickname}\n"
                f"🌊 Волна: {api_info.get('className', 'не указана')}\n"
                f"📚 Уровень: {api_info.get('level', 'N/A')} (XP: {api_info.get('expValue', 0)})\n"
                f"📈 До след. уровня: {exp_to_next} XP\n"
                f"🏢 Кампус: {api_info.get('campus', {}).get('shortName', 'N/A')}\n"
                f"📌 Статус: {status}\n"
                f"🏴 Трайб: {tribe}\n"
                f"📱 Telegram: {tg_display if tg != 'не указан' else 'не указан'}"
            )
        else:
            # Базовая инфа если API недоступен
            message = (
                f"✅ Найден:\n\n"
                f"📋 Ник: {nickname}\n"
                f"👤 Имя: {user['name'] or 'не указано'}\n"
                f"📱 Telegram: {tg_display}"
            )
        
        keyboard = get_search_result_keyboard(nickname, update.effective_user.id)
        await update.message.reply_text(message, reply_markup=keyboard)
    else:
        message = f"🔍 Найдено {len(results)} совпадений:\n\n"
        for i, user in enumerate(results[:10], 1):
            tg = user['telegram']
            message += f"{i}. `{user['nickname']}` - {user['name'] or 'не указано'}"
            if tg:
                message += f" - @{tg.replace('@', '')}"
            message += "\n"

        if len(results) > 10:
            message += f"\n_и ещё {len(results) - 10} записей..._"

        keyboard = get_main_inline_keyboard(update.effective_user.id)
        await update.message.reply_text(message, parse_mode='Markdown', reply_markup=keyboard)


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик inline кнопок"""
    query = update.callback_query
    await query.answer()

    data = query.data
    user_id = update.effective_user.id

    # Обработка меню кнопок (доступно всем)
    if data.startswith("menu:"):
        action = data.split(":")[1]

        if action == "search":
            keyboard = get_main_inline_keyboard(user_id)
            await query.edit_message_text(
                "Введи ник (login) для поиска:\n\n"
                "Примеры: `adellaet`, `@adellaet`",
                reply_markup=keyboard
            )
            return

        elif action == "add":
            keyboard = get_main_inline_keyboard(user_id)
            await query.edit_message_text(
                "Чтобы добавить человека, используй команду:\n\n"
                "`/add ник имя @username`\n\n"
                "Пример: `/add newuser Иван @ivan_ivanov`",
                parse_mode='Markdown',
                reply_markup=keyboard
            )
            return

        elif action == "refresh":
            await refresh(update, context, from_callback=True)
            # refresh уже добавляет клавиатуру внутри
            return

        elif action == "pending":
            await pending(update, context, from_callback=True)
            # pending уже добавляет клавиатуру внутри
            return

        elif action == "help":
            await help_command(update, context, edit=True)
            # help уже добавляет клавиатуру внутри
            return

    # Обработка редактирования (только для того, кто вызвал поиск)
    if data.startswith("edit_name:"):
        parts = data.split(":")
        nickname = parts[1]
        allowed_user_id = int(parts[2]) if len(parts) > 2 else None
        
        if allowed_user_id and user_id != allowed_user_id:
            await query.answer("❌ Только тот, кто искал, может редактировать!", show_alert=True)
            return
        
        context.user_data['edit_nickname'] = nickname
        context.user_data['edit_field'] = 'name'
        await query.edit_message_text(
            f"Введи новое имя для `{nickname}`:",
            parse_mode='Markdown'
        )
        return

    if data.startswith("edit_tg:"):
        parts = data.split(":")
        nickname = parts[1]
        allowed_user_id = int(parts[2]) if len(parts) > 2 else None
        
        if allowed_user_id and user_id != allowed_user_id:
            await query.answer("❌ Только тот, кто искал, может редактировать!", show_alert=True)
            return
        
        context.user_data['edit_nickname'] = nickname
        context.user_data['edit_field'] = 'telegram'
        await query.edit_message_text(
            f"Введи новый Telegram username для `{nickname}`:\n\n"
            f"Пример: `@username` или `username`",
            parse_mode='Markdown'
        )
        return

    # Обработка заявок (только для админов)
    if not bot_instance.is_admin(user_id):
        await query.edit_message_text("❌ Только для администраторов!")
        return

    if data.startswith("approve:"):
        entry_id = int(data.split(":")[1])

        # Проверяем, это заявка на добавление или на редактирование
        entry = None
        for p in bot_instance.get_pending():
            if p['id'] == entry_id:
                entry = p
                break

        if entry and entry.get('type') == 'edit':
            # Одобряем редактирование
            entry = bot_instance.approve_edit(entry_id)
            if entry:
                field_name = "имя" if entry['field'] == 'name' else "Telegram"
                await query.edit_message_text(
                    f"✅ Заявка #{entry_id} одобрена!\n\n"
                    f"Ник: `{entry['school21']}`\n"
                    f"{field_name} изменено на: `{entry['new_value']}`"
                )
                # Уведомляем заявителя
                try:
                    keyboard = get_main_inline_keyboard(entry['requested_by'])
                    await context.bot.send_message(
                        entry['requested_by'],
                        f"🎉 Твоя заявка на изменение одобрена!\n\n"
                        f"{field_name} для `{entry['school21']}` обновлено.",
                        reply_markup=keyboard
                    )
                except Exception as e:
                    logger.error(f"Не удалось уведомить заявителя: {e}")
            else:
                await query.edit_message_text(f"❌ Заявка #{entry_id} не найдена!")
        else:
            # Одобряем добавление
            entry = bot_instance.approve_entry(entry_id)
            if entry:
                await query.edit_message_text(
                    f"✅ Заявка #{entry_id} одобрена!\n\n"
                    f"Ник: `{entry['school21']}` добавлен в базу."
                )
                # Уведомляем заявителя
                try:
                    keyboard = get_main_inline_keyboard(entry['requested_by'])
                    await context.bot.send_message(
                        entry['requested_by'],
                        f"🎉 Твоя заявка на добавление `{entry['school21']}` одобрена!\n\n"
                        f"Теперь можно искать по этому нику.",
                        reply_markup=keyboard
                    )
                except Exception as e:
                    logger.error(f"Не удалось уведомить заявителя: {e}")
            else:
                await query.edit_message_text(f"❌ Заявка #{entry_id} не найдена!")

    elif data.startswith("reject:"):
        entry_id = int(data.split(":")[1])
        entry = bot_instance.reject_entry(entry_id)

        if entry:
            await query.edit_message_text(f"❌ Заявка #{entry_id} отклонена.")

            # Уведомляем заявителя
            try:
                keyboard = get_main_inline_keyboard(entry['requested_by'])
                await context.bot.send_message(
                    entry['requested_by'],
                    f"❌ Твоя заявка на добавление `{entry['school21']}` отклонена.",
                    reply_markup=keyboard
                )
            except Exception as e:
                logger.error(f"Не удалось уведомить заявителя: {e}")
        else:
            await query.edit_message_text(f"❌ Заявка #{entry_id} не найдена!")


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик текстовых сообщений - ищем только если весь текст это один ник"""
    text = update.message.text.strip()

    # Проверяем, ожидаем ли ввод для редактирования
    if context.user_data.get('edit_nickname') and context.user_data.get('edit_field'):
        nickname = context.user_data['edit_nickname']
        field = context.user_data['edit_field']
        new_value = text

        # Убираем @ из username если нужно
        if field == 'telegram':
            new_value = new_value.replace('@', '').strip()

        # Создаем заявку на редактирование
        user = update.effective_user
        entry = bot_instance.add_edit_pending(
            nickname, field, new_value, user.id, user.full_name
        )

        # Очищаем состояние
        context.user_data.pop('edit_nickname', None)
        context.user_data.pop('edit_field', None)

        # Уведомляем админов
        field_name = "Имя" if field == 'name' else "Telegram"
        admin_message = (
            f"✏️ *Заявка #{entry['id']} на редактирование*\n\n"
            f"Ник: `{nickname}`\n"
            f"Поле: {field_name}\n"
            f"Новое значение: `{new_value}`\n"
            f"Запросил: {user.full_name} (@{user.username or 'нет'})"
        )
        inline_keyboard = get_pending_inline_keyboard(entry['id'])

        for admin_id in bot_instance.admin_ids:
            try:
                await context.bot.send_message(
                    admin_id, admin_message,
                    parse_mode='Markdown',
                    reply_markup=inline_keyboard
                )
            except Exception as e:
                logger.error(f"Не удалось отправить уведомление админу {admin_id}: {e}")

        await update.message.reply_text(
            f"✅ Заявка #{entry['id']} создана!\n\n"
            f"Ожидайте одобрения администратором."
        )
        return

    # В группах бот видит только команды и упоминания
    # Убираем упоминание бота из текста (если есть)
    bot_username = context.bot.username
    text = re.sub(rf'@{bot_username}\s*', '', text)

    # Находим только точные совпадения с никами (с границами слов)
    # Используем \b для точного совпадения, не части другого слова
    potential_nicks = re.findall(r'\b[a-zA-Z0-9_-]{2,}\b', text)

    if not potential_nicks:
        return  # Никаких ников в сообщении - молчим

    # Проверяем каждый найденный ник в базе - ТОЛЬКО точное совпадение
    for nick in potential_nicks:
        nick_lower = nick.lower()
        results = [u for u in bot_instance.find_user(nick) if u['nickname'].lower() == nick_lower]
        if results:
            # Нашли ник в базе - отвечаем найденным с API данными
            user = results[0]
            tg = user['telegram']
            nickname = user['nickname']

            # Формируем ссылку на Telegram
            tg_display = "не указан"
            if tg:
                tg_clean = tg.replace('@', '').strip()
                if tg_clean:
                    tg_display = f"@{tg_clean}"

            # Получаем данные из School21 API
            api_info = bot_instance.get_participant_info(nickname)
            
            if api_info:
                # Полный профиль как в /profile
                status_map = {
                    'ACTIVE': 'Активен',
                    'TEMPORARY_BLOCKING': 'Временная блокировка',
                    'EXPELLED': 'Отчислен',
                    'BLOCKED': 'Заблокирован',
                    'FROZEN': 'Заморожен',
                    'STUDY_COMPLETED': 'Обучение завершено'
                }
                status = status_map.get(api_info.get('status'), api_info.get('status', 'Неизвестно'))
                exp_to_next = api_info.get('expToNextLevel', 0)
                
                # Получаем трайб
                coalition = bot_instance.get_participant_coalition(nickname)
                tribe = coalition.get('name', 'N/A') if coalition else 'N/A'
                
                user_name = user['name'] or 'не указано'
                message = (
                    f"📊 Профиль School 21\n\n"
                    f"👤 Имя: {user_name}\n"
                    f"📋 Ник: {nickname}\n"
                    f"🌊 Волна: {api_info.get('className', 'не указана')}\n"
                    f"📚 Уровень: {api_info.get('level', 'N/A')} (XP: {api_info.get('expValue', 0)})\n"
                    f"📈 До след. уровня: {exp_to_next} XP\n"
                    f"🏢 Кампус: {api_info.get('campus', {}).get('shortName', 'N/A')}\n"
                    f"📌 Статус: {status}\n"
                    f"🏴 Трайб: {tribe}\n"
                    f"📱 Telegram: {tg_display if tg != 'не указан' else 'не указан'}"
                )
            else:
                # Базовая инфа если API недоступен
                message = (
                    f"✅ Найден:\n\n"
                    f"📋 Ник: {nickname}\n"
                    f"👤 Имя: {user['name'] or 'не указано'}\n"
                    f"📱 Telegram: {tg_display}"
                )
            
            keyboard = get_search_result_keyboard(nickname, update.effective_user.id)
            await update.message.reply_text(message, reply_markup=keyboard)
            return

    # Ни один ник не найден в базе - молчим (не отвечаем)


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показать профиль участника из API School 21"""
    if not context.args:
        await update.message.reply_text(
            "❌ Укажи ник: /profile yormwelk"
        )
        return

    login = context.args[0].strip()
    
    # Получаем данные из API
    info = bot_instance.get_participant_info(login)
    
    if not info:
        keyboard = get_main_inline_keyboard(update.effective_user.id)
        await update.message.reply_text(
            f"❌ Не удалось получить данные для {login}.\n\n"
            f"Возможно:\n"
            f"• Неверный ник\n"
            f"• API School 21 недоступен\n"
            f"• Не настроен токен (SCHOOL21_API_TOKEN)",
            reply_markup=keyboard
        )
        return

    # Получаем коалицию (трайб)
    coalition = bot_instance.get_participant_coalition(login)
    
    # Получаем активные проекты для дедлайнов
    active_projects = bot_instance.get_participant_projects(login, "IN_PROGRESS")
    
    # Формируем сообщение
    status_map = {
        'ACTIVE': 'Активен',
        'TEMPORARY_BLOCKING': 'Временная блокировка',
        'EXPELLED': 'Отчислен',
        'BLOCKED': 'Заблокирован',
        'FROZEN': 'Заморожен',
        'STUDY_COMPLETED': 'Обучение завершено'
    }
    status = status_map.get(info.get('status'), info.get('status', 'Неизвестно'))
    
    # Опыт до следующего уровня
    exp_to_next = info.get('expToNextLevel', 0)
    
    message = (
        f"📊 Профиль School 21\n\n"
        f"👤 Ник: {info['login']}\n"
        f"🌊 Волна: {info.get('className', 'не указана')}\n"
        f"📚 Уровень: {info.get('level', 'N/A')} (XP: {info.get('expValue', 0)})\n"
        f"📈 До след. уровня: {exp_to_next} XP\n"
        f"🏢 Кампус: {info.get('campus', {}).get('shortName', 'N/A')}\n"
        f"📌 Статус: {status}\n"
    )
    
    if coalition:
        message += f"🏴 Трайб: {coalition.get('name', 'N/A')}\n"
    
    # Ищем в локальной базе для Telegram
    local_results = bot_instance.find_user(login)
    if local_results:
        tg = local_results[0].get('telegram', '')
        if tg:
            tg_clean = tg.replace('@', '').strip()
            message += f"📱 Telegram: @{tg_clean}\n"
    
    # Ближайшие дедлайны с таймером
    if active_projects:
        from datetime import datetime
        now = datetime.now()
        deadlines = []
        
        for proj in active_projects[:5]:
            deadline_str = proj.get('finishDate') or proj.get('deadline')
            if deadline_str:
                try:
                    # Пробуем разные форматы дат
                    for fmt in ['%Y-%m-%dT%H:%M:%S', '%Y-%m-%d', '%d.%m.%Y']:
                        try:
                            deadline = datetime.strptime(deadline_str[:19], fmt)
                            break
                        except:
                            continue
                    else:
                        continue
                    
                    diff = deadline - now
                    days = diff.days
                    hours = diff.seconds // 3600
                    
                    if days > 0:
                        time_left = f"{days}д {hours}ч"
                    else:
                        time_left = f"{hours}ч"
                    
                    deadlines.append(f"• {proj.get('title', 'Unknown')}: {time_left}")
                except:
                    pass
        
        if deadlines:
            message += f"\n⏰ Дедлайны:\n" + "\n".join(deadlines)
    
    keyboard = get_main_inline_keyboard(update.effective_user.id)
    await update.message.reply_text(
        message,
        reply_markup=keyboard
    )


async def where(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Найти где сидит пользователь в кампусе (требует специального доступа)"""
    keyboard = get_main_inline_keyboard(update.effective_user.id)
    await update.message.reply_text(
        "⚠️ Функция временно недоступна.\n\n"
        "API карт кластеров требует специальных прав доступа (403 Forbidden).\n\n"
        "Для активации нужно:\n"
        "• Обратиться к администратору кампуса Магас\n"
        "• Получить доступ к API кластеров\n"
        "• Или узнать правильный client_id для OAuth",
        reply_markup=keyboard
    )


async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Update {update} caused error {context.error}")
    if update and update.effective_user:
        keyboard = get_main_inline_keyboard(update.effective_user.id)
        if update.message:
            await update.message.reply_text("⚠️ Произошла ошибка. Попробуй позже.", reply_markup=keyboard)
        elif update.callback_query:
            await update.callback_query.edit_message_text("⚠️ Произошла ошибка. Попробуй позже.", reply_markup=keyboard)


def main():
    if not bot_instance.bot_token:
        logger.error("TELEGRAM_BOT_TOKEN не установлен!")
        return

    application = Application.builder().token(bot_instance.bot_token).build()

    # Команды
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("refresh", refresh))
    application.add_handler(CommandHandler("add", add_user))
    application.add_handler(CommandHandler("pending", pending))
    application.add_handler(CommandHandler("approve", approve))
    application.add_handler(CommandHandler("reject", reject))
    application.add_handler(CommandHandler("profile", profile))  # Новая команда
    application.add_handler(CommandHandler("where", where))  # Где сидит

    # Callback кнопки (inline)
    application.add_handler(CallbackQueryHandler(button_callback))

    # Команда поиска
    application.add_handler(CommandHandler("search", search_command))

    # Текстовые сообщения (только если в режиме ожидания)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    application.add_error_handler(error_handler)

    logger.info("Бот запущен!")
    application.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == '__main__':
    main()
