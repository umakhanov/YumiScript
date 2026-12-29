//! Mutable growth buffers (`std.collections.list_builder`, `string_builder`, `byte_buffer`), the Rust twin of
//! `yumiscript_core/buffers.py`: same methods, same error text. Bytes are lists of integers in 0..255.
use crate::ops::{norm, to_big};
use crate::value::{err, Rt, Value};
use num_bigint::BigInt;
use num_traits::Signed;
use std::cell::RefCell;
use std::rc::Rc;

pub const MAX_ITEMS: usize = 1 << 28;

pub enum Buffer {
    List(Vec<Value>),
    Text(String, usize),
    Bytes(Vec<u8>),
}

pub type BufRef = Rc<RefCell<Buffer>>;

/// A method looked up on a buffer (`b.push`), ready to be called.
pub struct Bound {
    pub buffer: BufRef,
    pub method: String,
}

impl Buffer {
    pub fn label(&self) -> &'static str {
        match self {
            Buffer::List(_) => "list_builder",
            Buffer::Text(..) => "string_builder",
            Buffer::Bytes(_) => "byte_buffer",
        }
    }
    pub fn len(&self) -> usize {
        match self {
            Buffer::List(l) => l.len(),
            Buffer::Text(_, n) => *n,
            Buffer::Bytes(b) => b.len(),
        }
    }
}

pub fn new_list() -> Value {
    Value::Buf(Rc::new(RefCell::new(Buffer::List(Vec::new()))))
}
pub fn new_text() -> Value {
    Value::Buf(Rc::new(RefCell::new(Buffer::Text(String::new(), 0))))
}
pub fn new_bytes() -> Value {
    Value::Buf(Rc::new(RefCell::new(Buffer::Bytes(Vec::new()))))
}

pub fn show(b: &Buffer) -> String {
    format!("<{} of {}>", b.label(), b.len())
}

/// `(action, signed, bits, big_endian)` for names like `put_u32_le`; `None` when the name is not of that shape.
fn numeric(name: &str) -> Option<(&str, bool, usize, bool)> {
    let (action, rest) = name.split_once('_')?;
    if !matches!(action, "put" | "set" | "read") {
        return None;
    }
    let (kind, order) = match rest.split_once('_') {
        Some((k, o)) => (k, Some(o)),
        None => (rest, None),
    };
    let signed = match kind.as_bytes().first()? {
        b'u' => false,
        b'i' => true,
        _ => return None,
    };
    let bits: usize = match &kind[1..] {
        "8" => 8,
        "16" => 16,
        "32" => 32,
        "64" => 64,
        _ => return None,
    };
    let big = match order {
        None => false,
        Some("le") => false,
        Some("be") => true,
        _ => return None,
    };
    Some((action, signed, bits, big))
}

fn methods(kind: &Buffer) -> &'static [&'static str] {
    match kind {
        Buffer::List(_) => &["push", "extend", "pop", "last", "get", "set", "len", "clear", "reserve", "to_list", "take"],
        Buffer::Text(..) => &["push", "len", "clear", "reserve", "to_string", "take"],
        Buffer::Bytes(_) => &["push", "extend", "put_text", "pad_to", "get", "set", "slice", "pop", "len", "clear", "reserve", "to_list", "take", "to_text"],
    }
}

/// `b.name`: a bound method, or the reference's "unknown ... method" error.
pub fn member(buffer: &BufRef, name: &str) -> Rt<Value> {
    let kind = buffer.borrow();
    let known = methods(&kind).contains(&name) || (matches!(*kind, Buffer::Bytes(_)) && numeric(name).is_some());
    if !known {
        return err(format!("unknown {} method: {}", kind.label(), name));
    }
    drop(kind);
    Ok(Value::Bound(Rc::new(Bound { buffer: buffer.clone(), method: name.to_string() })))
}

fn int_of(v: &Value) -> Option<BigInt> {
    match v {
        Value::Int(_) | Value::Big(_) => to_big(v),
        _ => None,
    }
}

fn index(label: &str, v: &Value, what: &str) -> Rt<i64> {
    match v {
        Value::Int(i) => Ok(*i),
        // an integer beyond 64 bits is never a valid position; the reference reports it as out of range
        Value::Big(b) => Ok(if b.is_negative() { i64::MIN } else { i64::MAX }),
        _ => err(format!("{}: {} must be an integer", label, what)),
    }
}

fn room(label: &str, size: usize, extra: usize) -> Rt<()> {
    if size.saturating_add(extra) > MAX_ITEMS {
        return err(format!("{}: size limit exceeded", label));
    }
    Ok(())
}

fn byte(v: &Value) -> Option<u8> {
    match v {
        Value::Int(i) if (0..=255).contains(i) => Some(*i as u8),
        _ => None,
    }
}

fn byte_list(label: &str, v: &Value) -> Rt<Vec<u8>> {
    if let Value::List(l) = v {
        let bytes: Option<Vec<u8>> = l.iter().map(byte).collect();
        if let Some(b) = bytes {
            return Ok(b);
        }
    }
    err(format!("{}: expected list of bytes (integers in 0..255)", label))
}

pub fn int_to_bytes(prefix: &str, value: &Value, size: usize, big_endian: bool, signed: bool) -> Rt<Vec<u8>> {
    let Some(n) = int_of(value) else {
        return err(format!("{}expected an integer", prefix));
    };
    let bits = size * 8;
    let (low, high) = if signed {
        (-(BigInt::from(1) << (bits - 1)), (BigInt::from(1) << (bits - 1)) - 1)
    } else {
        (BigInt::from(0), (BigInt::from(1) << bits) - 1)
    };
    if n < low || n > high {
        return err(format!("{}value out of range for {} {}-bit integer", prefix, if signed { "signed" } else { "unsigned" }, bits));
    }
    let modulus = BigInt::from(1) << bits;
    let unsigned = if n.is_negative() { n + &modulus } else { n };
    let mut out = vec![0u8; size];
    let (_, digits) = unsigned.to_bytes_le();
    out[..digits.len()].copy_from_slice(&digits);
    if big_endian {
        out.reverse();
    }
    Ok(out)
}

pub fn bytes_to_int(prefix: &str, items: &Value, big_endian: bool, signed: bool) -> Rt<Value> {
    let Value::List(l) = items else {
        return err(format!("{}expected list of bytes (integers in 0..255)", prefix));
    };
    let Some(mut bytes) = l.iter().map(byte).collect::<Option<Vec<u8>>>() else {
        return err(format!("{}expected list of bytes (integers in 0..255)", prefix));
    };
    if bytes.is_empty() {
        return err(format!("{}expected at least one byte", prefix));
    }
    if big_endian {
        bytes.reverse();
    }
    let mut n = BigInt::from_bytes_le(num_bigint::Sign::Plus, &bytes);
    if signed && bytes.last().is_some_and(|b| b & 0x80 != 0) {
        n -= BigInt::from(1) << (bytes.len() * 8);
    }
    Ok(norm(n))
}

fn bytes_value(bytes: &[u8]) -> Value {
    Value::List(Rc::new(bytes.iter().map(|b| Value::Int(*b as i64)).collect()))
}

fn reserve(label: &str, arg: &Value) -> Rt<Value> {
    match arg {
        Value::Int(n) if (0..=MAX_ITEMS as i64).contains(n) => Ok(Value::Null),
        _ => err(format!("{}.reserve: expected a size in 0..{}", label, MAX_ITEMS)),
    }
}

pub fn call_method(buffer: &BufRef, method: &str, args: &[Value]) -> Rt<Value> {
    let mut b = buffer.borrow_mut();
    let label = b.label();
    match (&mut *b, method) {
        (Buffer::List(items), m) => match (m, args) {
            ("push", [x]) => {
                room(label, items.len(), 1)?;
                items.push(x.clone());
                Ok(Value::Null)
            }
            ("extend", [Value::List(xs)]) => {
                room(label, items.len(), xs.len())?;
                items.extend(xs.iter().cloned());
                Ok(Value::Null)
            }
            ("extend", [_]) => err("list_builder.extend: expected a list"),
            ("pop", []) => items.pop().map_or_else(|| err("list_builder.pop: empty"), Ok),
            ("last", []) => items.last().cloned().map_or_else(|| err("list_builder.last: empty"), Ok),
            ("get", [i]) => {
                let i = index("list_builder.get", i, "index")?;
                usize::try_from(i).ok().and_then(|i| items.get(i).cloned()).map_or_else(|| err("list_builder.get: index out of range"), Ok)
            }
            ("set", [i, x]) => {
                let i = index("list_builder.set", i, "index")?;
                match usize::try_from(i).ok().filter(|i| *i < items.len()) {
                    Some(i) => {
                        items[i] = x.clone();
                        Ok(Value::Null)
                    }
                    None => err("list_builder.set: index out of range"),
                }
            }
            ("len", []) => Ok(Value::Int(items.len() as i64)),
            ("clear", []) => {
                items.clear();
                Ok(Value::Null)
            }
            ("reserve", [n]) => reserve(label, n),
            ("to_list", []) => Ok(Value::List(Rc::new(items.clone()))),
            ("take", []) => Ok(Value::List(Rc::new(std::mem::take(items)))),
            _ => arity_error(label, m, args),
        },
        (Buffer::Text(text, count), m) => match (m, args) {
            ("push", [Value::Str(s)]) => {
                let n = s.chars().count();
                room(label, *count, n)?;
                text.push_str(s);
                *count += n;
                Ok(Value::Null)
            }
            ("push", [_]) => err("string_builder.push: expected text"),
            ("len", []) => Ok(Value::Int(*count as i64)),
            ("clear", []) => {
                text.clear();
                *count = 0;
                Ok(Value::Null)
            }
            ("reserve", [n]) => reserve(label, n),
            ("to_string", []) => Ok(Value::str(text)),
            ("take", []) => {
                *count = 0;
                Ok(Value::str(&std::mem::take(text)))
            }
            _ => arity_error(label, m, args),
        },
        (Buffer::Bytes(data), m) => {
            if let Some((action, signed, bits, big)) = numeric(m) {
                let size = bits / 8;
                let full = format!("byte_buffer.{}", m);
                let prefix = format!("{}: ", full);
                return match (action, args) {
                    ("put", [v]) => {
                        room(label, data.len(), size)?;
                        data.extend(int_to_bytes(&prefix, v, size, big, signed)?);
                        Ok(Value::Null)
                    }
                    ("set", [off, v]) => {
                        let off = index(&full, off, "offset")?;
                        let at = usize::try_from(off).ok().filter(|o| *o <= data.len().saturating_sub(size) && data.len() >= size);
                        let Some(at) = at else { return err(format!("{}: offset out of range", full)) };
                        let bytes = int_to_bytes(&prefix, v, size, big, signed)?;
                        data[at..at + size].copy_from_slice(&bytes);
                        Ok(Value::Null)
                    }
                    ("read", [off]) => {
                        let off = index(&full, off, "offset")?;
                        let at = usize::try_from(off).ok().filter(|o| *o <= data.len().saturating_sub(size) && data.len() >= size);
                        let Some(at) = at else { return err(format!("{}: offset out of range", full)) };
                        bytes_to_int("", &bytes_value(&data[at..at + size]), big, signed)
                    }
                    _ => arity_error(label, m, args),
                };
            }
            match (m, args) {
                ("push", [v]) => match byte(v) {
                    Some(x) => {
                        room(label, data.len(), 1)?;
                        data.push(x);
                        Ok(Value::Null)
                    }
                    None => err("byte_buffer.push: expected an integer in 0..255"),
                },
                ("extend", [v]) => {
                    let bytes = byte_list("byte_buffer.extend", v)?;
                    room(label, data.len(), bytes.len())?;
                    data.extend(bytes);
                    Ok(Value::Null)
                }
                ("put_text", [Value::Str(s)]) => {
                    room(label, data.len(), s.len())?;
                    data.extend_from_slice(s.as_bytes());
                    Ok(Value::Null)
                }
                ("put_text", [_]) => err("byte_buffer.put_text: expected text"),
                ("pad_to", [a]) | ("pad_to", [a, _]) => {
                    let fill = match args.get(1) {
                        None => Some(0u8),
                        Some(f) => byte(f),
                    };
                    let alignment = match a {
                        Value::Int(n) if (1..=1 << 20).contains(n) => *n as usize,
                        _ => return err("byte_buffer.pad_to: expected an alignment in 1..1048576"),
                    };
                    let Some(fill) = fill else { return err("byte_buffer.pad_to: fill must be a byte") };
                    let extra = (alignment - data.len() % alignment) % alignment;
                    room(label, data.len(), extra)?;
                    data.extend(std::iter::repeat(fill).take(extra));
                    Ok(Value::Null)
                }
                ("get", [i]) => {
                    let i = index("byte_buffer.get", i, "index")?;
                    usize::try_from(i).ok().and_then(|i| data.get(i)).map_or_else(|| err("byte_buffer.get: index out of range"), |b| Ok(Value::Int(*b as i64)))
                }
                ("set", [i, v]) => {
                    let i = index("byte_buffer.set", i, "index")?;
                    let Some(at) = usize::try_from(i).ok().filter(|i| *i < data.len()) else { return err("byte_buffer.set: index out of range") };
                    match byte(v) {
                        Some(x) => {
                            data[at] = x;
                            Ok(Value::Null)
                        }
                        None => err("byte_buffer.set: expected an integer in 0..255"),
                    }
                }
                ("slice", [a, z]) => {
                    let start = index("byte_buffer.slice", a, "index")?;
                    let stop = index("byte_buffer.slice", z, "index")?;
                    if 0 <= start && start <= stop && (stop as u64) <= data.len() as u64 {
                        Ok(bytes_value(&data[start as usize..stop as usize]))
                    } else {
                        err("byte_buffer.slice: range out of bounds")
                    }
                }
                ("pop", []) => data.pop().map_or_else(|| err("byte_buffer.pop: empty"), |b| Ok(Value::Int(b as i64))),
                ("len", []) => Ok(Value::Int(data.len() as i64)),
                ("clear", []) => {
                    data.clear();
                    Ok(Value::Null)
                }
                ("reserve", [n]) => reserve(label, n),
                ("to_list", []) => Ok(bytes_value(data)),
                ("take", []) => {
                    let out = bytes_value(data);
                    data.clear();
                    Ok(out)
                }
                ("to_text", []) => match std::str::from_utf8(data) {
                    Ok(s) => Ok(Value::str(s)),
                    Err(_) => err("byte_buffer.to_text: invalid UTF-8"),
                },
                _ => arity_error(label, m, args),
            }
        }
    }
}

fn arity_error(label: &str, method: &str, args: &[Value]) -> Rt<Value> {
    err(format!("{}.{}() called with {} unsupported argument{}", label, method, args.len(), if args.len() == 1 { "" } else { "s" }))
}
