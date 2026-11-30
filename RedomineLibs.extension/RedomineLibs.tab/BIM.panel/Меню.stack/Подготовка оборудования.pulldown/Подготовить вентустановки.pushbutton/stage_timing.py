# -*- coding: utf-8 -*-
"""Stage timings shared by preparation and recursive family processing."""
from __future__ import print_function

from contextlib import contextmanager
from timeit import default_timer


_logger = print


def configure_timing(logger):
    global _logger
    _logger = logger


def timing_note(message):
    _logger(u"[Вложения] {}".format(message))


@contextmanager
def timed_stage(label):
    # Write before entering Revit API: the last START locates a blocked call.
    _logger(u"[Время][НАЧАЛО] {}".format(label))
    started = default_timer()
    try:
        yield
    except BaseException:
        _logger(u"[Время][ОШИБКА] {} — {:.3f} с".format(label, default_timer() - started))
        raise
    else:
        _logger(u"[Время][КОНЕЦ] {} — {:.3f} с".format(label, default_timer() - started))


def timed_call(label, function, *args, **kwargs):
    with timed_stage(label):
        return function(*args, **kwargs)
