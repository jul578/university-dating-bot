import sqlite3
import logging
import json
import os
import time
from datetime import datetime
from aiogram import Bot, Dispatcher, types
from aiogram.contrib.fsm_storage.memory import MemoryStorage
from aiogram.dispatcher import FSMContext
from aiogram.dispatcher.filters.state import State, StatesGroup
from aiogram.utils import executor
from aiogram.types import InputMediaPhoto
import re

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ==================== КОНФИГУРАЦИЯ ====================
# Токен берется из переменных окружения (безопасно!)
BOT_TOKEN = os.getenv('BOT_TOKEN', '8356538378:AAERxXsdP3IKUi8LfjuzR6l-Bd6FEzfL0RY')

# Путь к базе данных (для Railway)
DB_PATH = os.getenv('DATABASE_URL', 'sqlite:///dating.db').replace('sqlite:///', '')
if DB_PATH.startswith('postgres://'):
    # Если используется PostgreSQL (в будущем)
    DB_PATH = 'dating.db'

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(bot, storage=storage)

# Константы
REPORT_THRESHOLD = 10

# ==================== ФУНКЦИИ БАЗЫ ДАННЫХ ====================
def safe_json_dumps(data):
    """Безопасное преобразование в JSON"""
    return json.dumps(data, ensure_ascii=False)

def safe_json_loads(data):
    """Безопасное чтение JSON"""
    if not data:
        return []
    try:
        return json.loads(data)
    except:
        return []

def init_db():
    """Инициализация базы данных с улучшенными настройками"""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    cur = conn.cursor()
    
    # Улучшенные настройки для сервера
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA cache_size=-2000")
    cur.execute("PRAGMA foreign_keys = ON")
    cur.execute("PRAGMA busy_timeout=5000")
    
    cur.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        gender TEXT NOT NULL,
        institute TEXT NOT NULL,
        year INTEGER NOT NULL,
        dormitory TEXT NOT NULL,
        about TEXT NOT NULL,
        photos TEXT DEFAULT '[]',
        is_active BOOLEAN DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    cur.execute('''CREATE TABLE IF NOT EXISTS likes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        from_user INTEGER NOT NULL,
        to_user INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(from_user) REFERENCES users(user_id) ON DELETE CASCADE,
        FOREIGN KEY(to_user) REFERENCES users(user_id) ON DELETE CASCADE,
        UNIQUE(from_user, to_user)
    )''')
    
    cur.execute('''CREATE TABLE IF NOT EXISTS filters (
        user_id INTEGER PRIMARY KEY,
        genders TEXT DEFAULT '[]',
        institutes TEXT DEFAULT '[]',
        years TEXT DEFAULT '[]',
        dormitories TEXT DEFAULT '[]',
        FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
    )''')
    
    cur.execute('''CREATE TABLE IF NOT EXISTS matches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user1 INTEGER NOT NULL,
        user2 INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(user1, user2),
        FOREIGN KEY(user1) REFERENCES users(user_id) ON DELETE CASCADE,
        FOREIGN KEY(user2) REFERENCES users(user_id) ON DELETE CASCADE
    )''')
    
    cur.execute('''CREATE TABLE IF NOT EXISTS reports (
        report_id INTEGER PRIMARY KEY AUTOINCREMENT,
        reporter_id INTEGER NOT NULL,
        reported_user_id INTEGER NOT NULL,
        reason TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(reporter_id) REFERENCES users(user_id) ON DELETE CASCADE,
        FOREIGN KEY(reported_user_id) REFERENCES users(user_id) ON DELETE CASCADE,
        UNIQUE(reporter_id, reported_user_id)
    )''')
    
    cur.execute('''CREATE TABLE IF NOT EXISTS rejected_likes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        rejected_user_id INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE,
        FOREIGN KEY(rejected_user_id) REFERENCES users(user_id) ON DELETE CASCADE,
        UNIQUE(user_id, rejected_user_id)
    )''')
    
    cur.execute('''CREATE TABLE IF NOT EXISTS messages (
        message_id INTEGER PRIMARY KEY AUTOINCREMENT,
        from_user INTEGER NOT NULL,
        to_user INTEGER NOT NULL,
        message_text TEXT,
        message_type TEXT NOT NULL,
        file_id TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        is_read BOOLEAN DEFAULT 0,
        FOREIGN KEY(from_user) REFERENCES users(user_id) ON DELETE CASCADE,
        FOREIGN KEY(to_user) REFERENCES users(user_id) ON DELETE CASCADE
    )''')
    
    cur.execute('''CREATE TABLE IF NOT EXISTS active_chats (
        user_id INTEGER NOT NULL,
        target_user_id INTEGER NOT NULL,
        last_activity TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, target_user_id),
        FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE,
        FOREIGN KEY(target_user_id) REFERENCES users(user_id) ON DELETE CASCADE
    )''')
    
    # Индексы для ускорения запросов
    cur.execute('CREATE INDEX IF NOT EXISTS idx_users_active ON users(is_active)')
    cur.execute('CREATE INDEX IF NOT EXISTS idx_likes_from ON likes(from_user)')
    cur.execute('CREATE INDEX IF NOT EXISTS idx_likes_to ON likes(to_user)')
    cur.execute('CREATE INDEX IF NOT EXISTS idx_messages_users ON messages(from_user, to_user)')
    cur.execute('CREATE INDEX IF NOT EXISTS idx_messages_unread ON messages(to_user, is_read) WHERE is_read = 0')
    
    conn.commit()
    conn.close()
    logger.info("База данных инициализирована")

def get_db_connection():
    """Создание подключения к базе данных с обработкой ошибок"""
    try:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn
    except Exception as e:
        logger.error(f"Ошибка подключения к БД: {e}")
        time.sleep(0.5)
        return sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)

# ==================== КЛАССЫ СОСТОЯНИЙ ====================
class Form(StatesGroup):
    name = State()
    gender = State()
    institute = State()
    year = State()
    dormitory = State()
    dormitory_choice = State()
    about = State()
    photos = State()

class FilterForm(StatesGroup):
    gender = State()
    institute = State()
    year = State()
    dormitory = State()

class EditForm(StatesGroup):
    name = State()
    gender = State()
    institute = State()
    year = State()
    dormitory = State()
    dormitory_choice = State()
    about = State()
    photos = State()

class ReportForm(StatesGroup):
    reason = State()

class ChatForm(StatesGroup):
    message = State()
    chat_active = State()

# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================
def check_user_profile(user_id):
    """Проверка наличия анкеты пользователя"""
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM users WHERE user_id = ? AND is_active = 1", (user_id,))
        result = cur.fetchone() is not None
        conn.close()
        return result
    except Exception as e:
        logger.error(f"Ошибка проверки профиля: {e}")
        return False

def get_incoming_likes_count(user_id):
    """Получение количества входящих лайков"""
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute('''SELECT COUNT(*) FROM likes 
                       WHERE to_user = ? 
                       AND from_user NOT IN (
                           SELECT rejected_user_id FROM rejected_likes WHERE user_id = ?
                       )
                       AND NOT EXISTS (
                           SELECT 1 FROM likes l2 
                           WHERE l2.from_user = ? AND l2.to_user = likes.from_user
                       )''', (user_id, user_id, user_id))
        
        count = cur.fetchone()[0]
        conn.close()
        return count
    except Exception as e:
        logger.error(f"Ошибка получения входящих лайков: {e}")
        return 0

def get_unread_messages_count(user_id):
    """Получение количества непрочитанных сообщений"""
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute('''SELECT COUNT(*) FROM messages 
                       WHERE to_user = ? AND is_read = 0''', (user_id,))
        count = cur.fetchone()[0]
        conn.close()
        return count
    except Exception as e:
        logger.error(f"Ошибка получения сообщений: {e}")
        return 0

def update_chat_activity(user_id, target_user_id):
    """Обновление времени последней активности в чате"""
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute('''INSERT OR REPLACE INTO active_chats (user_id, target_user_id, last_activity) 
                       VALUES (?, ?, CURRENT_TIMESTAMP)''', (user_id, target_user_id))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Ошибка обновления активности чата: {e}")

# ==================== ОСНОВНЫЕ КОМАНДЫ ====================
async def send_welcome_message(message: types.Message):
    """Приветственное сообщение"""
    welcome_text = """
🎓 <b>Добро пожаловать в бот знакомств для студентов!</b> 🎓

❤️ <b>Новая система лайков:</b>
• Когда кто-то лайкает твою анкету - ты увидишь это в "Входящих"
• Можешь ответить взаимностью ❤️ или отклонить 👎
• При взаимном лайке - начинается общение!

<b>Основные команды:</b>
/start - Главное меню
/profile - Моя анкета
/view - Смотреть анкеты
/likes - Входящие лайки
/chats - Мои чаты
/filters - Настроить фильтры
/settings - Настройки анкеты
/help - Помощь

📋 <b>Правила использования:</b>
• Указывайте реальные данные
• Будьте вежливы
• Сообщайте о нарушениях

<b>Готов начать знакомства?</b>
"""
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(types.InlineKeyboardButton("📝 Создать анкету", callback_data="create_profile"))
    keyboard.add(types.InlineKeyboardButton("📋 Правила", callback_data="show_rules"))
    
    await message.answer(welcome_text, parse_mode="HTML", reply_markup=keyboard)

# Команда /start
@dp.message_handler(commands=['start'], state='*')
async def start_cmd(message: types.Message, state: FSMContext):
    """Главная команда бота"""
    await state.finish()
    
    if check_user_profile(message.from_user.id):
        incoming_likes = get_incoming_likes_count(message.from_user.id)
        unread_messages = get_unread_messages_count(message.from_user.id)
        
        menu_text = f"<b>Главное меню</b> 🎓\n\n"
        
        if incoming_likes > 0:
            menu_text += f"💌 У тебя <b>{incoming_likes}</b> новых лайков!\n"
        
        if unread_messages > 0:
            menu_text += f"💬 У тебя <b>{unread_messages}</b> непрочитанных сообщений!\n\n"
        
        if incoming_likes == 0 and unread_messages == 0:
            menu_text += "Что хочешь сделать?"
        
        keyboard = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
        
        if incoming_likes > 0:
            keyboard.add(types.KeyboardButton(f"💌 Входящие лайки ({incoming_likes})"))
        
        buttons = [
            "👀 Смотреть анкеты",
            "👤 Моя анкета",
            "💬 Мои чаты",
            "📨 Входящие лайки",
            "🔍 Фильтры поиска",
            "⚙️ Настройки"
        ]
        
        for i in range(0, len(buttons), 2):
            row = buttons[i:i+2]
            keyboard.add(*[types.KeyboardButton(text) for text in row])
        
        await message.answer(menu_text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await send_welcome_message(message)

# Команда /help
@dp.message_handler(commands=['help'], state='*')
async def help_cmd(message: types.Message, state: FSMContext):
    """Помощь по боту"""
    await state.finish()
    help_text = """
ℹ️ <b>Помощь по использованию бота</b>

<b>Основные команды:</b>
/start - Главное меню
/profile - Моя анкета  
/view - Смотреть анкеты
/likes - Входящие лайки
/chats - Мои чаты
/filters - Фильтры поиска
/settings - Настройки анкеты
/rules - Правила использования
/cancel - Отмена действия
/delete_profile - Удалить анкету

<b>Если возникли проблемы:</b>
1. Попробуйте команду /start
2. Перезапустите бота
3. Проверьте интернет-соединение
"""
    await message.answer(help_text, parse_mode="HTML")

# Команда /rules
@dp.message_handler(commands=['rules'], state='*')
async def show_rules_cmd(message: types.Message, state: FSMContext):
    """Правила использования"""
    await state.finish()
    rules_text = f"""
📋 <b>Правила использования бота</b>

<b>1. Достоверность информации:</b>
- Указывайте только реальные данные о себе
- Используйте свои настоящие фотографии
- Не вводите других пользователей в заблуждение

<b>2. Запрещено:</b>
- Размещение рекламы и коммерческих предложений
- Размещение контактов до взаимного мэтча
- Оскорбления и неуважительное поведение
- Рассылка спама и фейковых анкет
- Использование чужих фотографий

<b>3. Система жалоб:</b>
- Если вы обнаружили нарушение - нажмите кнопку "Пожаловаться" в анкете
- Укажите причину жалобы
- При получении <b>{REPORT_THRESHOLD} жалоб от разных пользователей</b> анкета автоматически удаляется
- Повторные нарушения могут привести к блокировке

<b>4. Общение:</b>
- Будьте вежливы и уважительны
- Не присылайте нежелательный контент
- Сообщайте о проблемах в общении через жалобы

<b>5. Безопасность:</b>
- Не передавайте личную информацию незнакомцам
- Встречайтесь в общественных местах
- Сообщайте о подозрительном поведение

Нарушение правил может привести к удалению анкеты или блокировке.
"""
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main"))
    
    await message.answer(rules_text, parse_mode="HTML", reply_markup=keyboard)

# Команда /cancel
@dp.message_handler(commands=['cancel'], state='*')
async def cancel_handler(message: types.Message, state: FSMContext):
    """Отмена текущего действия"""
    current_state = await state.get_state()
    if current_state is None:
        await message.answer("Нет активных действий для отмены.", reply_markup=types.ReplyKeyboardRemove())
        return
    
    await state.finish()
    await message.answer("❌ Действие отменено. Используйте /start", reply_markup=types.ReplyKeyboardRemove())

# ==================== ОБРАБОТКА ТЕКСТОВЫХ КОМАНД ====================
@dp.message_handler(lambda message: message.text in ["👀 Смотреть анкеты", "/view"], state='*')
async def handle_view_button(message: types.Message, state: FSMContext):
    await state.finish()
    if not check_user_profile(message.from_user.id):
        await message.answer("❌ У вас нет анкеты. Создайте её с помощью /start")
        return
    
    await message.answer("🔍 <b>Поиск анкет...</b>", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
    await view_profiles_command(message)

@dp.message_handler(lambda message: message.text in ["👤 Моя анкета", "/profile"], state='*')
async def handle_profile_button(message: types.Message, state: FSMContext):
    await state.finish()
    if not check_user_profile(message.from_user.id):
        await message.answer("❌ У вас нет анкеты. Создайте её с помощью /start")
        return
    
    await message.answer("👤 <b>Ваша анкета:</b>", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
    await show_profile(message, message.from_user.id, is_own=True)

@dp.message_handler(lambda message: message.text in ["💬 Мои чаты", "/chats"], state='*')
async def handle_chats_button(message: types.Message, state: FSMContext):
    await state.finish()
    if not check_user_profile(message.from_user.id):
        await message.answer("❌ Сначала создайте анкету с помощью /start")
        return
    
    await message.answer("💬 <b>Ваши чаты:</b>", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
    await show_chats(message)

@dp.message_handler(lambda message: "Входящие лайки" in message.text or message.text == "/likes", state='*')
async def handle_likes_button(message: types.Message, state: FSMContext):
    await state.finish()
    if not check_user_profile(message.from_user.id):
        await message.answer("❌ Сначала создайте анкету с помощью /start")
        return
    
    await message.answer("💌 <b>Входящие лайки:</b>", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
    await show_next_like(message)

@dp.message_handler(lambda message: message.text in ["🔍 Фильтры поиска", "/filters"], state='*')
async def handle_filters_button(message: types.Message, state: FSMContext):
    await state.finish()
    if not check_user_profile(message.from_user.id):
        await message.answer("❌ Сначала создайте анкету с помощью /start")
        return
    
    await message.answer("⚙️ <b>Фильтры поиска</b>", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("🎓 Настроить институты", callback_data="filter_institute"),
        types.InlineKeyboardButton("🚻 Настроить пол", callback_data="filter_gender")
    )
    keyboard.add(
        types.InlineKeyboardButton("📚 Настроить курсы", callback_data="filter_year"),
        types.InlineKeyboardButton("🏠 Настроить общежития", callback_data="filter_dormitory")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔄 Сбросить фильтры", callback_data="reset_filters"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await message.answer(
        "⚙️ <b>Фильтры поиска</b>\n\n"
        "Настройте параметры для поиска анкет:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.message_handler(lambda message: message.text in ["⚙️ Настройки", "/settings"], state='*')
async def handle_settings_button(message: types.Message, state: FSMContext):
    await state.finish()
    
    if not check_user_profile(message.from_user.id):
        await message.answer("❌ Сначала создайте анкету с помощью /start")
        return
    
    await message.answer("⚙️ <b>Настройки анкеты</b>", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("✏️ Редактировать анкету", callback_data="edit_profile")
    )
    keyboard.add(
        types.InlineKeyboardButton("🗑️ Удалить анкету", callback_data="delete_profile_confirm")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await message.answer(
        "⚙️ <b>Настройки анкеты</b>\n\n"
        "Здесь вы можете отредактировать или удалить свою анкету:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

# ==================== ОБРАБОТЧИКИ CALLBACK ====================
@dp.callback_query_handler(lambda c: c.data == 'create_profile', state='*')
async def create_profile_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await Form.name.set()
    await bot.send_message(callback_query.from_user.id, "Отлично! Давайте создадим вашу анкету! 🎓\n\nВведите ваше имя:", reply_markup=types.ReplyKeyboardRemove())

@dp.callback_query_handler(lambda c: c.data == 'show_rules', state='*')
async def show_rules_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await show_rules_cmd(callback_query.message, None)

@dp.callback_query_handler(lambda c: c.data in ['back_to_main', 'filters_menu', 'back_to_settings', 'my_chats', 'close_likes'], state='*')
async def back_to_main_callback(callback_query: types.CallbackQuery, state: FSMContext):
    try:
        if state:
            await state.finish()
    except:
        pass
    
    await callback_query.answer()
    
    user_id = callback_query.from_user.id
    
    if check_user_profile(user_id):
        incoming_likes_count = get_incoming_likes_count(user_id)
        unread_messages_count = get_unread_messages_count(user_id)
        
        menu_text = f"<b>Главное меню</b> 🎓\n\n"
        
        if incoming_likes_count > 0:
            menu_text += f"💌 У тебя <b>{incoming_likes_count}</b> новых лайков!\n"
        
        if unread_messages_count > 0:
            menu_text += f"💬 У тебя <b>{unread_messages_count}</b> непрочитанных сообщений!\n\n"
        
        if incoming_likes_count == 0 and unread_messages_count == 0:
            menu_text += "Что хочешь сделать?"
        
        keyboard = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
        
        if incoming_likes_count > 0:
            keyboard.add(types.KeyboardButton(f"💌 Входящие лайки ({incoming_likes_count})"))
        
        buttons = [
            "👀 Смотреть анкеты",
            "👤 Моя анкета",
            "💬 Мои чаты",
            "📨 Входящие лайки",
            "🔍 Фильтры поиска",
            "⚙️ Настройки"
        ]
        
        for i in range(0, len(buttons), 2):
            row = buttons[i:i+2]
            keyboard.add(*[types.KeyboardButton(text) for text in row])
        
        await bot.send_message(user_id, menu_text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await send_welcome_message(callback_query.message)

@dp.callback_query_handler(lambda c: c.data == 'edit_profile', state='*')
async def edit_profile_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    if not check_user_profile(callback_query.from_user.id):
        await callback_query.answer("❌ Сначала создайте анкету!", show_alert=True)
        return
    await callback_query.answer()
    await edit_profile_menu(callback_query.message)

# ==================== ОБРАБОТЧИКИ СОЗДАНИЯ АНКЕТЫ ====================
@dp.message_handler(state=Form.name)
async def process_name(message: types.Message, state: FSMContext):
    if len(message.text) < 2:
        await message.answer("Имя должно содержать хотя бы 2 символа. Введите ваше имя:")
        return
    await state.update_data(name=message.text.strip())
    await Form.next()
    await message.answer("Выберите пол:", reply_markup=types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton("М"), types.KeyboardButton("Ж")]
        ], resize_keyboard=True, one_time_keyboard=True
    ))

@dp.message_handler(state=Form.gender)
async def process_gender(message: types.Message, state: FSMContext):
    if message.text not in ["М", "Ж"]:
        await message.answer("Пожалуйста, выберите пол используя кнопки:")
        return
    await state.update_data(gender=message.text)
    await Form.next()
    await message.answer("Выберите институт:", reply_markup=types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton("ЭкоТех"), types.KeyboardButton("ИНМиН")],
            [types.KeyboardButton("ГИ"), types.KeyboardButton("ЭУПП")],
            [types.KeyboardButton("ИТКН"), types.KeyboardButton("ИБО")],
            [types.KeyboardButton("ИНОБР"), types.KeyboardButton("ИИБС")]
        ], resize_keyboard=True, one_time_keyboard=True
    ))

@dp.message_handler(state=Form.institute)
async def process_institute(message: types.Message, state: FSMContext):
    institutes = ["ЭкоТех", "ИНМиН", "ГИ", "ЭУПП", "ИТКН", "ИБО", "ИНОБР", "ИИБС"]
    if message.text not in institutes:
        await message.answer("Пожалуйста, выберите институт из списка:")
        return
    await state.update_data(institute=message.text)
    await Form.next()
    await message.answer("Выберите курс:", reply_markup=types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton("1"), types.KeyboardButton("2"), types.KeyboardButton("3")],
            [types.KeyboardButton("4"), types.KeyboardButton("5"), types.KeyboardButton("1 (магистратура)")],
            [types.KeyboardButton("2 (магистратура)")]
        ], resize_keyboard=True, one_time_keyboard=True
    ))

@dp.message_handler(state=Form.year)
async def process_year(message: types.Message, state: FSMContext):
    valid_years = ["1", "2", "3", "4", "5", "1 (магистратура)", "2 (магистратура)"]
    if message.text not in valid_years:
        await message.answer("Пожалуйста, выберите курс из списка:")
        return
    
    year_map = {
        "1": 1, "2": 2, "3": 3, "4": 4, "5": 5,
        "1 (магистратура)": 6, "2 (магистратура)": 7
    }
    
    await state.update_data(year=year_map[message.text])
    await Form.next()
    
    await message.answer("Живете ли вы в общежитии?", reply_markup=types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton("Да"), types.KeyboardButton("Нет")]
        ], resize_keyboard=True, one_time_keyboard=True
    ))

@dp.message_handler(state=Form.dormitory)
async def process_dormitory(message: types.Message, state: FSMContext):
    if message.text == "Нет":
        await state.update_data(dormitory="Не живу в общежитии")
        await Form.about.set()
        await message.answer("Расскажите о себе (увлечения, интересы, что ищете):", reply_markup=types.ReplyKeyboardRemove())
    elif message.text == "Да":
        await Form.dormitory_choice.set()
        await message.answer("Выберите ваше общежитие:", reply_markup=types.ReplyKeyboardMarkup(
            keyboard=[
                [types.KeyboardButton("М-1"), types.KeyboardButton("М-2"), types.KeyboardButton("М-3")],
                [types.KeyboardButton("М-4"), types.KeyboardButton("Г-1"), types.KeyboardButton("Г-2")],
                [types.KeyboardButton("ДСГ-5"), types.KeyboardButton("ДСГ-6"), types.KeyboardButton("Дом-коммуна")]
            ], resize_keyboard=True, one_time_keyboard=True
        ))
    else:
        await message.answer("Пожалуйста, выберите вариант используя кнопки:")

@dp.message_handler(state=Form.dormitory_choice)
async def process_dormitory_choice(message: types.Message, state: FSMContext):
    dormitories = ["М-1", "М-2", "М-3", "М-4", "Г-1", "Г-2", "ДСГ-5", "ДСГ-6", "Дом-коммуна"]
    if message.text not in dormitories:
        await message.answer("Пожалуйста, выберите общежитие из списка:")
        return
    
    await state.update_data(dormitory=message.text)
    await Form.about.set()
    await message.answer("Расскажите о себе (увлечения, интересы, что ищете):", reply_markup=types.ReplyKeyboardRemove())

@dp.message_handler(state=Form.about)
async def process_about(message: types.Message, state: FSMContext):
    if len(message.text) < 10:
        await message.answer("Расскажите о себе подробнее (минимум 10 символов):")
        return
    
    await state.update_data(about=message.text.strip())
    await Form.next()
    await message.answer("Теперь добавьте до 3 фотографий. Отправьте первую фото (или /skip чтобы пропустить):")

@dp.message_handler(content_types=['photo'], state=Form.photos)
async def process_photos(message: types.Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get('photos', [])
    
    if len(photos) < 3:
        photos.append(message.photo[-1].file_id)
        await state.update_data(photos=photos)
        
        if len(photos) < 3:
            await message.answer(f"Фото {len(photos)}/3 добавлено. Можете отправить еще фото или нажмите /skip чтобы продолжить.")
        else:
            await finish_profile(message, state)
    else:
        await message.answer("Вы уже добавили максимальное количество фото (3). Завершаем создание анкеты...")
        await finish_profile(message, state)

@dp.message_handler(commands=['skip'], state=Form.photos)
async def skip_photos(message: types.Message, state: FSMContext):
    await finish_profile(message, state)

async def finish_profile(message: types.Message, state: FSMContext):
    data = await state.get_data()
    
    required_fields = ['name', 'gender', 'institute', 'year', 'dormitory', 'about']
    missing_fields = []
    
    for field in required_fields:
        if field not in data:
            missing_fields.append(field)
    
    if missing_fields:
        await message.answer(f"Ошибка: не заполнены поля: {', '.join(missing_fields)}. Начните заново с /start")
        await state.finish()
        return
    
    photos = data.get('photos', [])
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        cur.execute("""INSERT OR REPLACE INTO users 
                      (user_id, name, gender, institute, year, dormitory, about, photos, is_active) 
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                   (message.from_user.id, data['name'], data['gender'],
                    data['institute'], data['year'], data['dormitory'],
                    data['about'], safe_json_dumps(photos)))
        
        cur.execute("INSERT OR IGNORE INTO filters (user_id) VALUES (?)", (message.from_user.id,))
        
        conn.commit()
    except Exception as e:
        await message.answer(f"Ошибка при сохранении анкеты: {str(e)}")
        logger.error(f"Error saving profile: {e}")
        return
    finally:
        conn.close()
    
    await state.finish()
    
    await show_profile(message, message.from_user.id, is_own=True)
    
    await message.answer(
        "🎉 <b>Анкета создана!</b>\n\n"
        "Теперь ты можешь:\n"
        "• /view - Смотреть анкеты других студентов\n"
        "• /filters - Настроить фильтры поиска\n"
        "• /likes - Посмотреть входящие лайки\n"
        "• /chats - Начать общение\n\n"
        "<i>Удачи в знакомствах! 💫</i>",
        parse_mode="HTML"
    )

# ==================== ПОКАЗ АНКЕТЫ ====================
async def show_profile(message: types.Message, user_id, is_own=False):
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    profile = cur.fetchone()
    conn.close()
    
    if not profile:
        await message.answer("Анкета не найдена")
        return
    
    user_id, name, gender, institute, year, dormitory, about, photos_json, is_active, created_at, last_seen = profile
    
    if not is_active and not is_own:
        await message.answer("Эта анкета больше не активна")
        return
    
    year_map = {1: "1 курс", 2: "2 курс", 3: "3 курс", 4: "4 курс", 5: "5 курс", 6: "1 курс магистратуры", 7: "2 курс магистратуры"}
    year_text = year_map.get(year, str(year))
    
    caption = f"<b>{gender}, {name}, {institute}</b>\n\n"
    caption += f"📚 {year_text}\n"
    caption += f"🏠 {dormitory}\n"
    caption += f"💬 {about}"
    
    if not is_active:
        caption += "\n\n⚠️ <i>Эта анкета деактивирована</i>"
    
    photos = safe_json_loads(photos_json)
    
    if photos:
        media_group = []
        for i, photo in enumerate(photos):
            if i == 0:
                media_group.append(InputMediaPhoto(photo, caption=caption, parse_mode="HTML"))
            else:
                media_group.append(InputMediaPhoto(photo))
        
        try:
            await message.answer_media_group(media_group)
        except:
            await message.answer_photo(photos[0], caption=caption, parse_mode="HTML")
    else:
        await message.answer(caption, parse_mode="HTML")

# ==================== ВХОДЯЩИЕ ЛАЙКИ ====================
@dp.message_handler(commands=['likes'], state='*')
async def likes_cmd(message: types.Message, state: FSMContext):
    await state.finish()
    if not check_user_profile(message.from_user.id):
        await message.answer("❌ Сначала создайте анкету с помощью /start")
        return
    await show_next_like(message)

async def show_next_like(message: types.Message):
    user_id = message.from_user.id
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute('''SELECT u.* FROM users u
                   JOIN likes l ON u.user_id = l.from_user
                   WHERE l.to_user = ?
                   AND u.user_id NOT IN (
                       SELECT rejected_user_id FROM rejected_likes WHERE user_id = ?
                   )
                   AND u.is_active = 1
                   AND NOT EXISTS (
                       SELECT 1 FROM likes l2 
                       WHERE l2.from_user = ? AND l2.to_user = u.user_id
                   )
                   ORDER BY l.created_at DESC
                   LIMIT 1''', (user_id, user_id, user_id))
    
    profile = cur.fetchone()
    conn.close()
    
    if not profile:
        await message.answer(
            "💌 <b>Входящие лайки</b>\n\n"
            "Пока тут пусто... Но это ненадолго!\n\n"
            "Продолжайте знакомиться с помощью /view - ваша анкета обязательно кому-то понравится! 💫",
            parse_mode="HTML"
        )
        return
    
    await show_like_profile(message, profile)

async def show_like_profile(message: types.Message, profile):
    user_id, name, gender, institute, year, dormitory, about, photos_json, is_active, created_at, last_seen = profile
    
    year_map = {1: "1 курс", 2: "2 курс", 3: "3 курс", 4: "4 курс", 5: "5 курс", 6: "1 курс магистратуры", 7: "2 курс магистратуры"}
    year_text = year_map.get(year, str(year))
    
    caption = f"💘 <b>Тебя лайкнул(а)!</b>\n\n"
    caption += f"<b>{gender}, {name}, {institute}</b>\n\n"
    caption += f"📚 {year_text}\n"
    caption += f"🏠 {dormitory}\n"
    caption += f"💬 {about}"
    
    photos = safe_json_loads(photos_json)
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("❤️ Ответить взаимностью", callback_data=f"mutual_like_{user_id}"),
        types.InlineKeyboardButton("👎 Отклонить", callback_data=f"reject_like_{user_id}")
    )
    keyboard.add(
        types.InlineKeyboardButton("⏭️ Следующий", callback_data="next_like"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    if photos:
        await message.answer_photo(photos[0], caption=caption, reply_markup=keyboard, parse_mode="HTML")
    else:
        await message.answer(caption, reply_markup=keyboard, parse_mode="HTML")

@dp.callback_query_handler(lambda c: c.data.startswith('mutual_like_'), state='*')
async def process_mutual_like(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    user_id = callback_query.from_user.id
    liked_user_id = int(callback_query.data.split('_')[2])
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM likes WHERE from_user = ? AND to_user = ?", (user_id, liked_user_id))
    if cur.fetchone():
        await callback_query.answer("Вы уже лайкнули эту анкету!")
        conn.close()
        return
    
    cur.execute("INSERT INTO likes (from_user, to_user) VALUES (?, ?)", (user_id, liked_user_id))
    
    cur.execute("SELECT * FROM likes WHERE from_user = ? AND to_user = ?", (liked_user_id, user_id))
    if cur.fetchone():
        cur.execute("INSERT OR IGNORE INTO matches (user1, user2) VALUES (?, ?)", 
                   (min(user_id, liked_user_id), max(user_id, liked_user_id)))
        
        cur.execute("SELECT name FROM users WHERE user_id = ?", (user_id,))
        user_name_result = cur.fetchone()
        user_name = user_name_result[0] if user_name_result else "Пользователь"
        
        cur.execute("SELECT name FROM users WHERE user_id = ?", (liked_user_id,))
        liked_user_name_result = cur.fetchone()
        liked_user_name = liked_user_name_result[0] if liked_user_name_result else "Пользователь"
        
        update_chat_activity(user_id, liked_user_id)
        update_chat_activity(liked_user_id, user_id)
        
        conn.commit()
        conn.close()
        
        keyboard_user = types.InlineKeyboardMarkup()
        keyboard_user.add(types.InlineKeyboardButton("💬 Открыть чат", callback_data=f"open_chat_{liked_user_id}"))
        
        keyboard_liked = types.InlineKeyboardMarkup()
        keyboard_liked.add(types.InlineKeyboardButton("💬 Открыть чат", callback_data=f"open_chat_{user_id}"))
        
        await bot.send_message(
            user_id, 
            f"🎉 <b>Взаимный лайк с {liked_user_name}!</b>\n\n"
            f"Теперь вы можете общаться в чате!",
            parse_mode="HTML",
            reply_markup=keyboard_user
        )
        
        await bot.send_message(
            liked_user_id,
            f"🎉 <b>{user_name} ответил(а) вам взаимностью!</b>\n\n"
            f"Теперь вы можете общаться в чате!",
            parse_mode="HTML",
            reply_markup=keyboard_liked
        )
        
        await callback_query.answer("Взаимный лайк! 💕")
    else:
        conn.commit()
        conn.close()
        await callback_query.answer("Лайк отправлен! ❤️")
    
    await show_next_like(callback_query.message)

@dp.callback_query_handler(lambda c: c.data.startswith('reject_like_'), state='*')
async def process_reject_like(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    user_id = callback_query.from_user.id
    rejected_user_id = int(callback_query.data.split('_')[2])
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("INSERT INTO rejected_likes (user_id, rejected_user_id) VALUES (?, ?)", 
                (user_id, rejected_user_id))
    conn.commit()
    conn.close()
    
    await callback_query.answer("Лайк отклонен")
    await show_next_like(callback_query.message)

@dp.callback_query_handler(lambda c: c.data == 'next_like', state='*')
async def next_like_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await show_next_like(callback_query.message)

# ==================== ПРОСМОТР АНКЕТ ====================
@dp.message_handler(commands=['view'], state='*')
async def view_cmd(message: types.Message, state: FSMContext):
    await state.finish()
    if not check_user_profile(message.from_user.id):
        await message.answer("❌ Сначала создайте анкету с помощью /start")
        return
    
    await message.answer("🔍 <b>Поиск анкет...</b>", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
    await view_profiles_command(message)

user_view_state = {}

async def view_profiles_command(message: types.Message):
    user_id = message.from_user.id
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM filters WHERE user_id = ?", (user_id,))
    filter_data = cur.fetchone()
    
    if not filter_data:
        cur.execute("INSERT INTO filters (user_id) VALUES (?)", (user_id,))
        conn.commit()
        filter_data = (user_id, '[]', '[]', '[]', '[]')
    
    user_id_filter, genders_json, institutes_json, years_json, dormitories_json = filter_data
    
    genders = safe_json_loads(genders_json)
    institutes = safe_json_loads(institutes_json)
    years = safe_json_loads(years_json)
    dormitories = safe_json_loads(dormitories_json)
    
    query = """SELECT * FROM users 
               WHERE user_id != ? AND is_active = 1
               AND user_id NOT IN (
                   SELECT to_user FROM likes WHERE from_user = ?
                   UNION
                   SELECT rejected_user_id FROM rejected_likes WHERE user_id = ?
               )"""
    params = [user_id, user_id, user_id]
    
    if genders:
        placeholders = ','.join('?' for _ in genders)
        query += f" AND gender IN ({placeholders})"
        params.extend(genders)
    
    if institutes:
        placeholders = ','.join('?' for _ in institutes)
        query += f" AND institute IN ({placeholders})"
        params.extend(institutes)
    
    if years:
        years_str = [str(year) for year in years]
        placeholders = ','.join('?' for _ in years_str)
        query += f" AND year IN ({placeholders})"
        params.extend(years_str)
    
    if dormitories:
        placeholders = ','.join('?' for _ in dormitories)
        query += f" AND dormitory IN ({placeholders})"
        params.extend(dormitories)
    
    query += " ORDER BY RANDOM()"
    
    cur.execute(query, params)
    profiles = cur.fetchall()
    conn.close()
    
    if not profiles:
        await message.answer("😔 По вашим фильтрам анкет не найдено. Попробуйте изменить фильтры /filters")
        return
    
    user_view_state[user_id] = {
        'profiles': profiles,
        'current_index': 0
    }
    
    await show_next_profile(message)

async def show_next_profile(message: types.Message):
    user_id = message.from_user.id
    if user_id not in user_view_state:
        await message.answer("Начните просмотр с помощью /view")
        return
    
    state = user_view_state[user_id]
    profiles = state['profiles']
    current_index = state['current_index']
    
    if current_index >= len(profiles):
        await message.answer("🎉 Вы просмотрели все анкеты! Попробуйте изменить фильтры /filters")
        del user_view_state[user_id]
        return
    
    profile = profiles[current_index]
    profile_user_id, name, gender, institute, year, dormitory, about, photos_json, is_active, created_at, last_seen = profile
    
    year_map = {1: "1 курс", 2: "2 курс", 3: "3 курс", 4: "4 курс", 5: "5 курс", 6: "1 курс магистратуры", 7: "2 курс магистратуры"}
    year_text = year_map.get(year, str(year))
    
    caption = f"<b>{gender}, {name}, {institute}</b>\n\n"
    caption += f"📚 {year_text}\n"
    caption += f"🏠 {dormitory}\n"
    caption += f"💬 {about}"
    
    photos = safe_json_loads(photos_json)
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("❤️ Лайк", callback_data=f"like_{profile_user_id}"),
        types.InlineKeyboardButton("👎 Пропустить", callback_data="skip")
    )
    keyboard.add(
        types.InlineKeyboardButton("🚫 Пожаловаться", callback_data=f"report_{profile_user_id}")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    if photos:
        await message.answer_photo(photos[0], caption=caption, reply_markup=keyboard, parse_mode="HTML")
    else:
        await message.answer(caption, reply_markup=keyboard, parse_mode="HTML")

@dp.callback_query_handler(lambda c: c.data.startswith('like_'), state='*')
async def process_like(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    user_id = callback_query.from_user.id
    liked_user_id = int(callback_query.data.split('_')[1])
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM likes WHERE from_user = ? AND to_user = ?", (user_id, liked_user_id))
    if cur.fetchone():
        await callback_query.answer("Вы уже лайкнули эту анкету!")
        conn.close()
        return
    
    cur.execute("INSERT INTO likes (from_user, to_user) VALUES (?, ?)", (user_id, liked_user_id))
    
    cur.execute("SELECT * FROM likes WHERE from_user = ? AND to_user = ?", (liked_user_id, user_id))
    if cur.fetchone():
        cur.execute("INSERT OR IGNORE INTO matches (user1, user2) VALUES (?, ?)", 
                   (min(user_id, liked_user_id), max(user_id, liked_user_id)))
        
        cur.execute("SELECT name FROM users WHERE user_id = ?", (user_id,))
        user_name_result = cur.fetchone()
        user_name = user_name_result[0] if user_name_result else "Пользователь"
        
        cur.execute("SELECT name FROM users WHERE user_id = ?", (liked_user_id,))
        liked_user_name_result = cur.fetchone()
        liked_user_name = liked_user_name_result[0] if liked_user_name_result else "Пользователь"
        
        update_chat_activity(user_id, liked_user_id)
        update_chat_activity(liked_user_id, user_id)
        
        conn.commit()
        conn.close()
        
        keyboard_user = types.InlineKeyboardMarkup()
        keyboard_user.add(types.InlineKeyboardButton("💬 Открыть чат", callback_data=f"open_chat_{liked_user_id}"))
        
        keyboard_liked = types.InlineKeyboardMarkup()
        keyboard_liked.add(types.InlineKeyboardButton("💬 Открыть чат", callback_data=f"open_chat_{user_id}"))
        
        await bot.send_message(
            user_id, 
            f"🎉 <b>Взаимный лайк с {liked_user_name}!</b>\n\n"
            f"Теперь вы можете общаться в чате!",
            parse_mode="HTML",
            reply_markup=keyboard_user
        )
        
        await bot.send_message(
            liked_user_id,
            f"🎉 <b>{user_name} ответил(а) вам взаимностью!</b>\n\n"
            f"Теперь вы можете общаться в чате!",
            parse_mode="HTML",
            reply_markup=keyboard_liked
        )
        
        await callback_query.answer("Взаимный лайк! 💕")
    else:
        conn.commit()
        conn.close()
        
        try:
            conn2 = get_db_connection()
            cur2 = conn2.cursor()
            cur2.execute("SELECT name FROM users WHERE user_id = ?", (user_id,))
            user_name_result = cur2.fetchone()
            user_name = user_name_result[0] if user_name_result else "Кто-то"
            conn2.close()
            
            await bot.send_message(
                liked_user_id,
                f"💌 <b>У тебя новый лайк!</b>\n\n"
                f"Твоя анкета понравилась {user_name}\n"
                f"Посмотри входящие лайки: /likes",
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error(f"Error sending like notification: {e}")
        
        await callback_query.answer("Лайк отправлен! ❤️")
    
    if user_id in user_view_state:
        user_view_state[user_id]['current_index'] += 1
        await show_next_profile(callback_query.message)

@dp.callback_query_handler(lambda c: c.data == 'skip', state='*')
async def process_skip(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    user_id = callback_query.from_user.id
    if user_id in user_view_state:
        user_view_state[user_id]['current_index'] += 1
        await callback_query.answer("Пропущено")
        await show_next_profile(callback_query.message)

# ==================== ЧАТЫ ====================
@dp.message_handler(commands=['chats'], state='*')
async def chats_cmd(message: types.Message, state: FSMContext):
    await state.finish()
    if not check_user_profile(message.from_user.id):
        await message.answer("❌ Сначала создайте анкету с помощью /start")
        return
    await show_chats(message)

async def show_chats(message: types.Message):
    user_id = message.from_user.id
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("""
        SELECT DISTINCT 
            CASE 
                WHEN m.user1 = ? THEN m.user2 
                ELSE m.user1 
            END as match_user_id,
            u.name, 
            u.institute, 
            u.year
        FROM matches m 
        JOIN users u ON u.user_id = CASE 
            WHEN m.user1 = ? THEN m.user2 
            ELSE m.user1 
        END
        WHERE (m.user1 = ? OR m.user2 = ?) 
            AND u.is_active = 1
        ORDER BY m.created_at DESC
    """, (user_id, user_id, user_id, user_id))
    
    matches = cur.fetchall()
    
    if not matches:
        await message.answer(
            "💬 <b>Мои чаты</b>\n\n"
            "У вас пока нет активных чатов.\n\n"
            "Найдите взаимные симпатии с помощью /view и начните общение! 💫",
            parse_mode="HTML"
        )
        return
    
    response = "💬 <b>Мои чаты</b>\n\n"
    
    keyboard = types.InlineKeyboardMarkup()
    
    for match in matches:
        match_user_id, name, institute, year = match
        year_map = {1: "1 курс", 2: "2 курс", 3: "3 курс", 4: "4 курс", 5: "5 курс", 6: "1 курс магистратуры", 7: "2 курс магистратуры"}
        year_text = year_map.get(year, str(year))
        
        cur.execute("SELECT COUNT(*) FROM messages WHERE from_user = ? AND to_user = ? AND is_read = 0", 
                   (match_user_id, user_id))
        unread_count = cur.fetchone()[0]
        
        unread_text = f" ({unread_count}📨)" if unread_count > 0 else ""
        
        response += f"👤 <b>{name}</b>{unread_text}\n"
        response += f"🎓 {institute}, {year_text}\n\n"
        
        button_text = f"💬 {name}{' 🔔' if unread_count > 0 else ''}"
        keyboard.add(types.InlineKeyboardButton(
            button_text, 
            callback_data=f"open_chat_{match_user_id}"
        ))
    
    conn.close()
    
    keyboard.add(types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main"))
    
    await message.answer(response, parse_mode="HTML", reply_markup=keyboard)

@dp.callback_query_handler(lambda c: c.data.startswith('open_chat_'), state='*')
async def open_chat(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    user_id = callback_query.from_user.id
    target_user_id = int(callback_query.data.split('_')[2])
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM matches WHERE (user1 = ? AND user2 = ?) OR (user1 = ? AND user2 = ?)", 
               (min(user_id, target_user_id), max(user_id, target_user_id), 
                max(user_id, target_user_id), min(user_id, target_user_id)))
    
    if not cur.fetchone():
        await callback_query.answer("❌ У вас нет мэтча с этим пользователем")
        conn.close()
        return
    
    cur.execute("UPDATE messages SET is_read = 1 WHERE from_user = ? AND to_user = ?", 
                (target_user_id, user_id))
    conn.commit()
    
    cur.execute("SELECT name, institute, year FROM users WHERE user_id = ?", (target_user_id,))
    target_user_info = cur.fetchone()
    
    if not target_user_info:
        await callback_query.answer("Пользователь не найден")
        conn.close()
        return
    
    target_name, target_institute, target_year = target_user_info
    year_map = {1: "1 курс", 2: "2 курс", 3: "3 курс", 4: "4 курс", 5: "5 курс", 6: "1 курс магистратуры", 7: "2 курс магистратуры"}
    year_text = year_map.get(target_year, str(target_year))
    
    cur.execute('''
        SELECT from_user, message_text, message_type, file_id, created_at 
        FROM messages 
        WHERE (from_user = ? AND to_user = ?) OR (from_user = ? AND to_user = ?)
        ORDER BY created_at DESC 
        LIMIT 10
    ''', (user_id, target_user_id, target_user_id, user_id))
    
    messages = cur.fetchall()
    conn.close()
    
    history_text = f"💬 <b>Чат с {target_name}</b>\n🎓 {target_institute}, {year_text}\n\n"
    
    if not messages:
        history_text += "📝 <i>Начните общение - отправьте первое сообщение!</i>"
    else:
        history_text += "<b>История сообщений:</b>\n\n"
        for msg in reversed(messages):
            from_user, message_text, message_type, file_id, created_at = msg
            time_str = str(created_at)
            time = time_str.split(' ')[1][:5] if ' ' in time_str else time_str[:5]
            
            if from_user == user_id:
                history_text += f"<b>Вы</b> ({time}): "
            else:
                history_text += f"<b>{target_name}</b> ({time}): "
            
            if message_type == 'text':
                history_text += f"{message_text}\n"
            elif message_type == 'photo':
                history_text += "📷 [Фото]\n"
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(types.InlineKeyboardButton("📝 Отправить сообщение", callback_data=f"start_chat_{target_user_id}"))
    keyboard.add(types.InlineKeyboardButton("👤 Посмотреть анкету", callback_data=f"view_profile_{target_user_id}"))
    keyboard.add(types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main"))
    
    await callback_query.message.edit_text(history_text, parse_mode="HTML", reply_markup=keyboard)
    await callback_query.answer()

@dp.callback_query_handler(lambda c: c.data.startswith('start_chat_'), state='*')
async def start_chat(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    target_user_id = int(callback_query.data.split('_')[2])
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM matches WHERE (user1 = ? AND user2 = ?) OR (user1 = ? AND user2 = ?)", 
               (min(callback_query.from_user.id, target_user_id), max(callback_query.from_user.id, target_user_id), 
                max(callback_query.from_user.id, target_user_id), min(callback_query.from_user.id, target_user_id)))
    
    if not cur.fetchone():
        await callback_query.answer("❌ У вас нет мэтча с этим пользователем")
        conn.close()
        return
    
    cur.execute("SELECT name FROM users WHERE user_id = ?", (target_user_id,))
    target_name_result = cur.fetchone()
    target_name = target_name_result[0] if target_name_result else "Пользователь"
    conn.close()
    
    await ChatForm.chat_active.set()
    await state.update_data(chat_target=target_user_id)
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(types.InlineKeyboardButton("🚫 Закрыть активный чат", callback_data=f"close_active_chat_{target_user_id}"))
    keyboard.add(types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main"))
    
    await callback_query.message.edit_text(
        f"💬 <b>Активный чат с {target_name}</b>\n\n"
        "✅ Теперь все ваши сообщения (текст или фото) будут отправляться этому пользователю.\n\n"
        "<i>Для выхода из активного чата нажмите кнопку ниже или используйте команду /cancel</i>",
        parse_mode="HTML",
        reply_markup=keyboard
    )
    await callback_query.answer("Активный чат установлен! Пишите сообщения...")

@dp.message_handler(state=ChatForm.chat_active, content_types=['text', 'photo'])
async def process_active_chat(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    data = await state.get_data()
    target_user_id = data.get('chat_target')
    
    if not target_user_id:
        await message.answer("❌ Ошибка: не выбран собеседник. Выйдите из активного чата и откройте его заново.")
        await state.finish()
        return
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM matches WHERE (user1 = ? AND user2 = ?) OR (user1 = ? AND user2 = ?)", 
               (min(user_id, target_user_id), max(user_id, target_user_id), 
                max(user_id, target_user_id), min(user_id, target_user_id)))
    
    if not cur.fetchone():
        await message.answer("❌ Невозможно отправить сообщение - у вас больше нет мэтча с этим пользователем")
        await state.finish()
        conn.close()
        return
    
    cur.execute("SELECT name FROM users WHERE user_id = ?", (user_id,))
    user_name_result = cur.fetchone()
    user_name = user_name_result[0] if user_name_result else "Пользователь"
    
    if message.text:
        message_text = message.text
        message_type = 'text'
        file_id = None
        
        try:
            cur.execute("INSERT INTO messages (from_user, to_user, message_text, message_type) VALUES (?, ?, ?, ?)",
                       (user_id, target_user_id, message_text, message_type))
            
            keyboard = types.InlineKeyboardMarkup()
            keyboard.add(types.InlineKeyboardButton("💬 Ответить", callback_data=f"start_chat_{user_id}"))
            
            await bot.send_message(
                target_user_id,
                f"💌 <b>Новое сообщение от {user_name}:</b>\n\n{message_text}",
                parse_mode="HTML",
                reply_markup=keyboard
            )
            
            await message.answer(f"✅ Сообщение отправлено!")
            
        except Exception as e:
            logger.error(f"Error sending message: {e}")
            await message.answer("❌ Не удалось отправить сообщение.")
        
    elif message.photo:
        message_text = message.caption if message.caption else ""
        message_type = 'photo'
        file_id = message.photo[-1].file_id
        
        try:
            cur.execute("INSERT INTO messages (from_user, to_user, message_text, message_type, file_id) VALUES (?, ?, ?, ?, ?)",
                       (user_id, target_user_id, message_text, message_type, file_id))
            
            caption = f"💌 <b>Новое фото от {user_name}</b>"
            if message_text:
                caption += f":\n\n{message_text}"
            
            keyboard = types.InlineKeyboardMarkup()
            keyboard.add(types.InlineKeyboardButton("💬 Ответить", callback_data=f"start_chat_{user_id}"))
            
            await bot.send_photo(
                target_user_id,
                file_id,
                caption=caption,
                parse_mode="HTML",
                reply_markup=keyboard
            )
            
            await message.answer(f"✅ Фото отправлено!")
            
        except Exception as e:
            logger.error(f"Error sending photo: {e}")
            await message.answer("❌ Не удалось отправить фото.")
    
    update_chat_activity(user_id, target_user_id)
    update_chat_activity(target_user_id, user_id)
    
    conn.commit()
    conn.close()

@dp.callback_query_handler(lambda c: c.data.startswith('close_active_chat_'), state='*')
async def close_active_chat(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer("Активный чат закрыт")
    await back_to_main_callback(callback_query, state)

@dp.callback_query_handler(lambda c: c.data.startswith('view_profile_'), state='*')
async def view_profile_from_chat(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    target_user_id = int(callback_query.data.split('_')[2])
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM users WHERE user_id = ?", (target_user_id,))
    profile = cur.fetchone()
    conn.close()
    
    if not profile:
        await callback_query.answer("Анкета не найдена")
        return
    
    user_id, name, gender, institute, year, dormitory, about, photos_json, is_active, created_at, last_seen = profile
    
    year_map = {1: "1 курс", 2: "2 курс", 3: "3 курс", 4: "4 курс", 5: "5 курс", 6: "1 курс магистратуры", 7: "2 курс магистратуры"}
    year_text = year_map.get(year, str(year))
    
    caption = f"<b>{gender}, {name}, {institute}</b>\n\n"
    caption += f"📚 {year_text}\n"
    caption += f"🏠 {dormitory}\n"
    caption += f"💬 {about}"
    
    photos = safe_json_loads(photos_json)
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(types.InlineKeyboardButton("💬 Открыть чат", callback_data=f"open_chat_{target_user_id}"))
    keyboard.add(types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main"))
    
    if photos:
        await callback_query.message.answer_photo(photos[0], caption=caption, reply_markup=keyboard, parse_mode="HTML")
    else:
        await callback_query.message.answer(caption, reply_markup=keyboard, parse_mode="HTML")
    
    await callback_query.answer()

# ==================== СИСТЕМА ЖАЛОБ ====================
@dp.callback_query_handler(lambda c: c.data.startswith('report_'), state='*')
async def start_report(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    reported_user_id = int(callback_query.data.split('_')[1])
    
    if callback_query.from_user.id == reported_user_id:
        await callback_query.answer("Нельзя пожаловаться на свою анкету!")
        return
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM reports WHERE reporter_id = ? AND reported_user_id = ?", 
                (callback_query.from_user.id, reported_user_id))
    existing_report = cur.fetchone()
    conn.close()
    
    if existing_report:
        await callback_query.answer("Вы уже жаловались на эту анкету!")
        return
    
    await ReportForm.reason.set()
    await state.update_data(reported_user_id=reported_user_id)
    
    await callback_query.message.answer(
        "📝 <b>Пожаловаться на анкету</b>\n\n"
        "Опишите причину жалобы:\n"
        "• Недостоверная информация\n"
        "• Реклама/спам\n"
        "• Подозрительное поведение\n"
        "• Другое нарушение правил\n\n"
        "<i>Опишите проблему подробно:</i>",
        parse_mode="HTML"
    )
    await callback_query.answer()

@dp.message_handler(state=ReportForm.reason)
async def process_report_reason(message: types.Message, state: FSMContext):
    reason = message.text
    
    if len(reason) < 5:
        await message.answer("Пожалуйста, опишите причину жалобы более подробно (минимум 5 символов):")
        return
    
    data = await state.get_data()
    reported_user_id = data['reported_user_id']
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        cur.execute("INSERT INTO reports (reporter_id, reported_user_id, reason) VALUES (?, ?, ?)",
                    (message.from_user.id, reported_user_id, reason))
        
        cur.execute("SELECT COUNT(DISTINCT reporter_id) FROM reports WHERE reported_user_id = ?", (reported_user_id,))
        report_count = cur.fetchone()[0]
        
        if report_count >= REPORT_THRESHOLD:
            cur.execute("UPDATE users SET is_active = 0 WHERE user_id = ?", (reported_user_id,))
            
            cur.execute("SELECT name FROM users WHERE user_id = ?", (reported_user_id,))
            result = cur.fetchone()
            user_name = result[0] if result else "Пользователь"
            
            try:
                await bot.send_message(
                    reported_user_id,
                    "⚠️ <b>Ваша анкета была удалена</b>\n\n"
                    f"Ваша анкета '{user_name}' была удалена из-за многочисленных жалоб от других пользователей.\n\n"
                    "Если вы считаете, что это ошибка, вы можете:\n"
                    "1. Создать новую анкету с достоверной информацией\n"
                    "2. Соблюдать правила сообщества\n\n"
                    "<i>При повторных нарушениях возможна блокировка.</i>",
                    parse_mode="HTML"
                )
            except Exception as e:
                logger.error(f"Error notifying user about deletion: {e}")
        
        conn.commit()
    except Exception as e:
        logger.error(f"Error processing report: {e}")
    finally:
        conn.close()
    
    await state.finish()
    await message.answer(
        "✅ <b>Жалоба отправлена</b>\n\n"
        "Спасибо за вашу бдительность! Мы рассмотрим вашу жалобу в ближайшее время.\n\n"
        "Продолжайте просмотр анкет с помощью /view",
        parse_mode="HTML"
    )

# ==================== РЕДАКТИРОВАНИЕ АНКЕТЫ ====================
async def edit_profile_menu(message: types.Message):
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("👤 Имя", callback_data="edit_name"),
        types.InlineKeyboardButton("🚻 Пол", callback_data="edit_gender")
    )
    keyboard.add(
        types.InlineKeyboardButton("🎓 Институт", callback_data="edit_institute"),
        types.InlineKeyboardButton("📚 Курс", callback_data="edit_year")
    )
    keyboard.add(
        types.InlineKeyboardButton("🏠 Общежитие", callback_data="edit_dormitory"),
        types.InlineKeyboardButton("💬 О себе", callback_data="edit_about")
    )
    keyboard.add(
        types.InlineKeyboardButton("📷 Фотографии", callback_data="edit_photos")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await message.answer(
        "✏️ <b>Редактирование анкеты</b>\n\n"
        "Выберите поле для редактирования:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data == 'edit_name', state='*')
async def edit_name_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await EditForm.name.set()
    await callback_query.message.answer("Введите новое имя:")

@dp.callback_query_handler(lambda c: c.data == 'edit_gender', state='*')
async def edit_gender_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await EditForm.gender.set()
    await callback_query.message.answer("Выберите пол:", reply_markup=types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton("М"), types.KeyboardButton("Ж")]
        ], resize_keyboard=True, one_time_keyboard=True
    ))

@dp.callback_query_handler(lambda c: c.data == 'edit_institute', state='*')
async def edit_institute_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await EditForm.institute.set()
    await callback_query.message.answer("Выберите институт:", reply_markup=types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton("ЭкоТех"), types.KeyboardButton("ИНМиН")],
            [types.KeyboardButton("ГИ"), types.KeyboardButton("ЭУПП")],
            [types.KeyboardButton("ИТКН"), types.KeyboardButton("ИБО")],
            [types.KeyboardButton("ИНОБР"), types.KeyboardButton("ИИБС")]
        ], resize_keyboard=True, one_time_keyboard=True
    ))

@dp.callback_query_handler(lambda c: c.data == 'edit_year', state='*')
async def edit_year_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await EditForm.year.set()
    await callback_query.message.answer("Выберите курс:", reply_markup=types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton("1"), types.KeyboardButton("2"), types.KeyboardButton("3")],
            [types.KeyboardButton("4"), types.KeyboardButton("5"), types.KeyboardButton("1 (магистратура)")],
            [types.KeyboardButton("2 (магистратура)")]
        ], resize_keyboard=True, one_time_keyboard=True
    ))

@dp.callback_query_handler(lambda c: c.data == 'edit_dormitory', state='*')
async def edit_dormitory_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await EditForm.dormitory.set()
    await callback_query.message.answer("Живете ли вы в общежитии?", reply_markup=types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton("Да"), types.KeyboardButton("Нет")]
        ], resize_keyboard=True, one_time_keyboard=True
    ))

@dp.callback_query_handler(lambda c: c.data == 'edit_about', state='*')
async def edit_about_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await EditForm.about.set()
    await callback_query.message.answer("Расскажите о себе (увлечения, интересы, что ищете):", reply_markup=types.ReplyKeyboardRemove())

@dp.callback_query_handler(lambda c: c.data == 'edit_photos', state='*')
async def edit_photos_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    await EditForm.photos.set()
    await callback_query.message.answer("Отправьте до 3 новых фотографий. Отправьте первую фото (или /skip чтобы пропустить):")

@dp.message_handler(state=EditForm.name)
async def process_edit_name(message: types.Message, state: FSMContext):
    if len(message.text) < 2:
        await message.answer("Имя должно содержать хотя бы 2 символа. Введите ваше имя:")
        return
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET name = ? WHERE user_id = ?", (message.text.strip(), message.from_user.id))
    conn.commit()
    conn.close()
    
    await state.finish()
    await message.answer("✅ Имя обновлено!")
    await show_profile(message, message.from_user.id, is_own=True)

@dp.message_handler(state=EditForm.gender)
async def process_edit_gender(message: types.Message, state: FSMContext):
    if message.text not in ["М", "Ж"]:
        await message.answer("Пожалуйста, выберите пол используя кнопки:")
        return
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET gender = ? WHERE user_id = ?", (message.text, message.from_user.id))
    conn.commit()
    conn.close()
    
    await state.finish()
    await message.answer("✅ Пол обновлен!")
    await show_profile(message, message.from_user.id, is_own=True)

@dp.message_handler(state=EditForm.institute)
async def process_edit_institute(message: types.Message, state: FSMContext):
    institutes = ["ЭкоТех", "ИНМиН", "ГИ", "ЭУПП", "ИТКН", "ИБО", "ИНОБР", "ИИБС"]
    if message.text not in institutes:
        await message.answer("Пожалуйста, выберите институт из списка:")
        return
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET institute = ? WHERE user_id = ?", (message.text, message.from_user.id))
    conn.commit()
    conn.close()
    
    await state.finish()
    await message.answer("✅ Институт обновлен!")
    await show_profile(message, message.from_user.id, is_own=True)

@dp.message_handler(state=EditForm.year)
async def process_edit_year(message: types.Message, state: FSMContext):
    valid_years = ["1", "2", "3", "4", "5", "1 (магистратура)", "2 (магистратура)"]
    if message.text not in valid_years:
        await message.answer("Пожалуйста, выберите курс из списка:")
        return
    
    year_map = {
        "1": 1, "2": 2, "3": 3, "4": 4, "5": 5,
        "1 (магистратура)": 6, "2 (магистратура)": 7
    }
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET year = ? WHERE user_id = ?", (year_map[message.text], message.from_user.id))
    conn.commit()
    conn.close()
    
    await state.finish()
    await message.answer("✅ Курс обновлен!")
    await show_profile(message, message.from_user.id, is_own=True)

@dp.message_handler(state=EditForm.dormitory)
async def process_edit_dormitory(message: types.Message, state: FSMContext):
    if message.text == "Нет":
        dormitory = "Не живу в общежитии"
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("UPDATE users SET dormitory = ? WHERE user_id = ?", (dormitory, message.from_user.id))
        conn.commit()
        conn.close()
        
        await state.finish()
        await message.answer("✅ Информация об общежитии обновлена!")
        await show_profile(message, message.from_user.id, is_own=True)
    elif message.text == "Да":
        await EditForm.dormitory_choice.set()
        await message.answer("Выберите ваше общежитие:", reply_markup=types.ReplyKeyboardMarkup(
            keyboard=[
                [types.KeyboardButton("М-1"), types.KeyboardButton("М-2"), types.KeyboardButton("М-3")],
                [types.KeyboardButton("М-4"), types.KeyboardButton("Г-1"), types.KeyboardButton("Г-2")],
                [types.KeyboardButton("ДСГ-5"), types.KeyboardButton("ДСГ-6"), types.KeyboardButton("Дом-коммуна")]
            ], resize_keyboard=True, one_time_keyboard=True
        ))
    else:
        await message.answer("Пожалуйста, выберите вариант используя кнопки:")

@dp.message_handler(state=EditForm.dormitory_choice)
async def process_edit_dormitory_choice(message: types.Message, state: FSMContext):
    dormitories = ["М-1", "М-2", "М-3", "М-4", "Г-1", "Г-2", "ДСГ-5", "ДСГ-6", "Дом-коммуна"]
    if message.text not in dormitories:
        await message.answer("Пожалуйста, выберите общежитие из списка:")
        return
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET dormitory = ? WHERE user_id = ?", (message.text, message.from_user.id))
    conn.commit()
    conn.close()
    
    await state.finish()
    await message.answer("✅ Информация об общежитии обновлена!")
    await show_profile(message, message.from_user.id, is_own=True)

@dp.message_handler(state=EditForm.about)
async def process_edit_about(message: types.Message, state: FSMContext):
    if len(message.text) < 10:
        await message.answer("Расскажите о себе подробнее (минимум 10 символов):")
        return
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET about = ? WHERE user_id = ?", (message.text.strip(), message.from_user.id))
    conn.commit()
    conn.close()
    
    await state.finish()
    await message.answer("✅ Информация о себе обновлена!")
    await show_profile(message, message.from_user.id, is_own=True)

@dp.message_handler(content_types=['photo'], state=EditForm.photos)
async def process_edit_photos(message: types.Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get('photos', [])
    
    if len(photos) < 3:
        photos.append(message.photo[-1].file_id)
        await state.update_data(photos=photos)
        
        if len(photos) < 3:
            await message.answer(f"Фото {len(photos)}/3 добавлено. Можете отправить еще фото или нажмите /skip чтобы продолжить.")
        else:
            await finish_edit_photos(message, state)
    else:
        await message.answer("Вы уже добавили максимальное количество фото (3). Завершаем обновление...")
        await finish_edit_photos(message, state)

@dp.message_handler(commands=['skip'], state=EditForm.photos)
async def skip_edit_photos(message: types.Message, state: FSMContext):
    await finish_edit_photos(message, state)

async def finish_edit_photos(message: types.Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get('photos', [])
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if photos:
        cur.execute("UPDATE users SET photos = ? WHERE user_id = ?", (safe_json_dumps(photos), message.from_user.id))
        conn.commit()
        conn.close()
        await message.answer("✅ Фотографии обновлены!")
    else:
        conn.close()
        await message.answer("✅ Режим редактирования фотографий завершен (фото не изменены).")
    
    await state.finish()
    await show_profile(message, message.from_user.id, is_own=True)

# ==================== ФИЛЬТРЫ ====================
@dp.callback_query_handler(lambda c: c.data == 'filter_gender', state='*')
async def filter_gender_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("👨 Только мужчины", callback_data="filter_gender_m"),
        types.InlineKeyboardButton("👩 Только женщины", callback_data="filter_gender_f")
    )
    keyboard.add(
        types.InlineKeyboardButton("👥 Все полы", callback_data="filter_gender_all"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.answer(
        "🚻 <b>Фильтр по полу</b>\n\n"
        "Выберите, анкеты какого пола показывать:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data == 'filter_institute', state='*')
async def filter_institute_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("🎓 ЭкоТех", callback_data="filter_institute_ЭкоТех"),
        types.InlineKeyboardButton("🎓 ИНМиН", callback_data="filter_institute_ИНМиН")
    )
    keyboard.add(
        types.InlineKeyboardButton("🎓 ГИ", callback_data="filter_institute_ГИ"),
        types.InlineKeyboardButton("🎓 ЭУПП", callback_data="filter_institute_ЭУПП")
    )
    keyboard.add(
        types.InlineKeyboardButton("🎓 ИТКН", callback_data="filter_institute_ИТКН"),
        types.InlineKeyboardButton("🎓 ИБО", callback_data="filter_institute_ИБО")
    )
    keyboard.add(
        types.InlineKeyboardButton("🎓 ИНОБР", callback_data="filter_institute_ИНОБР"),
        types.InlineKeyboardButton("🎓 ИИБС", callback_data="filter_institute_ИИБС")
    )
    keyboard.add(
        types.InlineKeyboardButton("✅ Все институты", callback_data="filter_institute_all"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.answer(
        "🎓 <b>Фильтр по институтам</b>\n\n"
        "Выберите институты для показа:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data == 'filter_year', state='*')
async def filter_year_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("1️⃣ 1 курс", callback_data="filter_year_1"),
        types.InlineKeyboardButton("2️⃣ 2 курс", callback_data="filter_year_2"),
        types.InlineKeyboardButton("3️⃣ 3 курс", callback_data="filter_year_3")
    )
    keyboard.add(
        types.InlineKeyboardButton("4️⃣ 4 курс", callback_data="filter_year_4"),
        types.InlineKeyboardButton("5️⃣ 5 курс", callback_data="filter_year_5")
    )
    keyboard.add(
        types.InlineKeyboardButton("🎓 1 магистратура", callback_data="filter_year_6"),
        types.InlineKeyboardButton("🎓 2 магистратура", callback_data="filter_year_7")
    )
    keyboard.add(
        types.InlineKeyboardButton("✅ Все курсы", callback_data="filter_year_all"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.answer(
        "📚 <b>Фильтр по курсам</b>\n\n"
        "Выберите курсы для показа:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data == 'filter_dormitory', state='*')
async def filter_dormitory_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    await callback_query.answer()
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("🏠 М-1", callback_data="filter_dormitory_М-1"),
        types.InlineKeyboardButton("🏠 М-2", callback_data="filter_dormitory_М-2"),
        types.InlineKeyboardButton("🏠 М-3", callback_data="filter_dormitory_М-3")
    )
    keyboard.add(
        types.InlineKeyboardButton("🏠 М-4", callback_data="filter_dormitory_М-4"),
        types.InlineKeyboardButton("🏠 Г-1", callback_data="filter_dormitory_Г-1"),
        types.InlineKeyboardButton("🏠 Г-2", callback_data="filter_dormitory_Г-2")
    )
    keyboard.add(
        types.InlineKeyboardButton("🏠 ДСГ-5", callback_data="filter_dormitory_ДСГ-5"),
        types.InlineKeyboardButton("🏠 ДСГ-6", callback_data="filter_dormitory_ДСГ-6"),
        types.InlineKeyboardButton("🏠 Дом-коммуна", callback_data="filter_dormitory_Дом-коммуна")
    )
    keyboard.add(
        types.InlineKeyboardButton("🏠 Не в общежитии", callback_data="filter_dormitory_Не живу в общежитии"),
        types.InlineKeyboardButton("✅ Все варианты", callback_data="filter_dormitory_all")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.answer(
        "🏠 <b>Фильтр по общежитиям</b>\n\n"
        "Выберите общежития для показа:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data.startswith('filter_gender_'), state='*')
async def process_filter_gender(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    gender_filter = callback_query.data.split('_')[2]
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if gender_filter == 'all':
        genders = []
    elif gender_filter == 'm':
        genders = ['М']
    elif gender_filter == 'f':
        genders = ['Ж']
    else:
        genders = []
    
    cur.execute("UPDATE filters SET genders = ? WHERE user_id = ?", (safe_json_dumps(genders), callback_query.from_user.id))
    conn.commit()
    conn.close()
    
    await callback_query.answer("Фильтр по полу обновлен!")
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("🎓 Настроить институты", callback_data="filter_institute"),
        types.InlineKeyboardButton("🚻 Настроить пол", callback_data="filter_gender")
    )
    keyboard.add(
        types.InlineKeyboardButton("📚 Настроить курсы", callback_data="filter_year"),
        types.InlineKeyboardButton("🏠 Настроить общежития", callback_data="filter_dormitory")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔄 Сбросить фильтры", callback_data="reset_filters"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.answer(
        "⚙️ <b>Фильтры поиска</b>\n\n"
        "Настройте параметры для поиска анкет:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data.startswith('filter_institute_'), state='*')
async def process_filter_institute(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    institute_filter = callback_query.data.split('_')[2]
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT institutes FROM filters WHERE user_id = ?", (callback_query.from_user.id,))
    result = cur.fetchone()
    
    if institute_filter == 'all':
        institutes = []
    else:
        current_institutes = safe_json_loads(result[0]) if result and result[0] else []
        
        if institute_filter in current_institutes:
            current_institutes.remove(institute_filter)
        else:
            current_institutes.append(institute_filter)
        
        institutes = current_institutes
    
    cur.execute("UPDATE filters SET institutes = ? WHERE user_id = ?", (safe_json_dumps(institutes), callback_query.from_user.id))
    conn.commit()
    conn.close()
    
    await callback_query.answer("Фильтр по институтам обновлен!")
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("🎓 Настроить институты", callback_data="filter_institute"),
        types.InlineKeyboardButton("🚻 Настроить пол", callback_data="filter_gender")
    )
    keyboard.add(
        types.InlineKeyboardButton("📚 Настроить курсы", callback_data="filter_year"),
        types.InlineKeyboardButton("🏠 Настроить общежития", callback_data="filter_dormitory")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔄 Сбросить фильтры", callback_data="reset_filters"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.answer(
        "⚙️ <b>Фильтры поиска</b>\n\n"
        "Настройте параметры для поиска анкет:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data.startswith('filter_year_'), state='*')
async def process_filter_year(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    year_filter = callback_query.data.split('_')[2]
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT years FROM filters WHERE user_id = ?", (callback_query.from_user.id,))
    result = cur.fetchone()
    
    if year_filter == 'all':
        years = []
    else:
        year_map = {
            '1': 1, '2': 2, '3': 3, '4': 4, '5': 5,
            '6': 6, '7': 7
        }
        
        current_years = safe_json_loads(result[0]) if result and result[0] else []
        
        year_value = year_map.get(year_filter)
        year_int = int(year_value) if year_value else 0
        
        if year_int in current_years:
            current_years.remove(year_int)
        else:
            current_years.append(year_int)
        
        years = current_years
    
    cur.execute("UPDATE filters SET years = ? WHERE user_id = ?", (safe_json_dumps(years), callback_query.from_user.id))
    conn.commit()
    conn.close()
    
    await callback_query.answer("Фильтр по курсам обновлен!")
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("🎓 Настроить институты", callback_data="filter_institute"),
        types.InlineKeyboardButton("🚻 Настроить пол", callback_data="filter_gender")
    )
    keyboard.add(
        types.InlineKeyboardButton("📚 Настроить курсы", callback_data="filter_year"),
        types.InlineKeyboardButton("🏠 Настроить общежития", callback_data="filter_dormitory")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔄 Сбросить фильтры", callback_data="reset_filters"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.answer(
        "⚙️ <b>Фильтры поиска</b>\n\n"
        "Настройте параметры для поиска анкет:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data.startswith('filter_dormitory_'), state='*')
async def process_filter_dormitory(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    dormitory_filter = callback_query.data.split('_')[2]
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT dormitories FROM filters WHERE user_id = ?", (callback_query.from_user.id,))
    result = cur.fetchone()
    
    if dormitory_filter == 'all':
        dormitories = []
    else:
        current_dormitories = safe_json_loads(result[0]) if result and result[0] else []
        
        if dormitory_filter in current_dormitories:
            current_dormitories.remove(dormitory_filter)
        else:
            current_dormitories.append(dormitory_filter)
        
        dormitories = current_dormitories
    
    cur.execute("UPDATE filters SET dormitories = ? WHERE user_id = ?", (safe_json_dumps(dormitories), callback_query.from_user.id))
    conn.commit()
    conn.close()
    
    await callback_query.answer("Фильтр по общежитиям обновлен!")
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("🎓 Настроить институты", callback_data="filter_institute"),
        types.InlineKeyboardButton("🚻 Настроить пол", callback_data="filter_gender")
    )
    keyboard.add(
        types.InlineKeyboardButton("📚 Настроить курсы", callback_data="filter_year"),
        types.InlineKeyboardButton("🏠 Настроить общежития", callback_data="filter_dormitory")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔄 Сбросить фильтры", callback_data="reset_filters"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.answer(
        "⚙️ <b>Фильтры поиска</b>\n\n"
        "Настройте параметры для поиска анкет:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data == 'reset_filters', state='*')
async def reset_filters_callback(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("UPDATE filters SET genders = '[]', institutes = '[]', years = '[]', dormitories = '[]' WHERE user_id = ?", 
                (callback_query.from_user.id,))
    conn.commit()
    conn.close()
    
    await callback_query.answer("Фильтры сброшены!")
    
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("🎓 Настроить институты", callback_data="filter_institute"),
        types.InlineKeyboardButton("🚻 Настроить пол", callback_data="filter_gender")
    )
    keyboard.add(
        types.InlineKeyboardButton("📚 Настроить курсы", callback_data="filter_year"),
        types.InlineKeyboardButton("🏠 Настроить общежития", callback_data="filter_dormitory")
    )
    keyboard.add(
        types.InlineKeyboardButton("🔄 Сбросить фильтры", callback_data="reset_filters"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.answer(
        "⚙️ <b>Фильтры поиска</b>\n\n"
        "Настройте параметры для поиска анкет:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

# ==================== УДАЛЕНИЕ АНКЕТЫ ====================
@dp.message_handler(commands=['delete_profile'], state='*')
async def delete_profile_cmd(message: types.Message, state: FSMContext):
    await state.finish()
    user_id = message.from_user.id
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        cur.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        conn.commit()
    except Exception as e:
        logger.error(f"Error deleting profile: {e}")
    finally:
        conn.close()
    
    await message.answer(
        "🗑️ <b>Ваша анкета и все данные удалены!</b>\n\n"
        "Теперь вы можете создать новую анкету с помощью /start",
        parse_mode="HTML"
    )

@dp.callback_query_handler(lambda c: c.data == 'delete_profile_confirm', state='*')
async def delete_profile_confirm(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    keyboard = types.InlineKeyboardMarkup()
    keyboard.add(
        types.InlineKeyboardButton("✅ Да, удалить", callback_data="delete_profile_final"),
        types.InlineKeyboardButton("🔙 Назад в главное меню", callback_data="back_to_main")
    )
    
    await callback_query.message.edit_text(
        "⚠️ <b>Подтверждение удаления анкеты</b>\n\n"
        "Вы уверены, что хотите удалить свою анкету?\n"
        "Это действие нельзя будет отменить!\n\n"
        "Все ваши данные, лайки, совпадения и чаты будут удалены.",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await callback_query.answer()

@dp.callback_query_handler(lambda c: c.data == 'delete_profile_final', state='*')
async def delete_profile_final(callback_query: types.CallbackQuery, state: FSMContext):
    if state:
        await state.finish()
    user_id = callback_query.from_user.id
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        cur.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        conn.commit()
    except Exception as e:
        logger.error(f"Error deleting profile: {e}")
    finally:
        conn.close()
    
    await callback_query.message.edit_text(
        "🗑️ <b>Анкета удалена</b>\n\n"
        "Ваша анкета и все связанные данные были удалены.\n\n"
        "Если захотите вернуться, просто начните заново с /start 🎓",
        parse_mode="HTML"
    )
    await callback_query.answer()

# ==================== ЗАПУСК БОТА ====================
if __name__ == '__main__':
    logger.info("Запуск бота...")
    
    try:
        init_db()
        logger.info("База данных успешно инициализирована")
    except Exception as e:
        logger.error(f"Ошибка инициализации БД: {e}")
    
    logger.info("Бот запущен и готов к работе!")
    logger.info(f"База данных находится в: {DB_PATH}")
    
    try:
        executor.start_polling(dp, skip_updates=True)
    except Exception as e:
        logger.error(f"Ошибка запуска бота: {e}")