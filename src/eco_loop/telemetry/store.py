"""In-memory + SQLite-persisted store for per-timestep telemetry.

In-memory (a bounded deque per run_id) serves fast reads for the live
dashboard/API. SQLite persists the full history for post-run analysis (the
baseline-vs-AI savings comparison) and survives process restarts.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections import defaultdict, deque
from datetime import datetime, timezone

from eco_loop.agent.decision import ControlDecision
from eco_loop.config import TelemetrySettings
from eco_loop.energyplus.points import ControlAction, SensorReading
from eco_loop.telemetry.models import DecisionRecord, TelemetryRecord

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS telemetry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    sim_time_hours REAL NOT NULL,
    zone_air_temp_c REAL NOT NULL,
    zone_pmv REAL NOT NULL,
    outdoor_air_temp_c REAL NOT NULL,
    electricity_facility_j REAL NOT NULL,
    district_heating_facility_j REAL NOT NULL,
    district_cooling_facility_j REAL NOT NULL,
    heating_setpoint_c REAL,
    cooling_setpoint_c REAL
);
CREATE INDEX IF NOT EXISTS idx_telemetry_run_id ON telemetry(run_id, id);

CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    sim_time_hours REAL NOT NULL,
    heating_setpoint_c REAL NOT NULL,
    cooling_setpoint_c REAL NOT NULL,
    rationale TEXT NOT NULL,
    is_fallback INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_decisions_run_id ON decisions(run_id, id);
"""

_SELECT_COLUMNS = """run_id, recorded_at, sim_time_hours, zone_air_temp_c, zone_pmv,
    outdoor_air_temp_c, electricity_facility_j, district_heating_facility_j,
    district_cooling_facility_j, heating_setpoint_c, cooling_setpoint_c"""

_DECISION_COLUMNS = """run_id, recorded_at, sim_time_hours, heating_setpoint_c,
    cooling_setpoint_c, rationale, is_fallback"""


class TelemetryStore:
    """Records every timestep reading + any control action taken."""

    _COMMIT_BATCH_SIZE = 50

    def __init__(self, settings: TelemetrySettings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._recent: dict[str, deque[TelemetryRecord]] = defaultdict(
            lambda: deque(maxlen=settings.in_memory_maxlen)
        )
        self._uncommitted = 0

        settings.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(settings.db_path), check_same_thread=False)
        with self._lock:
            # A full annual run is ~50k timesteps; committing (fsync) every
            # single insert made that take minutes instead of seconds,
            # especially over a bind-mounted volume. WAL + batched commits
            # keep writes durable-enough without serializing on disk sync
            # every timestep.
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def record(
        self, run_id: str, reading: SensorReading, action: ControlAction | None
    ) -> TelemetryRecord:
        record = TelemetryRecord(
            run_id=run_id,
            recorded_at=datetime.now(timezone.utc).isoformat(),
            sim_time_hours=reading.sim_time_hours,
            zone_air_temp_c=reading.zone_air_temp_c,
            zone_pmv=reading.zone_pmv,
            outdoor_air_temp_c=reading.outdoor_air_temp_c,
            electricity_facility_j=reading.electricity_facility_j,
            district_heating_facility_j=reading.district_heating_facility_j,
            district_cooling_facility_j=reading.district_cooling_facility_j,
            heating_setpoint_c=action.heating_setpoint_c if action else None,
            cooling_setpoint_c=action.cooling_setpoint_c if action else None,
        )

        self._recent[run_id].append(record)

        with self._lock:
            self._conn.execute(
                f"INSERT INTO telemetry ({_SELECT_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.run_id,
                    record.recorded_at,
                    record.sim_time_hours,
                    record.zone_air_temp_c,
                    record.zone_pmv,
                    record.outdoor_air_temp_c,
                    record.electricity_facility_j,
                    record.district_heating_facility_j,
                    record.district_cooling_facility_j,
                    record.heating_setpoint_c,
                    record.cooling_setpoint_c,
                ),
            )
            self._uncommitted += 1
            if self._uncommitted >= self._COMMIT_BATCH_SIZE:
                self._conn.commit()
                self._uncommitted = 0

        return record

    def record_decision(self, run_id: str, sim_time_hours: float, decision: ControlDecision) -> DecisionRecord:
        """Persist one LLM reasoning cycle. Rare enough (per reasoning interval, not per
        timestep) that we commit immediately rather than batching."""
        record = DecisionRecord(
            run_id=run_id,
            recorded_at=datetime.now(timezone.utc).isoformat(),
            sim_time_hours=sim_time_hours,
            heating_setpoint_c=decision.heating_setpoint_c,
            cooling_setpoint_c=decision.cooling_setpoint_c,
            rationale=decision.rationale,
            is_fallback=decision.is_fallback,
        )
        with self._lock:
            self._conn.execute(
                f"INSERT INTO decisions ({_DECISION_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    record.run_id,
                    record.recorded_at,
                    record.sim_time_hours,
                    record.heating_setpoint_c,
                    record.cooling_setpoint_c,
                    record.rationale,
                    int(record.is_fallback),
                ),
            )
            self._conn.commit()
        return record

    def get_decisions(self, run_id: str, limit: int = 10_000) -> list[DecisionRecord]:
        with self._lock:
            cursor = self._conn.execute(
                f"SELECT {_DECISION_COLUMNS} FROM decisions WHERE run_id = ? ORDER BY id ASC LIMIT ?",
                (run_id, limit),
            )
            rows = cursor.fetchall()
        return [
            DecisionRecord(
                run_id=row[0],
                recorded_at=row[1],
                sim_time_hours=row[2],
                heating_setpoint_c=row[3],
                cooling_setpoint_c=row[4],
                rationale=row[5],
                is_fallback=bool(row[6]),
            )
            for row in rows
        ]

    def flush(self) -> None:
        """Force-commit any buffered writes (e.g. before reading from another process)."""
        with self._lock:
            if self._uncommitted:
                self._conn.commit()
                self._uncommitted = 0

    def get_recent(self, run_id: str, limit: int = 100) -> list[TelemetryRecord]:
        """Fast, in-memory: the most recent `limit` readings for a run."""
        return list(self._recent.get(run_id, ()))[-limit:]

    def get_history(self, run_id: str, limit: int = 1000, offset: int = 0) -> list[TelemetryRecord]:
        """Full persisted history for a run, oldest first, paginated."""
        with self._lock:
            cursor = self._conn.execute(
                f"SELECT {_SELECT_COLUMNS} FROM telemetry WHERE run_id = ? "
                "ORDER BY id ASC LIMIT ? OFFSET ?",
                (run_id, limit, offset),
            )
            rows = cursor.fetchall()
        return [TelemetryRecord(*row) for row in rows]

    def list_runs(self) -> list[str]:
        with self._lock:
            cursor = self._conn.execute("SELECT DISTINCT run_id FROM telemetry ORDER BY run_id")
            return [row[0] for row in cursor.fetchall()]

    def latest(self, run_id: str) -> TelemetryRecord | None:
        recent = self._recent.get(run_id)
        if recent:
            return recent[-1]
        with self._lock:
            cursor = self._conn.execute(
                f"SELECT {_SELECT_COLUMNS} FROM telemetry WHERE run_id = ? ORDER BY id DESC LIMIT 1",
                (run_id,),
            )
            row = cursor.fetchone()
        return TelemetryRecord(*row) if row else None

    def close(self) -> None:
        self.flush()
        with self._lock:
            self._conn.close()
