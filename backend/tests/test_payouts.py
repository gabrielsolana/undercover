import sqlite3
from contextlib import closing

import pytest

from backend.models import Line, PayoutRequest
from backend.payouts import work_out_payout

PREMIUM = {
    "plan": "premium",
    "add_ons": [],
    "travelers": ["Ann", "Ben"],
    "trip": {"trip_cost": 3400.0},
}
LIMIT = 1000.0


def line(description, amount, kind="item", **extra):
    fields = {"quantity": 1, "nights": 0, "hours": 0} | extra
    return Line.model_validate(
        {"description": description, "amount": amount, "kind": kind} | fields
    )


def payout(benefit, lines, paid_by_others=0.0, policy=PREMIUM):
    request = PayoutRequest(benefit=benefit, lines=lines, paid_by_others=paid_by_others)
    return work_out_payout(policy, request, LIMIT)


def steps(result):
    return [(entry.step, entry.amount) for entry in result.calculation]


CLM_1011_LINES = [
    line("Hard-shell suitcase", 260),
    line("Suit: dinner jacket and trousers", 480),
    line("Camera body with its lens", 520, "electronics"),
    line("Black oxford dress shoes", 230),
    line("Four dress shirts", 340, quantity=4),
    line("Silver cufflinks", 120),
]


def test_a_lost_suitcase_with_sets_and_a_carrier_payment():
    result = payout("baggage", CLM_1011_LINES, paid_by_others=350)
    assert steps(result) == [
        ("Hard-shell suitcase", 260),
        ("Suit: dinner jacket and trousers, limited to $300.00", 300),
        ("Camera body with its lens, limited to $300.00", 300),
        ("Black oxford dress shoes", 230),
        ("Four dress shirts", 340),
        ("Silver cufflinks", 120),
        ("Less what others have paid or refunded", -350),
        ("Less the deductible", -50),
    ]
    assert result.payout == 1150
    assert result.needs_sign_off


def test_electronics_plus_raises_the_limit_for_electronics_only():
    plus = PREMIUM | {"add_ons": ["electronics_plus"]}
    lines = [line("Laptop", 1500, "electronics"), line("Headphones", 400)]
    assert steps(payout("baggage", lines, policy=plus))[:2] == [
        ("Laptop, limited to $1,200.00", 1200),
        ("Headphones, limited to $300.00", 300),
    ]


def test_cash_is_paid_up_to_100_in_all():
    lines = [
        line("Cash in the wallet", 180, "cash"),
        line("Cash in the bag", 70, "cash"),
    ]
    assert steps(payout("baggage", lines)) == [
        ("Cash, up to $100 in all", 100),
        ("Less the deductible", -50),
    ]


@pytest.mark.parametrize(
    ("travelers", "limit"), [(["Ann", "Ben"], 700), (["A"] * 3, 1400)]
)
def test_a_hotel_is_paid_per_room_and_night(travelers, limit):
    policy = PREMIUM | {"travelers": travelers}
    result = payout(
        "trip_delay", [line("Hotel", 2000, "hotel", nights=2)], policy=policy
    )
    assert steps(result)[0] == (f"Hotel, limited to ${limit:,.2f}", limit)


def test_meals_without_receipts_are_paid_per_traveler_and_day():
    meals = line("Meals", 500, "meals_without_receipts", hours=30)
    assert payout("trip_delay", [meals]).payout == 35 * 2 * 2


def test_the_deductible_only_applies_to_some_benefits():
    assert payout("trip_delay", [line("Taxi", 80, "expense")]).payout == 80
    assert payout("emergency_medical", [line("Clinic", 80, "expense")]).payout == 30


def test_the_payout_stops_at_the_benefit_maximum():
    lines = [line(f"Item {n}", 300) for n in range(7)]
    result = payout("baggage", lines)
    assert steps(result)[-1] == ("Less the amount over the maximum of $1,500", -550)
    assert result.payout == 1500


def test_a_trip_is_capped_at_its_cost():
    result = payout("trip_cancellation", [line("Prepaid tour", 4000, "expense")])
    assert result.payout == 3400


def test_the_payout_never_goes_below_zero():
    result = payout("trip_delay", [line("Taxi", 100, "expense")], paid_by_others=150)
    assert steps(result)[-1] == ("Nothing is left to pay", 50)
    assert result.payout == 0
    assert not result.needs_sign_off


def calculate(client, claim_id, lines, paid_by_others=350):
    return client.post(
        f"/api/claims/{claim_id}/payout",
        json={
            "benefit": "baggage",
            "lines": [entry.model_dump() for entry in lines],
            "paid_by_others": paid_by_others,
        },
    )


def test_calculate_payout_on_a_claims_policy(client, database):
    response = calculate(client, "CLM-1011", CLM_1011_LINES)
    assert response.status_code == 200
    assert response.json()["payout"] == 1150
    assert response.json()["needs_sign_off"]

    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE settings SET payout_approval_limit = 2000")
    assert not calculate(client, "CLM-1011", CLM_1011_LINES).json()["needs_sign_off"]


def test_calculate_payout_refusals(client):
    assert calculate(client, "CLM-9999", CLM_1011_LINES).status_code == 404
    good = CLM_1011_LINES[0].model_dump()
    for bad in (
        good | {"kind": "jewelry"},
        good | {"quantity": 0},
        {key: value for key, value in good.items() if key != "hours"},
    ):
        response = client.post(
            "/api/claims/CLM-1011/payout",
            json={"benefit": "baggage", "lines": [bad], "paid_by_others": 0},
        )
        assert response.status_code == 422, bad
    response = client.post(
        "/api/claims/CLM-1011/payout",
        json={"benefit": "lottery", "lines": [good], "paid_by_others": 0},
    )
    assert response.status_code == 422
