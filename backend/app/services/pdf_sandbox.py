import gc
import logging
import multiprocessing
import os
import resource
import threading

from app.services.pdf_parser import TooManyPagesError, parse_pdf_pages

logger = logging.getLogger(__name__)

# A PDF of a few KB can expand to gigabytes, so every file is read in a child process that may only use this much
# memory and time. When it exceeds them the upload fails and the server keeps running.
MEMORY_LIMIT_BYTES = 80 * 1024 * 1024
TIMEOUT_SECONDS = 150
LOWER_PRIORITY = 10

# fork needs no second import of the PDF libraries, which takes seconds on 0.1 CPU
_context = multiprocessing.get_context("fork")
# One at a time, so parallel uploads do not add up to more memory than the host has
_lock = threading.Lock()


class UnreadablePdfError(Exception):
    pass


def _limit_memory() -> None:
    with open("/proc/self/statm") as statm:
        used = int(statm.read().split()[0]) * resource.getpagesize()
    limit = used + MEMORY_LIMIT_BYTES
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def _read_in_child(connection, file_bytes: bytes) -> None:
    try:
        # Garbage collection would otherwise touch, and so copy, the memory shared with the server
        gc.freeze()
        _limit_memory()
        os.nice(LOWER_PRIORITY)
        result = parse_pdf_pages(file_bytes)
    except TooManyPagesError as e:
        result = e
    except BaseException as e:
        result = UnreadablePdfError(type(e).__name__)
    connection.send(result)
    connection.close()
    # Skips the exit handlers of the server process that were copied by fork
    os._exit(0)


def read_pdf(file_bytes: bytes) -> list[str]:
    """Extracts the text of every page, isolated from the server process."""
    with _lock:
        receiver, sender = _context.Pipe(duplex=False)
        child = _context.Process(target=_read_in_child, args=(sender, file_bytes), daemon=True)
        child.start()
        sender.close()
        try:
            if not receiver.poll(TIMEOUT_SECONDS):
                raise UnreadablePdfError("timeout")
            result = receiver.recv()
        except EOFError:
            result = UnreadablePdfError("the process was stopped")
        finally:
            child.kill()
            child.join()
            receiver.close()

    if isinstance(result, Exception):
        logger.warning("Reading a PDF failed: %r", result)
        raise result
    return result
