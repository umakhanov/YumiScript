//! Lexer for `.yus` source. A line-for-line port of `lex` in `yumiscript_core/frontend.py`: the same token kinds, the same
//! positions (1-based line and column counted in characters) and the same error messages.
use crate::value::str_repr;
use num_bigint::BigInt;

/// A syntax or semantic error with the position it is reported at.
#[derive(Debug, Clone)]
pub struct SourceError {
    pub detail: String,
    pub line: u32,
    pub col: u32,
}

impl SourceError {
    pub fn at(detail: impl Into<String>, line: u32, col: u32) -> SourceError {
        SourceError { detail: detail.into(), line, col }
    }
    /// `file:line:col: detail`, the text the reference prints.
    pub fn render(&self, file: &str) -> String {
        if file.is_empty() {
            format!("{}:{}: {}", self.line, self.col, self.detail)
        } else {
            format!("{}:{}:{}: {}", file, self.line, self.col, self.detail)
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Val {
    None,
    Int(BigInt),
    Float(f64),
    /// Decoded text of a string literal, or the raw text of an identifier, operator or separator.
    Text(String),
}

#[derive(Debug, Clone)]
pub struct Token {
    /// `ID`, `NUMBER`, `STRING`, `FSTRING`, `NL`, `EOF`, or the keyword / operator text itself.
    pub kind: &'static str,
    pub value: Val,
    pub line: u32,
    pub col: u32,
    /// An f-string with `${...}`: texts and lists of tokens in turn (docs/yep/YEP-0007-expressions-in-texts.md).
    pub parts: Option<std::rc::Rc<Vec<Piece>>>,
}

#[derive(Debug, Clone)]
pub enum Piece {
    Text(String),
    Code(Vec<Token>),
}

impl Token {
    fn new(kind: &'static str, value: Val, line: u32, col: u32) -> Token {
        Token { kind, value, line, col, parts: None }
    }
    /// The value as Python's `str()` shows it, for messages such as `unknown type: 5`.
    pub fn value_text(&self) -> String {
        match &self.value {
            Val::None => "None".into(),
            Val::Int(i) => i.to_string(),
            Val::Float(f) => crate::value::float_repr(*f),
            Val::Text(t) => t.clone(),
        }
    }
    pub fn text(&self) -> &str {
        match &self.value {
            Val::Text(t) => t,
            _ => "",
        }
    }
}

const KEYWORDS: &[&str] = &["let", "var", "fn", "if", "else", "while", "for", "in", "return", "true", "false", "null", "and", "or", "not", "break", "continue"];
const OPERATORS: &[&str] = &["=>", "->", "==", "!=", "<=", ">=",  "+=", "-=", "*=", "/=", "**", "+", "-", "*", "/", "%", "<", ">", "=", "!", "?", "|", "@", ".", ",", ":", "(", ")", "[", "]", "{", "}"];
const OP_KINDS: &[&str] = &["=>", "->", "==", "!=", "<=", ">=",  "+=", "-=", "*=", "/=", "**", "+", "-", "*", "/", "%", "<", ">", "=", "!", "?", "|", "@", ".", ",", ":", "(", ")", "[", "]", "{", "}"];

pub fn is_word(c: char) -> bool {
    crate::unicode_data::is_word(c)
}

pub fn is_id_start(c: char) -> bool {
    crate::unicode_data::is_word_start(c)
}

/// The end of the digits at `at`; one `_` may stand between two of them: 1_000_000.
fn digits_end(chars: &[char], at: usize, radix: u32) -> usize {
    let digit = |i: usize| chars.get(i).is_some_and(|d| d.is_digit(radix));
    let mut e = at;
    loop {
        if digit(e) {
            e += 1;
        } else if e > at && chars.get(e) == Some(&'_') && digit(e + 1) {
            e += 2;
        } else {
            return e;
        }
    }
}

/// Match a quoted literal starting at `at` (the opening quote): the body is any run of non-quote, non-backslash,
/// non-newline characters or backslash-escaped characters. Returns the index after the closing quote.
fn quoted(chars: &[char], at: usize) -> Option<usize> {
    let quote = chars[at];
    let mut i = at + 1;
    while i < chars.len() {
        match chars[i] {
            c if c == quote => return Some(i + 1),
            '\\' => {
                if i + 1 < chars.len() && chars[i + 1] != '\n' {
                    i += 2;
                } else {
                    return None;
                }
            }
            '\n' => return None,
            _ => i += 1,
        }
    }
    None
}

/// Python's `ast.literal_eval` for a string literal: the escapes it understands. `\N{name}` needs the Unicode name
/// table, which this runtime does not carry; it is reported as an error instead of guessed.
pub fn literal_text(body: &[char]) -> Result<String, String> {
    let mut out = String::new();
    let mut i = 0;
    let hex = |digits: &[char]| -> Result<u32, String> {
        let text: String = digits.iter().collect();
        if digits.iter().all(|c| c.is_ascii_hexdigit()) { u32::from_str_radix(&text, 16).map_err(|e| e.to_string()) } else { Err("bad escape".into()) }
    };
    while i < body.len() {
        let c = body[i];
        if c != '\\' {
            out.push(c);
            i += 1;
            continue;
        }
        i += 1;
        let Some(&e) = body.get(i) else { return Err("trailing backslash".into()) };
        i += 1;
        match e {
            '\n' => {}
            '\\' => out.push('\\'),
            '\'' => out.push('\''),
            '"' => out.push('"'),
            'a' => out.push('\u{7}'),
            'b' => out.push('\u{8}'),
            'f' => out.push('\u{c}'),
            'n' => out.push('\n'),
            'r' => out.push('\r'),
            't' => out.push('\t'),
            'v' => out.push('\u{b}'),
            '0'..='7' => {
                let mut value = e.to_digit(8).unwrap();
                let mut taken = 1;
                while taken < 3 && i < body.len() && body[i].is_digit(8) {
                    value = value * 8 + body[i].to_digit(8).unwrap();
                    i += 1;
                    taken += 1;
                }
                out.push(char::from_u32(value).ok_or("bad escape")?);
            }
            'x' | 'u' | 'U' => {
                let width = match e { 'x' => 2, 'u' => 4, _ => 8 };
                if i + width > body.len() {
                    return Err("truncated escape".into());
                }
                let value = hex(&body[i..i + width])?;
                i += width;
                match char::from_u32(value) {
                    Some(ch) => out.push(ch),
                    None => return Err("surrogate or out-of-range escape".into()),
                }
            }
            'N' => return Err("\\N{...} escapes are not supported by this compiler".into()),
            other => {
                out.push('\\');
                out.push(other);
            }
        }
    }
    Ok(out)
}

/// A text inside of ${...} inside of a text ...: so many.  The search for the end of a text goes into the texts inside of it.
const MAX_TEXTS: usize = 100;
thread_local!(static TEXTS_OPEN: std::cell::Cell<usize> = const { std::cell::Cell::new(0) });
struct OpenText;
impl OpenText {
    fn new(line: u32, col: u32) -> Result<OpenText, SourceError> {
        TEXTS_OPEN.set(TEXTS_OPEN.get() + 1);
        let open = OpenText;
        if TEXTS_OPEN.get() > MAX_TEXTS {
            return Err(SourceError::at("maximum nesting or recursion depth exceeded", line, col));
        }
        Ok(open)
    }
}
impl Drop for OpenText {
    fn drop(&mut self) {
        TEXTS_OPEN.set(TEXTS_OPEN.get() - 1);
    }
}

/// The index of the `}` that closes the `${` whose `{` stands at `at`, and that of the `:` before a format; (line, col) is the place of `chars[at]`.
fn expression_end(chars: &[char], at: usize, line: u32, col: u32) -> Result<(usize, Option<usize>), SourceError> {
    let (mut depth, mut i) = (0usize, at + 1);
    let (mut inside, mut colon) = (0i32, None);
    while i < chars.len() && chars[i] != '\n' {
        match chars[i] {
            '"' | '\'' => {
                let end = if chars[i - 1] == 'f' && !is_word(chars[i - 2]) { template_end(chars, i, line, col + (i - at) as u32)?.0 } else { quoted(chars, i) };
                let Some(end) = end else { break };
                i = end;
                continue;
            }
            c if c == '#' || (c == '/' && chars.get(i + 1) == Some(&'/')) => return Err(SourceError::at("a comment cannot stand inside ${ }", line, col + (i - at) as u32)),
            '{' => depth += 1,
            '(' | '[' => inside += 1,
            ')' | ']' => inside -= 1,
            ':' if depth == 0 && inside == 0 && colon.is_none() => colon = Some(i),
            '}' if depth == 0 => return Ok((i, colon)),
            '}' => depth -= 1,
            _ => {}
        }
        i += 1;
    }
    Err(SourceError::at("missing } after ${ (the character $ itself is written $$)", line, col - 1))
}

/// Where a `${...}` has its `$`, its `}` and the `:` before a format.
type Place = (usize, usize, Option<usize>);

/// An f-string whose quote stands at `at` = (line, col): the index after it (None: not closed) and the places `$`, `}` of its `${...}`.
fn template_end(chars: &[char], at: usize, line: u32, col: u32) -> Result<(Option<usize>, Vec<Place>), SourceError> {
    let _open = OpenText::new(line, col)?;
    let mut found = Vec::new();
    let mut i = at + 1;
    while i < chars.len() && chars[i] != '\n' {
        let following = chars.get(i + 1).copied();
        match chars[i] {
            c if c == chars[at] => return Ok((Some(i + 1), found)),
            '\\' if following != Some('$') => {
                if following.is_none() || following == Some('\n') {
                    break;
                }
                i += 2
            }
            '$' if following == Some('$') => i += 2,
            '$' if following == Some('{') => {
                let (end, colon) = expression_end(chars, i + 1, line, col + (i + 1 - at) as u32)?;
                found.push((i, end, colon));
                i = end + 1
            }
            _ => i += 1,
        }
    }
    Ok((None, found))
}

/// Texts over several lines (docs/yep/YEP-0034-texts-over-lines.md): the first character, the index behind the last one, how many characters of every line are not text.
fn block_of(chars: &[char], start: usize, stop: usize, line: u32) -> Result<(usize, usize, usize), SourceError> {
    let mut first = start;
    while first < stop && matches!(chars[first], ' ' | '\t' | '\r') {
        first += 1;
    }
    if first >= stop || chars[first] != '\n' {
        return Ok((start, stop, 0));
    }
    first += 1;
    let (mut common, mut at, mut last) = (None::<&[char]>, first, stop);
    while at <= stop {
        let mut begin = at;
        while begin < stop && matches!(chars[begin], ' ' | '\t') {
            begin += 1;
        }
        let mut end = begin;
        while end < stop && chars[end] != '\n' {
            end += 1;
        }
        let closing = end == stop && begin == stop;
        if closing || (begin < end && chars[begin] != '\r') {
            let blank = &chars[at..begin];
            common = Some(match common {
                None => blank,
                Some(old) => {
                    let same = old.iter().zip(blank).take_while(|(a, b)| a == b).count();
                    if same < old.len() && same < blank.len() {
                        let (line, col) = place_of(chars, start, line, 1, at + same);
                        return Err(SourceError::at("the lines of this text begin some with tabs and some with spaces: use the same for all of them", line, col));
                    }
                    &old[..same]
                }
            });
        }
        if closing {
            last = first.max(at - 1);
            if last > first && chars[last - 1] == '\r' {
                last -= 1;
            }
        }
        at = end + 1;
    }
    Ok((first, last, common.map_or(0, <[char]>::len)))
}

/// chars[from..to] without what does not belong to the text: the characters at the left of every line and the \r of a file from Windows.
fn block_text(chars: &[char], from: usize, to: usize, block: (usize, usize, usize)) -> Vec<char> {
    let (mut i, stop) = (from.max(block.0), to.min(block.1));
    let mut out = Vec::new();
    while i < stop {
        if block.2 > 0 && chars[i - 1] == '\n' {
            let mut left = block.2;
            while left > 0 && i < stop && matches!(chars[i], ' ' | '\t') {
                i += 1;
                left -= 1;
            }
            if i >= stop {
                break;
            }
        }
        if chars[i] != '\r' || chars.get(i + 1) != Some(&'\n') {
            out.push(chars[i]);
        }
        i += 1;
    }
    out
}

/// The line and the column of chars[at]; chars[pos] stands at line:col.
fn place_of(chars: &[char], pos: usize, line: u32, col: u32, at: usize) -> (u32, u32) {
    let (mut l, mut c) = (line, col);
    for x in &chars[pos..at] {
        if *x == '\n' {
            l += 1;
            c = 1;
        } else {
            c += 1;
        }
    }
    (l, c)
}

/// Like template_end for f""" ... """ at `at`, the first of the three quotes.
fn block_end(chars: &[char], at: usize, line: u32, col: u32) -> Result<(Option<usize>, Vec<Place>), SourceError> {
    let _open = OpenText::new(line, col)?;
    let quote = chars[at];
    let mut found = Vec::new();
    let mut i = at + 3;
    let mut known = (at, line, col);
    while i < chars.len() {
        let (c, following) = (chars[i], chars.get(i + 1).copied());
        if c == quote && following == Some(quote) && chars.get(i + 2) == Some(&quote) {
            return Ok((Some(i + 3), found));
        }
        if c == '\\' && following != Some('$') || c == '$' && following == Some('$') {
            i += 2;
        } else if c == '$' && following == Some('{') {
            let here = place_of(chars, known.0, known.1, known.2, i + 1);
            known = (i + 1, here.0, here.1);
            let (end, colon) = expression_end(chars, i + 1, here.0, here.1)?;
            found.push((i, end, colon));
            i = end + 1;
        } else {
            i += 1;
        }
    }
    Ok((None, found))
}

/// The token of an f-string with `${...}` at `pos` and the index after it; None when it has none.
fn template_token(chars: &[char], pos: usize, line: u32, col: u32) -> Result<Option<(Token, usize)>, SourceError> {
    let long = chars.get(pos + 2) == Some(&chars[pos + 1]) && chars.get(pos + 3) == Some(&chars[pos + 1]);
    let (end, found) = if long { block_end(chars, pos + 1, line, col + 1)? } else { template_end(chars, pos + 1, line, col + 1)? };
    let mut block = None;
    let size = if long { 3 } else { 1 };
    if long {
        let Some(end) = end else { return Err(SourceError::at("unterminated multiline string", line, col)) };
        block = Some(block_of(chars, pos + 4, end - 3, line)?);
        if found.is_empty() {
            let value = literal_text(&block_text(chars, pos + 4, end - 3, block.unwrap())).map_err(|_| SourceError::at("invalid multiline string", line, col))?;
            return Ok(Some((Token::new("FSTRING", Val::Text(value), line, col), end)));
        }
    }
    if found.is_empty() {
        return Ok(None);
    }
    let Some(end) = end else { return Err(SourceError::at(format!("unexpected character {}", str_repr(&chars[pos + 1].to_string())), line, col + 1)) };
    let text = |from: usize, to: usize| {
        let mut raw = block.map_or_else(|| chars[from..to].to_vec(), |b| block_text(chars, from, to, b));
        if raw.iter().rev().take_while(|c| **c == '\\').count() % 2 == 1 {
            raw.push('\\'); // the backslash of \$ stays a backslash
        }
        literal_text(&raw).map(Piece::Text).map_err(|_| SourceError::at("invalid string", line, col))
    };
    let mut parts = Vec::new();
    let mut start = pos + 1 + size;
    for (dollar, close, colon) in found {
        parts.push(text(start, dollar)?);
        // the ${...} stands on one line
        let (line, column) = place_of(chars, pos, line, col, dollar);
        let place = |i: usize| column + (i - dollar) as u32;
        let mut inner = lex_chars(&chars[dollar + 2..colon.unwrap_or(close)], line, place(dollar + 2))?;
        if inner.len() == 1 {
            return Err(SourceError::at("empty ${}: write an expression inside, or $$ for the character $", line, place(dollar)));
        }
        if let Some(colon) = colon {
            inner.insert(inner.len() - 1, Token::new("FORMAT", Val::Text(chars[colon + 1..close].iter().collect()), line, place(colon)));
        }
        inner.insert(inner.len() - 1, Token::new("}", Val::Text("}".into()), line, place(close)));
        parts.push(Piece::Code(inner));
        start = close + 1;
    }
    parts.push(text(start, end - size)?);
    let raw = block.map_or_else(|| chars[pos + 2..end - 1].to_vec(), |b| block_text(chars, pos + 4, end - 3, b));
    let mut token = Token::new("FSTRING", Val::Text(raw.into_iter().collect()), line, col);
    token.parts = Some(std::rc::Rc::new(parts));
    Ok(Some((token, end)))
}

pub fn lex(source: &str) -> Result<Vec<Token>, SourceError> {
    // a leading UTF-8 byte order mark (EF BB BF) is not part of the program; columns count from the first real character (KL-50); a mark anywhere else is still an error
    let chars: Vec<char> = source.strip_prefix('\u{feff}').unwrap_or(source).chars().collect();
    lex_chars(&chars, 1, 1)
}

fn lex_chars(chars: &[char], mut line: u32, mut col: u32) -> Result<Vec<Token>, SourceError> {
    let mut out: Vec<Token> = Vec::new();
    let mut pos = 0usize;
    let mut depth = 0usize;
    // The body of a function literal, `fn(x) { ... }`, may stand inside ( ) or [ ] and its newlines still end statements (selfhost/lexer.yus has the same rule).
    let mut literals: Vec<bool> = Vec::new();
    let mut braces: Vec<Option<usize>> = Vec::new();
    let mut after_parameters: Option<usize> = None;
    // the braces with parts, `card { ... }`, are such a body too, those of `if VALUE {` are not; a `for` in [ ] makes a list: (the open ( and [ around an `if` or `for`
    // that waits for them, is it a `for`) (docs/yep/YEP-0035-parts-in-braces.md, YEP-0036-lists-by-loops.md)
    let mut waiting: Vec<(usize, bool)> = Vec::new();
    let mut previous = "";
    let starts = |at: usize, text: &str| text.chars().enumerate().all(|(k, c)| chars.get(at + k) == Some(&c));
    while pos < chars.len() {
        if starts(pos, "\"\"\"") || starts(pos, "'''") {
            let delimiter: String = chars[pos..pos + 3].iter().collect();
            let mut end = pos + 3;
            while end < chars.len() && !starts(end, &delimiter) {
                end += if chars[end] == '\\' { 2 } else { 1 };
            }
            if end >= chars.len() {
                return Err(SourceError::at("unterminated multiline string", line, col));
            }
            let raw = &chars[pos..end + 3];
            let value = literal_text(&block_text(chars, pos + 3, end, block_of(chars, pos + 3, end, line)?)).map_err(|_| SourceError::at("invalid multiline string", line, col))?;
            out.push(Token::new("STRING", Val::Text(value), line, col));
            let newlines = raw.iter().filter(|c| **c == '\n').count() as u32;
            line += newlines;
            if newlines > 0 {
                let tail = raw.iter().rposition(|c| *c == '\n').unwrap();
                col = (raw.len() - tail - 1) as u32 + 1;
            } else {
                col += raw.len() as u32;
            }
            pos = end + 3;
            continue;
        }
        let c = chars[pos];
        if c == 'f' && matches!(chars.get(pos + 1), Some('"' | '\'')) {
            if let Some((token, end)) = template_token(chars, pos, line, col)? {
                out.push(token);
                previous = "FSTRING";
                (line, col) = place_of(chars, pos, line, col, end);
                pos = end;
                continue;
            }
        }
        let (kind, end): (&'static str, usize);
        if (c == '/' && chars.get(pos + 1) == Some(&'/')) || c == '#' {
            let mut e = pos;
            while e < chars.len() && chars[e] != '\n' {
                e += 1;
            }
            (kind, end) = ("COMMENT", e);
        } else if matches!(c, ' ' | '\t' | '\r') {
            let mut e = pos;
            while e < chars.len() && matches!(chars[e], ' ' | '\t' | '\r') {
                e += 1;
            }
            (kind, end) = ("SPACE", e);
        } else if c == '\n' || c == ';' {
            (kind, end) = ("NL", pos + 1);
        } else if c == '0' && matches!(chars.get(pos + 1), Some('x' | 'X')) && chars.get(pos + 2).is_some_and(|d| d.is_ascii_hexdigit()) {
            let e = digits_end(chars, pos + 2, 16);
            (kind, end) = ("NUMBER", e);
        } else if c == '0' && matches!(chars.get(pos + 1), Some('b' | 'B')) && matches!(chars.get(pos + 2), Some('0' | '1')) {
            let e = digits_end(chars, pos + 2, 2);
            (kind, end) = ("NUMBER", e);
        } else if c.is_ascii_digit() {
            let mut e = digits_end(chars, pos, 10);
            if chars.get(e) == Some(&'.') && chars.get(e + 1).is_some_and(|d| d.is_ascii_digit()) {
                e = digits_end(chars, e + 1, 10);
            }
            if matches!(chars.get(e), Some('e' | 'E')) {
                // 1e6, 2.5e-3
                let digits = if matches!(chars.get(e + 1), Some('+' | '-')) { e + 2 } else { e + 1 };
                if chars.get(digits).is_some_and(|d| d.is_ascii_digit()) {
                    e = digits;
                    while e < chars.len() && chars[e].is_ascii_digit() {
                        e += 1;
                    }
                }
            }
            (kind, end) = ("NUMBER", e);
        } else if c == 'f' && matches!(chars.get(pos + 1), Some('"') | Some('\'')) && quoted(chars, pos + 1).is_some() {
            (kind, end) = ("FSTRING", quoted(chars, pos + 1).unwrap());
        } else if (c == '"' || c == '\'') && quoted(chars, pos).is_some() {
            (kind, end) = ("STRING", quoted(chars, pos).unwrap());
        } else if is_id_start(c) {
            let mut e = pos + 1;
            while e < chars.len() && is_word(chars[e]) {
                e += 1;
            }
            (kind, end) = ("ID", e);
        } else {
            let hit = OPERATORS.iter().position(|op| starts(pos, op));
            match hit {
                Some(k) => (kind, end) = ("OP", pos + OPERATORS[k].chars().count()),
                None => return Err(SourceError::at(format!("unexpected character {}", str_repr(&c.to_string())), line, col)),
            }
        }
        let raw: String = chars[pos..end].iter().collect();
        let mut token_kind = kind;
        let mut value = Val::Text(raw.clone());
        match kind {
            "NUMBER" => {
                let raw = raw.replace('_', "");
                let radix = match raw.get(..2) {
                    Some("0x" | "0X") => 16,
                    Some("0b" | "0B") => 2,
                    _ => 10,
                };
                value = if radix != 10 {
                    let value = BigInt::parse_bytes(raw[2..].as_bytes(), radix).filter(|v| raw.len() <= 3000 || raw.len() <= 15000 && v.to_str_radix(10).len() <= 4300);
                    Val::Int(value.ok_or_else(|| SourceError::at("invalid numeric literal", line, col))?)
                } else if raw.contains(['.', 'e', 'E']) {
                    Val::Float(raw.parse::<f64>().ok().filter(|v| v.is_finite()).ok_or(()).map_err(|_| SourceError::at("invalid numeric literal", line, col))?)
                } else {
                    Val::Int(raw.parse::<BigInt>().ok().filter(|_| raw.len() <= 4300).ok_or(()).map_err(|_| SourceError::at("invalid numeric literal", line, col))?)
                };
            }
            "STRING" | "FSTRING" => {
                let (from, to) = (pos + if kind == "FSTRING" { 2 } else { 1 }, end - 1);
                value = Val::Text(literal_text(&chars[from..to]).map_err(|_| SourceError::at("invalid string", line, col))?);
            }
            "OP" => token_kind = OP_KINDS[OPERATORS.iter().position(|op| *op == raw).unwrap()],
            "ID" => {
                if let Some(k) = KEYWORDS.iter().position(|w| *w == raw) {
                    token_kind = KEYWORDS[k];
                }
            }
            _ => {}
        }
        let is_newline = raw == "\n";
        if token_kind != "COMMENT" && token_kind != "SPACE" && !(depth > 0 && is_newline) {
            out.push(Token::new(token_kind, value, line, col));
        }
        match token_kind {
            "(" | "[" => {
                depth += 1;
                literals.push(token_kind == "(" && previous == "fn");
            }
            ")" | "]" => {
                depth = depth.saturating_sub(1);
                if literals.pop() == Some(true) {
                    after_parameters = Some(literals.len());
                }
            }
            "{" => {
                if after_parameters == Some(literals.len()) {
                    braces.push(Some(depth));
                    depth = 0;
                } else if waiting.last().is_some_and(|w| w.0 == literals.len())
                    && matches!(previous, "ID" | "NUMBER" | "STRING" | "FSTRING" | ")" | "]" | "}" | "true" | "false" | "null")
                {
                    if waiting.pop().is_some_and(|w| w.1) {
                        braces.push(Some(depth));
                        depth = 0;
                    } else {
                        braces.push(None);
                    }
                } else if previous == "ID" || previous == ")" {
                    braces.push(Some(depth));
                    depth = 0;
                } else {
                    braces.push(None);
                }
                after_parameters = None;
            }
            "}" => {
                if let Some(Some(outer)) = braces.pop() {
                    depth = outer;
                }
            }
            "=>" => after_parameters = None,
            "if" | "for" => waiting.push((literals.len(), token_kind == "for")),
            _ => {}
        }
        if token_kind != "COMMENT" && token_kind != "SPACE" && !is_newline {
            previous = token_kind;
        }
        let newlines = raw.chars().filter(|c| *c == '\n').count() as u32;
        if newlines > 0 {
            line += newlines;
            col = raw.rsplit('\n').next().unwrap().chars().count() as u32 + 1;
        } else {
            col += raw.chars().count() as u32;
        }
        pos = end;
    }
    out.push(Token::new("EOF", Val::None, line, col));
    Ok(out)
}
