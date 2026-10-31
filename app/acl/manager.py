from app.acl.user import User

DEFAULT_USER = "default"


class AclManager:
    def __init__(self):
        self.users = {}
        default = self.get_or_create_user(DEFAULT_USER)
        default.enable()
        default.allow_any_password()

    @property
    def default_user(self):
        return self.users[DEFAULT_USER]

    def find_user(self, username):
        return self.users.get(username)

    def get_or_create_user(self, username):
        user = self.users.get(username)
        if user is None:
            user = User(username)
            self.users[username] = user
        return user
