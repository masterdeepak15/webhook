from flows import FlowStore, webhook_flow, new_flow_id


def test_store_is_bounded_and_newest_first():
    s = FlowStore(maxlen=2)
    for i in "abc":
        s.add({"id": i})
    assert [f["id"] for f in s.list()] == ["c", "b"]


def test_update_returns_none_for_unknown_id():
    s = FlowStore(maxlen=2)
    assert s.update("nope", x=1) is None


def test_update_and_get_merge_fields():
    s = FlowStore(maxlen=2)
    s.add({"id": "a"})
    assert s.update("a", x=1)["x"] == 1
    assert s.get("a")["x"] == 1


def test_webhook_flow_has_synthetic_200_response():
    f = webhook_flow({"id": "a", "scheme": "http"})
    assert f["source"] == "webhook"
    assert f["protocol"] == "http"
    assert f["response"]["status"] == 200
    assert f["ws_messages"] == [] and f["intercept"] is None


def test_new_flow_id_unique():
    assert new_flow_id() != new_flow_id()
