from windowsagent.secrets_mask import luhn_ok, mask, mask_body


def m(s):
    return mask(s)[0]


def test_keys_hidden():
    assert "[hidden key]" in m("key AIzaSyA1234567890abcdefghijklmnopqrstu ok")
    assert "nvapi" not in m("use nvapi-abcdefghijklmnopqrstuvwxyz0123")
    assert "[hidden bot token]" in m("token 123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw0")
    assert "Bearer [hidden token]" in m("Authorization: Bearer abcdefghijklmnop1234")


def test_otp_password_pin():
    assert m("Your OTP is 482913. Do not share") == "Your OTP is [hidden code]. Do not share"
    assert "482913" not in m("verification code: 482913")
    assert m("password: hunter22") == "password: [hidden]"
    assert m("mera pin hai 4321") == "mera pin hai [hidden]"
    assert m("UPI PIN 123456").endswith("[hidden]")


def test_cards_luhn():
    assert luhn_ok("4111 1111 1111 1111")
    assert m("card 4111 1111 1111 1111 exp") == "card [hidden card no.] exp"
    assert "4111111111111112" in m("number 4111111111111112")  # fails Luhn: not a card


def test_aadhaar_pan_ifsc_account():
    # 2345 6789 0124 is not Verhoeff-valid; use a known valid test number
    valid = "4991 1866 5246"  # Verhoeff-valid example used in UIDAI docs samples
    out = m(f"Aadhaar {valid}")
    assert out == "Aadhaar [hidden Aadhaar]"
    assert m("PAN ABCDE1234F") == "PAN [hidden PAN]"
    assert m("IFSC SBIN0001234") == "IFSC [hidden IFSC]"
    assert m("account number 123456789012") == "account number [hidden account no.]"


def test_ordinary_text_stays():
    for s in ("Meeting at 10:30 on 20 Dec 2026", "Price ₹1,299 only", "call 9876543210",
              "Order #4521 shipped", "Python 3.13 code se list banao", "Room 1203, floor 12"):
        assert m(s) == s, s


def test_mask_body_counts_and_keeps_system():
    body = {"system": "OTP is 123456",
            "messages": [{"role": "user", "content": [{"type": "text", "text": "OTP is 123456"}]},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x",
                                                       "content": [{"type": "text", "text": "pwd: secret99"}]}]}]}
    assert mask_body(body) == 2
    assert body["system"] == "OTP is 123456"
    assert "[hidden code]" in body["messages"][0]["content"][0]["text"]
    assert "secret99" not in body["messages"][1]["content"][0]["content"][0]["text"]


def test_postal_pin_code_stays():
    assert m("Jaipur PIN code 302017") == "Jaipur PIN code 302017"
    assert m("pin code: 302017") == "pin code: 302017"
