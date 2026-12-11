"""Мгновенные DOM-действия через JavaScript (без ActionChains и движения мыши)."""
from selenium.webdriver.support import expected_conditions as EC

POLL = 0.05  # шаг опроса WebDriverWait (50 мс)

SET_VALUE_JS = """
const el = arguments[0];
const value = arguments[1];
const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement;
Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, value);
el.dispatchEvent(new Event('input', {bubbles: true}));
el.dispatchEvent(new Event('change', {bubbles: true}));
"""


def fast_click(driver, wait, target, **_ignored):
    """Ждёт готовности элемента и мгновенно кликает по нему через JS."""
    element = wait.until(EC.element_to_be_clickable(target)) if isinstance(target, tuple) else target
    driver.execute_script("arguments[0].click();", element)
    return element


def fast_fill(driver, wait, target, text: str):
    """Мгновенно записывает значение в input/textarea через JS без посимвольного ввода."""
    element = wait.until(EC.presence_of_element_located(target)) if isinstance(target, tuple) else target
    driver.execute_script(SET_VALUE_JS, element, text)
    return element


# Алиас для обратной совместимости
move_and_click = fast_click
