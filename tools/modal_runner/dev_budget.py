"""Persistent GPU wall-time accounting for Modal development."""

import time

from tools.bfcl_recovery_v1.run import read, write_evidence

CHECKPOINT_SECONDS = 300
FUNCTION_TIMEOUT = 4 * 3600
# Leave time for an in-flight request, server shutdown, and the final commit.
SESSION_LIMIT_SECONDS = FUNCTION_TIMEOUT - 180


class CollectionStopped(Exception):
    """A handled stop with a resumable checkpoint."""


class DevBudget:
    def __init__(self, path, dev_projected_seconds, commit, *, started=None, clock=time.monotonic):
        self.path = path
        self.commit = commit
        self.clock = clock
        self.started = clock() if started is None else started
        self.last_commit = self.started
        self.limit = 1.25 * dev_projected_seconds
        self.previous = read(path)["cumulative_gpu_seconds"] if path.exists() else 0.0

    @property
    def seconds(self):
        return self.previous + self.clock() - self.started

    def checkpoint(self, *, force=False, status="running"):
        if force or self.clock() - self.last_commit >= CHECKPOINT_SECONDS:
            write_evidence(self.path, {
                "cumulative_gpu_seconds": self.seconds,
                "limit_seconds": self.limit,
                "status": status,
            })
            self.commit()
            self.last_commit = self.clock()

    def check(self):
        if self.seconds >= self.limit:
            raise CollectionStopped("budget_stop")
        if self.clock() - self.started >= SESSION_LIMIT_SECONDS:
            raise CollectionStopped("session_pause")
        self.checkpoint()
