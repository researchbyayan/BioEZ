"""Unit tests for incremental StreamProseExtractor."""
import json
import pytest

from bioez.stream_prose import StreamProseExtractor


def feed_chunks(text: str, size: int) -> list[str]:
    ext = StreamProseExtractor()
    deltas = []
    for i in range(0, len(text), size):
        piece = ext.feed(text[i:i + size])
        if piece:
            deltas.append(piece)
    tail = ext.finish()
    if tail:
        deltas.append(tail)
    return deltas


@pytest.mark.parametrize('chunk_size', [1, 2, 3, 7, 19, 256])
def test_streams_standard_markdown_blocks_incrementally(chunk_size):
    payload = json.dumps({
        'blocks': [
            {'type': 'markdown', 'text': 'Glucose ($\\ce{C6H12O6}$) is a hexose.\nSecond line with "quotes" and \\backslash.'},
            {'type': 'molecule', 'name': 'D-Glucose', 'formula': 'C6H12O6'},
            {'type': 'markdown', 'text': 'ATP stores cellular energy.'},
        ],
        'follow_ups': ['How does glycolysis work?'],
        'references': [{'title': 'Alberts MBOC'}],
    })
    deltas = feed_chunks(payload, chunk_size)
    combined = ''.join(deltas)
    assert combined == 'Glucose ($\\ce{C6H12O6}$) is a hexose.\nSecond line with "quotes" and \\backslash.\n\nATP stores cellular energy.'
    assert 'D-Glucose' not in combined
    assert 'Alberts' not in combined
    assert 'glycolysis' not in combined
    if chunk_size <= 7:
        # Must stream incrementally, not buffer everything until the end.
        assert len(deltas) >= 5


def test_split_json_keys_and_live_first_token():
    ext = StreamProseExtractor()
    assert ext.feed('{"bl') == ''
    assert ext.feed('ocks":[{"ty') == ''
    assert ext.feed('pe":"mark') == ''
    assert ext.feed('down","te') == ''
    assert ext.feed('xt":"Hel') == 'Hel'
    assert ext.feed('lo ') == 'lo '
    assert ext.feed('world!"}]}') == 'world!'
    assert ext.finish() == ''


@pytest.mark.parametrize('chunk_size', [1, 2, 4, 100])
def test_escaped_latex_and_control_characters(chunk_size):
    # Both properly double-escaped JSON LaTeX and single-escaped LaTeX (\ce, \frac, \times, \beta, \rightarrow, \underbrace).
    raw = r'{"blocks":[{"type":"markdown","text":"A: $\\ce{H2O}$, B: $\ce{CO2}$, $\frac{1}{2}$, $2 \times 3$, $\beta$, $\rightarrow$, $\text{C}$, $\underbrace{x}$, tab:\t1, nl:\n2"}]}'
    combined = ''.join(feed_chunks(raw, chunk_size))
    assert r'$\ce{H2O}$' in combined
    assert r'$\ce{CO2}$' in combined
    assert r'$\frac{1}{2}$' in combined
    assert r'$2 \times 3$' in combined
    assert r'$\beta$' in combined
    assert r'$\rightarrow$' in combined
    assert r'$\text{C}$' in combined
    assert r'$\underbrace{x}$' in combined
    assert 'tab:\t1' in combined
    assert 'nl:\n2' in combined


@pytest.mark.parametrize('chunk_size', [1, 2, 3, 5, 50])
def test_unicode_and_utf16_surrogate_pairs_across_chunks(chunk_size):
    # 37\u00b0C and DNA emoji U+1F9EC encoded as surrogate pair \uD83E\uDDEC.
    raw = r'{"blocks":[{"type":"markdown","text":"Temp 37\u00b0C 5\u2032\u21923\u2032 \uD83E\uDDEC DNA"}]}'
    combined = ''.join(feed_chunks(raw, chunk_size))
    assert combined == 'Temp 37°C 5′→3′ 🧬 DNA'


def test_unpaired_surrogates_do_not_crash():
    raw = r'{"blocks":[{"type":"markdown","text":"High \uD83E next and low \uDDEC end"}]}'
    combined = ''.join(feed_chunks(raw, 2))
    assert combined == 'High \ufffd next and low \ufffd end'


def test_reversed_key_order_markdown_vs_non_markdown():
    raw = json.dumps({
        'blocks': [
            {'text': 'Shown once type confirms markdown.', 'type': 'markdown'},
            {'text': 'Must not leak from non-markdown.', 'type': 'molecule', 'name': 'Water'},
        ]
    })
    combined = ''.join(feed_chunks(raw, 3))
    assert combined == 'Shown once type confirms markdown.'


def test_code_fenced_json_wrapper_does_not_leak_fence():
    raw = '```json\n{"blocks":[{"type":"markdown","text":"Mitochondria synthesize ATP."}]}\n```'
    for size in (1, 2, 5, 64):
        assert ''.join(feed_chunks(raw, size)) == 'Mitochondria synthesize ATP.'


def test_nested_objects_inside_gene_map_or_primers_do_not_leak():
    raw = json.dumps({
        'blocks': [
            {'type': 'gene_map', 'title': 'Lac operon', 'length': 5300, 'features': [{'name': 'lacZ', 'start': 1, 'end': 3075, 'text': 'nested'}]},
            {'type': 'markdown', 'text': 'The lac operon regulates lactose metabolism.'},
        ]
    })
    assert ''.join(feed_chunks(raw, 4)) == 'The lac operon regulates lactose metabolism.'


def test_raw_plain_prose_fallback_streams_immediately():
    ext = StreamProseExtractor()
    assert ext.feed('Benzene ') == 'Benzene '
    assert ext.feed('has six carbons.') == 'has six carbons.'
    assert ext.finish() == ''

    # Non-JSON code fence falls back to plain prose cleanly.
    ext2 = StreamProseExtractor()
    out = ext2.feed('```python\n') + ext2.feed('print(1)\n```') + ext2.finish()
    assert out == '```python\nprint(1)\n```'


def test_root_array_of_blocks_and_multiple_block_newlines():
    raw = json.dumps([
        {'type': 'markdown', 'text': 'First paragraph.\n'},
        {'type': 'markdown', 'text': 'Second paragraph.'},
    ])
    assert ''.join(feed_chunks(raw, 5)) == 'First paragraph.\n\nSecond paragraph.'
