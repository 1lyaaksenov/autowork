# autowork

Бот для расписания и проведения уроков. Запуск: `pip install -r requirements.txt`,
скопировать `.env.example` в `.env` и заполнить, один раз выполнить `python -m app.crm.auth`
(сохранит куки), затем `python main.py`.

    main.py                 точка входа
    app/config.py           настройки из .env
    app/crm/                Selenium: вход, календарь, окно занятия, форма «Провести»
    app/services/           BrowserWorker (один поток для браузера), расписание, проведение урока
    app/bot/                aiogram: кнопки, состояния, обработчики (handlers/)

## Docker

    cp .env.example .env              # заполнить EMAIL, PASSWORD_LK, BOT_TOKEN, ADMIN_ID
    mkdir data                        # здесь будут cookies.json и результаты
    # 1) куки: либо скопировать cookies.json с компьютера в ./data/, либо войти в контейнере:
    VNC=1 docker compose run --rm -p 127.0.0.1:6080:6080 bot python -m app.crm.auth
    #    и открыть http://localhost:6080/vnc.html
    # 2) запуск бота
    docker compose up -d --build
    # видеть браузер (проверка формы урока): VNC=1 docker compose up -d --build
    docker compose logs -f

Без VNC=1 браузер скрытый (HEADLESS=1 выставляется автоматически).
