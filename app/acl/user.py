import hashlib


def hash_password(password):
    if isinstance(password, str):
        password = password.encode()
    return hashlib.sha256(password).hexdigest()


class User:
    def __init__(self, username):
        self.username = username
        self.flags = ["off"]
        self.passwords = []

    @property
    def enabled(self):
        return self.has_flag("on")

    def has_flag(self, flag):
        return flag in self.flags

    def add_flag(self, flag):
        if flag not in self.flags:
            self.flags.append(flag)

    def remove_flag(self, flag):
        self.flags = [existing for existing in self.flags if existing != flag]

    def enable(self):
        self.remove_flag("off")
        self.add_flag("on")

    def disable(self):
        self.remove_flag("on")
        self.add_flag("off")

    def set_password(self, password):
        hashed = hash_password(password)
        if hashed not in self.passwords:
            self.passwords.append(hashed)
        self.remove_flag("nopass")

    def remove_password(self, password):
        hashed = hash_password(password)
        self.passwords = [existing for existing in self.passwords if existing != hashed]

    def reset_passwords(self):
        self.passwords = []
        self.remove_flag("nopass")

    def allow_any_password(self):
        self.passwords = []
        self.add_flag("nopass")

    def validate_password(self, password):
        if self.has_flag("nopass"):
            return True
        return hash_password(password) in self.passwords
