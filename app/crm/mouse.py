"""Плавное движение мыши Selenium с видимой красной точкой-курсором."""
from selenium.webdriver import ActionChains
from selenium.webdriver.support import expected_conditions as EC

DEFAULT_DURATION = 100  # мс на движение мыши
DEFAULT_PAUSE = 0.03    # пауза перед кликом (сек)
POLL = 0.1              # шаг опроса WebDriverWait вместо 0.5 с по умолчанию

# Прокрутка (только если элемент вне экрана) и красная точка-курсор за один вызов JS
PREPARE_CLICK_JS = """
const el = arguments[0];
const rect = el.getBoundingClientRect();
if (rect.top < 0 || rect.bottom > window.innerHeight || rect.left < 0 || rect.right > window.innerWidth) {
    el.scrollIntoView({block: 'center', behavior: 'instant'});
}
if (!document.getElementById('bot-cursor')) {
    const dot = document.createElement('div');
    dot.id = 'bot-cursor';
    dot.style.cssText = 'position:fixed;left:-50px;top:-50px;width:14px;height:14px;' +
        'margin:-7px 0 0 -7px;border-radius:50%;background:red;opacity:.7;' +
        'z-index:2147483647;pointer-events:none';
    document.body.appendChild(dot);
    document.addEventListener('mousemove', e => {
        dot.style.left = e.clientX + 'px';
        dot.style.top = e.clientY + 'px';
    }, true);
}
"""


def move_and_click(driver, wait, target, duration=DEFAULT_DURATION, pause=DEFAULT_PAUSE):
    """Ждёт элемент, быстро подводит к нему мышь и кликает."""
    element = wait.until(EC.element_to_be_clickable(target))
    driver.execute_script(PREPARE_CLICK_JS, element)
    ActionChains(driver, duration=duration).move_to_element(element).pause(pause).click().perform()
    return element
