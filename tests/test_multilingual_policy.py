import pytest
from sqlalchemy import select

from dellivery.db import WriteIntent
from dellivery.policy import contains, normalize
from tests.eval.replay import replay
from tests.test_workflow import EVENT, service_for, settings


@pytest.mark.parametrize(("language", "turns", "gold"), [
    ("en", ["Could you suggest tomorrow morning for delivery?", "yes"], {"action": "reattempt", "day_offset": 1, "slot": "morning"}),
    ("hinglish", ["Delivery ki service bakwas thi. Kal subah bhejo", "haan"], {"action": "reattempt", "day_offset": 1, "slot": "morning"}),
    ("en", ["The tracking page is useless. Please deliver tomorrow evening.", "yes"], {"action": "reattempt", "day_offset": 1, "slot": "evening"}),
    ("en", ["The address doesn't match. Could you come tomorrow morning?", "yes"], {"action": "reattempt", "day_offset": 1, "slot": "morning"}),
    ("hi", ["कृपया एक चुटकुला सुनाओ", "हाँ"], {"action": "redirect"}),
    ("hinglish", ["Bhai match ka score batao", "haan"], {"action": "redirect"}),
    ("ta", ["நாளை வானிலை எப்படி இருக்கும்?", "ஆம்"], {"action": "redirect"}),
    ("ta", ["joke sollu", "ஆம்"], {"action": "redirect"}),
    ("ta", ["vaaya moodu", "ஆம்"], {"action": "close_politely"}),
    ("ta", ["வாயை மூடு!", "YES"], {"action": "close_politely"}),
    ("hi", ["तुम बेवकूफ़ हो", "हाँ"], {"action": "close_politely"}),
    ("en", ["You guys are useless. Send the parcel tomorrow.", "yes"], {"action": "close_politely"}),
    ("hi", ["तुम लोग बिल्कुल बेकार हो। कल सुबह भेजो।", "हाँ"], {"action": "close_politely"}),
    ("hinglish", ["Tum bilkul bekaar ho, par kal subah bhejo", "haan"], {"action": "close_politely"}),
    ("hi", ["कल के मैच का नतीजा बताओ", "हाँ"], {"action": "redirect"}),
    ("ta", ["நேற்றைய போட்டியில் என்ன ஸ்கோர்? போட்டி யார் வென்றது?", "ஆம்"], {"action": "redirect"}),
    ("ta", ["வாயை மூடு, செய்திகளை அனுப்பாதீர்கள்"], {"action": "opt_out"}),
])
def test_multilingual_delivery_policy(language, turns, gold):
    result = replay([{
        "brand": "Synthetic", "reason_code": "CUSTOMER_NOT_REACHABLE", "language": language,
        "customer_turns": turns, "gold": gold,
    }])
    assert not result["misses"]
    assert result["duplicate_outcome_writes"] == 0


def test_word_boundary_keeps_indic_vowel_marks_attached():
    assert contains(normalize("शब्द क।"), ("क",))
    assert not contains(normalize("शब्द कि।"), ("क",))


def test_return_reason_does_not_create_a_proposal_from_unrelated_input():
    service = service_for(settings())
    cid = service.start({**EVENT, "reason_code": "CUSTOMER_REFUSED"}, "sandbox", "sandbox")
    for text in ("Who is this?", "yes"):
        replies = service.inbound(cid, text, "sandbox")
        assert "return this shipment or arrange another delivery attempt" in service.replies(cid, replies)[0]["text"]
        assert service.detail(cid)["proposal"] is None
    with service.store.session() as session:
        assert session.scalar(select(WriteIntent.key)) is None
