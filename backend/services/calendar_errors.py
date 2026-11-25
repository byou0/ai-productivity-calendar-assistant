"""Safe errors shared by OAuth, the Google adapter, and Calendar services."""


class CalendarFailure(Exception):
    def __init__(self, status, code, message, retryable=False, retry_after=None):
        self.status, self.code, self.message = status, code, message
        self.retryable, self.retry_after = retryable, retry_after
        super().__init__(message)
