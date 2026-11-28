from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class CommandSpec:
    name: bytes
    handler: Callable
    arity: int
    write: bool = False
    group: str = ""

    def accepts(self, argc):
        if self.arity >= 0:
            return argc == self.arity
        return argc >= -self.arity


COMMANDS = {}


def command(name, arity, write=False):
    def register(handler):
        key = name.lower().encode()
        group = handler.__module__.rsplit(".", 1)[-1]
        COMMANDS[key] = CommandSpec(key, handler, arity, write, group)
        return handler

    return register
