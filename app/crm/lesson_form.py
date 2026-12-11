"""Окно «Провести»: чтение и заполнение полей.

Здесь нет ввода с консоли. Отправка формы возможна только через save()
и только при ALLOW_SAVE=1 в .env.
"""
import time

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from app.config import get_settings
from app.crm.mouse import POLL, move_and_click

FORM = ".lesson-done-form"

READ_JS = """
const form = document.querySelector('.lesson-done-form');
const clean = s => s.replace(/\\s+/g, ' ').trim();
const val = s => { const e = form.querySelector(s); return e ? e.value : ''; };
const chosen = s => [...form.querySelectorAll(s + ' option:checked')].map(o => clean(o.text));
return {
    date: val('.date-input'),
    start: val('.time-from'),
    end: val('input.time-to'),
    subject: chosen('#lessondonegroupform-subject_id').join(', '),
    room: chosen('#lessondonegroupform-room_id').join(', '),
    teachers: chosen('#lessondonegroupform-teacher_ids'),
    groups: chosen('#lessondonegroupform-group_ids'),
    rows: [...form.querySelectorAll('tr.details-item')].map(tr => {
        const cell = tr.querySelector('.details-commission');
        return {
            id: tr.dataset.id,
            name: clean(tr.querySelector('.customer-name').textContent),
            attend: tr.querySelector('.details-attend').checked,
            writeoff: cell ? clean(cell.closest('td').textContent) : '',
            // у учеников с заранее проставленной причиной вместо полей стоит текст
            status: cell ? '' : clean((tr.querySelector('td[colspan]') || {textContent: ''}).textContent)
        };
    })
};
"""

SET_REASON_JS = """
const tr = document.querySelector(`.lesson-done-form tr.details-item[data-id="${arguments[0]}"]`);
const select = tr.querySelector('select.details-reason');
$(select).val(arguments[1]).trigger('change');  // как при выборе мышью: сайт пересчитает строку
return select.value;
"""

IDLE_JS = """
const submit = document.querySelector('.lesson-done-form [type=submit]');
return !(window.jQuery && jQuery.active) && !!submit && !submit.disabled;
"""

SET_TOPIC_JS = """
// поле темы - выпадающий список без вариантов, при вводе сайт показывает текстовое поле
if (typeof showTopicField === 'function') showTopicField(arguments[0]);
else {
    document.querySelector('#topic-field-select').style.display = 'none';
    const box = document.querySelector('#topic-field-input');
    box.style.display = '';
    box.querySelector('textarea').value = arguments[0];
}
return document.querySelector('#lessondonegroupform-topic').value;
"""

SET_VALUE_JS = """
const el = arguments[0];
const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement;
Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, arguments[1]);
el.dispatchEvent(new Event('input', {bubbles: true}));
el.dispatchEvent(new Event('change', {bubbles: true}));
"""


def wait_idle(driver, timeout=30):
    """Ждёт, пока закончатся запросы сайта и кнопка сохранения станет активной."""
    time.sleep(0.15)
    WebDriverWait(driver, timeout, poll_frequency=POLL).until(lambda d: d.execute_script(IDLE_JS))


def open_form(driver):
    """Нажимает «Провести» мышкой в открытом окне занятия."""
    wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    locator = (By.CSS_SELECTOR, '.popover button[data-url*="/lesson/update"]')
    button = wait.until(lambda d: d.find_element(*locator))
    try:
        move_and_click(driver, wait, button)
    except Exception:
        # окно с подсказкой могло закрыться при движении мыши
        driver.execute_script("arguments[0].click();", button)
    wait.until(lambda d: d.find_elements(By.CSS_SELECTOR, FORM + " tr.details-item, " + FORM))
    wait_idle(driver)
    return driver.execute_script(READ_JS)


def row(driver, customer_id):
    return driver.find_element(By.CSS_SELECTOR, f'{FORM} tr.details-item[data-id="{customer_id}"]')


def type_text(driver, element, text):
    """Кликает мышью в поле и вставляет текст.

    Текст вставляется скриптом, а не клавишами: так работают эмодзи и переводы строк,
    а клавиша Enter не нажимается, и форма не может уйти.
    """
    move_and_click(driver, WebDriverWait(driver, 15, poll_frequency=POLL), element)
    driver.execute_script(SET_VALUE_JS, element, text)


def set_present(driver, customer_id, present: bool) -> None:
    """Ставит или снимает галочку «был» мышкой. Сайт при этом пересчитывает строку."""
    checkbox = row(driver, customer_id).find_element(By.CSS_SELECTOR, ".details-attend")
    if checkbox.is_selected() != present:
        move_and_click(driver, WebDriverWait(driver, 15, poll_frequency=POLL), checkbox)
        wait_idle(driver)


def set_reason(driver, customer_id, excused: bool) -> None:
    """Причина отсутствия: уважительная (1) или неуважительная (2)."""
    driver.execute_script(SET_REASON_JS, customer_id, "1" if excused else "2")
    wait_idle(driver)


def set_bonus(driver, customer_id, value: str) -> None:
    field = row(driver, customer_id).find_element(By.CSS_SELECTOR, "input.details-bonus")
    type_text(driver, field, value)


def set_note(driver, customer_id, text: str) -> None:
    field = row(driver, customer_id).find_element(By.CSS_SELECTOR, "input.details-note")
    type_text(driver, field, text)


def set_topic(driver, text: str) -> None:
    driver.execute_script(SET_TOPIC_JS, text)


def set_homework(driver, text: str) -> None:
    field = driver.find_element(By.CSS_SELECTOR, "#lessondonegroupform-homework")
    type_text(driver, field, text)


# Поле «Комментарий» (#lessondonegroupform-note) намеренно нигде не трогается.


def save(driver) -> None:
    """Нажимает «Сохранить» мышкой. Работает только при ALLOW_SAVE=1."""
    if not get_settings().allow_save:
        raise PermissionError("Сохранение отключено: в .env стоит ALLOW_SAVE=0")
    button = driver.find_element(By.CSS_SELECTOR, FORM + " .modal-footer button[type=submit]")
    move_and_click(driver, WebDriverWait(driver, 15, poll_frequency=POLL), button)
