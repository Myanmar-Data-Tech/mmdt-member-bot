"""Temporary demo event data for the Telegram /events flow."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Event:
    id: str
    title: str
    starts_on: date
    location: str
    description: str
    registration_url: str


def dummy_events(today: date | None = None) -> tuple[Event, ...]:
    """Return sample events with dates relative to today for safe local testing."""
    today = today or date.today()
    # Deliberately not date-sorted: the listing must sort by the nearest event.
    return (
        Event(
            id="data-session",
            title="Demo Data Community Session",
            starts_on=today + timedelta(days=14),
            location="Online",
            description="A sample event for testing the event details and registration flow.",
            registration_url="https://example.invalid/register/data-session",
        ),
        Event(
            id="python-workshop",
            title="Demo Python Workshop",
            starts_on=today + timedelta(days=3),
            location="Yangon",
            description="A sample hands-on workshop. This is placeholder event content.",
            registration_url="https://example.invalid/register/python-workshop",
        ),
        Event(
            id="community-meetup",
            title="Demo Community Meetup",
            starts_on=today + timedelta(days=30),
            location="Mandalay",
            description="A sample meetup for testing upcoming-event ordering.",
            registration_url="https://example.invalid/register/community-meetup",
        ),
    )


def upcoming_events(events: tuple[Event, ...], today: date | None = None) -> tuple[Event, ...]:
    """Return events occurring today or later, nearest first."""
    today = today or date.today()
    return tuple(sorted(
        (event for event in events if event.starts_on >= today),
        key=lambda event: (event.starts_on, event.id),
    ))


def find_event(events: tuple[Event, ...], event_id: str) -> Event | None:
    return next((event for event in events if event.id == event_id), None)
