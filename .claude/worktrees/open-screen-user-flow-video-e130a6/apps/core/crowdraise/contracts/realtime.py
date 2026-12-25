"""Contract state push (CNTR-F03). One message to the contract channel and both parties' dashboard channels."""

from crowdraise.contracts.models import Contract
from crowdraise.platform import rt

MESSAGE_TYPE = "contract.state"


def publish_contract_state(contract: Contract) -> None:
    """Small, private-data-free message; `status_version` is the ordering key (clients refetch on a gap)."""
    ts = contract.updated_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    data: dict[str, object] = {
        "type": MESSAGE_TYPE,
        "contract_id": str(contract.pk),
        "status": contract.status,
        "status_version": contract.status_version,
        "on_hold": contract.on_hold,
        "ts": ts,
    }
    for channel in (
        f"contract:{contract.pk}",
        f"dashboard:{contract.founder_id}",
        f"dashboard:{contract.investor_id}",
    ):
        rt.publish(channel, MESSAGE_TYPE, data)
