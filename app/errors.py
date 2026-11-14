WRONG_TYPE = "WRONGTYPE Operation against a key holding the wrong kind of value"
NOT_INTEGER = "ERR value is not an integer or out of range"
NOT_FLOAT = "ERR value is not a valid float"
OVERFLOW = "ERR increment or decrement would overflow"
SYNTAX = "ERR syntax error"
EMPTY_COMMAND = "ERR empty command"
NO_SUCH_KEY = "ERR no such key"
INDEX_OUT_OF_RANGE = "ERR index out of range"
NEGATIVE_COUNT = "ERR value is out of range, must be positive"
TIMEOUT_NOT_FLOAT = "ERR timeout is not a float or out of range"
NEGATIVE_TIMEOUT = "ERR timeout is negative"
EXEC_WITHOUT_MULTI = "ERR EXEC without MULTI"
DISCARD_WITHOUT_MULTI = "ERR DISCARD without MULTI"
MULTI_NESTED = "ERR MULTI calls can not be nested"
SUBSCRIBE_INSIDE_MULTI = "ERR SUBSCRIBE is not allowed inside MULTI"
WATCH_INSIDE_MULTI = "ERR WATCH inside MULTI is not allowed"
EXEC_ABORT = "EXECABORT Transaction discarded because of previous errors."
WRONG_PASS = "WRONGPASS invalid username-password pair or user is disabled."
NO_AUTH = "NOAUTH Authentication required."
NOT_MASTER = "ERR PSYNC/REPLCONF is not supported on a replica"
READ_ONLY = "READONLY You can't write against a read only replica."


class RedisError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


class QuitSignal(Exception):
    pass


def wrong_args(command):
    return RedisError("ERR wrong number of arguments for '%s' command" % command)


def unknown_command(name, args):
    preview = " ".join("'%s'" % arg.decode("utf-8", "replace") for arg in args[:8])
    return RedisError(
        "ERR unknown command '%s', with args beginning with: %s"
        % (name.decode("utf-8", "replace"), preview)
    )


def subscribe_context(name):
    return RedisError(
        "ERR Can't execute '%s': only (P|S)SUBSCRIBE / (P|S)UNSUBSCRIBE / PING / QUIT / RESET "
        "are allowed in this context" % name.decode("utf-8", "replace")
    )


def invalid_lon_lat(longitude, latitude):
    return RedisError("ERR invalid longitude,latitude pair %f,%f" % (longitude, latitude))
