//! The part of the standard library (`import std.NAME as x`) that runs without Python.
//!
//! Rules for every function here: on the inputs it handles it gives exactly what `yumiscript_core/stdlib.py` gives (the tests
//! run both and compare); on inputs whose Python behaviour depends on library details that are not ported (odd argument
//! types, the text of Python's own TypeErrors, rarely used options) it stops with `Fail::Unsupported`, which the command
//! line reports as exit status 3 — never a different answer. Modules that are not ported at all say so when imported.
use crate::collections::{MapData, SetData};
use crate::ops;
use crate::value::*;
use num_bigint::BigInt;
use num_traits::{FromPrimitive, Zero};
use std::io::Write;
use std::rc::Rc;

/// Modules of the reference that this runtime knows by name (ported or not): anything else is "unknown standard module".
const KNOWN: &[&str] = &[
    "math", "string", "collections", "files", "path", "json", "csv", "xml", "time", "datetime", "random", "regex", "http", "network", "crypto",
    "encoding", "compression", "decimal", "database", "sqlite", "system", "process", "logging", "testing", "async", "tasks", "threading", "io",
    "statistics", "validation", "cli", "config", "errors", "web", "ui", "game", "ai", "telegram",
];

/// Functions of the ported modules, as `(module, [names])`; the full call name is `std.MODULE.NAME`.
pub const FUNCTIONS: &[(&str, &[&str])] = &[
    ("math", &["sqrt", "floor", "ceil", "sin", "cos", "gcd", "log", "is_finite"]),
    ("string", &["upper", "lower", "trim", "split", "join", "replace", "starts_with", "ends_with", "is_letter", "is_digit", "is_alnum", "is_space", "is_identifier", "valid_code", "chars", "slice"]),
    ("collections", &["sorted", "unique", "items", "get", "reversed", "contains", "set_union", "set_intersection", "list_builder", "string_builder", "byte_buffer"]),
    ("path", &["join", "name", "parent", "suffix", "normalize"]),
    ("json", &["parse", "encode", "load", "save"]),
    ("errors", &["make", "fail"]),
    ("validation", &["in_range", "identifier"]),
    ("testing", &["require", "equal"]),
    ("io", &["write", "write_line"]),
    ("system", &["platform", "architecture", "getenv", "exit"]),
    ("encoding", &["utf8", "text", "base64", "unbase64", "int_to_bytes", "bytes_to_int"]),
    ("crypto", &["sha256", "hmac_sha256", "equal", "token_hex"]),
    ("time", &["unix", "monotonic"]),
    ("files", &["read_text", "write_text", "exists", "read_bytes", "write_bytes", "append_text", "append_bytes", "make_executable"]),
    ("cli", &["parse", "args", "program"]),
];

/// The scope of `std.NAME`: its constants and functions.
pub fn module(name: &str) -> Rt<Rc<Env>> {
    if !KNOWN.contains(&name) {
        return err(format!("unknown standard module: {}", name));
    }
    let Some((module, functions)) = FUNCTIONS.iter().find(|(m, _)| *m == name) else {
        return Err(Fail::Unsupported(format!("standard library module std.{} (not ported to the Rust runtime yet)", name)));
    };
    let scope = Env::new(None);
    for function in functions.iter() {
        scope.define(function, Value::Builtin(full_name(module, function)), false)?;
    }
    if *module == "math" {
        scope.define("pi", Value::Float(std::f64::consts::PI), false)?;
        scope.define("e", Value::Float(std::f64::consts::E), false)?;
    }
    Ok(scope)
}

/// The `'static` call name `std.MODULE.NAME` for a table entry.
fn full_name(module: &str, function: &str) -> &'static str {
    thread_local! {
        static NAMES: std::cell::RefCell<std::collections::HashMap<String, &'static str>> = Default::default();
    }
    NAMES.with(|names| {
        let key = format!("std.{}.{}", module, function);
        let mut names = names.borrow_mut();
        if let Some(name) = names.get(&key) {
            return *name;
        }
        let leaked: &'static str = Box::leak(key.clone().into_boxed_str());
        names.insert(key, leaked);
        leaked
    })
}

fn unsupported<T>(name: &str, why: &str) -> Rt<T> {
    Err(Fail::Unsupported(format!("{}: {}", name, why)))
}

/// A Python `ValueError`-style failure of a std function: `std.module.name: detail`.
fn fail<T>(name: &str, detail: impl AsRef<str>) -> Rt<T> {
    // the reference shows the exception's class name when its message is empty
    let detail = detail.as_ref();
    err(format!("{}: {}", name, if detail.is_empty() { "ValueError" } else { detail }))
}

pub fn call(name: &str, args: &[Value], out: &mut dyn Write) -> Rt<Value> {
    let mut parts = name.splitn(3, '.');
    let (_, module, function) = (parts.next(), parts.next().unwrap_or(""), parts.next().unwrap_or(""));
    match module {
        "math" => math(name, function, args),
        "string" => string(name, function, args),
        "collections" => collections(name, function, args),
        "path" => path(name, function, args),
        "json" => json(name, function, args),
        "errors" => errors(name, function, args),
        "validation" => validation(name, function, args),
        "testing" => testing(name, function, args),
        "io" => io(name, function, args, out),
        "system" => system(name, function, args, out),
        "encoding" => encoding(name, function, args),
        "crypto" => crypto(name, function, args),
        "time" => time(name, function, args),
        "files" => files(name, function, args),
        "cli" => cli(name, function, args),
        _ => unsupported(name, "not ported"),
    }
}

// ----------------------------------------------------------------------------------------------------------------- math

enum N {
    I(BigInt),
    F(f64),
}

fn number_arg(name: &str, v: &Value) -> Rt<N> {
    match v {
        Value::Int(i) => Ok(N::I(BigInt::from(*i))),
        Value::Bool(b) => Ok(N::I(BigInt::from(*b as i64))),
        Value::Big(b) => Ok(N::I(b.as_ref().clone())),
        Value::Float(f) => Ok(N::F(*f)),
        _ => unsupported(name, "argument that is not a number"),
    }
}

fn to_float(name: &str, n: &N) -> Rt<f64> {
    match n {
        N::F(f) => Ok(*f),
        N::I(b) => match ops::big_to_f64(b) {
            Ok(f) => Ok(f),
            Err(Fail::Error(m)) => fail(name, m),
            Err(e) => Err(e),
        },
    }
}

fn math(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("sqrt", [x]) => {
            let f = to_float(name, &number_arg(name, x)?)?;
            if f < 0.0 {
                return fail(name, "math domain error");
            }
            Ok(Value::Float(f.sqrt()))
        }
        ("floor", [x]) | ("ceil", [x]) => match number_arg(name, x)? {
            N::I(b) => Ok(ops::norm(b)),
            N::F(f) => {
                if f.is_nan() {
                    return fail(name, "cannot convert float NaN to integer");
                }
                if f.is_infinite() {
                    return fail(name, "cannot convert float infinity to integer");
                }
                let r = if function == "floor" { f.floor() } else { f.ceil() };
                Ok(ops::norm(BigInt::from_f64(r).unwrap_or_default()))
            }
        },
        ("sin", [x]) | ("cos", [x]) => {
            let f = to_float(name, &number_arg(name, x)?)?;
            if f.is_infinite() {
                return fail(name, "math domain error");
            }
            Ok(Value::Float(if function == "sin" { f.sin() } else { f.cos() }))
        }
        ("gcd", values) => {
            let mut g = BigInt::zero();
            for v in values {
                match number_arg(name, v)? {
                    N::I(b) => g = num_integer::Integer::gcd(&g, &b),
                    N::F(_) => return unsupported(name, "float argument"),
                }
            }
            Ok(ops::norm(g))
        }
        ("log", [x]) | ("log", [x, _]) => {
            let n = number_arg(name, x)?;
            if let N::I(b) = &n {
                if b.bits() > 1000 {
                    return unsupported(name, "integer beyond the range of a float");
                }
            }
            let f = to_float(name, &n)?;
            if f <= 0.0 {
                return fail(name, "math domain error");
            }
            match args.get(1) {
                None => Ok(Value::Float(f.ln())),
                Some(base) => {
                    let b = to_float(name, &number_arg(name, base)?)?;
                    if b <= 0.0 {
                        return fail(name, "math domain error");
                    }
                    if b == 1.0 {
                        return unsupported(name, "base 1");
                    }
                    Ok(Value::Float(f.ln() / b.ln()))
                }
            }
        }
        ("is_finite", [x]) => match number_arg(name, x)? {
            N::F(f) => Ok(Value::Bool(f.is_finite())),
            N::I(b) if b.bits() <= 1000 => Ok(Value::Bool(true)),
            N::I(_) => unsupported(name, "integer beyond the range of a float"),
        },
        _ => unsupported(name, "argument count or types not covered by the Rust runtime"),
    }
}

// --------------------------------------------------------------------------------------------------------------- string

/// Python's `str.isspace` for one character.
fn space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

fn text_arg<'a>(name: &str, v: &'a Value) -> Rt<&'a str> {
    match v {
        Value::Str(s) => Ok(s),
        _ => unsupported(name, "argument that is not text"),
    }
}

fn list_of(items: Vec<Value>) -> Value {
    Value::List(Rc::new(items))
}

fn text_only<'a>(name: &str, v: &'a Value) -> Rt<&'a str> {
    match v {
        Value::Str(s) => Ok(s),
        _ => fail(name, "expected text"),
    }
}

fn all_in(name: &str, table: &[(u32, u32)], v: &Value) -> Rt<Value> {
    let text = text_only(name, v)?;
    Ok(Value::Bool(!text.is_empty() && text.chars().all(|c| crate::unicode_data::contains(table, c as u32))))
}

fn string(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    use crate::unicode_data as u;
    match (function, args) {
        ("is_letter", [s]) => all_in(name, u::ALPHA, s),
        ("is_digit", [s]) => all_in(name, u::DIGIT, s),
        ("is_alnum", [s]) => all_in(name, u::ALNUM, s),
        ("is_space", [s]) => all_in(name, u::SPACE, s),
        ("is_identifier", [s]) => Ok(Value::Bool(u::is_identifier(text_only(name, s)?))),
        ("chars", [s]) => Ok(list_of(text_only(name, s)?.chars().map(|c| Value::str(c.encode_utf8(&mut [0; 4]))).collect())),
        ("slice", [s, a, z]) => {
            let text = text_only(name, s)?;
            let (Value::Int(a), Value::Int(z)) = (a, z) else { return fail(name, "expected integer positions") };
            let total = text.chars().count() as i64;
            if !(0 <= *a && a <= z && *z <= total) {
                return fail(name, "slice out of range");
            }
            Ok(Value::str(&text.chars().skip(*a as usize).take((*z - *a) as usize).collect::<String>()))
        }
        ("valid_code", [Value::Int(n)]) => Ok(Value::Bool(u32::try_from(*n).ok().and_then(char::from_u32).is_some())),
        ("valid_code", [Value::Big(_)]) => Ok(Value::Bool(false)),
        ("valid_code", [_]) => fail(name, "expected an integer"),
        ("upper", [s]) => Ok(Value::str(&text_arg(name, s)?.to_uppercase())),
        ("lower", [s]) => Ok(Value::str(&text_arg(name, s)?.to_lowercase())),
        ("trim", [s]) => Ok(Value::str(text_arg(name, s)?.trim_matches(space))),
        ("trim", [s, chars]) => {
            let set: Vec<char> = text_arg(name, chars)?.chars().collect();
            Ok(Value::str(text_arg(name, s)?.trim_matches(|c| set.contains(&c))))
        }
        ("split", [s]) | ("split", [s, Value::Null]) | ("split", [s, Value::Null, _]) | ("split", [s, _]) | ("split", [s, _, _]) => {
            let text = text_arg(name, s)?;
            let limit = match args.get(2) {
                None => -1,
                Some(Value::Int(n)) => *n,
                Some(Value::Bool(b)) => *b as i64,
                Some(_) => return unsupported(name, "maxsplit that is not an integer"),
            };
            match args.get(1) {
                None | Some(Value::Null) => {
                    let mut result = Vec::new();
                    let chars: Vec<char> = text.chars().collect();
                    let mut i = 0;
                    let mut splits = 0;
                    loop {
                        while i < chars.len() && space(chars[i]) {
                            i += 1;
                        }
                        if i >= chars.len() {
                            break;
                        }
                        if limit >= 0 && splits >= limit {
                            // the rest, with trailing whitespace kept (Python: "a b  ".split(None, 0) -> ['a b  '])
                            result.push(Value::str(&chars[i..].iter().collect::<String>()));
                            break;
                        }
                        let start = i;
                        while i < chars.len() && !space(chars[i]) {
                            i += 1;
                        }
                        result.push(Value::str(&chars[start..i].iter().collect::<String>()));
                        splits += 1;
                    }
                    Ok(list_of(result))
                }
                Some(sep) => {
                    let sep = text_arg(name, sep)?;
                    if sep.is_empty() {
                        return fail(name, "empty separator");
                    }
                    let parts: Vec<Value> = if limit < 0 {
                        text.split(sep).map(Value::str).collect()
                    } else {
                        text.splitn(limit as usize + 1, sep).map(Value::str).collect()
                    };
                    Ok(list_of(parts))
                }
            }
        }
        ("join", [sep, items]) => {
            let sep = text_arg(name, sep)?;
            let values = match items {
                Value::List(l) | Value::Tuple(l) => l.as_ref().clone(),
                Value::Set(s) => s.walked(),
                _ => return unsupported(name, "items that are not a list"),
            };
            let mut parts = Vec::with_capacity(values.len());
            for v in &values {
                parts.push(text_arg(name, v)?.to_string());
            }
            Ok(Value::str(&parts.join(sep)))
        }
        ("replace", [s, old, new]) => Ok(Value::str(&text_arg(name, s)?.replace(text_arg(name, old)?, text_arg(name, new)?))),
        ("replace", [s, old, new, Value::Int(count)]) => {
            let (s, old, new) = (text_arg(name, s)?, text_arg(name, old)?, text_arg(name, new)?);
            Ok(Value::str(&if *count < 0 { s.replace(old, new) } else { s.replacen(old, new, *count as usize) }))
        }
        ("starts_with", [s, prefix]) | ("ends_with", [s, prefix]) => {
            let s = text_arg(name, s)?;
            let candidates: Vec<&str> = match prefix {
                Value::Str(p) => vec![p],
                Value::Tuple(items) => items.iter().map(|p| text_arg(name, p)).collect::<Rt<_>>()?,
                _ => return unsupported(name, "prefix that is not text"),
            };
            Ok(Value::Bool(candidates.iter().any(|p| if function == "starts_with" { s.starts_with(p) } else { s.ends_with(p) })))
        }
        _ => unsupported(name, "argument count or types not covered by the Rust runtime"),
    }
}

// ----------------------------------------------------------------------------------------------------------- collections

fn is_numeric(v: &Value) -> bool {
    matches!(v, Value::Int(_) | Value::Big(_) | Value::Bool(_) | Value::Float(_))
}

pub fn sequence(name: &str, v: &Value) -> Rt<Vec<Value>> {
    crate::builtins::items_of(v).map_err(|e| match e {
        Fail::Error(text) => Fail::Error(format!("{}: {}", name, text)),
        other => other,
    })
}

pub fn hashable(name: &str, v: &Value) -> Rt<()> {
    crate::vm::hashable(v).map_err(|e| match e {
        Fail::Error(text) => Fail::Error(format!("{}: {}", name, text)),
        other => other,
    })
}

fn collections(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("list_builder", []) => Ok(crate::buffers::new_list()),
        ("string_builder", []) => Ok(crate::buffers::new_text()),
        ("byte_buffer", []) => Ok(crate::buffers::new_bytes()),
        ("list_builder" | "string_builder" | "byte_buffer", _) => fail(name, "takes no arguments"),
        ("sorted", [xs]) => {
            let pairs = sequence(name, xs)?.into_iter().map(|x| (x.clone(), x)).collect();
            crate::methods::sorted(pairs, false).map(list_of).map_err(|e| match e {
                Fail::Error(text) => Fail::Error(format!("{}: {}", name, text)),
                other => other,
            })
        }
        ("unique", [xs]) => {
            let items = sequence(name, xs)?;
            items.iter().try_for_each(|i| hashable(name, i))?;
            Ok(list_of(SetData::from_items(items).to_vec()))
        }
        ("items", [m]) => match m {
            Value::Map(m) => Ok(list_of(m.iter().map(|(k, v)| list_of(vec![k.clone(), v.clone()])).collect())),
            _ => fail(name, "expected map"),
        },
        ("get", [m, key]) | ("get", [m, key, _]) => match m {
            Value::Map(m) => {
                hashable(name, key)?;
                Ok(m.get(key).cloned().unwrap_or_else(|| args.get(2).cloned().unwrap_or(Value::Null)))
            }
            _ => fail(name, "expected map"),
        },
        ("reversed", [xs]) => match xs {
            Value::List(_) | Value::Tuple(_) | Value::Str(_) | Value::Map(_) => {
                let mut items = sequence(name, xs)?;
                items.reverse();
                Ok(list_of(items))
            }
            Value::Set(_) => fail(name, "'frozenset' object is not reversible"),
            Value::Range(..) => {
                let mut items = sequence(name, xs)?;
                items.reverse();
                Ok(list_of(items))
            }
            other => fail(name, &format!("'{}' object is not reversible", other.type_name())),
        },
        ("set_union" | "set_intersection", [a, b]) => {
            let what = &function[4..];
            let Value::Set(a) = a else {
                return fail(name, &format!("descriptor '{}' for 'frozenset' objects doesn't apply to a '{}' object", what, a.type_name()));
            };
            if !matches!(b, Value::List(_) | Value::Tuple(_) | Value::Set(_) | Value::Map(_) | Value::Str(_) | Value::Range(..)) {
                return fail(name, &format!("'{}' object is not iterable", b.type_name()));
            }
            let items = crate::builtins::items_of(b)?;
            items.iter().try_for_each(|i| hashable(name, i))?;
            let mut out = if what == "union" { (**a).clone() } else { SetData::default() };
            for item in items {
                if what == "union" || a.contains(&item) {
                    out.insert(item);
                }
            }
            Ok(Value::Set(Rc::new(out)))
        }
        ("contains", [xs, x]) => match xs {
            Value::List(l) | Value::Tuple(l) => Ok(Value::Bool(l.iter().any(|v| equal(v, x)))),
            Value::Set(s) => {
                hashable(name, x)?;
                Ok(Value::Bool(s.contains(x)))
            }
            Value::Map(m) => {
                hashable(name, x)?;
                Ok(Value::Bool(m.get(x).is_some()))
            }
            Value::Str(s) => match x {
                Value::Str(sub) => Ok(Value::Bool(s.contains(&**sub))),
                other => fail(name, format!("'in <string>' requires string as left operand, not {}", py_type(other))),
            },
            Value::Range(..) => crate::ops::binary("in", x, xs),
            other => fail(name, &format!("argument of type '{}' is not iterable", other.type_name())),
        },
        _ => unsupported(name, "argument count or types not covered by the Rust runtime"),
    }
}

// -------------------------------------------------------------------------------------------------------------- path

fn path(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("join", [first, rest @ ..]) => {
            let mut result = text_arg(name, first)?.to_string();
            for part in rest {
                let part = text_arg(name, part)?;
                if part.starts_with('/') {
                    result = part.to_string();
                } else if result.is_empty() || result.ends_with('/') {
                    result.push_str(part);
                } else {
                    result.push('/');
                    result.push_str(part);
                }
            }
            Ok(Value::str(&result))
        }
        ("name", [p]) => Ok(Value::str(text_arg(name, p)?.rsplit('/').next().unwrap_or(""))),
        ("parent", [p]) => {
            let p = text_arg(name, p)?;
            let cut = p.rfind('/').map(|i| i + 1).unwrap_or(0);
            let head = &p[..cut];
            let trimmed = head.trim_end_matches('/');
            Ok(Value::str(if trimmed.is_empty() { head } else { trimmed }))
        }
        ("suffix", [p]) => {
            let p = text_arg(name, p)?;
            let last = p.split('/').filter(|c| !c.is_empty() && *c != ".").next_back().unwrap_or("");
            Ok(Value::str(match last.rfind('.') {
                Some(i) if i > 0 && i + 1 < last.len() => &last[i..],
                _ => "",
            }))
        }
        ("normalize", [p]) => {
            let p = text_arg(name, p)?;
            if p.is_empty() {
                return Ok(Value::str("."));
            }
            let slashes = p.len() - p.trim_start_matches('/').len();
            let initial = if slashes == 2 { 2 } else { (slashes > 0) as usize };
            let mut out: Vec<&str> = Vec::new();
            for comp in p.split('/') {
                if comp.is_empty() || comp == "." {
                    continue;
                }
                if comp != ".." || (initial == 0 && out.is_empty()) || out.last() == Some(&"..") {
                    out.push(comp);
                } else if !out.is_empty() {
                    out.pop();
                }
            }
            let joined = format!("{}{}", "/".repeat(initial), out.join("/"));
            Ok(Value::str(if joined.is_empty() { "." } else { &joined }))
        }
        _ => unsupported(name, "argument count or types not covered by the Rust runtime"),
    }
}

// -------------------------------------------------------------------------------------------------------------- json

fn json(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("encode", [v]) => {
            let mut out = String::new();
            json_encode(name, v, 1, &mut out)?;
            Ok(Value::str(&out))
        }
        ("encode", [v, Value::Int(indent)]) if (1..=8).contains(indent) => {
            let v = json_plain(name, v)?;
            json_validate(name, &v, 1)?;
            let mut out = String::new();
            json_lines(&v, *indent as usize, 0, &mut out);
            Ok(Value::str(&out))
        }
        ("encode", [_, _]) => fail(name, "the second argument is the number of spaces of a level, 1 to 8"),
        ("save", [Value::Str(path), v]) => {
            let mut out = String::new();
            json_encode(&format!("{}: {}", name, path), v, 1, &mut out)?;
            files("std.files.write_text", "write_text", &[args[0].clone(), Value::str(&out)]).map_err(|f| file_said(name, path, f, "std.files.write_text"))
        }
        ("parse", [Value::Str(text)]) => crate::jsonvalue::parse(name, text),
        ("parse", [_]) => unsupported(name, "argument that is not text"),
        _ => unsupported(name, "argument count not covered by the Rust runtime"),
    }
}

/// An error of `json.load` or `json.save` names the file.
fn file_said(name: &str, path: &str, problem: Fail, inner: &str) -> Fail {
    match problem {
        Fail::Error(said) => {
            let said = said.strip_prefix(&format!("{}: ", inner)).unwrap_or(&said);
            Fail::Error(if said.contains(path) { format!("{}: {}", name, said) } else { format!("{}: {}: {}", name, path, said) })
        }
        other => other,
    }
}

/// The text of the file that `json.load` reads.
pub fn json_file(name: &str, path: &str, limit: Value) -> Rt<Value> {
    files("std.files.read_text", "read_text", &[Value::str(path), limit]).map_err(|f| file_said(name, path, f, "std.files.read_text"))
}

fn json_encode(name: &str, v: &Value, depth: usize, out: &mut String) -> Rt<()> {
    // the reference validates the whole value first (depth, key types, value types), then encodes
    let v = &json_plain(name, v)?;
    json_validate(name, v, depth)?;
    json_write(v, out);
    Ok(())
}

/// Objects as maps of their public fields (docs/yep/YEP-0026-classes.md).
fn json_plain(name: &str, v: &Value) -> Rt<Value> {
    if !crate::shaped::holds(v) {
        return Ok(v.clone());
    }
    crate::shaped::plain(v, "$", &mut Vec::new(), 0).or_else(|text| fail(name, &text))
}

/// The value over several lines, `indent` spaces a level.
fn json_lines(v: &Value, indent: usize, level: usize, out: &mut String) {
    let line = |out: &mut String, level: usize| {
        out.push('\n');
        out.push_str(&" ".repeat(indent * level));
    };
    match v {
        Value::List(l) if !l.is_empty() => {
            out.push('[');
            for (i, item) in l.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                line(out, level + 1);
                json_lines(item, indent, level + 1, out);
            }
            line(out, level);
            out.push(']');
        }
        Value::Map(m) if m.iter().next().is_some() => {
            out.push('{');
            for (i, (k, item)) in m.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                line(out, level + 1);
                json_write(k, out);
                out.push_str(": ");
                json_lines(item, indent, level + 1, out);
            }
            line(out, level);
            out.push('}');
        }
        _ => json_write(v, out),
    }
}

fn json_validate(name: &str, v: &Value, depth: usize) -> Rt<()> {
    if depth > 129 {
        return fail(name, "JSON nesting exceeds 128");
    }
    match v {
        Value::Map(m) => {
            for (k, item) in m.iter() {
                if !matches!(k, Value::Str(_)) {
                    return fail(name, "JSON object keys must be strings");
                }
                json_validate(name, item, depth + 1)?;
            }
            Ok(())
        }
        Value::List(l) => l.iter().try_for_each(|i| json_validate(name, i, depth + 1)),
        Value::Null | Value::Bool(_) | Value::Int(_) | Value::Big(_) | Value::Str(_) => Ok(()),
        Value::Float(f) if f.is_finite() => Ok(()),
        Value::Float(_) => fail(name, "JSON number must be finite"),
        _ => fail(name, "unsupported JSON value"),
    }
}

fn json_write(v: &Value, out: &mut String) {
    match v {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Int(i) => out.push_str(&i.to_string()),
        Value::Big(b) => out.push_str(&b.to_string()),
        Value::Float(f) => out.push_str(&float_repr(*f)),
        Value::Str(s) => json_string(s, out),
        Value::List(l) => {
            out.push('[');
            for (i, item) in l.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                json_write(item, out);
            }
            out.push(']');
        }
        Value::Map(m) => {
            out.push('{');
            for (i, (k, item)) in m.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                if let Value::Str(k) = k {
                    json_string(k, out);
                }
                out.push(':');
                json_write(item, out);
            }
            out.push('}');
        }
        _ => {}
    }
}

/// `json.dumps(..., ensure_ascii=False)` for a string: only the quote, the backslash and control characters are escaped.
fn json_string(s: &str, out: &mut String) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

// ------------------------------------------------------------------------------------------------- small modules

fn errors(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("make", [Value::Str(code), Value::Str(message)]) => {
            let mut m = MapData::new();
            m.insert(Value::str("code"), Value::Str(code.clone()));
            m.insert(Value::str("message"), Value::Str(message.clone()));
            Ok(Value::Map(Rc::new(m)))
        }
        ("make", [_, _]) => fail(name, "expected text error code and message"),
        ("fail", [Value::Str(message)]) => fail(name, &**message),
        ("fail", [other]) => {
            check_text(other)?;
            fail(name, py_str(other)?)
        }
        _ => unsupported(name, "argument count not covered by the Rust runtime"),
    }
}

/// Python `str(value)` where it agrees with YumiScript display (scalars, lists, tuples, maps of those).
fn py_str(v: &Value) -> Rt<String> {
    match v {
        Value::Str(s) => Ok(s.to_string()),
        Value::Null | Value::Bool(_) | Value::Int(_) | Value::Big(_) | Value::Float(_) | Value::List(_) | Value::Tuple(_) | Value::Map(_) => py_repr(v),
        _ => Err(Fail::Unsupported("text form of this value".into())),
    }
}

fn validation(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("in_range", [v, lo, hi]) => {
            if is_numeric(v) && is_numeric(lo) && is_numeric(hi) {
                let ok = |a: &Value, b: &Value| matches!(ops::binary("<=", a, b), Ok(Value::Bool(true)));
                if [v, lo, hi].iter().any(|x| matches!(x, Value::Float(f) if f.is_nan())) {
                    return Ok(Value::Bool(false));
                }
                Ok(Value::Bool(ok(lo, v) && ok(v, hi)))
            } else if let (Value::Str(a), Value::Str(b), Value::Str(c)) = (v, lo, hi) {
                Ok(Value::Bool(b <= a && a <= c))
            } else {
                unsupported(name, "arguments that are not all numbers or all text")
            }
        }
        ("identifier", [Value::Str(s)]) => {
            if !s.is_ascii() {
                return unsupported(name, "non-ASCII identifier (Unicode identifier rules)");
            }
            let mut chars = s.chars();
            let ok = chars.next().is_some_and(|c| c.is_ascii_alphabetic() || c == '_') && chars.all(|c| c.is_ascii_alphanumeric() || c == '_');
            Ok(Value::Bool(ok))
        }
        ("identifier", [_]) => Ok(Value::Bool(false)),
        _ => unsupported(name, "argument count not covered by the Rust runtime"),
    }
}

fn testing(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("require", [c]) | ("require", [c, _]) => {
            if c.truthy() {
                return Ok(Value::Null);
            }
            match args.get(1) {
                None => fail(name, "assertion failed"),
                Some(Value::Str(m)) => fail(name, &**m),
                Some(_) => unsupported(name, "message that is not text"),
            }
        }
        ("equal", [a, b]) => {
            if equal(a, b) {
                Ok(Value::Null)
            } else {
                let shown = |v: &Value| {
                    let text = if let Value::Str(s) = v { format!("\"{}\"", &**s) } else { display(v) };
                    if text.chars().count() > 300 { text.chars().take(300).collect::<String>() + "..." } else { text }
                };
                let (got, wanted) = (shown(a), shown(b));
                if got == wanted {
                    return fail(name, format!("values are not equal, but they look the same: {got} (a number and a text inside a list, or two objects)"));
                }
                if got.chars().count() + wanted.chars().count() < 80 {
                    return fail(name, format!("values are not equal: got {got}, expected {wanted}"));
                }
                fail(name, format!("values are not equal:\n  got      {got}\n  expected {wanted}"))
            }
        }
        _ => unsupported(name, "argument count not covered by the Rust runtime"),
    }
}

fn io(name: &str, function: &str, args: &[Value], out: &mut dyn Write) -> Rt<Value> {
    let write = |out: &mut dyn Write, text: &str| out.write_all(text.as_bytes()).and_then(|_| out.flush()).map_err(|e| Fail::Error(e.to_string()));
    match (function, args) {
        ("write", [Value::Str(s)]) => {
            write(out, s)?;
            Ok(Value::Null)
        }
        ("write_line", [Value::Str(s)]) => {
            write(out, &format!("{}\n", s))?;
            Ok(Value::Null)
        }
        ("write", [other]) | ("write_line", [other]) => {
            unsupported(name, &format!("{} argument (Python prints it differently from YumiScript)", other.type_name()))
        }
        _ => unsupported(name, "argument count not covered by the Rust runtime"),
    }
}

fn system(name: &str, function: &str, args: &[Value], out: &mut dyn Write) -> Rt<Value> {
    match (function, args) {
        ("exit", [] | [Value::Int(_)]) => {
            let code = match args.first() {
                Some(Value::Int(n)) if (0..=255).contains(n) => *n as i32,
                None => 0,
                _ => return fail(name, "exit code must be an integer in 0..255"),
            };
            let _ = out.flush();
            let _ = std::io::stderr().flush();
            std::process::exit(code)
        }
        ("exit", [Value::Str(reason)]) => {
            let _ = out.flush();
            eprintln!("{}", reason);
            std::process::exit(1)
        }
        ("exit", [_]) => fail(name, "exit code must be an integer in 0..255"),
        ("platform", []) => Ok(Value::str(if cfg!(target_os = "linux") {
            "Linux"
        } else if cfg!(target_os = "macos") {
            "Darwin"
        } else if cfg!(target_os = "windows") {
            "Windows"
        } else {
            return unsupported(name, "platform name");
        })),
        ("architecture", []) => Ok(Value::str(match (std::env::consts::ARCH, cfg!(target_os = "macos")) {
            ("x86_64", _) => "x86_64",
            ("aarch64", true) => "arm64",
            ("aarch64", false) => "aarch64",
            _ => return unsupported(name, "architecture name"),
        })),
        ("getenv", [Value::Str(key)]) | ("getenv", [Value::Str(key), _]) => match std::env::var_os(&**key) {
            None => Ok(args.get(1).cloned().unwrap_or(Value::Null)),
            Some(v) => match v.into_string() {
                Ok(s) => Ok(Value::str(&s)),
                Err(_) => unsupported(name, "environment value that is not UTF-8"),
            },
        },
        _ => unsupported(name, "argument count or types not covered by the Rust runtime"),
    }
}

fn bytes_arg(name: &str, v: &Value) -> Rt<Vec<u8>> {
    match v {
        Value::List(l) if l.iter().all(|x| matches!(x, Value::Int(i) if (0..=255).contains(i))) => Ok(l.iter().map(|x| if let Value::Int(i) = x { *i as u8 } else { 0 }).collect()),
        Value::List(_) | Value::Tuple(_) | Value::Str(_) | Value::Map(_) | Value::Set(_) | Value::Null | Value::Int(_) | Value::Float(_) | Value::Bool(_) | Value::Big(_) => {
            fail(name, "expected list of bytes (integers in 0..255)")
        }
        _ => unsupported(name, "argument that is not a list"),
    }
}

const B64: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

fn byte_order(name: &str, order: Option<&Value>) -> Rt<bool> {
    match order {
        None => Ok(false),
        Some(Value::Str(o)) if &**o == "little" => Ok(false),
        Some(Value::Str(o)) if &**o == "big" => Ok(true),
        Some(_) => fail(name, "byte order must be \"little\" or \"big\""),
    }
}

fn signed_flag(name: &str, flag: Option<&Value>) -> Rt<bool> {
    match flag {
        None => Ok(false),
        Some(Value::Bool(b)) => Ok(*b),
        Some(_) => fail(name, "signed must be true or false"),
    }
}

fn encoding(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("int_to_bytes", [value, size, rest @ ..]) if rest.len() <= 2 => {
            let size = match size {
                Value::Int(n) if (1..=8).contains(n) => *n as usize,
                _ => return fail(name, "size must be an integer in 1..8"),
            };
            let big = byte_order(name, rest.first())?;
            let signed = signed_flag(name, rest.get(1))?;
            let bytes = crate::buffers::int_to_bytes(&format!("{}: ", name), value, size, big, signed)?;
            Ok(list_of(bytes.into_iter().map(|b| Value::Int(b as i64)).collect()))
        }
        ("bytes_to_int", [items, rest @ ..]) if rest.len() <= 2 => {
            let big = byte_order(name, rest.first())?;
            let signed = signed_flag(name, rest.get(1))?;
            crate::buffers::bytes_to_int(&format!("{}: ", name), items, big, signed)
        }
        ("utf8", [Value::Str(s)]) => Ok(list_of(s.bytes().map(|b| Value::Int(b as i64)).collect())),
        ("text", [xs]) => {
            let bytes = bytes_arg(name, xs)?;
            match String::from_utf8(bytes) {
                Ok(s) => Ok(Value::str(&s)),
                Err(_) => unsupported(name, "bytes that are not valid UTF-8 (the reference's decoder message is not ported)"),
            }
        }
        ("base64", [xs]) => {
            let bytes = bytes_arg(name, xs)?;
            let mut out = String::new();
            for chunk in bytes.chunks(3) {
                let n = (chunk[0] as u32) << 16 | (*chunk.get(1).unwrap_or(&0) as u32) << 8 | *chunk.get(2).unwrap_or(&0) as u32;
                for i in 0..4 {
                    if i <= chunk.len() {
                        out.push(B64[((n >> (18 - 6 * i)) & 63) as usize] as char);
                    } else {
                        out.push('=');
                    }
                }
            }
            Ok(Value::str(&out))
        }
        ("unbase64", [Value::Str(s)]) => {
            let bytes = s.as_bytes();
            let canonical = bytes.len() % 4 == 0 && {
                let body = bytes.iter().rposition(|b| *b != b'=').map_or(0, |i| i + 1);
                bytes.len() - body <= 2 && bytes[..body].iter().all(|b| B64.contains(b))
            };
            if !canonical {
                return unsupported(name, "text that is not canonical base64 (the reference's error messages are not ported)");
            }
            let mut out = Vec::new();
            for chunk in bytes.chunks(4) {
                let mut n = 0u32;
                let mut valid: u32 = 0;
                for b in chunk {
                    n <<= 6;
                    if *b != b'=' {
                        n |= B64.iter().position(|c| c == b).unwrap() as u32;
                        valid += 1;
                    }
                }
                for i in 0..valid.saturating_sub(1) {
                    out.push((n >> (16 - 8 * i)) as u8 & 0xff);
                }
            }
            Ok(list_of(out.into_iter().map(|b| Value::Int(b as i64)).collect()))
        }
        _ => unsupported(name, "argument count or types not covered by the Rust runtime"),
    }
}

// -------------------------------------------------------------------------------------------------------------- crypto

const K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74,
    0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d,
    0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e,
    0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5,
    0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

pub fn sha256(data: &[u8]) -> [u8; 32] {
    let mut h: [u32; 8] = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
    let mut message = data.to_vec();
    message.push(0x80);
    while message.len() % 64 != 56 {
        message.push(0);
    }
    message.extend_from_slice(&((data.len() as u64) * 8).to_be_bytes());
    for block in message.chunks(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([block[4 * i], block[4 * i + 1], block[4 * i + 2], block[4 * i + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let mut v = h;
        for i in 0..64 {
            let s1 = v[4].rotate_right(6) ^ v[4].rotate_right(11) ^ v[4].rotate_right(25);
            let ch = (v[4] & v[5]) ^ (!v[4] & v[6]);
            let t1 = v[7].wrapping_add(s1).wrapping_add(ch).wrapping_add(K[i]).wrapping_add(w[i]);
            let s0 = v[0].rotate_right(2) ^ v[0].rotate_right(13) ^ v[0].rotate_right(22);
            let maj = (v[0] & v[1]) ^ (v[0] & v[2]) ^ (v[1] & v[2]);
            let t2 = s0.wrapping_add(maj);
            v = [t1.wrapping_add(t2), v[0], v[1], v[2], v[3].wrapping_add(t1), v[4], v[5], v[6]];
        }
        for i in 0..8 {
            h[i] = h[i].wrapping_add(v[i]);
        }
    }
    let mut out = [0u8; 32];
    for (i, word) in h.iter().enumerate() {
        out[4 * i..4 * i + 4].copy_from_slice(&word.to_be_bytes());
    }
    out
}

pub fn hmac_sha256(key: &[u8], message: &[u8]) -> [u8; 32] {
    let mut block = [0u8; 64];
    if key.len() > 64 {
        block[..32].copy_from_slice(&sha256(key));
    } else {
        block[..key.len()].copy_from_slice(key);
    }
    let mut inner: Vec<u8> = block.iter().map(|b| b ^ 0x36).collect();
    inner.extend_from_slice(message);
    let mut outer: Vec<u8> = block.iter().map(|b| b ^ 0x5c).collect();
    outer.extend_from_slice(&sha256(&inner));
    sha256(&outer)
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{:02x}", b)).collect()
}

fn crypto(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("sha256", [Value::Str(s)]) => Ok(Value::str(&hex(&sha256(s.as_bytes())))),
        ("hmac_sha256", [Value::Str(k), Value::Str(m)]) => Ok(Value::str(&hex(&hmac_sha256(k.as_bytes(), m.as_bytes())))),
        ("equal", [Value::Str(a), Value::Str(b)]) => Ok(Value::Bool(a.as_bytes() == b.as_bytes())),
        ("token_hex", [] | [Value::Int(_)]) => {
            let size = match args.first() {
                Some(Value::Int(n)) => *n,
                _ => 32,
            };
            if !(1..=4096).contains(&size) {
                return fail(name, "token length must be in 1..4096");
            }
            let mut bytes = vec![0u8; size as usize];
            use std::io::Read;
            std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut bytes)).map_err(|e| Fail::Error(format!("{}: {}", name, e)))?;
            Ok(Value::str(&hex(&bytes)))
        }
        _ => unsupported(name, "argument count or types not covered by the Rust runtime"),
    }
}

fn time(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("unix", []) => Ok(Value::Float(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0))),
        ("monotonic", []) => {
            thread_local! { static START: std::time::Instant = std::time::Instant::now(); }
            Ok(Value::Float(START.with(|s| s.elapsed().as_secs_f64()) + 1000.0))
        }
        _ => unsupported(name, "argument count not covered by the Rust runtime"),
    }
}

/// Python's name of a value's type, as it appears in its own error messages.
fn py_type(v: &Value) -> &'static str {
    match v {
        Value::Null => "NoneType",
        Value::Bool(_) => "bool",
        Value::Int(_) | Value::Big(_) => "int",
        Value::Float(_) => "float",
        Value::Str(_) => "str",
        Value::List(_) => "list",
        Value::Tuple(_) => "tuple",
        Value::Set(_) => "frozenset",
        Value::Map(_) => "dict",
        _ => "object",
    }
}

// -------------------------------------------------------------------------------------------------------------- files

/// How `str(Path(p))` shows a path in error messages: repeated slashes and `.` components are gone.
static PROGRAM: std::sync::Mutex<(String, Vec<String>)> = std::sync::Mutex::new((String::new(), Vec::new()));

/// Record the running program's name and arguments (what `std.cli.args()` and `std.cli.program()` return).
pub fn set_program(name: &str, args: Vec<String>) {
    if let Ok(mut p) = PROGRAM.lock() {
        *p = (name.to_string(), args);
    }
}

fn cli(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    match (function, args) {
        ("args", []) => {
            let p = PROGRAM.lock().map_err(|_| Fail::Error("std.cli: poisoned".into()))?;
            Ok(list_of(p.1.iter().map(|a| Value::str(a)).collect()))
        }
        ("program", []) => {
            let p = PROGRAM.lock().map_err(|_| Fail::Error("std.cli: poisoned".into()))?;
            Ok(Value::str(&p.0))
        }
        ("parse", [Value::List(items)]) => {
            let mut options = MapData::new();
            let mut positions = Vec::new();
            let mut only_positions = false;
            for item in items.iter() {
                let Value::Str(a) = item else { return fail(name, "command-line arguments must be text") };
                if only_positions {
                    positions.push(item.clone());
                } else if &**a == "--" {
                    only_positions = true;
                } else if let Some(rest) = a.strip_prefix("--") {
                    let (key, value) = match rest.split_once('=') {
                        Some((k, v)) => (k, Value::str(v)),
                        None => (rest, Value::Bool(true)),
                    };
                    let key_value = Value::str(key);
                    if key.is_empty() || options.get(&key_value).is_some() {
                        return fail(name, "empty or duplicate option name");
                    }
                    options.insert(key_value, value);
                } else {
                    positions.push(item.clone());
                }
            }
            let mut result = MapData::new();
            result.insert(Value::str("options"), Value::Map(Rc::new(options)));
            result.insert(Value::str("arguments"), list_of(positions));
            Ok(Value::Map(Rc::new(result)))
        }
        ("parse", [_]) => fail(name, "object of type is not iterable"),
        _ => unsupported(name, "argument count or types not covered by the Rust runtime"),
    }
}

fn path_text(p: &str) -> String {
    let rooted = p.starts_with('/');
    let parts: Vec<&str> = p.split('/').filter(|c| !c.is_empty() && *c != ".").collect();
    let body = parts.join("/");
    match (rooted, body.is_empty()) {
        (true, true) => "/".into(),
        (true, false) => format!("/{}", body),
        (false, true) => ".".into(),
        _ => body,
    }
}

const TEXT_LIMIT: u64 = 256 * 1024 * 1024;
const FILE_LIMIT: usize = 8 * 1024 * 1024;

/// Write `data` to a temporary file beside `p`, flush it, then replace `p` atomically (like the reference).
fn write_atomic(name: &str, p: &str, data: &[u8]) -> Rt<Value> {
    use std::io::{Read, Write};
    let io_fail = |e: std::io::Error, p: &str| -> Fail {
        Fail::Error(format!("{}: {}", name, crate::vm::os_message(&e, std::path::Path::new(&path_text(p)))))
    };
            let target = std::path::Path::new(p);
            // a device, a pipe or a socket (also behind a link) is written to, never replaced
            if let Ok(meta) = std::fs::metadata(target) {
                if !meta.is_file() && !meta.is_dir() {
                    return std::fs::OpenOptions::new().write(true).open(target).and_then(|mut f| f.write_all(data)).map(|_| Value::Null).map_err(|e| io_fail(e, p));
                }
            }
            let parent = match target.parent() {
                Some(d) if !d.as_os_str().is_empty() => d.to_path_buf(),
                _ => std::path::PathBuf::from("."),
            };
            // like the reference: write a temporary file next to the target, then replace the target atomically
            let mut n = 0u32;
            let temp = loop {
                let candidate = parent.join(format!(".yumiscript-tmp-{}-{}", std::process::id(), n));
                match private_file().write(true).create_new(true).open(&candidate) {
                    Ok(f) => break (candidate, f),
                    Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists && n < 1000 => n += 1,
                    Err(e) => {
                        // the reference shows its random temporary name, inside the absolute folder
                        let absolute = if parent.is_absolute() { parent.clone() } else { std::env::current_dir().unwrap_or_default().join(&parent) };
                        let folder = path_text(&absolute.to_string_lossy());
                        let mut noise = [0u8; 8];
                        let _ = std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut noise));
                        let letters: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789_";
                        let random: String = noise.iter().map(|b| letters[*b as usize % letters.len()] as char).collect();
                        return Err(Fail::Error(format!("{}: {}", name, crate::vm::os_message(&e, std::path::Path::new(&format!("{}/tmp{}", folder.trim_end_matches('/'), random))))));
                    }
                }
            };
            let (temp_path, mut file) = temp;
            let written = file.write_all(data).and_then(|_| file.sync_all()).and_then(|_| std::fs::rename(&temp_path, target));
            if let Err(e) = written {
                let _ = std::fs::remove_file(&temp_path);
                return Err(io_fail(e, p));
            }
            Ok(Value::Null)
}

/// Options that create a file with the rights of the reference (0600: only the owner reads and writes it).
fn private_file() -> std::fs::OpenOptions {
    #[allow(unused_mut)]
    let mut options = std::fs::OpenOptions::new();
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    options
}

/// Add `data` to the end of `p`; a missing file is created with the rights of write_text (0600). A device or a pipe is written to, a link is followed.
fn append(name: &str, p: &str, data: &[u8]) -> Rt<Value> {
    use std::io::Write;
    if p.contains('\0') {
        return fail(name, "embedded null byte");
    }
    let mut options = private_file();
    options.append(true).create(true);
    #[cfg(target_os = "linux")]
    std::os::unix::fs::OpenOptionsExt::custom_flags(&mut options, 0o400); // O_NOCTTY
    let written = options.open(p).and_then(|mut f| f.write_all(data));
    written.map(|_| Value::Null).map_err(|e| Fail::Error(format!("{}: {}", name, crate::vm::os_message(&e, std::path::Path::new(&path_text(p))))))
}

fn files(name: &str, function: &str, args: &[Value]) -> Rt<Value> {
    use std::io::Read;
    let io_fail = |e: std::io::Error, p: &str| -> Fail {
        Fail::Error(format!("{}: {}", name, crate::vm::os_message(&e, std::path::Path::new(&path_text(p)))))
    };
    match (function, args) {
        ("read_text", [Value::Str(p), rest @ ..]) if rest.len() < 2 => {
            // an ordinary file may have 256 MiB; what has no size of its own (a device, a pipe, /proc) stays at 8 MiB; the author's own number is for both
            let given = match rest {
                [] | [Value::Null] => None,
                [Value::Int(n)] if (0..=1i64 << 40).contains(n) => Some(*n as u64),
                _ => return fail(name, "limit must be a whole number of bytes, up to 1099511627776"),
            };
            let mut data = Vec::new();
            let file = std::fs::File::open(&**p).map_err(|e| io_fail(e, p))?;
            let size = file.metadata().map(|m| if m.is_file() { m.len() } else { 0 }).unwrap_or(0);
            let limit = given.unwrap_or(if size > 0 { TEXT_LIMIT } else { FILE_LIMIT as u64 });
            if size <= limit {
                file.take(limit + 1).read_to_end(&mut data).map_err(|e| io_fail(e, p))?;
            }
            if size > limit || data.len() as u64 > limit {
                let shown = if limit > 0 && limit % 1048576 == 0 { format!("{} MiB", limit >> 20) } else { format!("{} bytes", limit) };
                return fail(name, format!("file exceeds {}; more with limit = BYTES", shown));
            }
            match String::from_utf8(data) {
                Ok(text) => Ok(Value::str(&text)),
                Err(_) => unsupported(name, "file that is not valid UTF-8 (the reference's decoder message is not ported)"),
            }
        }
        ("write_text", [Value::Str(p), Value::Str(text)]) => write_atomic(name, p, text.as_bytes()),
        ("write_text", [Value::Str(_), _]) => fail(name, "expected text"),
        ("append_text", [Value::Str(p), Value::Str(text)]) => append(name, p, text.as_bytes()),
        ("append_text", [Value::Str(_), _]) => fail(name, "expected text"),
        ("append_bytes", [Value::Str(p), xs]) => append(name, p, &bytes_arg(name, xs)?),
        ("append_bytes", [_, _]) => fail(name, "expected text path and list of bytes"),
        ("write_bytes", [Value::Str(p), xs]) => {
            let data = bytes_arg(name, xs)?;
            write_atomic(name, p, &data)
        }
        ("write_bytes", [_, _]) => fail(name, "expected text path and list of bytes"),
        ("read_bytes", [Value::Str(p)]) => {
            let mut data = Vec::new();
            let file = std::fs::File::open(&**p).map_err(|e| io_fail(e, p))?;
            file.take(FILE_LIMIT as u64 + 1).read_to_end(&mut data).map_err(|e| io_fail(e, p))?;
            if data.len() > FILE_LIMIT {
                return fail(name, "file exceeds 8 MiB");
            }
            Ok(list_of(data.into_iter().map(|b| Value::Int(b as i64)).collect()))
        }
        ("make_executable", [Value::Str(p)]) => {
            use std::os::unix::fs::PermissionsExt;
            let meta = std::fs::metadata(&**p).map_err(|e| io_fail(e, p))?;
            if !meta.is_file() {
                return fail(name, "not a regular file");
            }
            std::fs::set_permissions(&**p, std::fs::Permissions::from_mode(0o755)).map_err(|e| io_fail(e, p))?;
            Ok(Value::Null)
        }
        ("exists", [Value::Str(p)]) => Ok(Value::Bool(std::path::Path::new(&**p).exists())),
        _ => unsupported(name, "argument count or types not covered by the Rust runtime"),
    }
}
