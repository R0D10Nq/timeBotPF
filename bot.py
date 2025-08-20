import os
import logging
from datetime import datetime, timedelta
from dotenv import load_dotenv
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import Application, CommandHandler, ContextTypes
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from playwright.async_api import async_playwright

# Загрузка переменных окружения
load_dotenv()

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)

# Конфигурация
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
TELEGRAM_USER_ID = os.getenv('TELEGRAM_USER_ID')
PLANFIX_LOGIN = os.getenv('PLANFIX_LOGIN')
PLANFIX_PASSWORD = os.getenv('PLANFIX_PASSWORD')

async def check_time_entries(date_str=None):
    """Проверка внесенного времени за указанную дату через веб-интерфейс"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)  # Сделаем браузер видимым для отладки
        context = await browser.new_context()
        page = await context.new_page()

        try:
            logging.info("Начинаю проверку времени")
            
            # Логин в PlanFix
            logging.info("Перехожу на страницу логина")
            await page.goto('https://synergy.planfix.ru/login/')
            await page.wait_for_load_state('domcontentloaded')
            
            # Сделаем скриншот страницы логина
            await page.screenshot(path='login_page.png')
            
            # Ждем появления формы логина
            logging.info("Жду появления формы логина")
            await page.wait_for_selector('input[name="login"]', timeout=10000)
            await page.wait_for_selector('input[name="password"]', timeout=10000)
            
            logging.info("Ввожу логин")
            await page.fill('input[name="login"]', PLANFIX_LOGIN)
            logging.info(f"Введенный логин: {PLANFIX_LOGIN}")
            
            logging.info("Ввожу пароль")
            await page.fill('input[name="password"]', PLANFIX_PASSWORD)
            
            # Сделаем скриншот заполненной формы
            await page.screenshot(path='filled_login_form.png')
            
            logging.info("Нажимаю кнопку входа")
            submit_button = await page.query_selector('button[type="submit"]')
            if submit_button:
                await submit_button.click()
            else:
                logging.error("Кнопка входа не найдена!")
                await page.screenshot(path='no_submit_button.png')
                return 0, date_str

            # Ждем редиректа после входа
            logging.info("Жду перенаправления после входа")
            await page.wait_for_load_state('networkidle')
            
            # Проверяем URL после входа
            current_url = page.url
            logging.info(f"Текущий URL после входа: {current_url}")
            
            # Сделаем скриншот после входа
            await page.screenshot(path='after_login.png')

            # Если дата не указана, используем сегодняшнюю
            if not date_str:
                date_str = datetime.now().strftime('%Y-%m-%d')
            
            logging.info(f"Проверяю время за дату: {date_str}")
            url = f'https://synergy.planfix.ru/report/541/time?period=day&date={date_str}'
            logging.info(f"Перехожу по URL: {url}")
            
            await page.goto(url)
            await page.wait_for_load_state('networkidle')
            
            # Проверяем, есть ли на странице текст об ошибке входа
            error_text = await page.text_content('body')
            if 'неверный логин' in error_text.lower() or 'неверный пароль' in error_text.lower():
                logging.error("Обнаружена ошибка входа на странице")
                await page.screenshot(path='login_error.png')
                return 0, date_str

            # Сделаем скриншот страницы с отчетом
            await page.screenshot(path='report_page.png')
            
            # Проверка наличия записей времени
            logging.info("Ищу записи времени на странице")
            await page.wait_for_selector('.time-entry-row', timeout=5000)
            time_entries = await page.query_selector_all('.time-entry-row')
            logging.info(f"Найдено записей: {len(time_entries)}")
            
            total_time = 0

            for entry in time_entries:
                time_text = await entry.query_selector('.duration')
                if time_text:
                    time_str = await time_text.inner_text()
                    logging.info(f"Найдена запись времени: {time_str}")
                    # Предполагаем формат "X ч Y мин"
                    hours = 0
                    minutes = 0
                    if 'ч' in time_str:
                        hours = int(time_str.split('ч')[0].strip())
                    if 'мин' in time_str:
                        minutes = int(time_str.split('мин')[0].split('ч')[-1].strip())
                    total_time += hours * 60 + minutes

            logging.info(f"Общее время: {total_time} минут")
            
            # Небольшая пауза для отладки
            await page.wait_for_timeout(5000)
            
            await browser.close()
            return total_time, date_str

        except Exception as e:
            logging.error(f"Ошибка при проверке времени: {str(e)}")
            # Сделаем скриншот при ошибке
            try:
                await page.screenshot(path='error_screenshot.png')
            except:
                pass
            await browser.close()
            return 0, date_str

async def find_last_time_entry():
    """Поиск записи времени за 6 декабря"""
    # Фиксированная дата - 6 декабря 2023
    date_str = "2023-12-06"
    total_time, _ = await check_time_entries(date_str)
    return total_time, date_str

async def send_reminder():
    """Отправка напоминания в Telegram"""
    async with Application.builder().token(TELEGRAM_BOT_TOKEN).build() as application:
        await application.bot.send_message(
            chat_id=TELEGRAM_USER_ID,
            text="⚠️ Напоминание: Не забудьте внести рабочее время за сегодня в PlanFix!"
        )

async def check_time_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды проверки времени"""
    message = await update.message.reply_text("🔍 Проверяю внесенное время...")
    
    # Проверяем время за сегодня
    total_time, _ = await check_time_entries()
    hours = total_time // 60
    minutes = total_time % 60
    
    if total_time == 0:
        await message.edit_text("❌ На сегодня время не внесено!")
    else:
        await message.edit_text(f"✅ Внесенное время за сегодня: {hours} ч {minutes} мин")

async def last_time_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды проверки последней записи времени"""
    message = await update.message.reply_text("🔍 Проверяю время за 6 декабря 2023...")
    
    last_time, last_date = await find_last_time_entry()
    
    if last_time > 0:
        last_hours = last_time // 60
        last_minutes = last_time % 60
        
        await message.edit_text(
            f"📅 Время за 6 декабря 2023:\n"
            f"Время: {last_hours} ч {last_minutes} мин"
        )
    else:
        await message.edit_text("❌ За 6 декабря 2023 время не найдено.")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /start"""
    keyboard = [
        ["/check_time"],
        ["/last_time"]
    ]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    
    await update.message.reply_text(
        "Привет! Я буду напоминать тебе о необходимости внести рабочее время в PlanFix.\n"
        "Проверка будет выполняться автоматически в конце каждого рабочего дня.\n\n"
        "Доступные команды:\n"
        "📊 /check_time - проверить время за сегодня\n"
        "📅 /last_time - показать последнюю запись времени",
        reply_markup=reply_markup
    )

async def scheduled_check():
    """Запланированная проверка времени"""
    total_time, _ = await check_time_entries()
    if total_time < 60:  # меньше 1 часа
        await send_reminder()

def main():
    # Инициализация приложения
    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    
    # Добавление обработчиков команд
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("check_time", check_time_command))
    application.add_handler(CommandHandler("last_time", last_time_command))
    
    # Настройка планировщика
    scheduler = AsyncIOScheduler()
    
    # Добавление задачи на проверку времени (в 18:00 каждый рабочий день)
    scheduler.add_job(
        scheduled_check,
        trigger=CronTrigger(
            day_of_week='mon-fri',
            hour=18,
            minute=0
        )
    )
    
    # Запуск планировщика
    scheduler.start()
    
    # Запуск бота
    application.run_polling()

if __name__ == '__main__':
    main()
