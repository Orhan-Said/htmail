"""Quoting untrusted values in error messages.

A value that failed validation came from a request body or a feed, so it can
be any size and nested to any depth. repr() of it recursed -- a list nested
2,000 deep raised RecursionError on Python 3.11 -- and echoed every byte of a
large one back into the message.
"""
import reprlib

_REPR = reprlib.Repr()
_REPR.maxlevel = 2
_REPR.maxstring = 60
_REPR.maxother = 60
_REPR.maxlist = _REPR.maxtuple = _REPR.maxdict = 3


def shown(value) -> str:
    """repr(value), cut short in length and depth."""
    return _REPR.repr(value)

