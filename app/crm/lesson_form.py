"""Окно «Провести»: мгновенное чтение и заполнение полей через JS (без мыши).

Отправка формы возможна только через save() и только при ALLOW_SAVE=1 в .env.
"""
import time

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from app.config import get_settings
from app.crm.mouse import POLL, SET_VALUE_JS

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
            status: cell ? '' : clean((tr.querySelector('td[colspan]') || {textContent: ''}).textContent)
        };
    })
};
"""

SET_PRESENT_JS = """
const cb = document.querySelector(`.lesson-done-form tr.details-item[data-id="${arguments[0]}"] .details-attend`);
if (!cb) throw new Error('Чекбокс посещаемости не найден для ' + arguments[0]);
if (cb.checked !== arguments[1]) {
    cb.click();
    return true;
}
return false;
"""

SET_REASON_JS = """
const tr = document.querySelector(`.lesson-done-form tr.details-item[data-id="${arguments[0]}"]`);
const select = tr.querySelector('select.details-reason');
$(select).val(arguments[1]).trigger('change');
return select.value;
"""

IDLE_JS = """
const submit = document.querySelector('.lesson-done-form [type=submit]');
return !(window.jQuery && jQuery.active) && !!submit && !submit.disabled;
"""

SET_TOPIC_JS = """
if (typeof showTopicField === 'function') showTopicField(arguments[0]);
else {
    document.querySelector('#topic-field-select').style.display = 'none';
    const box = document.querySelector('#topic-field-input');
    box.style.display = '';
    box.querySelector('textarea').value = arguments[0];
}
return document.querySelector('#lessondonegroupform-topic').value;
"""

SET_BY_SELECTOR_JS = """
const el = document.querySelector(arguments[0]);
if (!el) throw new Error('Поле не найдено: ' + arguments[0]);
const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement;
Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, arguments[1]);
el.dispatchEvent(new Event('input', {bubbles: true}));
el.dispatchEvent(new Event('change', {bubbles: true}));
"""


def wait_idle(driver, timeout=30):
    """Ждёт завершения AJAX-запросов сайта и активации кнопки сохранения."""
    time.sleep(0.05)
    WebDriverWait(driver, timeout, poll_frequency=POLL).until(lambda d: d.execute_script(IDLE_JS))


def open_form(driver):
    """Мгновенно нажимает «Провести» в открытом окне занятия через JS."""
    wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    locator = (By.CSS_SELECTOR, '.popover button[data-url*="/lesson/update"]')

    def visible_button(d):
        for btn in d.find_elements(*locator):
            if btn.is_displayed():
                return btn
        return False

    button = wait.until(visible_button)
    driver.execute_script("arguments[0].click();", button)
    wait.until(lambda d: d.find_elements(By.CSS_SELECTOR, FORM + " tr.details-item, " + FORM))
    wait_idle(driver)
    return driver.execute_script(READ_JS)


def row(driver, customer_id):
    return driver.find_element(By.CSS_SELECTOR, f'{FORM} tr.details-item[data-id="{customer_id}"]')


def type_text(driver, element, text):
    """Мгновенно вставляет текст в поле через JS."""
    driver.execute_script(SET_VALUE_JS, element, text)


def set_present(driver, customer_id, present: bool) -> None:
    """Мгновенно ставит или снимает галочку «был». Ждёт AJAX только если значение изменилось."""
    changed = driver.execute_script(SET_PRESENT_JS, str(customer_id), bool(present))
    if changed:
        wait_idle(driver)


def set_reason(driver, customer_id, excused: bool) -> None:
    """Причина отсутствия: уважительная (1) или неуважительная (2)."""
    driver.execute_script(SET_REASON_JS, str(customer_id), "1" if excused else "2")
    wait_idle(driver)


def set_bonus(driver, customer_id, value: str) -> None:
    selector = f'{FORM} tr.details-item[data-id="{customer_id}"] input.details-bonus'
    driver.execute_script(SET_BY_SELECTOR_JS, selector, value)


def set_note(driver, customer_id, text: str) -> None:
    selector = f'{FORM} tr.details-item[data-id="{customer_id}"] input.details-note'
    driver.execute_script(SET_BY_SELECTOR_JS, selector, text)


def set_topic(driver, text: str) -> None:
    driver.execute_script(SET_TOPIC_JS, text)


def set_homework(driver, text: str) -> None:
    driver.execute_script(SET_BY_SELECTOR_JS, "#lessondonegroupform-homework", text)


# Поле «Комментарий» (#lessondonegroupform-note) намеренно нигде не трогается.


def save(driver) -> None:
    """Нажимает «Сохранить» через JS. Работает только при ALLOW_SAVE=1."""
    if not get_settings().allow_save:
        raise PermissionError("Сохранение отключено: в .env стоит ALLOW_SAVE=0")
    wait_idle(driver)
    button = driver.find_element(By.CSS_SELECTOR, FORM + " .modal-footer button[type=submit]")
    driver.execute_script("arguments[0].click();", button)
