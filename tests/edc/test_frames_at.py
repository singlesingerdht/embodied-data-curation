"""Selected-frame reads retain source indices through the public episode API."""
from pathlib import Path

import numpy as np
import pytest
import yaml

from edc.data.ir.canonical import CanonicalEpisode
from edc.data.ir.dataset import Episode
from edc.data.readers.base import DataReader


class SequentialReader(DataReader):
    def __init__(self):
        self.visited = []
        self.images = {i: np.full((2, 3, 3), i, dtype=np.uint8) for i in (0, 2, 5, 9)}

    def open(self, path):
        return None

    def iter_frames(self, name):
        assert name == 'camera'
        for index, image in self.images.items():
            self.visited.append(index)
            yield {'index': index, 'image': image}


def test_default_frames_at_uses_source_indices_and_stops_after_last_request():
    reader = SequentialReader()
    frames = reader.frames_at('camera', [5, 2, 2])
    assert set(frames) == {2, 5}
    assert reader.visited == [0, 2, 5]
    for index, image in frames.items():
        np.testing.assert_array_equal(image, reader.images[index])


def test_missing_frames_are_not_replaced_by_neighbours():
    reader = SequentialReader()
    assert set(reader.frames_at('camera', [1, 2, 10])) == {2}


def test_empty_request_does_not_decode():
    reader = SequentialReader()
    assert reader.frames_at('camera', []) == {}
    assert reader.visited == []


@pytest.mark.parametrize('wrapper', ['episode', 'canonical', 'si'])
def test_episode_frame_access_preserves_source_indices(wrapper):
    from edc.data.ir.units import SIEpisode
    reader = SequentialReader()
    episode = Episode(id='sample', path=Path('sample'), format='episode', profile={})
    episode._reader = reader
    if wrapper == 'canonical':
        episode = CanonicalEpisode(episode)
    elif wrapper == 'si':
        episode = SIEpisode(episode)
    frames = episode.frames_at('camera', [2, 5])
    assert set(frames) == {2, 5}
    np.testing.assert_array_equal(frames[5], reader.images[5])


def bag_reader(tmp_path, files):
    from edc.data.readers.rosbag import RosBagReader
    metadata = {'rosbag2_bagfile_information': {'relative_file_paths': files}}
    (tmp_path / 'metadata.yaml').write_text(yaml.safe_dump(metadata))
    reader = RosBagReader()
    reader._path = str(tmp_path)
    return reader


def test_single_mcap_uses_metadata_nested_path(tmp_path, monkeypatch):
    from edc.data.readers.mcap import McapReader
    source = tmp_path / 'recording' / 'part.mcap'
    source.parent.mkdir()
    source.touch()
    # An unrelated file must not override the declared storage path.
    (tmp_path / 'unrelated.mcap').touch()
    reader = bag_reader(tmp_path, ['recording/part.mcap'])
    calls = []
    monkeypatch.setattr(McapReader, 'open', lambda self, path: calls.append(path))
    expected = {3: np.ones((2, 3, 3), dtype=np.uint8)}

    def read_selected(self, name, indices):
        assert name == 'camera' and indices == [3]
        return expected

    monkeypatch.setattr(McapReader, 'frames_at', read_selected)
    assert reader.frames_at('camera', [3]) is expected
    assert calls == [str(source)]


@pytest.mark.parametrize('second_exists', [True, False])
def test_split_bag_never_seeks_into_one_storage_file(tmp_path, monkeypatch, second_exists):
    from edc.data.readers.mcap import McapReader
    for name in (['first.mcap', 'second.mcap'] if second_exists else ['first.mcap']):
        (tmp_path / name).touch()
    reader = bag_reader(tmp_path, ['first.mcap', 'second.mcap'])
    sequential = SequentialReader()
    monkeypatch.setattr(reader, 'iter_frames', sequential.iter_frames)

    def reject_single_file(*args):
        pytest.fail('Split bag requires the full ordered stream')

    monkeypatch.setattr(McapReader, 'open', reject_single_file)
    frames = reader.frames_at('camera', [2, 5])
    assert set(frames) == {2, 5}
    assert sequential.visited == [0, 2, 5]
