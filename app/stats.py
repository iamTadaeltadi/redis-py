import time


class Stats:
    def __init__(self):
        self.started_at = time.time()
        self.connections = 0
        self.clients = 0
        self.commands = 0
        self.last_save = int(time.time())
