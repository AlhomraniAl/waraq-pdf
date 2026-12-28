"""PDF engine. No module in this package knows about the user interface."""


class PdfError(Exception):
    """An error whose message is written for the person using the app."""


class NeedPassword(PdfError):
    pass


class Cancelled(Exception):
    pass
