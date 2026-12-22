import pytest
from django.test import Client


class TestUrls:
    @pytest.mark.parametrize("path", ["/", "/live"])
    def test_the_web_serves_no_page(self, client: Client, path: str) -> None:
        """The web serves no page of the app (nginx does): an address outside the API and the test pages is a 404."""
        # WHEN
        response = client.get(path)
        # THEN
        assert response.status_code == 404
