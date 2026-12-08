import json
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command

from marmotte.api import api


def _operation_ids(schema: dict[str, dict[str, dict[str, object]]]) -> list[str]:
    """Every operation id of an OpenAPI ``paths`` object, in path order."""
    return [str(operation["operationId"]) for methods in schema.values() for operation in methods.values()]


def _served_schema() -> dict[str, object]:
    """The schema as the API serves it: through JSON, where the status codes of the responses become strings."""
    return json.loads(json.dumps(api.get_openapi_schema()))


class TestOperationIds:
    def test_operation_ids_are_view_names(self) -> None:
        """An operation id is the name of its view, without the module path."""
        # GIVEN
        # WHEN
        paths = api.get_openapi_schema()["paths"]
        # THEN
        assert paths["/api/state"]["get"]["operationId"] == "get_state"
        assert paths["/api/modes/sieste"]["post"]["operationId"] == "post_sieste"
        assert paths["/api/phones/{phone_id}"]["patch"]["operationId"] == "patch_phone"

    def test_operation_ids_are_unique(self) -> None:
        """Two operations never share an id, or the generated client would lose one of them."""
        # GIVEN
        # WHEN
        ids = _operation_ids(api.get_openapi_schema()["paths"])
        # THEN
        assert len(ids) > 10
        assert len(ids) == len(set(ids))


class TestExportApiSchema:
    def test_writes_the_served_schema(self, tmp_path: Path) -> None:
        """The command writes the schema that the API serves, as sorted JSON that ends with a newline."""
        # GIVEN
        output = tmp_path / "s.json"
        # WHEN
        call_command("export_api_schema", output=output)
        # THEN
        text = output.read_text(encoding="utf-8")
        assert text == json.dumps(_served_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    def test_default_output_is_the_frontend_schema(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """Without ``--output``, the command writes ``frontend/openapi.json`` next to ``backend/``."""
        # GIVEN
        monkeypatch.setattr(settings, "BACKEND_DIR", tmp_path / "backend")
        (tmp_path / "frontend").mkdir()
        # WHEN
        call_command("export_api_schema")
        # THEN
        written = json.loads((tmp_path / "frontend" / "openapi.json").read_text(encoding="utf-8"))
        assert written == _served_schema()

    def test_output_given_as_a_string_is_honoured(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """An ``output`` given as a string is written there, and the schema of ``frontend/`` is left alone."""
        # GIVEN
        monkeypatch.setattr(settings, "BACKEND_DIR", tmp_path / "backend")
        (tmp_path / "frontend").mkdir()
        output = tmp_path / "elsewhere.json"
        # WHEN
        call_command("export_api_schema", output=str(output))
        # THEN
        assert json.loads(output.read_text(encoding="utf-8")) == _served_schema()
        assert not (tmp_path / "frontend" / "openapi.json").exists()
