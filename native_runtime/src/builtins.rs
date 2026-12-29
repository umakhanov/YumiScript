//! The root-scope functions of the reference runtime that this runtime supports.
use crate::ops::{big_to_f64, norm, to_big};
use crate::value::*;
use num_bigint::BigInt;
use num_integer::Integer;
use num_traits::{FromPrimitive, Signed, ToPrimitive, Zero};
use std::io::Write;
use std::rc::Rc;

pub const NAMES: &[&str] = &["print", "len", "range", "int", "float", "str", "abs", "min", "max", "sum", "round", "append", "ord", "chr"];
pub const UNSUPPORTED_NAMES: &[&str] = &["input"];

fn expect_int(v: &Value, what: &str) -> Rt<i64> {
    match v {
        Value::Int(i) => Ok(*i),
        Value::Bool(b) => Ok(*b as i64),
        Value::Big(_) => Err(Fail::Unsupported("range with integers beyond 64 bits".into())),
        _ => err(format!("'{}' object cannot be interpreted as an integer", v.type_name())).map_err(|e| {
            let _ = what;
            e
        }),
    }
}

pub fn items_of(v: &Value) -> Rt<Vec<Value>> {
    match v {
        Value::List(l) | Value::Tuple(l) => Ok(l.as_ref().clone()),
        Value::Set(s) => Ok(s.walked()),
        Value::Str(s) => Ok(s.chars().map(|c| Value::str(&c.to_string())).collect()),
        Value::Map(m) => Ok(m.iter().map(|(k, _)| k.clone()).collect()),
        Value::Range(a, b, c) => {
            let n = range_len(*a, *b, *c);
            if n > 50_000_000 {
                return Err(Fail::Unsupported("iterating a range of more than 50 million items at once".into()));
            }
            Ok((0..n).map(|i| Value::Int(a + i * c)).collect())
        }
        _ => err(format!("'{}' object is not iterable", v.type_name())),
    }
}

fn parse_int_text(text: &str, base: i64) -> Rt<Value> {
    let bad = || err(format!("invalid literal for int() with base {}: {}", base, str_repr(text)));
    if base != 0 && !(2..=36).contains(&base) {
        return err("int() base must be >= 2 and <= 36, or 0");
    }
    let t = text.trim_matches(|c: char| c.is_whitespace());
    if !t.is_ascii() {
        // CPython would read Unicode decimal digits; the language only accepts ASCII digits (LANGUAGE_SPEC.md, Conversions),
        // so the reference runtime and this one both answer with the usual error text.
        return bad();
    }
    let (neg, rest) = match t.strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, t.strip_prefix('+').unwrap_or(t)),
    };
    let lower = rest.to_ascii_lowercase();
    let mut radix = base as u32;
    let mut digits = lower.as_str();
    let prefix = |p: &str| digits.strip_prefix(p).map(|d| d.to_string());
    let (detected, stripped) = if digits.starts_with("0x") {
        (16, prefix("0x"))
    } else if digits.starts_with("0o") {
        (8, prefix("0o"))
    } else if digits.starts_with("0b") {
        (2, prefix("0b"))
    } else {
        (0, None)
    };
    let owned;
    if detected != 0 && (base == 0 || base as u32 == detected) {
        radix = detected;
        owned = stripped.unwrap();
        digits = owned.strip_prefix('_').unwrap_or(&owned);
    } else if base == 0 {
        radix = 10;
        if digits.len() > 1 && digits.starts_with('0') && digits.chars().any(|c| c != '0' && c != '_') {
            return bad(); // "010" is not a literal in base 0
        }
    }
    if digits.is_empty() || digits.starts_with('_') || digits.ends_with('_') || digits.contains("__") {
        return bad();
    }
    let clean: String = digits.chars().filter(|c| *c != '_').collect();
    if !clean.chars().all(|c| c.to_digit(36).map_or(false, |d| d < radix)) {
        return bad();
    }
    if radix == 10 && clean.trim_start_matches('0').len() > 4300 {
        return Err(Fail::Unsupported("int() of text with more than 4300 digits (limit of the reference runtime)".into()));
    }
    let magnitude = BigInt::parse_bytes(clean.as_bytes(), radix).ok_or_else(|| Fail::Error("invalid literal".into()))?;
    Ok(norm(if neg { -magnitude } else { magnitude }))
}

/// The reference `round(float, n)`: the exact decimal value of the float rounded half to even at n digits, then the
/// nearest float to that decimal. Done on exact integers, so ties and large digit counts behave the same.
fn round_float_digits(f: f64, n: i64) -> Rt<f64> {
    if !f.is_finite() {
        return Ok(f);
    }
    if n > 323 {
        return Ok(f);
    }
    if n < -308 {
        return Ok(0.0 * f);
    }
    let bits = f.to_bits();
    let exponent = ((bits >> 52) & 0x7ff) as i64;
    let fraction = bits & ((1u64 << 52) - 1);
    let (mantissa, exp2) = if exponent == 0 { (fraction, -1074) } else { (fraction | (1u64 << 52), exponent - 1075) };
    let mut numerator = BigInt::from(mantissa);
    let mut denominator = BigInt::from(1);
    if exp2 >= 0 {
        numerator <<= exp2 as usize;
    } else {
        denominator <<= (-exp2) as usize;
    }
    let ten = BigInt::from(10);
    if n >= 0 {
        numerator *= num_traits::pow::Pow::pow(&ten, n as u32);
    } else {
        denominator *= num_traits::pow::Pow::pow(&ten, (-n) as u32);
    }
    let (q, r) = numerator.div_rem(&denominator);
    let twice = &r * 2;
    let q = if twice > denominator || (twice == denominator && q.is_odd()) { q + 1 } else { q };
    let sign = if f.is_sign_negative() { -1.0 } else { 1.0 };
    let result = if n >= 0 {
        crate::ops::true_div_pub(&q, &num_traits::pow::Pow::pow(&ten, n as u32))?
    } else {
        let scaled = q * num_traits::pow::Pow::pow(&ten, (-n) as u32);
        scaled.to_f64().unwrap_or(f64::INFINITY)
    };
    if result.is_infinite() {
        return err("rounded value too large to represent");
    }
    Ok(sign * result)
}

fn round_int_digits(x: &BigInt, n: i64) -> Rt<Value> {
    if n >= 0 {
        return Ok(norm(x.clone()));
    }
    let k = (-n) as u64;
    if k > x.bits() / 3 + 2 && k > 20 {
        // 10^k is far larger than |x|: the nearest multiple is zero
        return Ok(Value::Int(0));
    }
    let p = num_traits::pow::Pow::pow(&BigInt::from(10), k as u32);
    let (q, r) = x.div_mod_floor(&p);
    let twice = &r * 2;
    let q = if twice > p || (twice == p && q.is_odd()) { q + 1 } else { q };
    Ok(norm(q * p))
}

/// Python's `sum` from 3.12 on: exact integers, then Neumaier-compensated floats.
fn sum_values(items: &[Value], start: Value) -> Rt<Value> {
    if let Value::Str(_) = start {
        return err("sum() can't sum strings [use ''.join(seq) instead]");
    }
    let mut total = start;
    let mut at = 0;
    if let Value::Int(_) | Value::Big(_) = total {
        let mut exact = to_big(&total).unwrap();
        while at < items.len() {
            match &items[at] {
                Value::Int(_) | Value::Big(_) | Value::Bool(_) => exact += to_big(&items[at]).unwrap(),
                _ => break,
            }
            at += 1;
        }
        total = norm(exact);
    }
    if at < items.len() && matches!(items[at], Value::Float(_)) && matches!(total, Value::Int(_) | Value::Big(_)) {
        total = Value::Float(big_to_f64(&to_big(&total).unwrap())?);
    }
    if let Value::Float(start) = total {
        let (mut f_result, mut c) = (start, 0.0f64);
        while at < items.len() {
            match &items[at] {
                Value::Float(x) => {
                    let t = f_result + x;
                    if f_result.abs() >= x.abs() {
                        c += (f_result - t) + x;
                    } else {
                        c += (x - t) + f_result;
                    }
                    f_result = t;
                }
                Value::Int(i) => f_result += *i as f64,
                Value::Bool(b) => f_result += *b as i64 as f64,
                _ => break,
            }
            at += 1;
        }
        if c != 0.0 && c.is_finite() {
            f_result += c;
        }
        total = Value::Float(f_result);
    }
    while at < items.len() {
        total = crate::ops::binary("+", &total, &items[at])?;
        at += 1;
    }
    Ok(total)
}

fn parse_float_text(text: &str) -> Rt<Value> {
    let bad = || err(format!("could not convert string to float: {}", str_repr(text)));
    let t = text.trim_matches(|c: char| c.is_whitespace());
    let low = t.to_ascii_lowercase();
    let (sign, rest) = match low.strip_prefix('-') {
        Some(r) => (-1.0, r.to_string()),
        None => (1.0, low.strip_prefix('+').unwrap_or(&low).to_string()),
    };
    match rest.as_str() {
        "inf" | "infinity" => return Ok(Value::Float(sign * f64::INFINITY)),
        "nan" => return Ok(Value::Float(f64::NAN)),
        _ => {}
    }
    // PEP 515: an underscore is allowed only between two digits (not next to '.', 'e', a sign or another underscore)
    let cs: Vec<char> = rest.chars().collect();
    let lonely = |i: usize| i == 0 || i + 1 == cs.len() || !cs[i - 1].is_ascii_digit() || !cs[i + 1].is_ascii_digit();
    if rest.is_empty() || (0..cs.len()).any(|i| cs[i] == '_' && lonely(i)) {
        return bad();
    }
    let clean: String = rest.chars().filter(|c| *c != '_').collect();
    if !clean.chars().all(|c| c.is_ascii_digit() || matches!(c, '.' | 'e' | '+' | '-')) {
        return bad();
    }
    match clean.parse::<f64>() {
        Ok(f) => Ok(Value::Float(sign * f)),
        Err(_) => bad(),
    }
}

/// `print(values, end = "\n")`.
pub fn print(args: &[Value], end: &Value, out: &mut dyn Write) -> Rt<Value> {
    args.iter().chain([end]).try_for_each(check_text)?;
    let line = args.iter().map(display).collect::<Vec<_>>().join(" ") + &display(end);
    out.write_all(line.as_bytes()).map_err(|e| Fail::Error(e.to_string()))?;
    Ok(Value::Null)
}

pub fn call(name: &str, args: &[Value], out: &mut dyn Write) -> Rt<Value> {
    if name.starts_with('\u{1}') {
        return crate::methods::hidden(name, args);
    }
    if name.starts_with("std.") {
        return crate::stdlib::call(name, args, out);
    }
    match name {
        "print" => {
            print(args, &Value::str("\n"), out)
        }
        "len" => {
            if args.len() != 1 {
                return err(format!("len() takes exactly one argument ({} given)", args.len()));
            }
            match &args[0] {
                Value::Str(s) => Ok(Value::Int(s.chars().count() as i64)),
                Value::List(l) | Value::Tuple(l) => Ok(Value::Int(l.len() as i64)),
                Value::Set(l) => Ok(Value::Int(l.len() as i64)),
                Value::Map(m) => Ok(Value::Int(m.len() as i64)),
                Value::Range(a, b, c) => Ok(Value::Int(range_len(*a, *b, *c))),
                Value::Buf(buffer) => Ok(Value::Int(buffer.borrow().len() as i64)),
                v => err(format!("object of type '{}' has no len()", v.type_name())),
            }
        }
        "range" => {
            let ints: Vec<i64> = args.iter().map(|a| expect_int(a, "range")).collect::<Rt<_>>()?;
            match ints.as_slice() {
                [stop] => Ok(Value::Range(0, *stop, 1)),
                [start, stop] => Ok(Value::Range(*start, *stop, 1)),
                [start, stop, step] => {
                    if *step == 0 {
                        return err("range() arg 3 must not be zero");
                    }
                    Ok(Value::Range(*start, *stop, *step))
                }
                [] => err("range expected at least 1 argument, got 0"),
                _ => err(format!("range expected at most 3 arguments, got {}", ints.len())),
            }
        }
        "int" => match args {
            [] => Ok(Value::Int(0)),
            [Value::Int(_)] | [Value::Big(_)] => Ok(args[0].clone()),
            [Value::Bool(b)] => Ok(Value::Int(*b as i64)),
            [Value::Float(f)] => {
                if f.is_nan() {
                    err("cannot convert float NaN to integer")
                } else if f.is_infinite() {
                    err("cannot convert float infinity to integer")
                } else {
                    Ok(norm(BigInt::from_f64(f.trunc()).unwrap_or_else(BigInt::zero)))
                }
            }
            [Value::Str(s)] => parse_int_text(s, 10),
            [v] => err(format!("int() argument must be a string, a bytes-like object or a real number, not '{}'", v.type_name())),
            [Value::Str(s), base] => match base {
                Value::Int(b) => parse_int_text(s, *b),
                Value::Bool(b) => parse_int_text(s, *b as i64),
                Value::Big(_) => err("int() base must be >= 2 and <= 36, or 0"),
                other => err(format!("'{}' object cannot be interpreted as an integer", other.type_name())),
            },
            [_, _] => err("int() can't convert non-string with explicit base"),
            _ => err(format!("int() takes at most 2 arguments ({} given)", args.len())),
        },
        "float" => match args {
            [] => Ok(Value::Float(0.0)),
            [Value::Int(i)] => Ok(Value::Float(*i as f64)),
            [Value::Big(b)] => Ok(Value::Float(big_to_f64(b)?)),
            [Value::Bool(b)] => Ok(Value::Float(*b as i64 as f64)),
            [Value::Float(f)] => Ok(Value::Float(*f)),
            [Value::Str(s)] => parse_float_text(s),
            [v] => err(format!("float() argument must be a string or a real number, not '{}'", v.type_name())),
            _ => err(format!("float expected at most 1 argument, got {}", args.len())),
        },
        "str" => match args {
            [v] => {
                check_text(v)?;
                Ok(Value::str(&display(v)))
            }
            [] => err("display() missing 1 required positional argument: 'x'"),
            _ => err(format!("display() takes 1 positional argument but {} were given", args.len())),
        },
        "abs" => match args {
            [Value::Int(i)] => Ok(i.checked_abs().map(Value::Int).unwrap_or_else(|| norm(BigInt::from(*i).abs()))),
            [Value::Big(b)] => Ok(norm(b.abs())),
            [Value::Bool(b)] => Ok(Value::Int(*b as i64)),
            [Value::Float(f)] => Ok(Value::Float(f.abs())),
            [v] => err(format!("bad operand type for abs(): '{}'", v.type_name())),
            _ => err(format!("abs() takes exactly one argument ({} given)", args.len())),
        },
        "min" | "max" => {
            let items = match args {
                [] => return err(format!("{} expected at least 1 argument, got 0", name)),
                [one] => items_of(one)?,
                many => many.to_vec(),
            };
            if items.is_empty() {
                return err(format!("{}() iterable argument is empty", name));
            }
            let mut best = items[0].clone();
            for item in &items[1..] {
                let better = crate::ops::binary(if name == "min" { "<" } else { ">" }, item, &best)?;
                if better.truthy() {
                    best = item.clone();
                }
            }
            Ok(best)
        }
        "sum" => {
            let items = match args {
                [one] | [one, _] => items_of(one)?,
                _ => return err(format!("sum expected at most 2 arguments, got {}", args.len())),
            };
            sum_values(&items, if args.len() == 2 { args[1].clone() } else { Value::Int(0) })
        }
        "round" => match args {
            [Value::Int(_)] | [Value::Big(_)] | [Value::Int(_), Value::Null] | [Value::Big(_), Value::Null] => Ok(args[0].clone()),
            [Value::Bool(b)] | [Value::Bool(b), Value::Null] => Ok(Value::Int(*b as i64)),
            [Value::Float(f)] | [Value::Float(f), Value::Null] => {
                if f.is_nan() {
                    return err("cannot convert float NaN to integer");
                }
                if f.is_infinite() {
                    return err("cannot convert float infinity to integer");
                }
                let r = f.round();
                let r = if (f - f.trunc()).abs() == 0.5 { 2.0 * (f / 2.0).round() } else { r };
                Ok(norm(BigInt::from_f64(r).unwrap_or_else(BigInt::zero)))
            }
            [number, digits] if to_big(number).is_some() || matches!(number, Value::Float(_)) => {
                let n = match digits {
                    Value::Int(i) => *i,
                    Value::Bool(b) => *b as i64,
                    Value::Big(b) => if b.is_negative() { i64::MIN } else { i64::MAX },
                    other => return err(format!("'{}' object cannot be interpreted as an integer", other.type_name())),
                };
                match number {
                    Value::Float(f) => Ok(Value::Float(round_float_digits(*f, n)?)),
                    other => round_int_digits(&to_big(other).unwrap(), n),
                }
            }
            [v] | [v, _] => err(format!("type {} doesn't define __round__ method", v.type_name())),
            _ => err(format!("round() takes at most 2 arguments ({} given)", args.len())),
        },
        "ord" => match args {
            [Value::Str(s)] if s.chars().count() == 1 => Ok(Value::Int(s.chars().next().map_or(0, |c| c as i64))),
            [_] => err("ord() expects a string of exactly one character"),
            _ => err(format!("_ord() takes 1 positional argument but {} were given", args.len())),
        },
        "chr" => match args {
            [Value::Int(n)] => match u32::try_from(*n).ok().and_then(char::from_u32) {
                Some(c) => Ok(Value::str(&c.to_string())),
                None => err("chr() argument is not a valid Unicode code point"),
            },
            [Value::Big(_)] => err("chr() argument is not a valid Unicode code point"),
            [_] => err("chr() expects an integer"),
            _ => err(format!("_chr() takes 1 positional argument but {} were given", args.len())),
        },
        "append" => match args {
            [xs, x] => crate::ops::binary("+", xs, &Value::List(Rc::new(vec![x.clone()]))),
            _ => err(format!("<lambda>() takes 2 positional arguments but {} were given", args.len())),
        },
        other => Err(Fail::Unsupported(format!("builtin {}", other))),
    }
}
