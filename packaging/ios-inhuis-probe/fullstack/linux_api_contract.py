"""Real isolated backend session and mobile API mutation smoke."""
import http.client
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import sys
from policy import allowed_api

def approved_receipt(payload):
    # The public SSOT deliberately strips internal parse_status. The
    # canonical PostgreSQL verifier below checks the exact stored states.
    return isinstance(payload, dict) and bool(payload.get("approved_at"))


SAFE_API_ERRORS = {
    "Voorraadmutatie vereist een expliciete ruimte of sublocatie": "legacy_location_required",
    "Geen geldige locatie beschikbaar voor voorraadmutatie": "location_missing",
    "Een hoofdruimte is verplicht voor dit huishouden": "global_location_required",
    "Een exacte voorraadlocatie is verplicht voor dit huishouden": "exact_location_required",
    "Aantal moet groter zijn dan 0": "positive_quantity_required",
    "Aantal moet voor aankoop en afboeken een geheel getal zijn": "integer_quantity_required",
}


def safe_api_error(raw):
    try:
        detail = json.loads(raw).get("detail")
        return SAFE_API_ERRORS.get(detail, "unclassified") if isinstance(detail, str) else "unclassified"
    except (ValueError, AttributeError, TypeError):
        return "unclassified"


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("IOS_CI_STARTUP_ONLY") != "true":
        raise SystemExit("Isolated Linux CI only")
    sys.path.insert(0, str(Path(os.environ["GITHUB_WORKSPACE"]) / "backend/tests"))
    fixture = json.loads((Path(os.environ["IOS_CI_TMP"]) / "fixture.json").read_text())
    group = os.environ["IOS_CI_GROUP"]
    f = fixture[{"inventory":"unpack","kassa":"kassa","almost":"almost_out"}[group]]
    cookie = ""
    def request(label, method, path, payload=None):
        nonlocal cookie
        body = b"" if payload is None else json.dumps(payload).encode()
        if not allowed_api(method, path, body):
            raise RuntimeError("API policy denied: " + label)
        headers = {"Host":"127.0.0.1:18443","X-Forwarded-Proto":"https","Accept":"application/json","Content-Type":"application/json"}
        if cookie:
            headers["Cookie"] = cookie
        conn = http.client.HTTPConnection("127.0.0.1",18000,timeout=45)
        try:
            conn.request(method,path,body=body or None,headers=headers)
            response = conn.getresponse()
            raw = response.read()
            print(f"INHUIS_IOS_LINUX_API stage={label} status={response.status}",flush=True)
            if not 200 <= response.status < 300:
                raise RuntimeError("API failed: " + label + " reason=" + safe_api_error(raw))
            for key,value in response.getheaders():
                if key.lower() == "set-cookie":
                    cookies = SimpleCookie()
                    cookies.load(value)
                    for name,morsel in cookies.items():
                        cookie = name+"="+morsel.coded_value
            return json.loads(raw) if raw else None
        finally:
            conn.close()
    request("login","POST","/api/auth/login",{"email":f["email"],"password":f["password"]})
    assert cookie, "Session cookie missing"
    session = request("session","GET","/api/session")
    assert session["email"] == f["email"] and session["role"] == "admin" and session["context_type"] == "regular"
    assert session["active_household_id"] == f["household_id"]
    def stock():
        data = request("stock_read","GET","/api/dev/inventory-preview?household_article_id="+f["article_id"])
        return sum(float(r["aantal"] or 0) for r in data["rows"] if r["household_article_id"] == f["article_id"])
    if group == "inventory":
        from p0_unpacking_fixture import INVENTORY_ID
        initial = float(f["existing_quantity"])
        assert stock() == initial
        for label,kind,quantity,expected,note in (
            ("increment","adjustment",initial+1,initial+1,"Voorraad verhoogd via mobiel artikeldetail."),
            ("decrement","consume",1,initial,"Voorraad verlaagd via mobiel artikeldetail."),
            ("decimal","adjustment",3.75,3.75,"Exact aantal aangepast via mobiel artikeldetail."),
            ("restore","adjustment",initial,initial,"Exact aantal aangepast via mobiel artikeldetail."),
        ):
            request(label,"POST","/api/household-articles/"+f["article_id"]+"/inventory-events",{"inventory_id":INVENTORY_ID,"article_name":f["article_name"],"quantity":quantity,"event_type":kind,"note":note})
            actual = stock()
            assert actual == expected, f"{label}: expected {expected}, observed {actual}"
        # Prove the same persisted history that the iOS UI reads later.
        from sqlalchemy import text
        from app.db import engine
        with engine.begin() as conn:
            rows = conn.execute(text("""
                SELECT note, count(*) AS n FROM inventory_events
                WHERE household_id=:household AND household_article_id=:article
                  AND source='manual_inventory_api'
                GROUP BY note
            """), {"household":f["household_id"], "article":f["article_id"]}).mappings().all()
        assert {r["note"]:int(r["n"]) for r in rows} == {
            "Voorraad verhoogd via mobiel artikeldetail.":1,
            "Voorraad verlaagd via mobiel artikeldetail.":1,
            "Exact aantal aangepast via mobiel artikeldetail.":2,
        }, "Inventory mutation history mismatch"
        print("INHUIS_IOS_LINUX_INVENTORY_HISTORY_GREEN")
    elif group == "kassa":
        from p0_kassa_review_fixture import verify
        first = "/api/receipts/"+f["uncertain_receipt_id"]
        second = "/api/receipts/"+f["financial_receipt_id"]
        request("receipt_edit","PATCH",first+"/lines/"+f["uncertain_line_id"],{"article_name":f["uncertain_product"]+" - iOS gecontroleerd","is_validated":True})
        request("first_approve","POST",first+"/approve")
        assert approved_receipt(request("first_receipt","GET",first)), "First approval not persisted"
        request("receipt_add","POST",second+"/lines",{"article_name":"Inhuis iOS synthetische kassaregel","quantity":1,"unit":"stuks","unit_price":0,"line_total":0,"is_validated":True})
        request("second_approve","POST",second+"/approve")
        assert approved_receipt(request("second_receipt","GET",second)), "Financial approval not persisted"
        os.environ["P0_KASSA_REVIEW_UNCERTAIN_LINE_ID"] = f["uncertain_line_id"]
        verify()
    elif group == "almost":
        from test_shopping_list_active_creation import verify_competing_active_list_creation
        verify_competing_active_list_creation()
        assert stock() == float(f["initial_quantity"])
        request("almost_transfer_add","POST","/api/shopping-list/items",{"article_name":f["article_name"],"source_type":"household_article","source_id":f["article_id"]})
        request("almost_transfer_mark","POST","/api/households/"+f["household_id"]+"/almost-out/mark-in-shopping",{"article_ids":[f["article_id"]]})
        items = request("almost_transfer_read","GET","/api/shopping-list")["items"]
        assert sum(x["source_id"] == f["article_id"] and x["source_type"] == "household_article" and not x["checked"] for x in items) == 1
        request("almost_transfer_restore","POST","/api/households/"+f["household_id"]+"/almost-out/restore")
        request("almost_correction","POST","/api/household-articles/"+f["article_id"]+"/inventory-events",{"inventory_id":f["inventory_id"],"article_name":f["article_name"],"quantity":float(f["target_quantity"]),"event_type":"adjustment","note":"Exact aantal aangepast via mobiel artikeldetail."})
        assert stock() == float(f["target_quantity"])
    print("INHUIS_IOS_LINUX_API_GROUP_GREEN",group)

if __name__ == "__main__":
    main()
