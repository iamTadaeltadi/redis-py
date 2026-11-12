def encode_command(args):
    return b"*%d\r\n" % len(args) + b"".join(b"$%d\r\n%s\r\n" % (len(arg), arg) for arg in args)


def encode_commands(commands):
    return b"".join(encode_command(args) for args in commands)


def persist_and_propagate(deps, client, commands):
    if not commands:
        return
    payload = encode_commands(commands)
    if deps.aof is not None:
        deps.aof.write(payload)
    if deps.repl is not None:
        deps.repl.propagate(payload, client)
