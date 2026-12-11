"""Создание быстрого браузера без загрузки картинок (локально и в Docker)."""
import os

from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.chrome.service import Service


def create_driver(headless: bool) -> webdriver.Chrome:
    options = webdriver.ChromeOptions()
    # Не ждём загрузки картинок, шрифтов и сторонних скриптов — работаем сразу по DOM
    options.page_load_strategy = "eager"
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--blink-settings=imagesEnabled=false")
    options.add_experimental_option(
        "prefs",
        {
            "profile.managed_default_content_settings.images": 2,
            "profile.default_content_setting_values.notifications": 2,
        },
    )
    # Оптимизация памяти для сервера (3 ГБ ОЗУ / 1 ядро)
    for argument in (
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-default-apps",
        "--disable-sync",
        "--mute-audio",
        "--no-first-run",
        "--disable-features=TranslateUI",
        "--renderer-process-limit=1",
        "--js-flags=--max-old-space-size=256",
    ):
        options.add_argument(argument)
    if headless:
        options.add_argument("--headless=new")
    if os.getenv("CHROME_BIN"):  # в Docker: /usr/bin/chromium
        options.binary_location = os.environ["CHROME_BIN"]
    if os.getenv("CHROME_NO_SANDBOX") == "1":  # Chrome в контейнере работает от root
        for argument in ("--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"):
            options.add_argument(argument)
    driver_path = os.getenv("CHROMEDRIVER_PATH")  # в Docker: /usr/bin/chromedriver
    service = Service(driver_path) if driver_path else Service()
    driver = webdriver.Chrome(service=service, options=options)
    if not headless:
        try:
            driver.maximize_window()
        except WebDriverException:  # без оконного менеджера (Xvfb) окно уже нужного размера
            pass
    return driver
