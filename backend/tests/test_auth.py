def test_register_success(client):
    resp = client.post("/api/auth/register", json={
        "email": "new@test.com",
        "username": "newuser",
        "password": "pass1234",
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["username"] == "newuser"
    assert data["email"] == "new@test.com"
    assert "id" in data


def test_register_duplicate_username(client):
    payload = {"email": "a@test.com", "username": "dup", "password": "pass1234"}
    client.post("/api/auth/register", json=payload)
    resp = client.post("/api/auth/register", json={**payload, "email": "b@test.com"})
    assert resp.status_code == 400


def test_register_duplicate_email(client):
    payload = {"email": "dup@test.com", "username": "user1", "password": "pass1234"}
    client.post("/api/auth/register", json=payload)
    resp = client.post("/api/auth/register", json={**payload, "username": "user2"})
    assert resp.status_code == 400


def test_login_success(client, registered_user):
    resp = client.post("/api/auth/login", json=registered_user)
    assert resp.status_code == 200
    assert "access_token" in resp.json()


def test_login_wrong_password(client, registered_user):
    resp = client.post("/api/auth/login", json={**registered_user, "password": "wrong"})
    assert resp.status_code == 401


def test_get_me(client, auth_headers):
    resp = client.get("/api/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["username"] == "trader"


def test_get_me_no_token(client):
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401
