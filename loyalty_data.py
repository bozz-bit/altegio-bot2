"""Лояльность по ID карточки клиента, без поиска по форматированному телефону."""
from visit_closing import fail, integer


async def client_loyalty(alt, client_id, *, certificate_statuses=None):
    client_id = integer(client_id, positive=True)
    options = {} if certificate_statuses is None else {"params": [("certificate_status_slugs[]", slug) for slug in certificate_statuses]}
    response = await alt._request("GET", f"/locations/{alt.location_id}/client/{client_id}/loyalty", **options)
    data = response.get("data")
    if not isinstance(data, dict):
        fail("Altegio не вернул подтверждённые данные лояльности клиента.")
    for key in ("abonements", "certificates"):
        rows = data.get(key)
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            fail("Altegio не вернул полный список абонементов и сертификатов клиента.")
        identities = [integer(row.get("id"), positive=True) for row in rows]
        if len(set(identities)) != len(identities):
            fail("Altegio вернул повторяющиеся записи лояльности. Нужна проверка.")
    return data
