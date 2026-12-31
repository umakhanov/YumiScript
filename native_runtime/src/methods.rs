//! The methods of texts, lists and maps (docs/yep/YEP-0014-methods-of-values.md) and the hidden functions that the parser puts into a program for `E[a:b]`,
//! `let a, b = E` and `${value:format}`: the same names, checks and texts as `yumiscript_core/methods.py`.
use crate::ops;
use crate::value::*;
use std::rc::Rc;

/// `value.name`: a method taken from a built-in value.
pub struct Method {
    pub value: Value,
    pub name: &'static str,
}

pub const HIDDEN: &[&str] = &["\u{1}cut", "\u{1}unpack", "\u{1}form", "\u{1}changes", "\u{1}change", "\u{1}div", "\u{1}gap"];
const OF_TEXT: &[&str] = &["split", "lines", "trim", "upper", "lower", "replace", "starts", "ends", "find", "has", "reverse", "count"];
const OF_LIST: &[&str] = &["add", "insert", "remove", "has", "find", "sort", "reverse", "map", "keep", "join", "first", "last", "get", "count"];
const OF_MAP: &[&str] = &["get", "has", "add", "remove", "sort", "top", "keys", "values", "items"];
/// Is it the name of a method of texts, lists, maps or ranges?
pub fn is_name(name: &str) -> bool {
    [OF_TEXT, OF_LIST, OF_MAP, OF_RANGE].iter().any(|names| names.contains(&name))
}

const OF_RANGE: &[&str] = &["find", "has", "sort", "reverse", "map", "keep", "join", "first", "last", "get", "count"];

/// The parameters of a method and how many of them must be given.
fn parameters(name: &str) -> (&'static [&'static str], usize) {
    match name {
        "split" => (&["separator", "limit"], 0),
        "trim" => (&["characters"], 0),
        "join" => (&["separator"], 1),
        "replace" => (&["old", "new", "count"], 2),
        "starts" | "ends" => (&["text"], 1),
        "find" | "has" | "count" => (&["item"], 1),
        "add" => (&["item", "n"], 1),
        "top" => (&["n"], 1),
        "insert" => (&["index", "item"], 2),
        "remove" => (&["key"], 1),
        "sort" => (&["key", "reverse"], 0),
        "map" | "keep" => (&["function"], 1),
        "get" => (&["key", "default"], 1),
        _ => (&[], 0),
    }
}

fn text<'a>(name: &str, v: &'a Value) -> Rt<&'a str> {
    match v {
        Value::Str(s) => Ok(s),
        other => err(format!("{} needs a text, not {}", name, other.type_name())),
    }
}

fn list(items: Vec<Value>) -> Value {
    Value::List(Rc::new(items))
}

/// Where the message of a caught error starts: behind `FILE.yus:LINE:COLUMN: `, or 0 when there is no place.
fn error_start(text: &str) -> usize {
    let b = text.as_bytes();
    let digits = |mut i: usize| {
        while i < b.len() && b[i].is_ascii_digit() {
            i += 1;
        }
        i
    };
    for (i, c) in b.iter().enumerate() {
        if *c == b'\n' {
            return 0;
        }
        if *c == b':' && [".yus", ">"].iter().any(|end| b[..i].ends_with(end.as_bytes())) {
            let line = digits(i + 1);
            if line > i + 1 && b.get(line) == Some(&b':') {
                let column = digits(line + 1);
                if column > line + 1 && b[column..].starts_with(b": ") {
                    return column + 2;
                }
            }
        }
    }
    0
}

/// What a caught error says about itself (docs/yep/YEP-0018-kinds-of-errors.md): E.kind, E.message, E.place.  The table of the kinds is the one of the native runtime.
fn error_part(text: &str, name: &str) -> String {
    let start = error_start(text);
    let message = &text[start..];
    match name {
        "message" => return message.to_string(),
        "place" => return text[..start.saturating_sub(2)].to_string(),
        _ => {}
    }
    if start == 0 {
        return "user".to_string();
    }
    let b = message.as_bytes();
    // one text from end to end: `'str' and 'int'` is not one
    let whole = |inner: &[u8]| {
        let mut i = 0;
        while i < inner.len() {
            if inner[i] == b'\\' {
                i += 1;
            } else if inner[i] == b[0] {
                return false;
            }
            i += 1;
        }
        true
    };
    let quoted = b.len() > 1 && (b[0] == b'\'' || b[0] == b'"') && b[b.len() - 1] == b[0] && whole(&b[1..b.len() - 1]);
    if quoted || (message.starts_with('(') && message.ends_with(')')) || (!b.is_empty() && b.iter().all(|c| c.is_ascii_digit() || *c == b'-' || *c == b'.')) {
        return "key".to_string();
    }
    let source = include_str!("../../selfhost/native/rt/errkind.yus");
    let table = source.split("fn rt_error_table() {\n    return \"").nth(1).and_then(|rest| rest.split('"').next()).unwrap_or("");
    for line in table.split("\\n") {
        if let Some((kind, words)) = line.split_once('|') {
            if message.contains(words) {
                return kind.to_string();
            }
        }
    }
    "other".to_string()
}

pub fn method_of(value: &Value, name: &str) -> Rt<Value> {
    if let (Value::Str(s), "kind" | "message" | "place") = (value, name) {
        return Ok(Value::str(&error_part(s, name)));
    }
    let (names, label) = match value {
        Value::Str(_) => (OF_TEXT, "a text"),
        Value::List(_) => (OF_LIST, "a list"),
        Value::Map(_) => (OF_MAP, "a map"),
        Value::Range(..) => (OF_RANGE, "a range"),
        _ => {
            let label = match value.type_name() {
                "int" => "an int",
                "float" => "a float",
                "bool" => "a bool",
                "NoneType" => "null",
                "tuple" => "a tuple",
                "frozenset" => "a set",
                "Dec" => "a decimal",
                _ if matches!(value, Value::Closure(_) | Value::Builtin(_) | Value::Method(_) | Value::Record(_)) => "a function",
                _ => "this value",
            };
            let missing = if label == "null" { ": the value is missing (a function without return, or nothing was found)" } else { "" };
            return err(format!("{} has no '{}'{}", label, name, missing));
        }
    };
    if let Some(name) = names.iter().find(|n| **n == name) {
        return Ok(Value::Method(Rc::new(Method { value: value.clone(), name })));
    }
    let advice = if matches!(value, Value::Map(_)) { format!("; a value is read with [\"{}\"]", name) } else { String::new() };
    err(format!("{} has no method '{}', it has {}{}", label, name, names.join(", "), advice))
}

fn count_checked(name: &str, given: usize, value: &Value) -> Rt<()> {
    let (mut names, least) = parameters(name);
    if name == "add" && matches!(value, Value::List(_)) {
        names = &names[..1];
    }
    if given < least || given > names.len() {
        let wanted = if least == names.len() { least.to_string() } else { format!("{} to {}", least, names.len()) };
        return err(format!("{} expects {} argument{}, got {}", name, wanted, if wanted == "1" { "" } else { "s" }, given));
    }
    Ok(())
}

/// The arguments of a call in the order of the parameters.
pub fn placed(m: &Method, mut args: Vec<Value>, names: &[String], mut named: Vec<Value>) -> Rt<Vec<Value>> {
    let name = m.name;
    let (params, _) = parameters(name);
    for key in names {
        match params.iter().position(|p| p == key) {
            None => return err(format!("{}: unknown argument {}", name, key)),
            Some(i) if i < args.len() => return err(format!("{}: duplicate argument {}", name, key)),
            _ => {}
        }
    }
    let mut names = names.to_vec();
    for key in params.iter().skip(args.len()) {
        if names.is_empty() {
            break;
        }
        args.push(match names.iter().position(|n| n == key) {
            Some(i) => {
                names.remove(i);
                named.remove(i)
            }
            None => if *key == "reverse" { Value::Bool(false) } else { Value::Null },
        });
    }
    count_checked(name, args.len(), &m.value)?;
    Ok(args)
}

/// Sort by the first of each pair; equal ones keep their order.
pub(crate) fn sorted(mut pairs: Vec<(Value, Value)>, reverse: bool) -> Rt<Vec<Value>> {
    if reverse {
        pairs.reverse();
    }
    for i in 1..pairs.len() {
        ops::binary("<", &pairs[i].0, &pairs[i - 1].0)?; // a pair that cannot be compared is an error, as in the reference
    }
    let less = |p: &Value, q: &Value| matches!(ops::binary("<", p, q), Ok(Value::Bool(true)));
    pairs.sort_by(|a, b| if less(&a.0, &b.0) { std::cmp::Ordering::Less } else if less(&b.0, &a.0) { std::cmp::Ordering::Greater } else { std::cmp::Ordering::Equal });
    if reverse {
        pairs.reverse();
    }
    Ok(pairs.into_iter().map(|p| p.1).collect())
}

/// How many times, at most; null and a negative number: as often as it fits.
fn times(name: &str, v: Option<&Value>) -> Rt<i64> {
    match v {
        None | Some(Value::Null) | Some(Value::Big(_)) => Ok(-1),
        Some(Value::Int(n)) => Ok((*n).max(-1)),
        Some(other) => err(format!("{} needs a number (an int), not {}", name, other.type_name())),
    }
}

fn std_text(function: &str, value: &Value) -> Rt<Value> {
    crate::stdlib::call(function, std::slice::from_ref(value), &mut std::io::sink())
}

/// `ask` calls a function of the program.
pub fn call(m: &Method, args: &[Value], ask: &mut dyn FnMut(&Value, Vec<Value>) -> Rt<Value>) -> Rt<Value> {
    let name = m.name;
    if matches!(name, "add" | "insert" | "remove") {
        let what = if matches!(m.value, Value::List(_)) { "a list" } else { "a map" };
        return err(format!("{} changes {}, so it needs a variable, a field or an item to change: write var xs = ... first, then xs.{}(...)", name, what, name));
    }
    // a range is read like the list of its numbers
    let mut value = m.value.clone();
    if let (Value::Range(from, to, step), true) = (&m.value, name != "has") {
        let count = crate::value::range_len(*from, *to, *step);
        if matches!(name, "first" | "last") && count > 0 {
            return Ok(Value::Int(if name == "first" { *from } else { from + (count - 1) * step }));
        }
        let (mut at, mut numbers) = (*from, Vec::new());
        while if *step > 0 { at < *to } else { at > *to } {
            numbers.push(Value::Int(at));
            at += step;
        }
        value = list(numbers);
    }
    match (&value, name) {
        (_, "has") => ops::binary("in", &args[0], &m.value),
        (Value::Str(_), "trim") if matches!(args.first(), None | Some(Value::Null)) => std_text("std.string.trim", &m.value),
        (Value::Str(s), "trim") => {
            let characters = text(name, &args[0])?;
            Ok(Value::str(s.trim_matches(|c| characters.contains(c))))
        }
        (Value::Str(_), "upper") => std_text("std.string.upper", &m.value),
        (Value::Str(_), "lower") => std_text("std.string.lower", &m.value),
        (Value::Str(_), "split") if matches!(args.first(), None | Some(Value::Null)) => {
            let limit = Value::Int(times(name, args.get(1))?);
            crate::stdlib::call("std.string.split", &[m.value.clone(), Value::Null, limit], &mut std::io::sink())
        }
        (Value::Str(s), "split") => {
            let separator = text(name, &args[0])?;
            if separator.is_empty() {
                return err("split needs a separator that is not empty");
            }
            Ok(list(match times(name, args.get(1))? {
                n if n < 0 => s.split(separator).map(Value::str).collect(),
                n => s.splitn(n as usize + 1, separator).map(Value::str).collect(),
            }))
        }
        (Value::Str(s), "lines") => {
            let mut lines: Vec<Value> = s.split('\n').map(|l| Value::str(l.strip_suffix('\r').unwrap_or(l))).collect();
            if matches!(lines.last(), Some(Value::Str(l)) if l.is_empty()) {
                lines.pop();
            }
            Ok(list(lines))
        }
        (Value::Str(s), "reverse") => Ok(Value::str(&s.chars().rev().collect::<String>())),
        (Value::Str(s), "replace") => {
            let old = text(name, &args[0])?;
            if old.is_empty() {
                return err("replace needs a text to look for that is not empty");
            }
            let new = text(name, &args[1])?;
            Ok(Value::str(&match times(name, args.get(2))? {
                n if n < 0 => s.replace(old, new),
                n => s.replacen(old, new, n as usize),
            }))
        }
        (Value::Str(s), "starts") => Ok(Value::Bool(s.starts_with(text(name, &args[0])?))),
        (Value::Str(s), "ends") => Ok(Value::Bool(s.ends_with(text(name, &args[0])?))),
        (Value::Str(s), "find") => Ok(s.find(text(name, &args[0])?).map_or(Value::Null, |at| Value::Int(s[..at].chars().count() as i64))),
        (Value::Str(s), "count") => match text(name, &args[0])? {
            "" => err("count needs a text to look for that is not empty"),
            part => Ok(Value::Int(s.matches(part).count() as i64)),
        },
        (Value::List(l), "count") => Ok(Value::Int(l.iter().filter(|v| equal(v, &args[0])).count() as i64)),
        (Value::List(l), "find") => Ok(l.iter().position(|v| equal(v, &args[0])).map_or(Value::Null, |at| Value::Int(at as i64))),
        (Value::List(l), "first" | "last") => match if name == "first" { l.first() } else { l.last() } {
            Some(v) => Ok(v.clone()),
            None => err("the list is empty"),
        },
        (Value::List(l), "get") => {
            let at = match &args[0] {
                Value::Int(i) if *i < 0 => l.len() as i128 + *i as i128,
                Value::Int(i) => *i as i128,
                other if other.type_name() == "int" => -1,
                other => return err(format!("get needs the position of an item (an int), not {}", other.type_name())),
            };
            let found = if at >= 0 && at < l.len() as i128 { l.get(at as usize).cloned() } else { None };
            Ok(found.unwrap_or_else(|| args.get(1).cloned().unwrap_or(Value::Null)))
        }
        (Value::List(l), "reverse") => Ok(list(l.iter().rev().cloned().collect())),
        (Value::List(l), "join") => {
            let separator = text(name, &args[0])?;
            Ok(Value::str(&l.iter().map(display).collect::<Vec<_>>().join(separator)))
        }
        (Value::List(l), "map") => Ok(list(l.iter().map(|x| ask(&args[0], vec![x.clone()])).collect::<Rt<_>>()?)),
        (Value::List(l), "keep") => {
            let mut kept = Vec::new();
            for x in l.iter() {
                if ask(&args[0], vec![x.clone()])?.truthy() {
                    kept.push(x.clone());
                }
            }
            Ok(list(kept))
        }
        (Value::List(l), "sort") => {
            let mut pairs = Vec::new();
            for x in l.iter() {
                let key = match args.first() {
                    None | Some(Value::Null) => x.clone(),
                    Some(f) => ask(f, vec![x.clone()])?,
                };
                pairs.push((key, x.clone()));
            }
            Ok(list(sorted(pairs, args.get(1).is_some_and(Value::truthy))?))
        }
        (Value::Map(t), "sort" | "top") => {
            // the same map in the order of its values, or of key(name, value); equal ones keep their order
            let top = name == "top";
            let many = match args.first() {
                _ if !top => t.len(),
                Some(Value::Int(n)) if *n >= 0 => *n as usize,
                _ => return err("top needs how many: a whole number from 0 on"),
            };
            let mut pairs = Vec::new();
            for (k, v) in t.iter() {
                let key = match args.first() {
                    Some(f) if !top && !matches!(f, Value::Null) => ask(f, vec![k.clone(), v.clone()])?,
                    _ => v.clone(),
                };
                pairs.push((key, list(vec![k.clone(), v.clone()])));
            }
            let mut out = crate::collections::MapData::new();
            for pair in sorted(pairs, top || args.get(1).is_some_and(Value::truthy))?.into_iter().take(many) {
                if let Value::List(kv) = pair {
                    out.insert(kv[0].clone(), kv[1].clone());
                }
            }
            Ok(Value::Map(Rc::new(out)))
        }
        (Value::Map(t), "get") => {
            crate::vm::hashable(&args[0])?;
            Ok(t.get(&args[0]).cloned().unwrap_or_else(|| args.get(1).cloned().unwrap_or(Value::Null)))
        }
        (Value::Map(t), "keys") => Ok(list(t.iter().map(|(k, _)| k.clone()).collect())),
        (Value::Map(t), "values") => Ok(list(t.iter().map(|(_, v)| v.clone()).collect())),
        (Value::Map(t), "items") => Ok(list(t.iter().map(|(k, v)| list(vec![k.clone(), v.clone()])).collect())),
        _ => err("invalid bytecode: a method that its value does not have"),
    }
}

/// `[the changed copy, the result]` of `VALUE.name(args)`.
fn change(name: &str, args: &[Value], value: &Value) -> Rt<Value> {
    count_checked(name, args.len(), value)?;
    let mut result = Value::Null;
    let changed = match value {
        Value::Map(t) if name == "add" => {
            // a key that is not there starts at 0
            crate::vm::hashable(&args[0])?;
            let number = |v: &Value| matches!(v, Value::Int(_) | Value::Big(_) | Value::Float(_));
            let more = args.get(1).cloned().unwrap_or(Value::Int(1));
            if !number(&more) {
                return err(format!("add needs a number to add, not {}", more.type_name()));
            }
            let old = t.get(&args[0]).cloned().unwrap_or(Value::Int(0));
            if !number(&old) {
                return err(format!("add needs a number at {}, not {}", crate::vm::key_repr(&args[0]), old.type_name()));
            }
            let mut copy = t.as_ref().clone();
            copy.insert(args[0].clone(), ops::binary("+", &old, &more)?);
            Value::Map(Rc::new(copy))
        }
        Value::Map(t) => {
            crate::vm::hashable(&args[0])?;
            result = t.get(&args[0]).cloned().ok_or_else(|| Fail::Error(crate::vm::key_repr(&args[0])))?;
            let mut copy = crate::collections::MapData::new();
            for (k, v) in t.iter() {
                if !equal(k, &args[0]) {
                    copy.insert(k.clone(), v.clone());
                }
            }
            Value::Map(Rc::new(copy))
        }
        Value::List(l) => {
            let mut copy = l.as_ref().clone();
            if name == "add" {
                copy.push(args[0].clone());
                return Ok(list(vec![list(copy), result]));
            }
            let at = match &args[0] {
                Value::Int(i) if *i < 0 => i + copy.len() as i64,
                Value::Int(i) => *i,
                other if other.type_name() == "int" => -1, // far outside on one side or the other
                other => return err(format!("{} needs the position of an item (an int), not {}", name, other.type_name())),
            };
            if name == "insert" {
                if at < 0 || at > copy.len() as i64 {
                    return err("list insert position out of range");
                }
                copy.insert(at as usize, args[1].clone());
            } else {
                if at < 0 || at >= copy.len() as i64 {
                    return err("list index out of range");
                }
                result = copy.remove(at as usize);
            }
            list(copy)
        }
        _ => return err("invalid bytecode: a change of a value that cannot change"),
    };
    Ok(list(vec![changed, result]))
}

fn cut(value: &Value, start: &Value, stop: &Value) -> Rt<Value> {
    if !matches!(value, Value::Str(_) | Value::List(_) | Value::Tuple(_)) {
        return err(format!("a part [a:b] can be taken from a text, a list or a tuple, not from {}", value.type_name()));
    }
    let end = |v: &Value, count: usize, missing: usize| match v {
        Value::Null => Ok(missing),
        Value::Int(i) => Ok((if *i < 0 { *i + count as i64 } else { *i }).clamp(0, count as i64) as usize),
        Value::Big(i) => Ok(if i.sign() == num_bigint::Sign::Minus { 0 } else { count }),
        other => err(format!("the ends of [a:b] must be int, not {}", other.type_name())),
    };
    let both = |count: usize| -> Rt<(usize, usize)> {
        let (from, to) = (end(start, count, 0)?, end(stop, count, count)?);
        Ok((from, to.max(from)))
    };
    Ok(match value {
        Value::Str(s) => {
            let chars: Vec<char> = s.chars().collect();
            let (from, to) = both(chars.len())?;
            Value::str(&chars[from..to].iter().collect::<String>())
        }
        Value::List(l) => {
            let (from, to) = both(l.len())?;
            list(l[from..to].to_vec())
        }
        Value::Tuple(l) => {
            let (from, to) = both(l.len())?;
            Value::Tuple(Rc::new(l[from..to].to_vec()))
        }
        _ => unreachable!(),
    })
}

fn unpack(value: &Value, count: &Value) -> Rt<Value> {
    let Value::Int(count) = count else { return err("invalid bytecode: unpack") };
    match value {
        Value::List(l) | Value::Tuple(l) if l.len() as i64 == *count => Ok(value.clone()),
        Value::List(l) | Value::Tuple(l) => err(format!("{} names, but the value has {} item{}", count, l.len(), if l.len() == 1 { "" } else { "s" })),
        other => err(format!("{} names need a list or a tuple of {} items, not {}", count, count, other.type_name())),
    }
}

#[derive(Default)]
struct Spec {
    fill: Option<char>,
    align: Option<char>,
    plus: bool,
    sign: bool,
    zero: bool,
    width: usize,
    comma: bool,
    precision: Option<usize>,
    letter: Option<char>,
}

fn spec_of(text: &str) -> Option<Spec> {
    let chars: Vec<char> = text.chars().collect();
    let mut spec = Spec::default();
    let mut at = 0;
    let is_align = |c: Option<&char>| matches!(c, Some('<' | '>' | '^'));
    if is_align(chars.get(1)) {
        (spec.fill, spec.align) = (Some(chars[0]), Some(chars[1]));
        at = 2;
    } else if is_align(chars.first()) {
        spec.align = Some(chars[0]);
        at = 1;
    }
    if let Some(c @ ('+' | '-')) = chars.get(at) {
        (spec.sign, spec.plus) = (true, *c == '+');
        at += 1;
    }
    let number = |at: &mut usize, most: usize| -> Option<usize> {
        let from = *at;
        while *at < chars.len() && chars[*at].is_ascii_digit() && *at - from < most {
            *at += 1;
        }
        chars[from..*at].iter().collect::<String>().parse().ok()
    };
    if chars.get(at) == Some(&'0') {
        spec.zero = true;
        at += 1;
    }
    spec.width = number(&mut at, 4).unwrap_or(0);
    if chars.get(at) == Some(&',') {
        spec.comma = true;
        at += 1;
    }
    if chars.get(at) == Some(&'.') {
        at += 1;
        spec.precision = Some(number(&mut at, 3)?);
    }
    if let Some(c @ ('d' | 'f' | 'x' | 'b' | '%')) = chars.get(at) {
        spec.letter = Some(*c);
        at += 1;
    }
    if at == chars.len() && at > 0 { Some(spec) } else { None }
}

/// `${value:spec}`
fn form(value: &Value, spec: &Value) -> Rt<Value> {
    let source = text("format", spec)?;
    let Some(spec) = spec_of(source) else {
        return err(format!("unknown format '{}': write for example ${{x:.2f}}, ${{n:05}}, ${{n:,}} or ${{name:>10}}", source));
    };
    let number = matches!(value, Value::Int(_) | Value::Big(_) | Value::Float(_));
    if !number && (spec.sign || spec.zero || spec.comma || spec.precision.is_some() || spec.letter.is_some()) {
        return err(format!("the format '{}' needs a number, not {}", source, value.type_name()));
    }
    if let Some(letter @ ('d' | 'x' | 'b')) = spec.letter {
        if matches!(value, Value::Float(_)) {
            return err(format!("the format '{}' needs an int, not float", letter));
        }
        if spec.precision.is_some() {
            return err(format!("the format '{}' has no precision", letter));
        }
    }
    let mut body = display(value);
    let mut before = String::new();
    if number {
        if matches!(spec.letter, Some('f' | '%')) || spec.precision.is_some() {
            let mut x = match value {
                Value::Float(f) => *f,
                other => ops::big_to_f64(&ops::to_big(other).expect("a number"))?,
            };
            if spec.letter == Some('%') {
                x *= 100.0;
            }
            body = if x.is_finite() { format!("{:.*}", spec.precision.unwrap_or(6), x) } else { display(&Value::Float(x)) };
            if spec.letter == Some('%') {
                body.push('%');
            }
        } else if let Some(letter @ ('x' | 'b')) = spec.letter {
            body = ops::to_big(value).expect("an int").to_str_radix(if letter == 'x' { 16 } else { 2 });
        }
        if let Some(rest) = body.strip_prefix('-') {
            body = rest.to_string();
            before.push('-');
        } else if spec.plus {
            before.push('+');
        }
        if spec.comma && (body.starts_with(|c: char| c.is_ascii_digit()) || spec.letter == Some('x')) {
            let digits = body.chars().take_while(|c| c.is_ascii_hexdigit()).count();
            let mut grouped = String::new();
            for (i, c) in body.chars().enumerate() {
                if i > 0 && i < digits && (digits - i) % 3 == 0 {
                    grouped.push(',');
                }
                grouped.push(c);
            }
            body = grouped;
        }
    }
    let room = spec.width.saturating_sub(before.chars().count() + body.chars().count());
    if spec.zero && spec.align.is_none() {
        return Ok(Value::str(&format!("{}{}{}", before, "0".repeat(room), body)));
    }
    let left = match spec.align.unwrap_or(if number { '>' } else { '<' }) {
        '<' => 0,
        '>' => room,
        _ => room / 2,
    };
    let fill = spec.fill.unwrap_or(' ').to_string();
    Ok(Value::str(&format!("{}{}{}{}", fill.repeat(left), before, body, fill.repeat(room - left))))
}

/// `value?[key]`: is there no value, or no such key or place in it?  A key of a wrong kind is no gap: `value[key]` says what is wrong.
fn gap(value: &Value, key: &Value) -> Rt<bool> {
    let count = match value {
        Value::Null => return Ok(true),
        Value::Map(m) => return crate::vm::hashable(key).map(|_| m.get(key).is_none()),
        Value::List(l) => l.len(),
        Value::Tuple(l) => l.len(),
        Value::Str(s) => s.chars().count(),
        Value::Range(a, b, c) => crate::value::range_len(*a, *b, *c) as usize,
        _ => return Ok(false),
    } as i128;
    Ok(match key {
        Value::Int(i) => !(-count..count).contains(&(*i as i128)),
        other => other.type_name() == "int",
    })
}

pub fn hidden(name: &str, args: &[Value]) -> Rt<Value> {
    match (&name[1..], args) {
        ("cut", [value, start, stop]) => cut(value, start, stop),
        ("div", [a, b]) => ops::whole_div(a, b),
        ("gap", [value, key]) => gap(value, key).map(Value::Bool),
        ("unpack", [value, count]) => unpack(value, count),
        ("form", [value, spec]) => form(value, spec),
        ("changes", [value, name]) => Ok(Value::Bool(match value {
            Value::List(_) => true,
            Value::Map(_) => matches!(name, Value::Str(n) if matches!(&**n, "add" | "remove")),
            _ => false,
        })),
        ("change", [name, Value::List(args), value]) => change(text("change", name)?, args, value),
        _ => err("invalid bytecode: a hidden function with wrong arguments"),
    }
}
