import pytest

from stsd.library.adapters.files import LocalFileStore


@pytest.mark.parametrize(
    'content',
    [
        '中文内容\n第二行\n',
        '中文内容\r\n第二行\r\n',
        '中文内容\r第二行\r',
        '中文内容\r\n第二行\n第三行\r',
    ],
)
def test_file_round_trip_preserves_line_endings(tmp_path, content):
    store = LocalFileStore(tmp_path / 'files')

    content_hash = store.put(content)

    assert store.get(content_hash) == content
    assert store.put(content) == content_hash
