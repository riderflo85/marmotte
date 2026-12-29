from typing import Any

from django.test import Client


def _schema_name(operation: dict[str, Any], status: str) -> str:
    """Return the name of the schema that an operation declares for a response status."""
    return operation["responses"][status]["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]


class TestStatusOpenApi:
    def test_documents_the_routes(self, client: Client) -> None:
        """The OpenAPI schema, which /api/docs displays, lists the state, the noise test and the camera routes."""
        # WHEN
        response = client.get("/api/openapi.json")
        # THEN
        paths = response.json()["paths"]
        state = paths["/api/state"]["get"]
        mic_test = paths["/api/mic-test"]["post"]
        camera = paths["/api/camera/accept-failure"]["post"]
        assert response.status_code == 200
        assert state["tags"] == mic_test["tags"] == camera["tags"] == ["status"]
        assert _schema_name(state, "200") == "StateOut"
        assert [_schema_name(mic_test, status) for status in ("202", "409", "503")] == [
            "StateOut",
            "ErrorOut",
            "ErrorOut",
        ]
        assert [_schema_name(camera, status) for status in ("200", "409")] == ["StateOut", "ErrorOut"]

    def test_documents_the_state(self, client: Client) -> None:
        """The state lists its fields, with the nested objects (micro, camera, climate, repair and the others)."""
        # WHEN
        schemas = client.get("/api/openapi.json").json()["components"]["schemas"]
        # THEN
        assert set(schemas["StateOut"]["properties"]) == {
            "mode",
            "service",
            "countdown_remaining_s",
            "startup_remaining_s",
            "mic",
            "mic_test",
            "camera",
            "network",
            "certificate",
            "detection",
            "sending",
            "climate",
            "board",
            "clock_synced",
            "last_repaired",
            "reboot_allowed",
            "recipients",
            "sieste_blocked_by",
            "silent_blocked_by",
            "version",
        }
        assert set(schemas["MicOut"]["properties"]) == {"status", "level_db", "warning"}
        assert set(schemas["MicTestOut"]["properties"]) == {"state", "remaining_s"}
        camera_fields = {"status", "failure_accepted", "day_night", "last_image_age_s"}
        assert set(schemas["CameraOut"]["properties"]) == camera_fields
        assert set(schemas["NetworkOut"]["properties"]) == {"status", "link", "ssid", "band", "internet_lost"}
        assert set(schemas["PartOut"]["properties"]) == {"status", "warning"}
        assert set(schemas["ClimateOut"]["properties"]) == {
            "temperature_c",
            "temperature_level",
            "humidity",
            "humidity_level",
            "age_s",
        }
        assert set(schemas["BoardOut"]["properties"]) == {"temperature_c", "hot"}
        assert set(schemas["RepairedOut"]["properties"]) == {"part", "age_s"}
        assert set(schemas["CertificateOut"]["properties"]) == {"expires_in_days", "renewal_late"}


class TestLiveOpenApi:
    def test_documents_the_offer(self, client: Client) -> None:
        """The OpenAPI schema lists the route of the offer, with the offer as input and the answer or the error."""
        # WHEN
        response = client.get("/api/openapi.json")
        # THEN
        offer = response.json()["paths"]["/api/live/offer"]["post"]
        body = offer["requestBody"]["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]
        schemas = response.json()["components"]["schemas"]
        assert offer["tags"] == ["live"]
        assert body == "LiveOfferIn"
        assert [_schema_name(offer, status) for status in ("200", "503")] == ["LiveOfferOut", "ErrorOut"]
        assert set(schemas["LiveOfferIn"]["properties"]) == {"sdp"}
        assert schemas["LiveOfferIn"]["properties"]["sdp"]["minLength"] == 1
        assert set(schemas["LiveOfferOut"]["properties"]) == {"sdp", "video"}
