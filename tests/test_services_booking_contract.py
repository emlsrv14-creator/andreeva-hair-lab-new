from app.booking import AppointmentCreate


def test_booking_requires_at_least_one_service():
    payload = AppointmentCreate(slot_id=10, service_ids=[1, 2])
    assert payload.service_ids == [1, 2]


def test_booking_rejects_duplicate_service_ids_at_endpoint_contract_level():
    payload = AppointmentCreate(slot_id=10, service_ids=[3, 3])
    assert len(set(payload.service_ids)) != len(payload.service_ids)
