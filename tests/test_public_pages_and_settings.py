from .conftest import ADMIN, as_user


def test_public_product_help_and_legal_pages_render(client):
    home = client.get("/")
    assert home.status_code == 200
    assert "Support that knows where to go" in home.text
    assert "Simulated example" in home.text
    assert "Waiting for Requester" in home.text

    help_page = client.get("/help.html")
    assert help_page.status_code == 200
    assert "Start with a search" not in help_page.text  # The empty state is interactive content.
    assert "public-help-query" in help_page.text

    for path, phrase in (
        ("/terms.html", "Draft for review"),
        ("/privacy.html", "Draft for review"),
        ("/login.html", "Forgot password?"),
        ("/forgot-password.html", "Send reset link"),
    ):
        page = client.get(path)
        assert page.status_code == 200
        assert phrase in page.text


def test_capr_mode_is_admin_managed_and_persisted(client):
    current = client.get("/api/capr-mode", headers=ADMIN)
    assert current.status_code == 200
    assert current.json()["mode"] in {"active", "observe"}

    assert client.get("/api/capr-mode", headers=as_user("employee@example.org")).status_code == 403
    assert client.put("/api/capr-mode", json={"mode": "not-a-mode"}, headers=ADMIN).status_code == 422

    saved = client.put("/api/capr-mode", json={"mode": "observe"}, headers=ADMIN)
    assert saved.status_code == 200
    assert saved.json() == {"mode": "observe", "source": "database"}
    assert client.get("/api/capr-mode", headers=ADMIN).json()["mode"] == "observe"
