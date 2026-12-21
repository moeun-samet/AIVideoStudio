"""The narration speed and pitch of a tone (0a-8)."""
import pytest


def test_effective_voice_params_match_the_tone_preset():
    from src.core.constants import NARRATION_TONE_PRESETS
    from src.utils.script_utils import effective_voice_params

    tone, preset = next(iter(NARRATION_TONE_PRESETS.items()))
    speed, pitch = effective_voice_params(tone, 1.1)
    assert speed == pytest.approx(1.1 * float(preset.get("rate_mult", 1.0)))
    assert pitch == str(preset.get("pitch", "+0Hz"))
    assert effective_voice_params("no such tone", 1.2) == (1.2, "+0Hz")
