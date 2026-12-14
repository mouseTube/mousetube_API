"""The log file of the audit trail: one per month, the old ones removed, by the application itself
(nothing to set up on the server)."""

import contextlib
import glob
import logging
import os
import time


class MonthlyFileHandler(logging.FileHandler):
    """<directory>/audit-YYYY-MM.log, the last `months` months kept. No file is ever renamed, so
    several processes (gunicorn workers, Celery) can write it."""

    def __init__(self, directory, prefix="audit", months=12):
        self.directory, self.prefix, self.months = str(directory), prefix, months
        self.month = None
        super().__init__(self._path("current"), encoding="utf-8", delay=True)

    def _path(self, month):
        return os.path.abspath(
            os.path.join(self.directory, f"{self.prefix}-{month}.log")
        )

    def emit(self, record):
        month = time.strftime("%Y-%m", time.localtime(record.created))
        if month != self.month:
            self.month = month
            self.close()
            self.baseFilename = self._path(month)
            self._remove_old(month)
        super().emit(record)

    def _remove_old(self, month):
        year, number = map(int, month.split("-"))
        year, number = divmod(year * 12 + number - self.months, 12)
        oldest = self._path(f"{year}-{number + 1:02}")
        for path in glob.glob(self._path("????-??")):
            if path < oldest:
                # OSError: another process was first; the event must be written anyway
                with contextlib.suppress(OSError):
                    os.remove(path)
