from timeboxd.ledger import credit


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_start_endpoint_returns_session(client, settings, kid):
    resp = client.post(
        "/v1/play/sessions",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1", "client_id": "c1", "world_name": "w1"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["remaining_seconds"] == 600
    assert body["heartbeat_seconds"] == 30
    assert body["time_mode"] == "real"
    assert body["session_id"]


def test_game_time_mode_uses_reported_elapsed_on_heartbeat(
    client, settings, kid, clock
):
    updated = client.put(
        "/api/admin/play-settings",
        headers=auth(settings.admin_token),
        json={"time_mode": "game"},
    )
    assert updated.status_code == 200
    started = client.post(
        "/v1/play/sessions",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1", "client_id": "c1"},
    )
    assert started.status_code == 201
    body = started.json()
    assert body["time_mode"] == "game"
    clock.advance(300)
    heartbeat = client.post(
        f"/v1/play/sessions/{body['session_id']}/heartbeat",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1", "reported_elapsed_seconds": 20},
    )
    assert heartbeat.status_code == 200
    assert heartbeat.json() == {
        "remaining_seconds": 580,
        "stop": False,
        "time_mode": "game",
    }
    clock.advance(300)
    heartbeat = client.post(
        f"/v1/play/sessions/{body['session_id']}/heartbeat",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1", "reported_elapsed_seconds": 60},
    )
    assert heartbeat.json()["remaining_seconds"] == 540


def test_start_unknown_name_returns_403(client, settings):
    resp = client.post(
        "/v1/play/sessions",
        headers=auth(settings.mod_token),
        json={"luanti_name": "nobody", "client_id": "c1"},
    )
    assert resp.status_code == 403
    assert resp.json() == {"error": "unknown_player"}


def test_start_singleplayer_with_device_id_returns_session(client, settings, kid, db):
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO kid_devices (kid_id, device_id, created_at) "
            "VALUES (?, ?, ?)",
            ("kid1", "kuba-pc", 1000),
        )
    resp = client.post(
        "/v1/play/sessions",
        headers=auth(settings.mod_token),
        json={
            "luanti_name": "singleplayer",
            "client_id": "client-pc",
            "device_id": "kuba-pc",
        },
    )
    assert resp.status_code == 201
    session_id = resp.json()["session_id"]
    heartbeat = client.post(
        f"/v1/play/sessions/{session_id}/heartbeat",
        headers=auth(settings.mod_token),
        json={"luanti_name": "singleplayer", "device_id": "kuba-pc"},
    )
    assert heartbeat.status_code == 200
    ended = client.post(
        f"/v1/play/sessions/{session_id}/end",
        headers=auth(settings.mod_token),
        json={"luanti_name": "singleplayer", "device_id": "kuba-pc"},
    )
    assert ended.status_code == 200


def test_start_second_live_client_returns_409(client, settings, started):
    resp = client.post(
        "/v1/play/sessions",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1", "client_id": "c2"},
    )
    assert resp.status_code == 409
    assert resp.json() == {"error": "already_playing"}


def test_heartbeat_replaced_returns_close_reason(client, settings, started):
    client.post(
        "/v1/play/sessions",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1", "client_id": "c1"},
    )
    resp = client.post(
        f"/v1/play/sessions/{started['session_id']}/heartbeat",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1"},
    )
    assert resp.status_code == 410
    assert resp.json() == {"error": "session_closed", "close_reason": "replaced"}


def test_heartbeat_after_credit_extends(client, settings, started, db, kid):
    with db.transaction() as conn:
        credit(conn, kid, 60, "test", "api-credit", 1000)
    resp = client.post(
        f"/v1/play/sessions/{started['session_id']}/heartbeat",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1"},
    )
    assert resp.status_code == 200
    assert resp.json()["remaining_seconds"] > started["remaining_seconds"] - 30


def test_heartbeat_inactive_player_returns_403(client, settings, started, db):
    with db.transaction() as conn:
        conn.execute("UPDATE kids SET active = 0 WHERE id = 'kid1'")
    resp = client.post(
        f"/v1/play/sessions/{started['session_id']}/heartbeat",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1"},
    )
    assert resp.status_code == 403
    assert resp.json() == {"error": "inactive_player"}


def test_end_unknown_session_returns_404(client, settings):
    resp = client.post(
        "/v1/play/sessions/nope/end",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1"},
    )
    assert resp.status_code == 404
    assert resp.json() == {"error": "not_found"}


def test_end_returns_200(client, settings, started):
    resp = client.post(
        f"/v1/play/sessions/{started['session_id']}/end",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1"},
    )
    assert resp.status_code == 200
    assert resp.json()["remaining_seconds"] == 600
    assert resp.json()["charged_seconds"] == 0


def test_missing_token_returns_401(client):
    resp = client.post(
        "/v1/play/sessions",
        json={"luanti_name": "kid1", "client_id": "c1"},
    )
    assert resp.status_code == 401
    assert resp.json() == {"error": "invalid_token"}


def test_no_time_after_replacement_commits_usage(
    client, settings, kid, db, clock
):
    client.post(
        "/v1/kids/kid1/adjustments",
        headers=auth(settings.admin_token),
        json={"seconds": -580, "reason": "test", "idempotency_key": "a1"},
    )
    first = client.post(
        "/v1/play/sessions",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1", "client_id": "c1"},
    )
    assert first.status_code == 201
    clock.advance(25)
    second = client.post(
        "/v1/play/sessions",
        headers=auth(settings.mod_token),
        json={"luanti_name": "kid1", "client_id": "c1"},
    )
    assert second.status_code == 403
    assert second.json() == {"error": "no_time"}

    kids = client.get("/v1/admin/kids", headers=auth(settings.admin_token)).json()
    assert kids[0]["balance_seconds"] == 0
    sessions = client.get(
        "/v1/admin/sessions", headers=auth(settings.admin_token)
    ).json()
    assert sessions[0]["close_reason"] == "replaced"
    assert sessions[0]["ended_at"] is not None

