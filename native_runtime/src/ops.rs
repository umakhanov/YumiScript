//! Operators with the reference runtime's (Python's) results and messages for the supported types.
use crate::value::*;
use num_bigint::{BigInt, BigUint};
use num_integer::Integer;
use num_traits::{Signed, ToPrimitive, Zero};
use std::cmp::Ordering;
use std::rc::Rc;

/// Largest integer yumiscript-rt will build (in bits). Larger results stop with "not supported" instead of exhausting memory.
const MAX_BITS: u64 = 8_000_000;

pub fn to_big(v: &Value) -> Option<BigInt> {
    match v {
        Value::Int(i) => Some(BigInt::from(*i)),
        Value::Bool(b) => Some(BigInt::from(*b as i64)),
        Value::Big(b) => Some((**b).clone()),
        _ => None,
    }
}

/// The canonical value of an integer: `Int` whenever it fits in 64 bits.
pub fn norm(b: BigInt) -> Value {
    match b.to_i64() {
        Some(i) => Value::Int(i),
        None => Value::Big(Rc::new(b)),
    }
}

fn too_big<T>() -> Rt<T> {
    Err(Fail::Unsupported(format!("integer larger than {} bits", MAX_BITS)))
}

pub fn big_to_f64(b: &BigInt) -> Rt<f64> {
    match b.to_f64() {
        Some(f) if f.is_finite() => Ok(f),
        _ => err("int too large to convert to float"),
    }
}

/// Python's int / int: the correctly rounded quotient (Python never loses more than the final rounding).
fn true_div(a: &BigInt, b: &BigInt) -> Rt<f64> {
    if b.is_zero() {
        return err("division by zero");
    }
    let negative = a.is_negative() != b.is_negative();
    let sign = if negative { -1.0 } else { 1.0 };
    if a.is_zero() {
        return Ok(sign * 0.0);
    }
    let (x, y) = (a.abs().to_biguint().unwrap(), b.abs().to_biguint().unwrap());
    if x.bits() <= 53 && y.bits() <= 53 {
        return Ok(sign * (x.to_f64().unwrap() / y.to_f64().unwrap()));
    }
    // scale so that the integer quotient has 55 or 56 bits, keep a sticky bit for the remainder, round once
    let shift = 55 + y.bits() as i64 - x.bits() as i64;
    let (num, den) = if shift >= 0 { (&x << shift as usize, y) } else { (x, &y << (-shift) as usize) };
    let (q, r) = num.div_rem(&den);
    let mut q: BigUint = q << 1usize;
    if !r.is_zero() {
        q |= BigUint::from(1u8);
    }
    let exponent = -shift - 1;
    let magnitude = q.bits() as i64 - 1 + exponent; // floor(log2(result))
    if magnitude > 1023 {
        return err("integer division result too large for a float");
    }
    if magnitude < -1021 {
        return Err(Fail::Unsupported("quotient in the subnormal range of floats".into()));
    }
    let f = q.to_u64().unwrap() as f64; // at most 57 bits; u64 -> f64 rounds to nearest even in one step
    let half = exponent / 2;
    Ok(sign * f * 2f64.powi(half as i32) * 2f64.powi((exponent - half) as i32))
}

pub fn true_div_pub(a: &BigInt, b: &BigInt) -> Rt<f64> {
    true_div(a, b)
}

fn big_pow(x: &BigInt, y: &BigInt) -> Rt<Value> {
    if y.is_negative() {
        if x.is_zero() {
            return err("0.0 cannot be raised to a negative power");
        }
        let (f, e) = (big_to_f64(x)?, y.to_f64().unwrap_or(f64::NEG_INFINITY));
        return float_pow(f, e);
    }
    if x.is_zero() || x == &BigInt::from(1) {
        return Ok(norm(x.clone()));
    }
    if x == &BigInt::from(-1) {
        return Ok(Value::Int(if y.is_even() { 1 } else { -1 }));
    }
    let exp = match y.to_u32() {
        Some(e) => e,
        None => return too_big(),
    };
    if x.bits().saturating_mul(exp as u64) > MAX_BITS {
        return too_big();
    }
    Ok(norm(num_traits::pow::Pow::pow(x, exp)))
}

/// Integer arithmetic of any size. Callers pass Python-compatible operators.
fn big_int_op(op: &str, x: &BigInt, y: &BigInt, a: &Value, b: &Value) -> Rt<Value> {
    match op {
        "+" => Ok(norm(x + y)),
        "-" => Ok(norm(x - y)),
        "*" => {
            if x.bits() + y.bits() > MAX_BITS {
                return too_big();
            }
            Ok(norm(x * y))
        }
        "/" => Ok(Value::Float(true_div(x, y)?)),
        "%" => {
            if y.is_zero() {
                return err("integer modulo by zero");
            }
            Ok(norm(x.mod_floor(y)))
        }
        "**" => big_pow(x, y),
        "<" | ">" | "<=" | ">=" => Ok(Value::Bool(compare(op, x.cmp(y)))),
        _ => unsupported_operands(op, a, b),
    }
}

/// Operations where at least one side is an integer beyond 64 bits. None: not numeric, let the generic path report it.
fn big_binary(op: &str, a: &Value, b: &Value) -> Rt<Option<Value>> {
    if let (Some(x), Some(y)) = (to_big(a), to_big(b)) {
        return big_int_op(op, &x, &y, a, b).map(Some);
    }
    let (big, float, flipped) = match (a, b) {
        (Value::Big(x), Value::Float(f)) => (x, *f, false),
        (Value::Float(f), Value::Big(x)) => (x, *f, true),
        (Value::Str(_) | Value::List(_) | Value::Tuple(_), Value::Big(_)) | (Value::Big(_), Value::Str(_) | Value::List(_) | Value::Tuple(_)) if op == "*" => {
            return err("cannot fit 'int' into an index-sized integer")
        }
        _ => return Ok(None),
    };
    if matches!(op, "<" | ">" | "<=" | ">=") {
        let o = exact_cmp_float(big, float);
        let o = if flipped { o.map(Ordering::reverse) } else { o };
        return Ok(Some(Value::Bool(match o {
            Some(o) => compare(op, o),
            None => false,
        })));
    }
    let f = big_to_f64(big)?;
    let (p, q) = if flipped { (float, f) } else { (f, float) };
    float_op(op, p, q, a, b).map(Some)
}

fn unsupported_operands<T>(op: &str, a: &Value, b: &Value) -> Rt<T> {
    err(format!("unsupported operand type(s) for {}: '{}' and '{}'", if op == "**" { "** or pow()" } else { op }, a.type_name(), b.type_name()))
}

fn not_ordered<T>(op: &str, a: &Value, b: &Value) -> Rt<T> {
    err(format!("'{}' not supported between instances of '{}' and '{}'", op, a.type_name(), b.type_name()))
}

fn int_pow(base: i64, exp: i64) -> Rt<Value> {
    if exp < 0 {
        if base == 0 {
            return err("0.0 cannot be raised to a negative power");
        }
        return Ok(Value::Float((base as f64).powf(exp as f64)));
    }
    match u32::try_from(exp).ok().and_then(|e| base.checked_pow(e)) {
        Some(v) => Ok(Value::Int(v)),
        None => big_pow(&BigInt::from(base), &BigInt::from(exp)),
    }
}

fn float_mod(a: f64, b: f64) -> Rt<Value> {
    if b == 0.0 {
        return err("float modulo by zero");
    }
    let mut r = a % b;
    if r != 0.0 && (r < 0.0) != (b < 0.0) {
        r += b;
    } else if r == 0.0 {
        r = 0.0f64.copysign(b);
    }
    Ok(Value::Float(r))
}

fn float_pow(a: f64, b: f64) -> Rt<Value> {
    if a == 0.0 && b < 0.0 {
        return err("0.0 cannot be raised to a negative power");
    }
    if a < 0.0 && a.is_finite() && b.is_finite() && b.fract() != 0.0 {
        return err("a negative number cannot be raised to a fraction");
    }
    let r = a.powf(b);
    if r.is_infinite() && a.is_finite() && b.is_finite() {
        return err("(34, 'Numerical result out of range')");
    }
    Ok(Value::Float(r))
}

/// `item in collection` (docs/yep/YEP-0008-in.md).
fn holds(collection: &Value, item: &Value) -> Rt<bool> {
    let hashable = || crate::vm::hashable(item);
    match collection {
        Value::List(l) | Value::Tuple(l) => Ok(l.iter().any(|v| equal(v, item))),
        Value::Set(s) => hashable().map(|_| s.contains(item)),
        Value::Map(m) => hashable().map(|_| m.get(item).is_some()),
        Value::Range(from, to, step) => Ok(match item {
            Value::Int(x) => (if *step > 0 { x >= from && x < to } else { x <= from && x > to }) && (x - from) % step == 0,
            _ => false,
        }),
        Value::Str(s) => match item {
            Value::Str(part) => Ok(s.contains(&**part)),
            other => err(format!("only text can be looked for in a text, not {}", other.type_name())),
        },
        other => err(format!("'in' needs a list, a map, a set or a text, not {}", other.type_name())),
    }
}

pub fn binary(op: &str, a: &Value, b: &Value) -> Rt<Value> {
    match op {
        "==" => return Ok(Value::Bool(equal(a, b))),
        "!=" => return Ok(Value::Bool(!equal(a, b))),
        "case" => {
            return Ok(Value::Bool(match (a, b) {
                (Value::Object(o), Value::Record(r)) => o.record.lineage.contains(&r.id),
                (Value::EnumItem(e), Value::EnumType(d)) => e.enum_id == d.id,
                _ => equal(a, b),
            }))
        }
        "in" => return holds(b, a).map(Value::Bool),
        "not in" => return holds(b, a).map(|found| Value::Bool(!found)),
        _ => {}
    }
    if matches!(a, Value::Big(_)) || matches!(b, Value::Big(_)) {
        if let Some(r) = big_binary(op, a, b)? {
            return Ok(r);
        }
    }
    if let (Some(x), Some(y)) = (number(a), number(b)) {
        return arithmetic(op, x, y, a, b);
    }
    match (op, a, b) {
        ("+", Value::Str(x), Value::Str(y)) => {
            let mut s = String::with_capacity(x.len() + y.len());
            s.push_str(x);
            s.push_str(y);
            Ok(Value::Str(Rc::from(s)))
        }
        ("+", Value::List(x), Value::List(y)) => {
            let mut v = Vec::with_capacity(x.len() + y.len());
            v.extend(x.iter().cloned());
            v.extend(y.iter().cloned());
            Ok(Value::List(Rc::new(v)))
        }
        // docs/yep/YEP-0028-join-maps.md
        ("+", Value::Map(x), Value::Map(y)) => {
            let mut m = (**x).clone();
            for (k, v) in y.iter() {
                m.insert(k.clone(), v.clone());
            }
            Ok(Value::Map(Rc::new(m)))
        }
        ("+", Value::Str(_), _) => err(format!("can only concatenate str (not \"{}\") to str", b.type_name())),
        ("+", Value::List(_), _) => err(format!("can only concatenate list (not \"{}\") to list", b.type_name())),
        ("*", Value::Str(s), n) | ("*", n, Value::Str(s)) if number(n).is_some() && matches!(n, Value::Int(_) | Value::Bool(_)) => {
            let n = match number(n) { Some(Num::I(i)) => i, _ => 0 };
            if n <= 0 || s.is_empty() {
                return Ok(Value::str(""));
            }
            if (s.len() as u128) * (n as u128) > 100_000_000 {
                return Err(Fail::Unsupported("string repetition larger than 100 MB".into()));
            }
            Ok(Value::Str(Rc::from(s.repeat(n as usize))))
        }
        ("*", Value::List(l), n) | ("*", n, Value::List(l)) if matches!(n, Value::Int(_) | Value::Bool(_)) => {
            let n = match number(n) { Some(Num::I(i)) => i, _ => 0 };
            if n <= 0 || l.is_empty() {
                return Ok(Value::List(Rc::new(vec![])));
            }
            if (l.len() as u128) * (n as u128) > 10_000_000 {
                return Err(Fail::Unsupported("list repetition larger than 10 million items".into()));
            }
            let mut v = Vec::with_capacity(l.len() * n as usize);
            for _ in 0..n {
                v.extend(l.iter().cloned());
            }
            Ok(Value::List(Rc::new(v)))
        }
        ("<" | ">" | "<=" | ">=", Value::Str(x), Value::Str(y)) => Ok(Value::Bool(compare(op, x.cmp(y)))),
        ("+", Value::Tuple(x), Value::Tuple(y)) => {
            let mut v = Vec::with_capacity(x.len() + y.len());
            v.extend(x.iter().cloned());
            v.extend(y.iter().cloned());
            Ok(Value::Tuple(Rc::new(v)))
        }
        ("+", Value::Tuple(_), _) => err(format!("can only concatenate tuple (not \"{}\") to tuple", b.type_name())),
        ("*", Value::Tuple(l), n) | ("*", n, Value::Tuple(l)) if matches!(n, Value::Int(_) | Value::Bool(_)) => {
            let n = match number(n) { Some(Num::I(i)) => i, _ => 0 };
            if n <= 0 || l.is_empty() {
                return Ok(Value::Tuple(Rc::new(vec![])));
            }
            if (l.len() as u128) * (n as u128) > 10_000_000 {
                return Err(Fail::Unsupported("tuple repetition larger than 10 million items".into()));
            }
            let mut v = Vec::with_capacity(l.len() * n as usize);
            for _ in 0..n {
                v.extend(l.iter().cloned());
            }
            Ok(Value::Tuple(Rc::new(v)))
        }
        ("-", Value::Set(x), Value::Set(y)) => Ok(Value::Set(Rc::new(crate::collections::SetData::from_items(x.iter().filter(|p| !y.contains(p)).cloned().collect())))),
        ("<" | ">" | "<=" | ">=", Value::Set(x), Value::Set(y)) => {
            let within = |small: &crate::collections::SetData, large: &crate::collections::SetData| small.iter().all(|p| large.contains(p));
            Ok(Value::Bool(match op {
                "<=" => within(x, y),
                ">=" => within(y, x),
                "<" => x.len() < y.len() && within(x, y),
                _ => y.len() < x.len() && within(y, x),
            }))
        }
        ("<" | ">" | "<=" | ">=", Value::List(x), Value::List(y)) | ("<" | ">" | "<=" | ">=", Value::Tuple(x), Value::Tuple(y)) => {
            // the first position where the items differ decides; otherwise the shorter one is smaller
            for (p, q) in x.iter().zip(y.iter()) {
                if !equal(p, q) {
                    return binary(op, p, q);
                }
            }
            Ok(Value::Bool(compare(op, x.len().cmp(&y.len()))))
        }
        ("*", Value::Str(_) | Value::List(_) | Value::Tuple(_), other) | ("*", other, Value::Str(_) | Value::List(_) | Value::Tuple(_)) => {
            err(format!("can't multiply sequence by non-int of type '{}'", other.type_name()))
        }
        ("<" | ">" | "<=" | ">=", _, _) => not_ordered(op, a, b),
        _ => unsupported_operands(op, a, b),
    }
}

fn compare(op: &str, o: std::cmp::Ordering) -> bool {
    use std::cmp::Ordering::*;
    match op {
        "<" => o == Less,
        ">" => o == Greater,
        "<=" => o != Greater,
        _ => o != Less,
    }
}

fn arithmetic(op: &str, x: Num, y: Num, a: &Value, b: &Value) -> Rt<Value> {
    match (x, y) {
        (Num::I(p), Num::I(q)) => {
            let wide = || big_int_op(op, &BigInt::from(p), &BigInt::from(q), a, b);
            match op {
                "+" => p.checked_add(q).map(Value::Int).map_or_else(wide, Ok),
                "-" => p.checked_sub(q).map(Value::Int).map_or_else(wide, Ok),
                "*" => p.checked_mul(q).map(Value::Int).map_or_else(wide, Ok),
                "/" => {
                    if q == 0 {
                        return err("division by zero");
                    }
                    if p.unsigned_abs() < (1 << 53) && q.unsigned_abs() < (1 << 53) {
                        return Ok(Value::Float(p as f64 / q as f64)); // both exact: one correctly rounded division
                    }
                    wide()
                }
                "%" => {
                    if q == 0 {
                        return err("integer modulo by zero");
                    }
                    if q == -1 {
                        return Ok(Value::Int(0));
                    }
                    let r = p % q;
                    Ok(Value::Int(if r != 0 && (r < 0) != (q < 0) { r + q } else { r }))
                }
                "**" => int_pow(p, q),
                "<" | ">" | "<=" | ">=" => Ok(Value::Bool(compare(op, p.cmp(&q)))),
                _ => unsupported_operands(op, a, b),
            }
        }
        (Num::I(i), Num::F(f)) | (Num::F(f), Num::I(i))
            if matches!(op, "<" | ">" | "<=" | ">=") && i.unsigned_abs() > (1 << 53) =>
        {
            let o = exact_cmp_float(&BigInt::from(i), f);
            let o = if matches!(x, Num::F(_)) { o.map(Ordering::reverse) } else { o };
            Ok(Value::Bool(o.map_or(false, |o| compare(op, o))))
        }
        _ => float_op(op, x.f(), y.f(), a, b),
    }
}

fn float_op(op: &str, p: f64, q: f64, a: &Value, b: &Value) -> Rt<Value> {
    match op {
        "+" => Ok(Value::Float(p + q)),
        "-" => Ok(Value::Float(p - q)),
        "*" => Ok(Value::Float(p * q)),
        "/" => {
            if q == 0.0 {
                return err("float division by zero");
            }
            Ok(Value::Float(p / q))
        }
        "%" => float_mod(p, q),
        "**" => float_pow(p, q),
        "<" => Ok(Value::Bool(p < q)),
        ">" => Ok(Value::Bool(p > q)),
        "<=" => Ok(Value::Bool(p <= q)),
        ">=" => Ok(Value::Bool(p >= q)),
        _ => unsupported_operands(op, a, b),
    }
}

pub fn unary(op: &str, v: &Value) -> Rt<Value> {
    match op {
        "!" | "not" => Ok(Value::Bool(!v.truthy())),
        "-" => match number(v) {
            Some(Num::I(i)) => Ok(i.checked_neg().map(Value::Int).unwrap_or_else(|| norm(-BigInt::from(i)))),
            Some(Num::F(f)) => Ok(Value::Float(-f)),
            None => match v {
                Value::Big(b) => Ok(norm(-(**b).clone())),
                _ => err(format!("bad operand type for unary -: '{}'", v.type_name())),
            },
        },
        "+" => match number(v) {
            Some(Num::I(i)) => Ok(Value::Int(i)),
            Some(Num::F(f)) => Ok(Value::Float(f)),
            None => match v {
                Value::Big(_) => Ok(v.clone()),
                _ => err(format!("bad operand type for unary +: '{}'", v.type_name())),
            },
        },
        _ => Err(Fail::Unsupported(format!("unary operator {}", op))),
    }
}

/// `a div b` (docs/yep/YEP-0017-div.md): the quotient rounded down.
pub fn whole_div(a: &Value, b: &Value) -> Rt<Value> {
    let number = |v: &Value| matches!(v, Value::Int(_) | Value::Big(_) | Value::Bool(_) | Value::Float(_));
    if !number(a) || !number(b) {
        return unsupported_operands("div", a, b);
    }
    if let (Some(x), Some(y)) = (to_big(a), to_big(b)) {
        if y.is_zero() {
            return err("division by zero");
        }
        let quotient = &x / &y;
        let exact = &quotient * &y == x;
        let down = if !exact && (x < BigInt::from(0)) != (y < BigInt::from(0)) { quotient - BigInt::from(1) } else { quotient };
        return Ok(norm(down));
    }
    let float = |v: &Value| match (v, to_big(v)) {
        (Value::Float(f), _) => Ok(*f),
        (_, Some(big)) => big_to_f64(&big),
        _ => Ok(0.0),
    };
    let (x, y) = (float(a)?, float(b)?);
    if y == 0.0 {
        return err("float division by zero");
    }
    // as Python does it: the exact remainder first
    let rest = x % y;
    let mut quotient = (x - rest) / y;
    if rest != 0.0 && (rest < 0.0) != (y < 0.0) {
        quotient -= 1.0;
    }
    if quotient == 0.0 {
        return Ok(Value::Float(0.0f64.copysign(x / y)));
    }
    let mut down = quotient.floor();
    if quotient - down > 0.5 {
        down += 1.0;
    }
    Ok(Value::Float(down))
}
