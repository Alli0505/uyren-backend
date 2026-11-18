import pytest

from app.modules.assessment.report import Area, band_for, total_for


def area(id_, score):
    return Area(id=id_, score=score, max=1.5, note_kk="", note_ru="", not_scored=score is None)


def test_total_is_the_sum_of_four_scored_areas():
    areas = [area("task", 1.5), area("fluency", 1.0), area("language", 1.2), area("pronunciation", 1.1)]

    assert total_for(areas) == 4.8


def test_without_pronunciation_the_total_is_scaled_to_six():
    areas = [area("task", 1.5), area("fluency", 1.5), area("language", 1.5), area("pronunciation", None)]

    assert total_for(areas) == 6.0


def test_scaling_keeps_one_decimal():
    areas = [area("task", 1.0), area("fluency", 0.7), area("language", 1.1), area("pronunciation", None)]

    assert total_for(areas) == 3.7


@pytest.mark.parametrize(
    ("total", "band"),
    [(6.0, "above"), (5.4, "above"), (5.3, "at"), (4.5, "at"), (3.6, "almost"), (3.5, "below"), (0, "below")],
)
def test_bands_follow_the_writing_thresholds(total, band):
    assert band_for(total) == band
