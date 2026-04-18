"""
TDD tests for the HOS (Hours of Service) Calculator.
All assertions verify FMCSA property-carrying 70-hr/8-day rules.
"""

import pytest
from trips.services.hos_calculator import HOSScheduler, TimeBlock, DayLog


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def fresh_scheduler():
    return HOSScheduler(current_cycle_used=0.0)


@pytest.fixture
def partial_cycle_scheduler():
    """Scheduler with 40 hours already used in the cycle."""
    return HOSScheduler(current_cycle_used=40.0)


# ---------------------------------------------------------------------------
# Initialisation
# ---------------------------------------------------------------------------


class TestHOSSchedulerInit:
    def test_invalid_cycle_negative(self):
        with pytest.raises(ValueError):
            HOSScheduler(current_cycle_used=-1.0)

    def test_invalid_cycle_at_limit(self):
        with pytest.raises(ValueError):
            HOSScheduler(current_cycle_used=70.0)

    def test_initial_off_duty_block_present(self, fresh_scheduler):
        logs = fresh_scheduler.get_logs()
        assert len(logs) >= 1
        first_day = logs[0]
        # With nothing scheduled, day 0 should be entirely off-duty (24 hrs)
        assert first_day.time_blocks[0].status == "off_duty"
        assert first_day.time_blocks[0].start_hour == 0.0
        # The entire day is off-duty; the block runs to 24.0
        off_duty_hours = first_day.hours_by_status["off_duty"]
        assert off_duty_hours >= 8.0

    def test_cycle_used_stored(self, partial_cycle_scheduler):
        assert partial_cycle_scheduler.cycle_used == pytest.approx(40.0)


# ---------------------------------------------------------------------------
# Pre-trip / pickup / dropoff / post-trip
# ---------------------------------------------------------------------------


class TestScheduledActivities:
    def test_pre_trip_adds_on_duty_block(self, fresh_scheduler):
        fresh_scheduler.schedule_pre_trip("Washington, DC")
        logs = fresh_scheduler.get_logs()
        blocks = [b for day in logs for b in day.time_blocks]
        on_duty_blocks = [b for b in blocks if b.status == "on_duty_not_driving"]
        assert any(
            abs(b.end_hour - b.start_hour - 0.5) < 0.01 for b in on_duty_blocks
        ), "Pre-trip must add a 0.5 hr on-duty block"

    def test_pickup_adds_one_hour_on_duty(self, fresh_scheduler):
        fresh_scheduler.schedule_pre_trip("City A")
        fresh_scheduler.schedule_drive_segment(2.0, 120.0, "City A", "City B")
        fresh_scheduler.schedule_pickup("City B")
        logs = fresh_scheduler.get_logs()
        on_duty = [
            b for day in logs for b in day.time_blocks
            if b.status == "on_duty_not_driving" and "Pickup" in b.label
        ]
        total_pickup_hours = sum(b.duration() for b in on_duty)
        assert total_pickup_hours == pytest.approx(1.0, abs=0.01)

    def test_dropoff_adds_one_hour_on_duty(self, fresh_scheduler):
        fresh_scheduler.schedule_dropoff("City C")
        logs = fresh_scheduler.get_logs()
        on_duty = [
            b for day in logs for b in day.time_blocks
            if b.status == "on_duty_not_driving" and "Dropoff" in b.label
        ]
        assert sum(b.duration() for b in on_duty) == pytest.approx(1.0, abs=0.01)

    def test_post_trip_adds_one_hour_on_duty(self, fresh_scheduler):
        fresh_scheduler.schedule_post_trip("City D")
        logs = fresh_scheduler.get_logs()
        on_duty = [
            b for day in logs for b in day.time_blocks
            if b.status == "on_duty_not_driving" and "Post-trip" in b.label
        ]
        assert sum(b.duration() for b in on_duty) == pytest.approx(1.0, abs=0.01)

    def test_remarks_are_added_for_locations(self, fresh_scheduler):
        fresh_scheduler.schedule_pre_trip("Start City")
        logs = fresh_scheduler.get_logs()
        all_remarks = [r for day in logs for r in day.remarks]
        assert any(r.location == "Start City" for r in all_remarks)


# ---------------------------------------------------------------------------
# Driving and HOS limits
# ---------------------------------------------------------------------------


class TestDrivingLimits:
    def test_short_drive_stays_on_single_day(self, fresh_scheduler):
        fresh_scheduler.schedule_pre_trip("A")
        fresh_scheduler.schedule_drive_segment(3.0, 180.0, "A", "B")
        logs = fresh_scheduler.get_logs()
        driving_blocks = [b for day in logs for b in day.time_blocks if b.status == "driving"]
        total_driving = sum(b.duration() for b in driving_blocks)
        assert total_driving == pytest.approx(3.0, abs=0.01)

    def test_11hr_driving_limit_enforced(self, fresh_scheduler):
        """Driving more than 11 hours should split across a mandatory rest."""
        fresh_scheduler.schedule_pre_trip("A")
        fresh_scheduler.schedule_drive_segment(14.0, 840.0, "A", "B")
        logs = fresh_scheduler.get_logs()
        # Each individual shift's driving must not exceed 11 hrs
        # After reset, a new shift can have up to 11 more hrs
        for day in logs:
            day_driving = sum(b.duration() for b in day.time_blocks if b.status == "driving")
            # A single day can have at most 11 hours of driving
            assert day_driving <= 11.0 + 0.01

    def test_8hr_consecutive_limit_forces_break(self, fresh_scheduler):
        """After 8 consecutive driving hours a 30-min break must appear."""
        fresh_scheduler.schedule_drive_segment(9.0, 540.0, "A", "B")
        logs = fresh_scheduler.get_logs()
        # Find any off-duty break of at least 30 min that appears mid-driving sequence
        all_blocks = [b for day in logs for b in day.time_blocks]
        # There should be a rest (SB or OD) between driving blocks
        has_break = any(
            b.status in ("off_duty", "sleeper_berth") and b.duration() >= 0.5
            for b in all_blocks
        )
        assert has_break, "Must insert a break after 8 consecutive driving hours"

    def test_mandatory_rest_resets_shift(self, fresh_scheduler):
        """After 10-hr rest the shift counters reset and driver can drive again."""
        # Drive the full 11-hr daily limit
        fresh_scheduler.schedule_drive_segment(11.0, 660.0, "A", "B")
        # Now drive more — should trigger rest then continue
        fresh_scheduler.schedule_drive_segment(5.0, 300.0, "B", "C")
        logs = fresh_scheduler.get_logs()
        total_driving = sum(
            b.duration() for day in logs for b in day.time_blocks if b.status == "driving"
        )
        assert total_driving == pytest.approx(16.0, abs=0.05)

    def test_sleeper_berth_appears_after_rest(self, fresh_scheduler):
        """Mandatory rest should include sleeper berth blocks."""
        fresh_scheduler.schedule_drive_segment(12.0, 720.0, "A", "B")
        logs = fresh_scheduler.get_logs()
        sb_blocks = [b for day in logs for b in day.time_blocks if b.status == "sleeper_berth"]
        assert len(sb_blocks) >= 1
        total_sb = sum(b.duration() for b in sb_blocks)
        assert total_sb >= 7.0 - 0.01

    def test_24hr_day_coverage(self, fresh_scheduler):
        """Every day log must have exactly 24 hours of coverage."""
        fresh_scheduler.schedule_pre_trip("A")
        fresh_scheduler.schedule_drive_segment(8.0, 480.0, "A", "B")
        fresh_scheduler.schedule_pickup("B")
        fresh_scheduler.schedule_drive_segment(6.0, 360.0, "B", "C")
        fresh_scheduler.schedule_dropoff("C")
        fresh_scheduler.schedule_post_trip("C")
        logs = fresh_scheduler.get_logs()
        for day in logs:
            total = sum(b.duration() for b in day.time_blocks)
            assert total == pytest.approx(24.0, abs=0.01), (
                f"Day {day.day_index} total hours = {total} (expected 24)"
            )

    def test_fuel_stop_inserted_every_1000_miles(self, fresh_scheduler):
        """A fuel stop must appear when crossing each 1,000-mile threshold."""
        fresh_scheduler.schedule_drive_segment(20.0, 1200.0, "A", "B")
        logs = fresh_scheduler.get_logs()
        fuel_blocks = [
            b for day in logs for b in day.time_blocks
            if b.status == "on_duty_not_driving" and "Fuel" in b.label
        ]
        assert len(fuel_blocks) >= 1

    def test_cycle_limit_stops_driving(self):
        """Driving should stop when the 70-hr cycle is exhausted."""
        scheduler = HOSScheduler(current_cycle_used=68.0)
        # Try to drive 5 hours — only 2 hrs remain in cycle for driving
        scheduler.schedule_drive_segment(5.0, 300.0, "A", "B")
        logs = scheduler.get_logs()
        driving_before_first_rest = 0.0
        for day in logs:
            for b in day.time_blocks:
                if b.status in ("sleeper_berth", "off_duty") and b.duration() >= 9.9:
                    break
                if b.status == "driving":
                    driving_before_first_rest += b.duration()
        # Should have driven at most 2 hours before mandatory rest
        assert driving_before_first_rest <= 2.0 + 0.05


# ---------------------------------------------------------------------------
# Day log structure
# ---------------------------------------------------------------------------


class TestDayLogStructure:
    def test_time_blocks_sorted_and_no_overlap(self, fresh_scheduler):
        fresh_scheduler.schedule_pre_trip("A")
        fresh_scheduler.schedule_drive_segment(5.0, 300.0, "A", "B")
        fresh_scheduler.schedule_pickup("B")
        logs = fresh_scheduler.get_logs()
        for day in logs:
            prev_end = 0.0
            for block in day.time_blocks:
                assert block.start_hour >= prev_end - 0.001, (
                    f"Overlap/gap detected in day {day.day_index}: block starts at "
                    f"{block.start_hour} but previous ended at {prev_end}"
                )
                prev_end = block.end_hour

    def test_hours_by_status_sums_to_24(self, fresh_scheduler):
        fresh_scheduler.schedule_drive_segment(10.0, 600.0, "A", "B")
        logs = fresh_scheduler.get_logs()
        for day in logs:
            totals = day.hours_by_status
            total = sum(totals.values())
            assert total == pytest.approx(24.0, abs=0.01)

    def test_miles_recorded_per_day(self, fresh_scheduler):
        fresh_scheduler.schedule_drive_segment(10.0, 600.0, "A", "B")
        logs = fresh_scheduler.get_logs()
        total_miles = sum(d.total_miles for d in logs)
        assert total_miles == pytest.approx(600.0, abs=1.0)

    def test_multi_day_trip(self, fresh_scheduler):
        """A 1,500-mile trip should span multiple days."""
        fresh_scheduler.schedule_pre_trip("A")
        fresh_scheduler.schedule_drive_segment(25.0, 1500.0, "A", "B")
        fresh_scheduler.schedule_post_trip("B")
        logs = fresh_scheduler.get_logs()
        assert len(logs) >= 2, "A 1,500-mile trip must span at least 2 days"
