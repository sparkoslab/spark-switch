"""Spark Switch: one address for all your local AI models. Your apps keep it, whatever model runs behind it."""
__version__ = "1.0.0"


class Problem(Exception):
    """Something the person should read. `code` is the HTTP status it becomes on the page."""

    def __init__(self, text, code=400):
        super().__init__(text)
        self.code = code
