from parsing import parse_sale as p

OURS = """Асан Тестов
26B000113
1 курс
ШХИ
+77000000630
@asan_test"""

OTHER = """000101500069
2 курс
Муит
+77000000825
guest_test"""


def test_ours():
    r = p(OURS)
    assert r["kind"] == "ours"
    assert (r["name"], r["student_id"], r["course"], r["place"], r["phone"], r["tg"], r["qty"]) == \
        ("Асан Тестов", "26B000113", "1", "ШХИ", "+77000000630", "@asan_test", 1)


def test_other():
    r = p(OTHER)
    assert r["kind"] == "other"
    assert (r["iin"], r["course"], r["place"], r["phone"], r["tg"]) == \
        ("000101500069", "2", "Муит", "+77000000825", "@guest_test")


def test_variants():
    r = p("ФИО: Ким Тест\nID: 24b000234\nкурс: 3\nШИТиИ\n8 701 123 45 67\n2 билета")
    assert (r["kind"], r["student_id"], r["course"], r["phone"], r["qty"]) == ("ours", "24B000234", "3", "+77011234567", 2)
    r = p("000101500069\n1 курс\nNarxoz\n+77000000825\n@guest")
    assert (r["place"], r["tg"]) == ("Narxoz", "@guest")


def test_real_formats():
    from forms import match_school
    r = p("Тестов Нурлан Тестович\n25В000365\n2\nШИТиИ ИТМ\n8 700 000 34 12\n@nurlan_test")
    assert (r["student_id"], r["course"], r["phone"]) == ("25B000365", "2", "+77000003412")
    assert match_school(r["place"]) == "ШИТиИ"
    assert match_school("ШИТиИ,АИУ") == "ШИТиИ" and match_school("ШЭиНГИ, Нефтяная Инженерия") == "ШЭиНГИ"
    assert p("000202600099\n1курс\nКазНу\n+77000005265\nguest22")["course"] == "1"
    r = p("Тестов Рамиль Тестұлы\n000303500052\n2\nМиту\n87000000612\nТг нет")
    assert (r["place"], r["tg"]) == ("Миту", "")


def test_invisible_chars():
    t = "Тестова Айгуль Тестовна\n⁠26B000847\n⁠1 \n⁠БШ\n⁠87000007232\n⁠@aigul_test"
    r = p(t)
    assert (r["kind"], r["student_id"], r["course"], r["place"], r["phone"], r["tg"]) == \
        ("ours", "26B000847", "1", "БШ", "+77000007232", "@aigul_test"), r
    r = p("Ким Тест​\n﻿26B000001\n1\nШХИ\n+77000000001\n@kim_test")
    assert (r["name"], r["student_id"]) == ("Ким Тест", "26B000001"), r


def test_not_sales():
    for junk in ("ок", "спасибо большое", "Кто сегодня дежурит?", "/stats", "", None):
        assert p(junk) is None, junk
    assert p("Асан Тестов\n1 курс\n+77000000630")["kind"] == "incomplete"


if __name__ == "__main__":
    test_ours(); test_other(); test_variants(); test_real_formats(); test_invisible_chars(); test_not_sales()
    print("all OK")
