from tests.api.test_batches import upload

from rcm.localize.translator import NameLocalizer


class Fake:
    def translate_many(self, texts):
        return [f"ع:{t}" for t in texts]


def upload_localized(client, token, synthetic_csv, tmp_path, n=120):
    client.app.state.localizer = NameLocalizer(client.app.state.sessions, Fake())
    return upload(client, token, synthetic_csv, tmp_path, lang="ar", n=n).json()["batch_id"]


def lines(client, token, batch_id, lang, query="view=all&page_size=100"):
    return client.get(f"/v1/batches/{batch_id}/lines?{query}&lang={lang}", headers=token("viewer")).json()["lines"]


def test_arabic_lines_carry_arabic_names_and_english_lines_keep_english(client, token, synthetic_csv, tmp_path):
    batch_id = upload_localized(client, token, synthetic_csv, tmp_path)
    arabic = lines(client, token, batch_id, "ar")
    english = lines(client, token, batch_id, "en")
    assert arabic and all(ln["payer_label"] and ln["service_label"] for ln in arabic)
    assert any(ln["payer_label"].startswith("ع:") or not ln["payer_label"].isascii() for ln in arabic)
    assert [ln["payer"] for ln in arabic] == [ln["payer"] for ln in english]  # the filter key never changes
    assert [ln["payer_label"] for ln in english] == [ln["payer"] for ln in english]
    assert not any(k.endswith("_ar") for ln in arabic for k in ln)  # the twins are an internal detail


def test_a_name_without_a_translation_is_shown_as_it_is(client, token, synthetic_csv, tmp_path):
    client.app.state.localizer = NameLocalizer(client.app.state.sessions, None)  # glossary and memory only
    batch_id = upload(client, token, synthetic_csv, tmp_path, lang="ar", n=60).json()["batch_id"]
    for ln in lines(client, token, batch_id, "ar"):
        assert ln["service_label"] == ln["service_name"]


def test_summary_has_labels_and_arabic_rule_titles(client, token, synthetic_csv, tmp_path):
    batch_id = upload_localized(client, token, synthetic_csv, tmp_path, n=200)
    summary = client.get(f"/v1/batches/{batch_id}/summary", headers=token("viewer")).json()
    assert summary["labels"] and all(isinstance(k, str) and isinstance(v, str) for k, v in summary["labels"].items())
    for group in summary["by_payer"] + summary["by_service"] + summary["by_department"]:
        assert group["name"] in summary["labels"] or not any(c.isalpha() and c.isascii() for c in group["name"])
    assert all(r["title_ar"] for r in summary["rules"])


def test_search_finds_a_line_by_its_arabic_name(client, token, synthetic_csv, tmp_path):
    batch_id = upload_localized(client, token, synthetic_csv, tmp_path)
    first = lines(client, token, batch_id, "ar")[0]
    hits = lines(client, token, batch_id, "ar", f"view=all&page_size=100&q={first['service_label']}")
    assert any(h["row"] == first["row"] for h in hits)


def test_arabic_factor_details_and_explanations_have_no_english_money_unit(client, token, synthetic_csv, tmp_path):
    batch_id = upload_localized(client, token, synthetic_csv, tmp_path, n=200)
    flagged = lines(client, token, batch_id, "ar", "view=needs_action&page_size=100")
    texts = [f.get("detail") or "" for ln in flagged for f in ln["factors"]] + [b for ln in flagged if ln["explanation"] for b in ln["explanation"]["bullets"]]
    assert texts and not any("SAR" in t for t in texts)
