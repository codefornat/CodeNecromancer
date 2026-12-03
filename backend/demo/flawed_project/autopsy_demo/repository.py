from . import service
from .models import Record
from .missing_adapter import load


def fetch():
    return Record()
