import pytest

from app.modules.writing.scoring import accuracy, band_for, c1, c5, g4, snap_d


def test_c1_counts_covered_points():
    assert c1([True, True, False]) == 0.2
    assert c1([True] * 4) == 0.3
    assert c1([]) == 0.0


@pytest.mark.parametrize(
    "words,score", [(30, 0.3), (40, 0.3), (52, 0.3), (53, 0.2), (25, 0.3), (20, 0.18), (12, 0.0), (0, 0.0)]
)
def test_c5_volume_for_25_to_40(words, score):
    assert c5(words, 25, 40) == score


def test_accuracy_from_sentence_weights():
    sentences = [{"G2": "none"}, {"G2": "minor"}, {"G2": "serious"}]
    assert accuracy(sentences, "G2") == 0.04
    assert accuracy([{"G2": "none"}] * 3, "G2") == 0.3
    assert accuracy([{"G2": "lost"}], "G2") == 0.0


def test_accuracy_without_body_sentences_is_full():
    assert accuracy([], "O5") == 0.3


def test_accuracy_treats_a_missing_kind_as_no_error():
    assert accuracy([{"V2": "minor"}], "G3") == 0.3


def test_g4_repeated_topics():
    one = {"topic_id": "G-A2-26"}
    two = {"topic_id": "G-A1-03"}
    assert g4([]) == 0.3
    assert g4([one, one]) == 0.2
    assert g4([one, one, two, two]) == 0.1
    assert g4([one, one, two, two, {"topic_id": "X"}, {"topic_id": "X"}]) == 0.0
    assert g4([{"topic_id": None}, {"topic_id": None}]) == 0.3


@pytest.mark.parametrize(
    "total,band", [(6, "above"), (5.4, "above"), (4.5, "at"), (3.6, "almost"), (3.59, "below")]
)
def test_band_thresholds(total, band):
    assert band_for(total) == band


@pytest.mark.parametrize("raw,snapped", [(0.27, 0.3), (0.04, 0.0), (0.15, 0.2), (0.5, 0.3), (-1, 0.0)])
def test_d_score_off_the_grid_snaps_to_nearest(raw, snapped):
    assert snap_d(raw) == snapped
