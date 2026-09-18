import asyncio
import logging
import sys

from app.config import ConfigError, parse
from app.server import Server


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = parse(sys.argv[1:] if argv is None else argv)
    except ConfigError as exc:
        sys.stderr.write("%s\n" % exc)
        sys.exit(1)
    try:
        asyncio.run(Server(config).serve_forever())
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        sys.stderr.write("error: %s\n" % exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
