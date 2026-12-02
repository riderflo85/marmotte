from typing import Any

from django.test import Client


def _schema_name(operation: dict[str, Any], status: str) -> str:
    """Return the name of the schema that an operation declares for a response status."""
    return operation["responses"][status]["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]


class TestModesOpenApi:
    def test_documents_the_three_routes(self, client: Client) -> None:
        """The OpenAPI schema, which /api/docs displays, lists the three routes of the modes with their schemas."""
        # WHEN
        response = client.get("/api/openapi.json")
        # THEN
        paths = response.json()["paths"]
        assert response.status_code == 200
        for route in ("/api/modes/sieste", "/api/modes/silent", "/api/modes/end"):
            operation = paths[route]["post"]
            assert set(paths[route]) == {"post"}
            assert operation["tags"] == ["modes"]
            assert [_schema_name(operation, status) for status in ("200", "409")] == ["StateOut", "ErrorOut"]

    def test_documents_the_bounds_of_the_countdown(self, client: Client) -> None:
        """The body of the Sieste takes a countdown of 5 to 300 seconds, or none for the setting of the parents."""
        # WHEN
        schemas = client.get("/api/openapi.json").json()["components"]["schemas"]
        # THEN
        countdown = schemas["SiesteIn"]["properties"]["countdown_s"]
        assert {"type": "integer", "minimum": 5, "maximum": 300} in countdown["anyOf"]
        assert {"type": "null"} in countdown["anyOf"]
