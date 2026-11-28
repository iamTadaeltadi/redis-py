import hashlib

from app.glob import glob_match


def hash_password(password):
    if isinstance(password, str):
        password = password.encode()
    return hashlib.sha256(password).hexdigest()


ALL_COMMANDS = ("+", "@all")
NO_COMMANDS = ("-", "@all")
KEY_ACCESS = {"": "rw", "%RW": "rw", "%R": "r", "%W": "w"}


def _rule_matches(target, name, subcommand, categories):
    if target.startswith("@"):
        return target == "@all" or target[1:] in categories
    base, _, wanted = target.partition("|")
    return base == name and (not wanted or wanted == subcommand)


class User:
    def __init__(self, username):
        self.username = username
        self.flags = ["off"]
        self.passwords = []
        self.commands = [NO_COMMANDS]
        self.key_patterns = []
        self.channel_patterns = []

    @property
    def unrestricted(self):
        return (
            self.commands == [ALL_COMMANDS]
            and ("rw", b"*") in self.key_patterns
            and b"*" in self.channel_patterns
        )

    def reset(self):
        self.flags = ["off"]
        self.passwords = []
        self.commands = [NO_COMMANDS]
        self.key_patterns = []
        self.channel_patterns = []

    def adopt(self, other):
        self.flags = list(other.flags)
        self.passwords = list(other.passwords)
        self.commands = list(other.commands)
        self.key_patterns = list(other.key_patterns)
        self.channel_patterns = list(other.channel_patterns)

    def allow_everything(self):
        self.commands = [ALL_COMMANDS]
        self.key_patterns = [("rw", b"*")]
        self.channel_patterns = [b"*"]

    def add_command_rule(self, allow, target):
        rule = ("+" if allow else "-", target)
        if target == "@all":
            self.commands = [rule]
            return
        self.commands = [existing for existing in self.commands if existing[1] != target]
        self.commands.append(rule)

    def add_key_pattern(self, access, pattern):
        if (access, pattern) not in self.key_patterns:
            self.key_patterns.append((access, pattern))

    def reset_keys(self):
        self.key_patterns = []

    def add_channel_pattern(self, pattern):
        if pattern not in self.channel_patterns:
            self.channel_patterns.append(pattern)

    def reset_channels(self):
        self.channel_patterns = []

    def can_run(self, name, subcommand, categories):
        allowed = False
        for sign, target in self.commands:
            if _rule_matches(target, name, subcommand, categories):
                allowed = sign == "+"
        return allowed

    def can_access_key(self, key, access):
        for granted, pattern in self.key_patterns:
            if all(mode in granted for mode in access) and glob_match(pattern, key):
                return True
        return False

    def can_access_channel(self, channel, literal=False):
        if b"*" in self.channel_patterns:
            return True
        if literal:
            return channel in self.channel_patterns
        return any(glob_match(pattern, channel) for pattern in self.channel_patterns)

    def describe_commands(self):
        return " ".join(sign + target for sign, target in self.commands)

    def describe_keys(self):
        prefixes = {"rw": "~", "r": "%R~", "w": "%W~"}
        return " ".join(
            prefixes[access] + pattern.decode("utf-8", "replace")
            for access, pattern in self.key_patterns
        )

    def describe_channels(self):
        if not self.channel_patterns:
            return "resetchannels"
        return " ".join("&" + pattern.decode("utf-8", "replace") for pattern in self.channel_patterns)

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
