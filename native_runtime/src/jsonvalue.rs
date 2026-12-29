//! `std.json.parse`: the scanner of CPython's `json` module (the C one the reference runs), with the same error messages
//! and positions (Python 3.13 wording, including the "Illegal trailing comma" messages), producing YumiScript values.
use crate::collections::MapData;
use crate::ops;
use crate::value::*;
use num_bigint::BigInt;
use std::rc::Rc;

struct Scan<'a> {
    name: &'a str,
    s: Vec<char>,
}

enum Stop {
    /// `StopIteration(idx)`: "Expecting value" at idx.
    Value(usize),
    Fail(Fail),
}

type R<T> = Result<T, Stop>;

impl Scan<'_> {
    fn error<T>(&self, message: &str, pos: usize) -> R<T> {
        let lineno = self.s[..pos].iter().filter(|c| **c == '\n').count() + 1;
        let colno = match self.s[..pos].iter().rposition(|c| *c == '\n') {
            Some(i) => pos - i,
            None => pos + 1,
        };
        Err(Stop::Fail(Fail::Error(format!("{}: {}: line {} column {} (char {})", self.name, message, lineno, colno, pos))))
    }

    fn skip(&self, mut i: usize) -> usize {
        while i < self.s.len() && matches!(self.s[i], ' ' | '\t' | '\n' | '\r') {
            i += 1;
        }
        i
    }

    fn at(&self, i: usize) -> Option<char> {
        self.s.get(i).copied()
    }

    fn string(&self, begin: usize) -> R<(String, usize)> {
        // `begin` is the index of the opening quote
        let len = self.s.len();
        let mut end = begin + 1;
        let mut out = String::new();
        loop {
            let mut next = end;
            let mut c = '\0';
            while next < len {
                c = self.s[next];
                if c == '"' || c == '\\' {
                    break;
                }
                if (c as u32) <= 0x1f {
                    return self.error("Invalid control character at", next);
                }
                next += 1;
            }
            if next >= len || !(c == '"' || c == '\\') {
                return self.error("Unterminated string starting at", begin);
            }
            out.extend(&self.s[end..next]);
            next += 1;
            if c == '"' {
                return Ok((out, next));
            }
            if next == len {
                return self.error("Unterminated string starting at", begin);
            }
            let esc = self.s[next];
            if esc != 'u' {
                end = next + 1;
                let ch = match esc {
                    '"' => '"',
                    '\\' => '\\',
                    '/' => '/',
                    'b' => '\u{8}',
                    'f' => '\u{c}',
                    'n' => '\n',
                    'r' => '\r',
                    't' => '\t',
                    _ => return self.error("Invalid \\escape", end - 2),
                };
                out.push(ch);
            } else {
                next += 1;
                end = next + 4;
                if end >= len {
                    return self.error("Invalid \\uXXXX escape", next - 1);
                }
                let mut c = 0u32;
                for k in next..end {
                    match self.s[k].to_digit(16) {
                        Some(d) if self.s[k].is_ascii() => c = c << 4 | d,
                        _ => return self.error("Invalid \\uXXXX escape", end - 5),
                    }
                }
                next = end;
                if (0xd800..0xdc00).contains(&c) && end + 6 < len && self.s[next] == '\\' && self.s[next + 1] == 'u' {
                    // a surrogate pair
                    let mut c2 = 0u32;
                    let end2 = end + 6;
                    for k in next + 2..end2 {
                        match self.s[k].to_digit(16) {
                            Some(d) if self.s[k].is_ascii() => c2 = c2 << 4 | d,
                            _ => return self.error("Invalid \\uXXXX escape", end2 - 5),
                        }
                    }
                    if (0xdc00..0xe000).contains(&c2) {
                        c = 0x10000 + ((c - 0xd800) << 10) + (c2 - 0xdc00);
                        end = end2;
                    }
                }
                match char::from_u32(c) {
                    Some(ch) => out.push(ch),
                    None => return Err(Stop::Fail(Fail::Unsupported("JSON string with a lone surrogate escape (Rust text cannot hold it)".into()))),
                }
            }
        }
    }

    fn value(&self, idx: usize, depth: usize) -> R<(Value, usize)> {
        if depth > 900 {
            return Err(Stop::Fail(Fail::Unsupported("JSON nested deeper than the reference's recursion limit".into())));
        }
        let Some(c) = self.at(idx) else { return Err(Stop::Value(idx)) };
        let word = |w: &str| self.s[idx..].iter().take(w.len()).collect::<String>() == w;
        match c {
            '"' => {
                let (text, next) = self.string(idx)?;
                Ok((Value::str(&text), next))
            }
            '{' => self.object(idx, depth),
            '[' => self.array(idx, depth),
            'n' if word("null") => Ok((Value::Null, idx + 4)),
            't' if word("true") => Ok((Value::Bool(true), idx + 4)),
            'f' if word("false") => Ok((Value::Bool(false), idx + 5)),
            'N' if word("NaN") => Err(Stop::Fail(Fail::Error(format!("{}: invalid JSON number: NaN", self.name)))),
            'I' if word("Infinity") => Err(Stop::Fail(Fail::Error(format!("{}: invalid JSON number: Infinity", self.name)))),
            '-' if word("-Infinity") => Err(Stop::Fail(Fail::Error(format!("{}: invalid JSON number: -Infinity", self.name)))),
            _ => self.number(idx),
        }
    }

    fn number(&self, idx: usize) -> R<(Value, usize)> {
        let mut i = idx;
        if self.at(i) == Some('-') {
            i += 1;
        }
        match self.at(i) {
            Some('0') => i += 1,
            Some(c) if ('1'..='9').contains(&c) => {
                while self.at(i).is_some_and(|c| c.is_ascii_digit()) {
                    i += 1;
                }
            }
            _ => return Err(Stop::Value(idx)),
        }
        let int_end = i;
        let mut is_float = false;
        if self.at(i) == Some('.') && self.at(i + 1).is_some_and(|c| c.is_ascii_digit()) {
            i += 1;
            while self.at(i).is_some_and(|c| c.is_ascii_digit()) {
                i += 1;
            }
            is_float = true;
        }
        if matches!(self.at(i), Some('e') | Some('E')) {
            let mut k = i + 1;
            if matches!(self.at(k), Some('+') | Some('-')) {
                k += 1;
            }
            if self.at(k).is_some_and(|c| c.is_ascii_digit()) {
                while self.at(k).is_some_and(|c| c.is_ascii_digit()) {
                    k += 1;
                }
                i = k;
                is_float = true;
            }
        }
        let text: String = self.s[idx..i].iter().collect();
        if is_float {
            return Ok((Value::Float(text.parse::<f64>().unwrap_or(f64::NAN)), i));
        }
        let digits = int_end - idx - (self.s[idx] == '-') as usize;
        if digits > 4300 {
            return Err(Stop::Fail(Fail::Error(format!(
                "{}: Exceeds the limit (4300 digits) for integer string conversion: value has {} digits; split the number into parts first",
                self.name, digits
            ))));
        }
        let big: BigInt = text.parse().unwrap_or_default();
        Ok((ops::norm(big), i))
    }

    fn object(&self, start: usize, depth: usize) -> R<(Value, usize)> {
        let mut map = MapData::new();
        let mut idx = self.skip(start + 1);
        if self.at(idx) != Some('}') {
            loop {
                if self.at(idx) != Some('"') {
                    return self.error("Expecting property name enclosed in double quotes", idx);
                }
                let (key, next) = self.string(idx)?;
                idx = self.skip(next);
                if self.at(idx) != Some(':') {
                    return self.error("Expecting ':' delimiter", idx);
                }
                idx = self.skip(idx + 1);
                let (value, next) = self.value(idx, depth + 1)?;
                map.insert(Value::str(&key), value);
                idx = self.skip(next);
                if self.at(idx) == Some('}') {
                    break;
                }
                if self.at(idx) != Some(',') {
                    return self.error("Expecting ',' delimiter", idx);
                }
                let comma = idx;
                idx = self.skip(idx + 1);
                if self.at(idx) == Some('}') {
                    return self.error("Illegal trailing comma before end of object", comma);
                }
            }
        }
        Ok((Value::Map(Rc::new(map)), idx + 1))
    }

    fn array(&self, start: usize, depth: usize) -> R<(Value, usize)> {
        let mut items = Vec::new();
        let mut idx = self.skip(start + 1);
        if self.at(idx) != Some(']') {
            loop {
                let (value, next) = self.value(idx, depth + 1)?;
                items.push(value);
                idx = self.skip(next);
                if self.at(idx) == Some(']') {
                    break;
                }
                if self.at(idx) != Some(',') {
                    return self.error("Expecting ',' delimiter", idx);
                }
                let comma = idx;
                idx = self.skip(idx + 1);
                if self.at(idx) == Some(']') {
                    return self.error("Illegal trailing comma before end of array", comma);
                }
            }
        }
        Ok((Value::List(Rc::new(items)), idx + 1))
    }
}

/// Parse `text` like `std.json.parse`; `name` is the call name used to prefix error messages.
pub fn parse(name: &str, text: &str) -> Rt<Value> {
    let scan = Scan { name, s: text.chars().collect() };
    if scan.s.first() == Some(&'\u{feff}') {
        return match scan.error::<()>("Unexpected UTF-8 BOM (decode using utf-8-sig)", 0) {
            Err(Stop::Fail(f)) => Err(f),
            _ => unreachable!(),
        };
    }
    let finish = |r: R<Value>| match r {
        Ok(v) => Ok(v),
        Err(Stop::Fail(f)) => Err(f),
        Err(Stop::Value(_)) => unreachable!(),
    };
    let start = scan.skip(0);
    let outcome = match scan.value(start, 0) {
        Ok((value, end)) => {
            let end = scan.skip(end);
            if end != scan.s.len() {
                scan.error("Extra data", end).map(|()| value)
            } else {
                Ok(value)
            }
        }
        Err(Stop::Value(at)) => scan.error("Expecting value", at),
        Err(other) => Err(other),
    };
    let value = finish(outcome)?;
    validate(name, &value, 1)?;
    Ok(value)
}

/// `validate_json` of the reference: the decoded value may not nest deeper than 128 or hold a non-finite number.
fn validate(name: &str, v: &Value, depth: usize) -> Rt<()> {
    if depth > 129 {
        return err(format!("{}: JSON nesting exceeds 128", name));
    }
    match v {
        Value::Map(m) => m.iter().try_for_each(|(_, item)| validate(name, item, depth + 1)),
        Value::List(l) => l.iter().try_for_each(|item| validate(name, item, depth + 1)),
        Value::Float(f) if !f.is_finite() => err(format!("{}: JSON number must be finite", name)),
        _ => Ok(()),
    }
}
