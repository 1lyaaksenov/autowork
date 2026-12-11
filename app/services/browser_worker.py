"""Один поток для всей работы с Selenium.

Драйвер Selenium нельзя использовать из нескольких потоков одновременно, а
браузер с открытой формой урока живёт между сообщениями бота. Все вызовы
Selenium идут через один рабочий поток: они выстраиваются в очередь и не
мешают друг другу.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import partial


class BrowserWorker:
    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser")

    async def run(self, func, *args):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, partial(func, *args))

    def shutdown(self) -> None:
        self._pool.shutdown(wait=True)
