from engine.tracker import CentroidTracker


def box(x, y, w=40, h=80):
    return (x - w / 2, y - h / 2, x + w / 2, y + h / 2, 0.9)


def ids(tracks):
    return {round(t.centre[0]): t.id for t in tracks}


def test_one_person_keeps_their_id():
    tr = CentroidTracker()
    seen = {tr.update([box(320, 400 - 15 * i)])[0].id for i in range(20)}
    assert seen == {1}


def test_side_by_side_people_keep_separate_ids():
    tr = CentroidTracker(max_distance=60)
    first = None
    for i in range(20):
        tracks = tr.update([box(280, 400 - 15 * i), box(360, 400 - 15 * i)])
        assert len(tracks) == 2
        mapping = ids(tracks)
        first = first or mapping
        assert mapping == first
    assert len(set(first.values())) == 2


def test_short_occlusion_keeps_id():
    tr = CentroidTracker(max_missed=10)
    for i in range(5):
        tr.update([box(320, 400 - 15 * i)])
    for _ in range(6):          # hidden behind the door frame
        assert tr.update([]) == []
    # Reappears roughly where its velocity predicts.
    track = tr.update([box(320, 400 - 15 * 11)])[0]
    assert track.id == 1


def test_stale_tracks_are_dropped():
    tr = CentroidTracker(max_missed=3)
    tr.update([box(320, 300)])
    for _ in range(4):
        tr.update([])
    assert tr.tracks == {}
    assert tr.update([box(320, 300)])[0].id == 2


def test_far_detection_starts_a_new_track():
    tr = CentroidTracker(max_distance=50)
    tr.update([box(100, 300)])
    tracks = tr.update([box(500, 300)])
    assert [t.id for t in tracks] == [2]


def test_history_is_kept_and_bounded():
    tr = CentroidTracker(history=5)
    for i in range(12):
        track = tr.update([box(320, 400 - 10 * i)])[0]
    assert len(track.history) == 5
    assert track.history[-1] == track.centre


def test_people_crossing_paths_keep_ids():
    # Two people walk towards each other horizontally and pass with a gap.
    tr = CentroidTracker(max_distance=40)
    for i in range(20):
        a, b = 200 + 12 * i, 440 - 12 * i
        tracks = {t.id: t.centre for t in tr.update([box(a, 250), box(b, 330)])}
    assert tracks[1][1] == 250 and tracks[2][1] == 330
