"""Incremental prose extractor for live token streaming of BioEZ JSON answers.

Strictly a read-only preview: the caller keeps the exact raw provider stream
untouched for prepare_answer() and all biology/sequence/diagram validations.
"""
from __future__ import annotations

_HEX_DIGITS = frozenset('0123456789abcdefABCDEF')
_SIMPLE_ESCAPES = {'"': '"', '\\': '\\', '/': '/', 'n': '\n'}
_CTRL_ESCAPES = {'t': '\t', 'b': '\b', 'f': '\f', 'r': '\r'}


class _Frame:
    __slots__ = ('kind', 'state', 'current_key', 'is_blocks_array', 'is_block', 'block_type', 'buffered_text')

    def __init__(self, kind: str, *, is_blocks_array: bool = False, is_block: bool = False) -> None:
        self.kind = kind
        self.state = 'expect_key_or_end' if kind == 'object' else 'expect_value_or_end'
        self.current_key: str | None = None
        self.is_blocks_array = is_blocks_array
        self.is_block = is_block
        self.block_type: str | None = None
        self.buffered_text: list[str] | None = None


class StreamProseExtractor:
    """Incrementally extract readable prose from streamed JSON markdown blocks.

    Supports standard BioEZ JSON (`{"blocks":[{"type":"markdown","text":"..."}]}`),
    code-fenced JSON wrappers, arbitrary chunk boundaries (including split keys,
    escapes, and UTF-16 surrogate pairs), single-backslash LaTeX escapes, and
    raw plain-prose fallback when a model does not emit JSON.
    """

    def __init__(self) -> None:
        self._mode = 'detect'  # 'detect' | 'json' | 'plain'
        self._detect_buf = ''
        self._stack: list[_Frame] = []
        self._in_string = False
        self._str_role = 'skip'  # 'key' | 'type_value' | 'stream_text' | 'buffer_text' | 'skip'
        self._str_buf: list[str] = []
        self._esc_state = 'normal'  # 'normal' | 'backslash' | 'unicode' | 'ctrl_lookahead'
        self._unicode_buf = ''
        self._high_surrogate: int | None = None
        self._pending_ctrl: str | None = None
        self._emitted_any = False
        self._need_block_sep = False
        self._tail_newlines = 0

    def feed(self, chunk: str) -> str:
        if not chunk:
            return ''
        if self._mode == 'plain':
            return chunk
        if self._mode == 'detect':
            return self._feed_detect(chunk)
        return self._feed_json(chunk)

    def finish(self) -> str:
        if self._mode == 'detect':
            buf = self._detect_buf
            self._detect_buf = ''
            stripped = buf.lstrip('\ufeff \t\r\n')
            if not stripped or stripped.startswith('```'):
                return ''
            self._mode = 'plain'
            return buf
        if self._mode == 'plain':
            return ''
        out: list[str] = []
        if self._in_string:
            self._flush_pending_escapes(out)
        return ''.join(out)

    def _feed_detect(self, chunk: str) -> str:
        self._detect_buf += chunk
        stripped = self._detect_buf.lstrip('\ufeff \t\r\n')
        if not stripped:
            return ''
        first = stripped[0]
        if first in '{[':
            self._mode = 'json'
            buf = stripped
            self._detect_buf = ''
            return self._feed_json(buf)
        if first == '`':
            # Could be a Markdown code fence wrapping JSON (e.g. ```json\n{...}).
            if stripped == '`' or stripped == '``':
                return ''
            if stripped.startswith('```'):
                nl = stripped.find('\n')
                if nl == -1:
                    # Wait for newline if fence tag looks plausible (e.g. ```json).
                    tag = stripped[3:].strip()
                    if len(stripped) <= 24 and (not tag or tag.isalpha()):
                        return ''
                    return self._switch_to_plain()
                tag = stripped[3:nl].strip().lower()
                if tag not in ('', 'json', 'jsonc'):
                    return self._switch_to_plain()
                after = stripped[nl + 1:].lstrip(' \t\r\n')
                if not after:
                    return ''
                if after[0] in '{[':
                    self._mode = 'json'
                    self._detect_buf = ''
                    return self._feed_json(after)
                return self._switch_to_plain()
            return self._switch_to_plain()
        return self._switch_to_plain()

    def _switch_to_plain(self) -> str:
        self._mode = 'plain'
        buf = self._detect_buf
        self._detect_buf = ''
        return buf

    def _emit_prose(self, text: str, out: list[str]) -> None:
        if not text:
            return
        if self._need_block_sep and self._emitted_any:
            if self._tail_newlines == 0:
                out.append('\n\n')
            elif self._tail_newlines == 1:
                out.append('\n')
            self._need_block_sep = False
        out.append(text)
        self._emitted_any = True
        if text.endswith('\n\n'):
            self._tail_newlines = 2
        elif text.endswith('\n'):
            self._tail_newlines = 2 if (len(text) == 1 and self._tail_newlines >= 1) else 1
        else:
            self._tail_newlines = 0

    def _emit_char_to_role(self, ch: str, out: list[str]) -> None:
        role = self._str_role
        if role == 'stream_text':
            self._emit_prose(ch, out)
        elif role == 'buffer_text':
            if self._stack and self._stack[-1].buffered_text is not None:
                self._stack[-1].buffered_text.append(ch)
        elif role in ('key', 'type_value'):
            self._str_buf.append(ch)

    def _flush_high_surrogate(self, out: list[str]) -> None:
        if self._high_surrogate is not None:
            self._high_surrogate = None
            self._emit_char_to_role('\ufffd', out)

    def _flush_pending_escapes(self, out: list[str]) -> None:
        if self._esc_state == 'ctrl_lookahead' and self._pending_ctrl is not None:
            ctrl = _CTRL_ESCAPES[self._pending_ctrl]
            self._pending_ctrl = None
            self._esc_state = 'normal'
            self._emit_char_to_role(ctrl, out)
        elif self._esc_state == 'unicode':
            partial = '\\u' + self._unicode_buf
            self._unicode_buf = ''
            self._esc_state = 'normal'
            self._flush_high_surrogate(out)
            self._emit_char_to_role(partial, out)
        elif self._esc_state == 'backslash':
            self._esc_state = 'normal'
            self._flush_high_surrogate(out)
            self._emit_char_to_role('\\', out)
        else:
            self._flush_high_surrogate(out)

    def _finish_string(self, out: list[str]) -> None:
        self._flush_pending_escapes(out)
        role = self._str_role
        self._in_string = False
        self._str_role = 'skip'
        if not self._stack:
            self._str_buf.clear()
            return
        top = self._stack[-1]
        if role == 'key':
            top.current_key = ''.join(self._str_buf)
            self._str_buf.clear()
            top.state = 'expect_colon'
            return
        if role == 'type_value':
            btype = ''.join(self._str_buf)
            self._str_buf.clear()
            top.block_type = btype
            if btype == 'markdown' and top.buffered_text:
                buffered = ''.join(top.buffered_text)
                top.buffered_text = None
                self._emit_prose(buffered, out)
                if self._emitted_any:
                    self._need_block_sep = True
            elif btype != 'markdown':
                top.buffered_text = None
        elif role == 'stream_text':
            if self._emitted_any:
                self._need_block_sep = True
        self._str_buf.clear()
        top.state = 'expect_comma_or_end'

    def _start_string(self) -> None:
        self._in_string = True
        self._esc_state = 'normal'
        self._unicode_buf = ''
        self._high_surrogate = None
        self._pending_ctrl = None
        self._str_buf.clear()
        if not self._stack:
            self._str_role = 'skip'
            return
        top = self._stack[-1]
        if top.kind == 'object' and top.state == 'expect_key_or_end':
            self._str_role = 'key'
            return
        if top.kind == 'object' and top.state == 'expect_value' and top.is_block:
            if top.current_key == 'type':
                self._str_role = 'type_value'
                return
            if top.current_key == 'text':
                if top.block_type == 'markdown':
                    self._str_role = 'stream_text'
                    return
                if top.block_type is None:
                    top.buffered_text = []
                    self._str_role = 'buffer_text'
                    return
        self._str_role = 'skip'

    def _advance_value_done(self) -> None:
        if self._stack:
            self._stack[-1].state = 'expect_comma_or_end'

    def _feed_json(self, chunk: str) -> str:
        out: list[str] = []
        i = 0
        n = len(chunk)
        while i < n:
            if self._in_string:
                if self._esc_state == 'normal':
                    # Fast scan across plain non-special string characters in C.
                    if self._high_surrogate is None:
                        start = i
                        while i < n and chunk[i] != '"' and chunk[i] != '\\':
                            i += 1
                        if i > start:
                            seg = chunk[start:i]
                            role = self._str_role
                            if role == 'stream_text':
                                self._emit_prose(seg, out)
                            elif role == 'buffer_text':
                                if self._stack and self._stack[-1].buffered_text is not None:
                                    self._stack[-1].buffered_text.append(seg)
                            elif role in ('key', 'type_value'):
                                self._str_buf.append(seg)
                        if i >= n:
                            break
                    ch = chunk[i]
                    i += 1
                    if ch == '\\':
                        self._esc_state = 'backslash'
                    elif ch == '"':
                        self._finish_string(out)
                    else:
                        self._flush_high_surrogate(out)
                        self._emit_char_to_role(ch, out)
                elif self._esc_state == 'backslash':
                    ch = chunk[i]
                    i += 1
                    if ch == 'u':
                        self._esc_state = 'unicode'
                        self._unicode_buf = ''
                    elif ch in _SIMPLE_ESCAPES:
                        self._flush_high_surrogate(out)
                        self._esc_state = 'normal'
                        self._emit_char_to_role(_SIMPLE_ESCAPES[ch], out)
                    elif ch in _CTRL_ESCAPES:
                        self._flush_high_surrogate(out)
                        self._pending_ctrl = ch
                        self._esc_state = 'ctrl_lookahead'
                    else:
                        # Single-backslash LaTeX such as \ce{H2O}, \alpha, \(, \[.
                        self._flush_high_surrogate(out)
                        self._esc_state = 'normal'
                        self._emit_char_to_role('\\' + ch, out)
                elif self._esc_state == 'ctrl_lookahead':
                    ch = chunk[i]
                    esc = self._pending_ctrl
                    self._pending_ctrl = None
                    self._esc_state = 'normal'
                    if 'A' <= ch <= 'Z' or 'a' <= ch <= 'z':
                        # Preserve single-escaped LaTeX commands (\times, \text, \frac, \beta, \rightarrow).
                        self._emit_char_to_role('\\' + esc + ch, out)
                        i += 1
                    else:
                        self._emit_char_to_role(_CTRL_ESCAPES[esc], out)
                        # Re-process `ch` in normal string state (could be '"', '\\', etc.).
                elif self._esc_state == 'unicode':
                    ch = chunk[i]
                    if ch in _HEX_DIGITS:
                        self._unicode_buf += ch
                        i += 1
                        if len(self._unicode_buf) == 4:
                            cp = int(self._unicode_buf, 16)
                            self._unicode_buf = ''
                            self._esc_state = 'normal'
                            if 0xD800 <= cp <= 0xDBFF:
                                self._flush_high_surrogate(out)
                                self._high_surrogate = cp
                            elif 0xDC00 <= cp <= 0xDFFF and self._high_surrogate is not None:
                                full = 0x10000 + ((self._high_surrogate - 0xD800) << 10) + (cp - 0xDC00)
                                self._high_surrogate = None
                                self._emit_char_to_role(chr(full), out)
                            else:
                                self._flush_high_surrogate(out)
                                self._emit_char_to_role('\ufffd' if 0xDC00 <= cp <= 0xDFFF else chr(cp), out)
                    else:
                        # Not a 4-hex unicode escape (e.g. single-escaped \underbrace).
                        partial = '\\u' + self._unicode_buf
                        self._unicode_buf = ''
                        self._esc_state = 'normal'
                        self._flush_high_surrogate(out)
                        self._emit_char_to_role(partial, out)
                        # Re-process `ch` in normal string state.
                continue

            ch = chunk[i]
            i += 1
            if ch in ' \t\r\n':
                continue
            if ch == '"':
                self._start_string()
            elif ch == '{':
                parent = self._stack[-1] if self._stack else None
                is_block = bool(parent and parent.kind == 'array' and parent.is_blocks_array)
                self._stack.append(_Frame('object', is_block=is_block))
            elif ch == '}':
                if self._stack and self._stack[-1].kind == 'object':
                    self._stack.pop()
                    self._advance_value_done()
            elif ch == '[':
                parent = self._stack[-1] if self._stack else None
                is_blocks = (parent is None) or (
                    len(self._stack) == 1 and parent.kind == 'object' and parent.current_key == 'blocks'
                )
                self._stack.append(_Frame('array', is_blocks_array=is_blocks))
            elif ch == ']':
                if self._stack and self._stack[-1].kind == 'array':
                    self._stack.pop()
                    self._advance_value_done()
            elif ch == ':':
                if self._stack and self._stack[-1].kind == 'object':
                    self._stack[-1].state = 'expect_value'
            elif ch == ',':
                if self._stack:
                    top = self._stack[-1]
                    if top.kind == 'object':
                        top.current_key = None
                        top.state = 'expect_key_or_end'
                    else:
                        top.state = 'expect_value_or_end'
            else:
                # Primitive tokens (true, false, null, numbers) inside objects/arrays.
                if self._stack and self._stack[-1].state in ('expect_value', 'expect_value_or_end'):
                    self._stack[-1].state = 'expect_comma_or_end'
        return ''.join(out)
