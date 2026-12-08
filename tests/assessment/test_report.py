import pytest

from app.modules.assessment.report import Area, band_for, total_for


def area(id_, score):
    return Area(id=id_, score=score, max=2.5, note_kk="", note_ru="", not_scored=score is None)


def test_total_is_the_sum_of_four_scored_areas():
    areas = [area("task", 2.5), area("fluency", 1.7), area("language", 2.0), area("pronunciation", 1.8)]

    assert total_for(areas) == 8.0


def test_without_pronunciation_the_total_is_scaled_to_ten():
    areas = [area("task", 2.5), area("fluency", 2.5), area("language", 2.5), area("pronunciation", None)]

    assert total_for(areas) == 10.0


def test_scaling_keeps_one_decimal():
    areas = [area("task", 1.7), area("fluency", 1.2), area("language", 1.8), area("pronunciation", None)]

    assert total_for(areas) == 6.3


@pytest.mark.parametrize(
    ("total", "band"),
    [
        (10.0, "above"),
        (9.0, "above"),
        (8.9, "at"),
        (7.5, "at"),
        (6.0, "almost"),
        (5.9, "below"),
        (0, "below"),
    ],
)
def test_bands_are_the_writing_thresholds_on_the_ten_scale(total, band):
    assert band_for(total) == band
