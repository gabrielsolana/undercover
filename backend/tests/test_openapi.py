from backend.tests.api_rules import check_api_rules


def test_every_operation_follows_the_api_rules(client):
    check_api_rules(client)
