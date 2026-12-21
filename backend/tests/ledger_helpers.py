from tests.helpers import headers


def capture(client, token, payment_id):
    return client.post(f"/api/v1/payments/{payment_id}/capture", headers=headers(token))


def refund(client, token, payment_id):
    return client.post(f"/api/v1/payments/{payment_id}/refund", headers=headers(token))


def reconciliation(client, admin_token):
    response = client.get("/api/v1/admin/reconciliation", headers=headers(admin_token))
    assert response.status_code == 200, response.text
    return response.json()


def assert_consistent(client, admin_token):
    body = reconciliation(client, admin_token)
    assert body["consistent"] is True, body
