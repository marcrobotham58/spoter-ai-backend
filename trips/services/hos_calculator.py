"""
HOS (Hours of Service) Calculator for property-carrying drivers.

Rules implemented (70-hr/8-day cycle, no adverse conditions):
  - 11-hour driving limit per shift
  - 14-hour on-duty window per shift (not extended by breaks)
  - 30-minute break required after 8 consecutive driving hours
  - 10-hour off-duty rest required between shifts (represented as 7h SB + 3h OD)
  - 70-hour/8-day cycle limit

Trip activities:
  - Pre-trip inspection: 30 min (on-duty not driving)
  - Pickup: 1 hour (on-duty not driving)
  - Dropoff: 1 hour (on-duty not driving)
  - Post-trip inspection: 1 hour (on-duty not driving)
  - Fueling stop: 15 min (on-duty not driving), inserted every 1,000 miles

Schedule starts at 08:00 on Day 0.
"""

from dataclasses import dataclass, field
from typing import List, Dict, Optional
import math


@dataclass
class TimeBlock:
    status: str  # 'off_duty' | 'sleeper_berth' | 'driving' | 'on_duty_not_driving'
    start_hour: float  # hours since midnight of that day (0.0–24.0)
    end_hour: float
    label: str = ""

    def duration(self) -> float:
        return self.end_hour - self.start_hour


@dataclass
class Remark:
    hour: float  # hour within the day
    location: str


@dataclass
class DayLog:
    day_index: int  # 0-based from trip start
    time_blocks: List[TimeBlock] = field(default_factory=list)
    total_miles: float = 0.0
    remarks: List[Remark] = field(default_factory=list)

    @property
    def hours_by_status(self) -> Dict[str, float]:
        totals: Dict[str, float] = {
            "off_duty": 0.0,
            "sleeper_berth": 0.0,
            "driving": 0.0,
            "on_duty_not_driving": 0.0,
        }
        for block in self.time_blocks:
            totals[block.status] += block.duration()
        return totals


class HOSScheduler:
    """Schedules a truck driver's trip according to FMCSA HOS rules."""

    TRIP_START_HOUR = 8.0  # driver begins at 08:00
    MAX_DRIVING_PER_SHIFT = 11.0
    MAX_ON_DUTY_WINDOW = 14.0
    MAX_CONSECUTIVE_DRIVING = 8.0
    MANDATORY_BREAK_DURATION = 0.5
    MANDATORY_REST_SB = 7.0
    MANDATORY_REST_OD = 3.0
    MAX_CYCLE_HOURS = 70.0
    FUEL_INTERVAL_MILES = 1000.0
    FUEL_STOP_DURATION = 0.25  # 15 minutes

    def __init__(self, current_cycle_used: float = 0.0):
        if current_cycle_used < 0 or current_cycle_used >= self.MAX_CYCLE_HOURS:
            raise ValueError(
                f"current_cycle_used must be between 0 and {self.MAX_CYCLE_HOURS - 1}"
            )
        self.cycle_used = current_cycle_used

        # Absolute time: hours from midnight of Day 0
        self.current_time: float = self.TRIP_START_HOUR

        # Shift counters (reset after 10-hr rest)
        self.shift_driving: float = 0.0
        self.shift_on_duty: float = 0.0
        self.consecutive_driving: float = 0.0

        # Miles tracking
        self.miles_since_fuel: float = 0.0

        # Per-day storage
        self._blocks: Dict[int, List[TimeBlock]] = {}
        self._miles: Dict[int, float] = {}
        self._remarks: Dict[int, List[Remark]] = {}

        # Add initial off-duty block before trip start
        self._write_block("off_duty", 0.0, self.TRIP_START_HOUR)

    # ------------------------------------------------------------------
    # Public scheduling API
    # ------------------------------------------------------------------

    def schedule_pre_trip(self, location: str) -> None:
        """30-minute pre-trip inspection (on-duty, not driving)."""
        self._on_duty(0.5, f"Pre-trip: {location}")
        self._add_remark(location)

    def schedule_pickup(self, location: str) -> None:
        """1-hour pickup (on-duty, not driving)."""
        self._on_duty(1.0, f"Pickup: {location}")
        self._add_remark(location)

    def schedule_dropoff(self, location: str) -> None:
        """1-hour drop-off (on-duty, not driving)."""
        self._on_duty(1.0, f"Dropoff: {location}")
        self._add_remark(location)

    def schedule_post_trip(self, location: str) -> None:
        """1-hour post-trip inspection (on-duty, not driving)."""
        self._on_duty(1.0, f"Post-trip: {location}")
        self._add_remark(location)

    def schedule_fuel_stop(self, location: str) -> None:
        """15-minute fuel stop (on-duty, not driving)."""
        self._on_duty(self.FUEL_STOP_DURATION, f"Fuel: {location}")
        self._add_remark(location)

    def schedule_drive_segment(
        self,
        duration_hours: float,
        distance_miles: float,
        from_location: str,
        to_location: str,
    ) -> None:
        """
        Schedule a driving segment with full HOS compliance.
        Automatically inserts mandatory breaks, rests, and fuel stops.
        """
        if duration_hours <= 0:
            return

        mph = distance_miles / duration_hours if duration_hours > 0 else 0.0
        remaining_hours = duration_hours

        while remaining_hours > 0.001:
            # --- Check if fuel is needed before driving further ---
            if self.miles_since_fuel >= self.FUEL_INTERVAL_MILES:
                self.schedule_fuel_stop(f"Mile {int(self._total_miles_driven())}")
                self.miles_since_fuel = 0.0

            # --- Check 8-hr consecutive driving limit ---
            if self.consecutive_driving >= self.MAX_CONSECUTIVE_DRIVING:
                self._take_mandatory_break()

            # --- Determine max driveable hours before next required stop ---
            hours_until_fuel = (
                (self.FUEL_INTERVAL_MILES - self.miles_since_fuel) / mph
                if mph > 0
                else float("inf")
            )

            max_drive = min(
                self.MAX_DRIVING_PER_SHIFT - self.shift_driving,
                self.MAX_ON_DUTY_WINDOW - self.shift_on_duty,
                self.MAX_CONSECUTIVE_DRIVING - self.consecutive_driving,
                self.MAX_CYCLE_HOURS - self.cycle_used,
                hours_until_fuel,
                remaining_hours,
            )

            if max_drive <= 0.001:
                # If the 70-hr cycle is the binding constraint, a rest won't help
                # (driver needs a 34-hour restart — beyond scope; stop driving).
                if self.MAX_CYCLE_HOURS - self.cycle_used <= 0.001:
                    return
                # Other HOS limit (11-hr driving / 14-hr window) — take mandatory rest
                self._take_mandatory_rest()
                continue

            # --- Drive ---
            miles_now = max_drive * mph
            self._write_block("driving", self.current_time, self.current_time + max_drive)
            self._accrue_day_miles(self.current_time, self.current_time + max_drive, mph)

            self.shift_driving += max_drive
            self.shift_on_duty += max_drive
            self.consecutive_driving += max_drive
            self.cycle_used += max_drive
            self.miles_since_fuel += miles_now
            self.current_time += max_drive
            remaining_hours -= max_drive

        self._add_remark(to_location)

    def get_logs(self) -> List[DayLog]:
        """Return finalized day logs, filling any time gaps with off-duty."""
        # Fill remaining hours of last active day with off-duty
        last_day = self._day_of(self.current_time)
        tail = self.current_time % 24
        if tail > 0.001:
            self._write_block("off_duty", self.current_time, (last_day + 1) * 24.0)

        max_day = max(self._blocks.keys()) if self._blocks else 0
        logs: List[DayLog] = []
        for d in range(max_day + 1):
            raw_blocks = self._blocks.get(d, [])
            filled = self._fill_gaps(raw_blocks)
            logs.append(
                DayLog(
                    day_index=d,
                    time_blocks=filled,
                    total_miles=round(self._miles.get(d, 0.0), 1),
                    remarks=self._remarks.get(d, []),
                )
            )
        return logs

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _day_of(self, abs_hour: float) -> int:
        return int(abs_hour // 24)

    def _hour_in_day(self, abs_hour: float) -> float:
        return abs_hour % 24

    def _total_miles_driven(self) -> float:
        return sum(self._miles.values())

    def _write_block(self, status: str, start_abs: float, end_abs: float, label: str = "") -> None:
        """Write a time block, splitting across midnight boundaries."""
        cur = start_abs
        while cur < end_abs - 0.0001:
            day = self._day_of(cur)
            next_midnight = (day + 1) * 24.0
            seg_end_abs = min(end_abs, next_midnight)

            day_start = round(cur % 24, 6)
            day_end = round(seg_end_abs % 24, 6) if seg_end_abs < next_midnight else 24.0

            if day not in self._blocks:
                self._blocks[day] = []
            blocks = self._blocks[day]

            # Merge with the previous block if same status
            if (
                blocks
                and blocks[-1].status == status
                and abs(blocks[-1].end_hour - day_start) < 0.0001
            ):
                blocks[-1].end_hour = round(day_end, 6)
            else:
                blocks.append(TimeBlock(status=status, start_hour=day_start, end_hour=day_end, label=label))

            cur = seg_end_abs

    def _accrue_day_miles(self, start_abs: float, end_abs: float, mph: float) -> None:
        cur = start_abs
        while cur < end_abs - 0.0001:
            day = self._day_of(cur)
            next_midnight = (day + 1) * 24.0
            seg_end = min(end_abs, next_midnight)
            hours = seg_end - cur
            if day not in self._miles:
                self._miles[day] = 0.0
            self._miles[day] += hours * mph
            cur = seg_end

    def _on_duty(self, duration: float, label: str = "") -> None:
        """Add on-duty (not driving) time, forcing rest if 14-hr window exceeded."""
        remaining = duration
        while remaining > 0.001:
            available = self.MAX_ON_DUTY_WINDOW - self.shift_on_duty
            if available <= 0.001:
                self._take_mandatory_rest()
                continue
            chunk = min(available, remaining)
            self._write_block("on_duty_not_driving", self.current_time, self.current_time + chunk, label)
            self.shift_on_duty += chunk
            self.cycle_used += chunk
            self.current_time += chunk
            remaining -= chunk

    def _take_mandatory_break(self) -> None:
        """Insert a 30-minute off-duty break (resets consecutive driving counter)."""
        self._write_block("off_duty", self.current_time, self.current_time + self.MANDATORY_BREAK_DURATION)
        self.current_time += self.MANDATORY_BREAK_DURATION
        self.consecutive_driving = 0.0
        # 14-hr window is NOT paused by a short break

    def _take_mandatory_rest(self) -> None:
        """Insert a 10-hour mandatory rest (7h Sleeper Berth + 3h Off Duty)."""
        sb_end = self.current_time + self.MANDATORY_REST_SB
        od_end = sb_end + self.MANDATORY_REST_OD
        self._write_block("sleeper_berth", self.current_time, sb_end)
        self._write_block("off_duty", sb_end, od_end)
        self.current_time = od_end

        # Reset shift counters
        self.shift_driving = 0.0
        self.shift_on_duty = 0.0
        self.consecutive_driving = 0.0

    def _add_remark(self, location: str) -> None:
        day = self._day_of(self.current_time)
        hour = round(self._hour_in_day(self.current_time), 4)
        if day not in self._remarks:
            self._remarks[day] = []
        # Avoid duplicate location entries
        if not self._remarks[day] or self._remarks[day][-1].location != location:
            self._remarks[day].append(Remark(hour=hour, location=location))

    @staticmethod
    def _fill_gaps(blocks: List[TimeBlock]) -> List[TimeBlock]:
        """Fill any gaps in a 24-hour day with off-duty blocks."""
        sorted_blocks = sorted(blocks, key=lambda b: b.start_hour)
        filled: List[TimeBlock] = []
        cursor = 0.0
        for block in sorted_blocks:
            if block.start_hour > cursor + 0.0001:
                filled.append(TimeBlock("off_duty", round(cursor, 4), round(block.start_hour, 4)))
            filled.append(block)
            cursor = block.end_hour
        if cursor < 24.0 - 0.0001:
            filled.append(TimeBlock("off_duty", round(cursor, 4), 24.0))
        return filled
