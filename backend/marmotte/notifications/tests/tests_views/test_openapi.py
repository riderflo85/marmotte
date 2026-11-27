from typing import Any

from django.test import Client


def _schema_name(operation: dict[str, Any], status: str) -> str:
    """Return the name of the schema that an operation declares for a response status."""
    return operation["responses"][status]["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]


class TestNotificationsOpenApi:
    def test_documents_the_three_routes(self, client: Client) -> None:
        """The OpenAPI schema, which /api/docs displays, lists the three routes with their tag and response schema."""
        # WHEN
        response = client.get("/api/openapi.json")
        # THEN
        paths = response.json()["paths"]
        vapid_key = paths["/api/notifications/vapid-key"]
        subscriptions = paths["/api/notifications/subscriptions"]
        test = paths["/api/notifications/test"]
        assert response.status_code == 200
        assert (set(vapid_key), set(subscriptions), set(test)) == ({"get"}, {"post"}, {"post"})
        assert vapid_key["get"]["tags"] == subscriptions["post"]["tags"] == test["post"]["tags"] == ["notifications"]
        assert _schema_name(vapid_key["get"], "200") == "VapidKeyOut"
        assert _schema_name(subscriptions["post"], "200") == "SubscriptionOut"
        assert _schema_name(subscriptions["post"], "201") == "SubscriptionOut"
        assert _schema_name(test["post"], "200") == "TestNotificationOut"
