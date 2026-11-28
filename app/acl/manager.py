from app.acl.user import User

DEFAULT_USER = "default"


class AclManager:
    def __init__(self):
        self.users = {}
        default = self.get_or_create_user(DEFAULT_USER)
        default.enable()
        default.allow_any_password()
        default.allow_everything()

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

    def delete_user(self, username):
        if username == DEFAULT_USER:
            return False
        user = self.users.pop(username, None)
        if user is None:
            return False
        user.reset()
        return True

    def initial_user(self):
        default = self.default_user
        if default.enabled and default.has_flag("nopass"):
            return default
        return None

    def authenticate(self, username, password):
        user = self.find_user(username)
        if user is None or not user.enabled or not user.validate_password(password):
            return None
        return user
