"""APScheduler integration: quarterly / annual review triggers + manual firing."""

from __future__ import annotations

from datetime import date

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .companion import now_iso, start_companion


async def fire_schedule_trigger(app, trigger_id: int, session_id: str):
    """Fire a schedule trigger once (idempotent per trigger per day)."""
    store = app.state.store
    trig = store.get_trigger(int(trigger_id))
    if trig is None or not trig.get("enabled"):
        return None
    store.touch_trigger(int(trigger_id))
    rule = trig.get("rule") or {}
    frequency = rule.get("frequency", "quarterly")
    trigger = {
        "trigger_type": "schedule",
        "event_description": f"定期复盘（{frequency}）",
        "rule": rule,
        "as_of": now_iso(),
    }
    dedupe_id = f"SCH-{trigger_id}-{date.today().isoformat()}"
    ok, info = start_companion(app, session_id, trigger, trigger_id=dedupe_id)
    return {"accepted": ok, **info}


class TriggerScheduler:
    def __init__(self, app):
        self.app = app
        self.scheduler = AsyncIOScheduler()
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self.scheduler.start()
        self._started = True
        for trig in self.app.state.store.list_triggers():
            if trig.get("enabled") and trig.get("kind") == "schedule":
                self.register(trig)

    def shutdown(self) -> None:
        if not self._started:
            return
        try:
            self.scheduler.shutdown(wait=False)
        except Exception:
            pass
        self._started = False

    def _build_trigger(self, rule: dict):
        interval = rule.get("interval_seconds")
        if interval:
            return IntervalTrigger(seconds=float(interval))
        frequency = rule.get("frequency", "quarterly")
        if frequency == "annual":
            return CronTrigger(month=1, day=1, hour=9, minute=0)
        return CronTrigger(month="1,4,7,10", day=1, hour=9, minute=0)

    def register(self, trig: dict) -> None:
        job_id = f"trigger-{trig['id']}"
        try:
            self.scheduler.remove_job(job_id)
        except Exception:
            pass
        try:
            trigger = self._build_trigger(trig.get("rule") or {})
        except Exception:
            return
        trigger_id = int(trig["id"])
        session_id = trig["session_id"]

        async def job():
            await fire_schedule_trigger(self.app, trigger_id, session_id)

        self.scheduler.add_job(job, trigger, id=job_id, replace_existing=True)

    def unregister(self, trigger_id: int) -> None:
        try:
            self.scheduler.remove_job(f"trigger-{int(trigger_id)}")
        except Exception:
            pass
