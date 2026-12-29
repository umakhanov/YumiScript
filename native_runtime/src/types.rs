//! Optional type annotations ("contracts"): decoding from bytecode, their text form and the run-time check.
//! Mirrors `yumiscript_core/contracts.py` so error messages and acceptance rules match the reference.
use num_traits::{FromPrimitive, ToPrimitive};
use crate::json::J;
use crate::value::{Shape, err, Env, Rt, Value};
use std::fmt;
use std::rc::Rc;

#[derive(Clone, PartialEq, Debug)]
pub enum Type {
    Int,
    Float,
    Str,
    Bool,
    Null,
    Any,
    List(Box<Type>),
    Tuple(Box<Type>),
    Set(Box<Type>),
    Map(Box<Type>, Box<Type>),
    Union(Vec<Type>),
    /// A class, struct, interface or enum, looked up by name in the scope where the check happens.
    Nominal(String),
}

impl fmt::Display for Type {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Type::Int => write!(f, "int"),
            Type::Float => write!(f, "float"),
            Type::Str => write!(f, "str"),
            Type::Bool => write!(f, "bool"),
            Type::Null => write!(f, "null"),
            Type::Any => write!(f, "any"),
            Type::List(t) => write!(f, "list[{}]", t),
            Type::Tuple(t) => write!(f, "tuple[{}]", t),
            Type::Set(t) => write!(f, "set[{}]", t),
            Type::Map(k, v) => write!(f, "map[{}, {}]", k, v),
            Type::Union(items) => {
                let parts: Vec<String> = items.iter().map(|t| t.to_string()).collect();
                write!(f, "{}", parts.join(" | "))
            }
            Type::Nominal(name) => write!(f, "{}", name),
        }
    }
}

/// The type that `case int`, `case list` ... asks for.
pub fn kind_named(name: &str) -> Option<Type> {
    let any = || Box::new(Type::Any);
    Some(match name {
        "int" => Type::Int,
        "float" => Type::Float,
        "str" => Type::Str,
        "bool" => Type::Bool,
        "list" => Type::List(any()),
        "tuple" => Type::Tuple(any()),
        "set" => Type::Set(any()),
        "map" => Type::Map(any(), any()),
        _ => return None,
    })
}

/// Decode `null` (no annotation) or `[name, [args]]`.
pub fn decode(j: &J) -> Result<Option<Rc<Type>>, String> {
    if matches!(j, J::Null) {
        return Ok(None);
    }
    Ok(Some(Rc::new(decode_type(j, 0)?)))
}

fn decode_type(j: &J, depth: usize) -> Result<Type, String> {
    if depth >= 64 {
        return Err("malformed type".into());
    }
    let pair = j.as_arr().filter(|a| a.len() == 2).ok_or("malformed type")?;
    let name = pair[0].as_str().ok_or("malformed type operands")?;
    let args = pair[1].as_arr().ok_or("malformed type operands")?;
    if name == "nominal" {
        return match args.as_slice() {
            [J::Str(n)] if !n.is_empty() && n.len() <= 8192 => Ok(Type::Nominal(n.clone())),
            _ => Err("malformed nominal type".into()),
        };
    }
    let inner = |at: usize| -> Result<Box<Type>, String> { Ok(Box::new(decode_type(&args[at], depth + 1)?)) };
    let arity = |n: usize| if args.len() == n { Ok(()) } else { Err(format!("unsupported type {}", name)) };
    Ok(match name {
        "union" => {
            if args.len() < 2 {
                return Err("union needs at least two alternatives".into());
            }
            Type::Union(args.iter().map(|a| decode_type(a, depth + 1)).collect::<Result<_, _>>()?)
        }
        "int" => { arity(0)?; Type::Int }
        "float" => { arity(0)?; Type::Float }
        "str" => { arity(0)?; Type::Str }
        "bool" => { arity(0)?; Type::Bool }
        "null" => { arity(0)?; Type::Null }
        "any" => { arity(0)?; Type::Any }
        "list" => { arity(1)?; Type::List(inner(0)?) }
        "tuple" => { arity(1)?; Type::Tuple(inner(0)?) }
        "set" => { arity(1)?; Type::Set(inner(0)?) }
        "map" => { arity(2)?; Type::Map(inner(0)?, inner(1)?) }
        _ => return Err(format!("unsupported type {}", name)),
    })
}

impl Type {
    /// Does `value` satisfy this contract? Names are resolved in `env`; a missing name is an error, but only when a
    /// value that could belong to a declaration is actually compared with it (as in the reference).
    pub fn accepts(&self, value: &Value, env: &Env) -> Rt<bool> {
        Ok(match self {
            Type::Any => true,
            Type::Int => matches!(value, Value::Int(_) | Value::Big(_)),
            Type::Float => matches!(value, Value::Float(_)),
            Type::Str => matches!(value, Value::Str(_)),
            Type::Bool => matches!(value, Value::Bool(_)),
            Type::Null => matches!(value, Value::Null),
            Type::Nominal(name) => match value {
                Value::Object(_) | Value::EnumItem(_) => {
                    let declaration = env.get(name)?;
                    match (value, &declaration) {
                        (Value::Object(o), Value::Record(r)) => o.record.lineage.contains(&r.id),
                        (Value::EnumItem(e), Value::EnumType(d)) => e.enum_id == d.id,
                        _ => false,
                    }
                }
                _ => false,
            },
            Type::Union(items) => {
                for t in items {
                    if t.accepts(value, env)? {
                        return Ok(true);
                    }
                }
                false
            }
            Type::List(t) => match value {
                Value::List(items) => all(t, items, env)?,
                _ => false,
            },
            Type::Tuple(t) => match value {
                Value::Tuple(items) => all(t, items, env)?,
                _ => false,
            },
            Type::Set(t) => match value {
                Value::Set(items) => all(t, items, env)?,
                _ => false,
            },
            Type::Map(k, v) => match value {
                Value::Map(pairs) => {
                    for (key, item) in pairs.iter() {
                        if !(k.accepts(key, env)? && v.accepts(item, env)?) {
                            return Ok(false);
                        }
                    }
                    true
                }
                _ => false,
            },
        })
    }
}

fn all(t: &Type, items: &[Value], env: &Env) -> Rt<bool> {
    for item in items {
        if !t.accepts(item, env)? {
            return Ok(false);
        }
    }
    Ok(true)
}

impl Type {
    fn wants_float(&self) -> bool {
        match self {
            Type::Float => true,
            Type::Union(items) => items.iter().any(|t| matches!(t, Type::Float)),
            _ => false,
        }
    }

    /// Is it list[float], map[str, float], or a list or a map of those (or that or something else)?
    pub fn takes_floats(&self) -> bool {
        match self {
            Type::Union(items) => items.iter().any(Type::takes_floats),
            Type::List(item) | Type::Map(_, item) => item.wants_float() || item.takes_floats(),
            _ => false,
        }
    }
}

/// The float of the same value; none for a whole number that no float holds.
fn as_float(value: &Value) -> Option<f64> {
    match value {
        Value::Int(n) => Some(*n as f64).filter(|near| *near as i128 == *n as i128),
        Value::Big(n) => n.to_f64().filter(|near| near.is_finite() && num_bigint::BigInt::from_f64(*near).as_ref() == Some(&**n)),
        _ => None,
    }
}

/// What a place of this type makes of the value: `None` when it does not take it, `Err` with the number that no float holds.
/// `shape`: of a list or a map that is written there.
fn taken(t: &Type, value: &Value, shape: Option<&Shape>, env: &Env) -> Rt<Result<Option<Value>, Value>> {
    if t.accepts(value, env)? {
        return Ok(Ok(Some(value.clone())));
    }
    if matches!(value, Value::Int(_) | Value::Big(_)) && t.wants_float() {
        return Ok(as_float(value).map(|near| Some(Value::Float(near))).ok_or_else(|| value.clone()));
    }
    let Some(shape) = shape else { return Ok(Ok(None)) };
    let members = match t {
        Type::Union(members) => members.as_slice(),
        one => std::slice::from_ref(one),
    };
    for member in members.iter().filter(|m| m.takes_floats()) {
        let mut fits = true;
        match (member, value) {
            (Type::List(item), Value::List(items)) => {
                let mut made = Vec::with_capacity(items.len());
                for (at, v) in items.iter().enumerate() {
                    match taken(item, v, shape.item(at, items.len()), env)? {
                        Ok(Some(v)) => made.push(v),
                        Ok(None) => fits = false,
                        problem => return Ok(problem),
                    }
                }
                if fits {
                    return Ok(Ok(Some(Value::List(Rc::new(made)))));
                }
            }
            (Type::Map(key, item), Value::Map(pairs)) => {
                for (k, _) in pairs.iter() {
                    fits = fits && key.accepts(k, env)?;
                }
                if !fits {
                    continue;
                }
                let mut made = (**pairs).clone();
                for (at, (k, v)) in pairs.iter().enumerate() {
                    match taken(item, v, shape.item(at, pairs.len()), env)? {
                        Ok(Some(v)) => {
                            made.insert(k.clone(), v);
                        }
                        Ok(None) => fits = false,
                        problem => return Ok(problem),
                    }
                }
                if fits {
                    return Ok(Ok(Some(Value::Map(Rc::new(made)))));
                }
            }
            _ => {}
        }
    }
    Ok(Ok(None))
}

/// The value without the mark of a list or a map that is written at the place that takes it.
pub fn plain(value: Value) -> Value {
    match value {
        Value::Written(w) => w.0.clone(),
        other => other,
    }
}

/// What the place takes: the value, or the float of a whole number (docs/yep/YEP-0027-whole-numbers-for-float.md); the
/// contract error for `name` when `value` does not satisfy `annotation`.
pub fn check(annotation: &Type, value: Value, name: &str, env: &Env) -> Rt<Value> {
    let marked = if let Value::Written(w) = &value { Some(w.clone()) } else { None };
    let value = plain(value);
    match taken(annotation, &value, marked.as_ref().map(|w| &*w.1), env)? {
        Ok(Some(v)) => return Ok(v),
        Ok(None) => {}
        Err(n) => return err(format!("{}: {} does not fit exactly into a float; float(...) rounds it", name, crate::value::display(&n))),
    }
    let actual = if matches!(value, Value::Null) { "null" } else { value.type_name() };
    err(format!("{} expects {}, incompatible value of type {}", name, annotation, actual))
}
