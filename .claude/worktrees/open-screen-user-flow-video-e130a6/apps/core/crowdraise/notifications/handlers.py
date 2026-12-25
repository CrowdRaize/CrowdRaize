"""Outbox handler: fans a `notification.requested` event out to the in-app, email and push channels."""

from functools import partial

from django.db import transaction

from crowdraise import events
from crowdraise.events.models import OutboxEvent
from crowdraise.notifications import services


@events.subscribe(services.REQUESTED)
def fan_out(event: OutboxEvent) -> None:
    from crowdraise.notifications.tasks import send_delivery

    for delivery_id in services.fan_out(event.payload):
        transaction.on_commit(partial(send_delivery.delay, delivery_id))
