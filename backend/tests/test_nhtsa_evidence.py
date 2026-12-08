import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.vpic_client import decode_vin_nhtsa


class Response:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


def test_live_campaign_total_is_not_limited_to_preview(monkeypatch):
    def get(url, **kwargs):
        if "vpic" in url:
            return Response({"Results": [{"Make": "AUDI", "Model": "Q7", "ModelYear": "2024", "ErrorCode": "0"}]})
        return Response({"results": [{"NHTSACampaignNumber": f"24V00{i}", "Summary": "Inspection", "Remedy": "Contact manufacturer"} for i in range(5)]})
    monkeypatch.setattr("app.vpic_client.httpx.get", get)
    result = decode_vin_nhtsa("WA1VAAF77RD018421")
    assert result["potential_campaigns_count"] == 5
    assert len(result["recalls_preview"]) == 3
    assert result["recall_status"] == "live"
    assert result["recalls_fetched_at"]
    assert result["open_recalls_count"] is None
    assert result["vin_recall_status_verified"] is False
    assert "campaignNumber=24V000" in result["recalls_preview"][0]["source_url"]


def test_live_identity_does_not_mislabel_demo_recalls(monkeypatch):
    def get(url, **kwargs):
        if "vpic" in url:
            return Response({"Results": [{"Make": "PORSCHE", "Model": "MACAN", "ModelYear": "2025"}]})
        raise RuntimeError("recall service unavailable")
    monkeypatch.setattr("app.vpic_client.httpx.get", get)
    result = decode_vin_nhtsa("WP1AB2A56SLB44840")
    assert result["identity_status"] == "live"
    assert result["recall_status"] == "demo_fallback"
    assert result["potential_campaigns_count"] is None
    assert result["recalls_fetched_at"] is None
    assert result["safety_escalation_recommended"] is False


def test_successful_empty_response_differs_from_unavailable(monkeypatch):
    def get(url, **kwargs):
        return Response({"Results": [{"Make": "AUDI", "Model": "Q7", "ModelYear": "2024"}]}) if "vpic" in url else Response({"results": []})
    monkeypatch.setattr("app.vpic_client.httpx.get", get)
    result = decode_vin_nhtsa("WA1VAAF77RD018421")
    assert result["potential_campaigns_count"] == 0
    assert result["recall_status"] == "live"
    assert result["vin_recall_status_verified"] is False


def test_invalid_vin_never_calls_provider(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("Invalid VIN must not call provider")
    monkeypatch.setattr("app.vpic_client.httpx.get", fail)
    result = decode_vin_nhtsa("I" * 17)
    assert result["recall_status"] == "not_checked"
    assert result["potential_campaigns_count"] is None
