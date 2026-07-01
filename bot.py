import asyncio
import logging
from aiogram import Bot, Dispatcher, types
from aiogram.filters import CommandStart
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardRemove
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime
import os
from dotenv import load_dotenv

load_dotenv()

# ==========================================
# ТОКЕН И НАСТРОЙКИ БЕРУТСЯ ИЗ ФАЙЛА .env
# ==========================================
TOKEN = os.getenv("BOT_TOKEN")
ADMIN_CHAT_ID = int(os.getenv("ADMIN_ID"))
SPREADSHEET_ID = os.getenv("SPREADSHEET_ID")

# Подключаемся к Google Sheets
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
creds = Credentials.from_service_account_file("credentials.json", scopes=SCOPES)
gc = gspread.authorize(creds)
sheet = gc.open_by_key(SPREADSHEET_ID).sheet1

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())


# Состояние: бот ждёт от пользователя номер телефона
class RequestForm(StatesGroup):
    waiting_for_phone = State()


# ==========================================
# СТАРТ - приветствие + главное меню
# ==========================================
@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📋 Наши услуги")],
            [KeyboardButton(text="📞 Оставить заявку")]
        ],
        resize_keyboard=True
    )
    await message.answer(
        f"Привет, {message.from_user.first_name}! Выбери, что тебя интересует:",
        reply_markup=keyboard
    )


# ==========================================
# МЕНЮ УСЛУГ (inline-кнопки)
# ==========================================
@dp.message(lambda message: message.text == "📋 Наши услуги")
async def show_services(message: types.Message):
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💬 Консультация", callback_data="service_consult")],
            [InlineKeyboardButton(text="🎉 Организация мероприятий", callback_data="service_events")],
            [InlineKeyboardButton(text="💻 IT-обучение", callback_data="service_education")]
        ]
    )
    await message.answer("Вот наши услуги, выбери интересующую:", reply_markup=keyboard)


@dp.callback_query(lambda c: c.data == "service_consult")
async def process_consult(callback: types.CallbackQuery):
    await callback.message.answer(
        "Консультация: мы поможем разобраться с вашим вопросом. "
        "Стоимость от 5000 тг, длительность 30 минут."
    )
    await callback.answer()


@dp.callback_query(lambda c: c.data == "service_events")
async def process_events(callback: types.CallbackQuery):
    await callback.message.answer(
        "Организация мероприятий: буткэмпы, конференции, тренинги под ключ."
    )
    await callback.answer()


@dp.callback_query(lambda c: c.data == "service_education")
async def process_education(callback: types.CallbackQuery):
    await callback.message.answer(
        "IT-обучение: курсы, буткэмпы, менторство по актуальным IT-направлениям."
    )
    await callback.answer()


# ==========================================
# ПРИЁМ ЗАЯВКИ (FSM - запоминаем, что ждём номер)
# ==========================================
@dp.message(lambda message: message.text == "📞 Оставить заявку")
async def leave_request(message: types.Message, state: FSMContext):
    # Кнопка "Поделиться контактом" - Telegram сам подставит номер из профиля
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Поделиться номером", request_contact=True)]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )
    await message.answer(
        "Нажми на кнопку ниже, чтобы поделиться номером телефона:",
        reply_markup=keyboard
    )
    await state.set_state(RequestForm.waiting_for_phone)


@dp.message(RequestForm.waiting_for_phone)
async def process_phone(message: types.Message, state: FSMContext):
    # Если клиент нажал "Поделиться номером" - берём номер из контакта
    if message.contact:
        phone = message.contact.phone_number
    else:
        # Если вдруг написал номер текстом вручную - тоже принимаем
        phone = message.text

    name = message.from_user.first_name
    username = message.from_user.username or "нет username"

    await message.answer(
        f"Спасибо! Заявка принята ✅\nМы свяжемся с вами по номеру: {phone}",
        reply_markup=ReplyKeyboardRemove()
    )

    # Отправляем заявку прямо тебе в Telegram
    try:
        await bot.send_message(
            ADMIN_CHAT_ID,
            f"🆕 НОВАЯ ЗАЯВКА\n"
            f"Имя: {name}\n"
            f"Username: @{username}\n"
            f"Телефон: {phone}"
        )
    except Exception as e:
        logging.error(f"Не удалось отправить уведомление админу: {e}")

    # Записываем заявку в Google Таблицу
    try:
        sheet.append_row([
            datetime.now().strftime("%d.%m.%Y %H:%M"),
            name,
            f"@{username}",
            phone
        ])
    except Exception as e:
        logging.error(f"Не удалось записать заявку в таблицу: {e}")
        # Подстраховка - если таблица недоступна, хотя бы сохраним заявку в файл
        with open("failed_requests.txt", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now()} | {name} | @{username} | {phone}\n")

    await state.clear()


# ==========================================
# ЭХО - ловит всё остальное (должно быть ПОСЛЕДНИМ)
# ==========================================
@dp.message()
async def echo(message: types.Message):
    await message.answer(f"Ты написал: {message.text}")


# ==========================================
# ЗАПУСК БОТА
# ==========================================
async def main():
    while True:
        try:
            await dp.start_polling(bot)
            break  # если polling завершился штатно (например, через Ctrl+C) - выходим
        except (KeyboardInterrupt, SystemExit):
            logging.info("Бот остановлен вручную.")
            break
        except Exception as e:
            logging.error(f"Бот упал с ошибкой: {e}. Перезапуск через 5 секунд...")
            await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(main())