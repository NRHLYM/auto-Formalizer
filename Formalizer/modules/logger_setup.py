"""
Formalizer/modules/logger_setup.py
"""
import logging
import sys
import threading

class ThreadLogFilter(logging.Filter):
    """
    Log filter: only allows logs from specific threads to pass.
    """
    def __init__(self, thread_name):
        super().__init__()
        self.thread_name = str(thread_name)

    def filter(self, record):
        return record.threadName == self.thread_name

def setup_global_logging():
    """
    Initialize global logging: console output
    """
    logger = logging.getLogger()
    logger.setLevel(logging.DEBUG)

    if logger.hasHandlers():
        logger.handlers.clear()

    # Suppress third-party library noise
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("openai").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    # 1. Console Handler (retained, displays INFO from all threads)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_formatter = logging.Formatter('%(message)s')
    console_handler.setFormatter(console_formatter)
    logger.addHandler(console_handler)

    return logger

def setup_task_logger(log_file_path):
    """
    [Key] Mount an independent file log Handler for the current task.
    Use Filter to ensure it only records logs from the current thread.
    """
    # 1. Get current thread name
    # In main.py, we need to ensure each Worker thread has a unique name
    current_thread_name = threading.current_thread().name

    logger = logging.getLogger()

    # 2. Create file Handler
    file_handler = logging.FileHandler(log_file_path, mode='w', encoding='utf-8')
    file_handler.setLevel(logging.DEBUG) # Record all details of this thread

    # 3. Formatting (add thread name for debugging)
    file_formatter = logging.Formatter(
        '%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s',
        datefmt='%H:%M:%S'
    )
    file_handler.setFormatter(file_formatter)

    # 4. [Core] Add filter
    # Tell this Handler: only logs tagged with current_thread_name can be written!
    thread_filter = ThreadLogFilter(current_thread_name)
    file_handler.addFilter(thread_filter)

    logger.addHandler(file_handler)
    return file_handler

def close_task_logger(handler):
    """
    Task finished, remove Handler
    """
    if handler:
        logger = logging.getLogger()
        logger.removeHandler(handler)
        handler.close()