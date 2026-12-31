import pytest

from tests.conftest import SIGNUP

CATALOGUE = {
    "catalogue_text": "Caustic soda flakes, ₹42-48 per kg",
    "delivery_states": ["Gujarat", "Maharashtra"],
    "min_order_value": 5000,
}


async def step(client) -> str:
    return (await client.get("/me")).json()["onboarding_step"]


async def test_full_onboarding(seller):
    url = (await seller.get("/me")).json()["indiamart_url"]
    assert url.startswith("https://app.example.com/webhooks/indiamart/")
    assert len(url.rsplit("/", 1)[1]) >= 32

    assert (await seller.post("/onboarding/im/next")).status_code == 204
    assert await step(seller) == "wa"
    r = await seller.post("/onboarding/wa", json={"wa_number": "9825012345"})
    assert r.status_code == 204
    assert await step(seller) == "catalogue"
    assert (await seller.post("/onboarding/catalogue", json=CATALOGUE)).status_code == 204

    me = (await seller.get("/me")).json()
    assert me["onboarding_step"] == "done"
    assert me["wa_number"] == "+919825012345"
    assert {k: me[k] for k in CATALOGUE} == CATALOGUE


async def test_every_step_can_be_skipped(seller):
    for name in ("im", "wa", "catalogue"):
        assert (await seller.post(f"/onboarding/{name}/next")).status_code == 204
    assert await step(seller) == "done"


async def test_what_the_seller_sells_is_asked_with_the_products(seller):
    await seller.post("/onboarding/catalogue", json=CATALOGUE | {"category": "textiles"})
    assert (await seller.get("/me")).json()["category"] == "textiles"
    await seller.post("/onboarding/catalogue", json=CATALOGUE)
    assert (await seller.get("/me")).json()["category"] == "textiles"


async def test_editing_an_earlier_step_does_not_move_back(seller):
    await seller.post("/onboarding/catalogue", json=CATALOGUE)
    await seller.post("/onboarding/wa", json={"wa_number": "9825012345"})
    assert await step(seller) == "done"


@pytest.mark.parametrize(
    ("path", "body", "field"),
    [
        ("wa", {"wa_number": "123"}, "wa_number"),
        ("catalogue", CATALOGUE | {"catalogue_text": " "}, "catalogue_text"),
        ("catalogue", CATALOGUE | {"delivery_states": ["Atlantis"]}, "delivery_states"),
        ("catalogue", CATALOGUE | {"min_order_value": -1}, "min_order_value"),
    ],
)
async def test_bad_input_is_rejected(seller, path, body, field):
    r = await seller.post(f"/onboarding/{path}", json=body)
    assert (r.status_code, r.json()["fields"]) == (422, [field])
    assert await step(seller) == "im"


async def test_login_is_required(client):
    assert (await client.get("/me")).status_code == 401
    assert (await client.post("/onboarding/im/next")).status_code == 401
    assert (
        await client.post("/onboarding/wa", json={"wa_number": "9825012345"})
    ).status_code == 401


async def test_sellers_only_change_their_own_account(seller):
    await seller.post("/onboarding/catalogue", json=CATALOGUE)
    first = (await seller.get("/me")).json()
    await seller.post("/auth/signup", json=SIGNUP | {"email": "b@example.com"})
    second = (await seller.get("/me")).json()
    assert second["catalogue_text"] is None
    assert second["indiamart_url"] != first["indiamart_url"]
