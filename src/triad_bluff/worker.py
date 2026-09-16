"""Bounded evaluation worker façade; scheduling/admission remain explicit."""

from __future__ import annotations

from .resources import HostAdmission


class Worker:
    def __init__(self, admission: HostAdmission | None = None) -> None:
        self.admission = admission or HostAdmission(1)

    def can_start(self) -> bool:
        return self.admission.acquire()

    def finish(self) -> None:
        self.admission.release()
