from spa import edid


def test_fixed_profile_is_a_valid_hdmi_tv_with_sound():
    d = edid.build()
    assert len(d) == 256 and edid.is_valid(d) and sum(d[128:]) % 256 == 0
    ext = d[128:]
    assert ext[0] == 2 and ext[3] & 0x40                     # CTA block, basic audio
    assert bytes([0x03, 0x0C, 0x00]) in ext                  # HDMI vendor block
    assert not edid.is_valid(b"\x00" * 128)
