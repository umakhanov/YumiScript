//! `json.parse(text, Class)` and objects in JSON (docs/yep/YEP-0026-classes.md); mirrors `plain`, `_object` and `shaped` of `yumiscript_core/stdlib_data.py`.
use crate::types::Type;
use crate::value::*;
use std::rc::Rc;

/// Why a value could not be made: a text about the JSON (its place first), or a failure of the program itself (a default value that fails).
pub enum Stop<F> {
    Text(String),
    Flow(F),
}

/// Makes an object of a class: a value for every field that the JSON has, `None` where the class has to work it out.
pub type Make<'a, F> = &'a mut dyn FnMut(&Rc<RecordType>, Vec<Option<Value>>) -> Result<Value, F>;

fn text<T, F>(message: String) -> Result<T, Stop<F>> {
    Err(Stop::Text(message))
}

/// Is there an object or a member of an enum in it?  (without one `plain` would only copy the value)
pub fn holds(value: &Value) -> bool {
    match value {
        Value::EnumItem(_) | Value::Object(_) => true,
        Value::List(items) => items.iter().any(holds),
        Value::Map(m) => m.iter().any(|(_, item)| holds(item)),
        _ => false,
    }
}

/// Objects as maps of their public fields, members of enums as their names.
pub fn plain(value: &Value, path: &str, around: &mut Vec<*const Instance>, depth: usize) -> Result<Value, String> {
    if depth > 128 {
        return Err("JSON nesting exceeds 128".into());
    }
    Ok(match value {
        Value::EnumItem(item) => Value::str(&item.name),
        Value::Object(o) => {
            let name = &o.record.name;
            if around.contains(&Rc::as_ptr(o)) {
                return Err(format!("{}: this {} is already around it", path, name));
            }
            let fields = o.fields.borrow();
            let public: Vec<_> = o.record.fields.iter().zip(fields.iter()).filter(|(f, _)| !f.name.starts_with('_')).collect();
            if !fields.is_empty() && public.is_empty() {
                return Err(format!("{}: {} has only private fields, nothing of it can go into JSON", path, name));
            }
            around.push(Rc::as_ptr(o));
            let mut out = crate::collections::MapData::new();
            for (field, item) in public {
                out.insert(Value::str(&field.name), plain(item, &format!("{}.{}", path, field.name), around, depth + 1)?);
            }
            around.pop();
            Value::Map(Rc::new(out))
        }
        Value::List(items) => Value::List(Rc::new(items.iter().enumerate().map(|(i, item)| plain(item, &format!("{}[{}]", path, i), around, depth + 1)).collect::<Result<_, _>>()?)),
        Value::Map(m) => {
            let mut out = crate::collections::MapData::new();
            for (key, item) in m.iter() {
                out.insert(key.clone(), plain(item, &format!("{}.{}", path, display(key)), around, depth + 1)?);
            }
            Value::Map(Rc::new(out))
        }
        other => other.clone(),
    })
}

fn got(value: &Value) -> &'static str {
    match value {
        Value::Null => "null",
        Value::Bool(_) => "bool",
        Value::Int(_) | Value::Big(_) => "int",
        Value::Float(_) => "float",
        Value::Str(_) => "str",
        Value::List(_) => "list",
        _ => "map",
    }
}

/// The name that needs the fewest changed letters, when they are at most a third of it.
fn near<'a>(name: &str, names: impl Iterator<Item = &'a String>) -> String {
    let word: Vec<char> = name.chars().collect();
    let mut best = (word.len() + 1) / 3;
    let mut found: Option<&String> = None;
    for other in names {
        let letters: Vec<char> = other.chars().collect();
        let mut row: Vec<usize> = (0..=letters.len()).collect();
        for (i, a) in word.iter().enumerate() {
            let mut last = std::mem::replace(&mut row[0], i + 1);
            for (j, b) in letters.iter().enumerate() {
                let next = (row[j + 1] + 1).min(row[j] + 1).min(last + (a != b) as usize);
                last = std::mem::replace(&mut row[j + 1], next);
            }
        }
        let far = row[letters.len()];
        if far <= best && (found.is_none() || far < best) {
            best = far;
            found = Some(other);
        }
    }
    found.map_or(String::new(), |name| format!(", did you mean {}?", name))
}

fn object<F>(value: Value, class: &Value, path: &str, extra: bool, make: Make<F>) -> Result<Value, Stop<F>> {
    let record = match class {
        Value::EnumType(e) => {
            if let Value::Str(name) = &value {
                if let Some((_, item)) = e.members.iter().find(|(k, _)| **k == **name) {
                    return Ok(Value::EnumItem(item.clone()));
                }
            }
            let names: Vec<&str> = e.members.iter().map(|(k, _)| k.as_str()).collect();
            return text(format!("{}: expected one of {}", path, names.join(", ")));
        }
        Value::Record(r) => r,
        _ => return text(format!("{}: the type is no class", path)),
    };
    let Value::Map(pairs) = &value else { return text(format!("{}: expected {}, got {}", path, record.name, got(&value))) };
    if matches!(record.kind, Kind::Abstract | Kind::Interface) {
        let what = if record.kind == Kind::Abstract { "abstract" } else { "an interface" };
        return text(format!("{}: {} is {}, JSON does not say which class to make", path, record.name, what));
    }
    if let Some(f) = record.fields.iter().find(|f| f.own.is_none() && f.name.starts_with('_') && f.default.is_none()) {
        return text(format!("{}: {} has the private field {} without a default value, so it cannot be made from JSON", path, f.owner.name, f.name));
    }
    let mut values: Vec<Option<Value>> = vec![None; record.fields.len()];
    for (key, item) in pairs.iter() {
        let key = display(key);
        let Some(at) = record.fields.iter().position(|f| f.name == key && !key.starts_with('_')) else {
            if extra {
                continue;
            }
            let more = near(&key, record.fields.iter().map(|f| &f.name).filter(|n| !n.starts_with('_')));
            return text(format!("{}.{}: {} has no field {}{} (extra = true leaves unknown keys out)", path, key, record.name, key, more));
        };
        let field = &record.fields[at];
        if field.own != Some(false) {
            values[at] = Some(shaped(item.clone(), field.ty.as_deref(), &field.owner.env, &format!("{}.{}", path, key), extra, make)?);
        }
    }
    for (at, field) in record.fields.iter().enumerate().filter(|(_, f)| f.own.is_none()) {
        if values[at].is_none() && field.default.is_none() {
            let nothing = match &field.ty {
                Some(t) => t.accepts(&Value::Null, &field.owner.env).unwrap_or(false),
                None => false,
            };
            if !nothing {
                return text(format!("{}.{}: missing", path, field.name));
            }
            values[at] = Some(Value::Null);
        }
    }
    make(record, values).map_err(Stop::Flow)
}

/// A value of `json.parse` as a value of the type.
fn shaped<F>(value: Value, of: Option<&Type>, env: &Env, path: &str, extra: bool, make: Make<F>) -> Result<Value, Stop<F>> {
    let Some(of) = of else { return Ok(value) };
    if matches!(of, Type::Any) {
        return Ok(value);
    }
    let one = std::slice::from_ref(of);
    let members: &[Type] = if let Type::Union(all) = of { all } else { one };
    if matches!(value, Value::Map(_)) && members.iter().filter(|m| matches!(m, Type::Nominal(_))).count() > 1 {
        return text(format!("{}: the type {} names two classes, JSON does not say which", path, of));
    }
    for m in members {
        if matches!(m, Type::Null | Type::Int | Type::Float | Type::Str | Type::Bool) && m.accepts(&value, env).unwrap_or(false) {
            return Ok(value);
        }
    }
    for m in members {
        match (m, &value) {
            (Type::Any, _) => return Ok(value),
            (Type::Float, Value::Int(i)) => return Ok(Value::Float(*i as f64)),
            (Type::Float, Value::Big(_)) => return crate::ops::binary("*", &value, &Value::Float(1.0)).map_err(|_| Stop::Text(format!("{}: the number is too large for a float", path))),
            (Type::List(t), Value::List(items)) => {
                let mut out = Vec::with_capacity(items.len());
                for (i, item) in items.iter().enumerate() {
                    out.push(shaped(item.clone(), Some(t), env, &format!("{}[{}]", path, i), extra, make)?);
                }
                return Ok(Value::List(Rc::new(out)));
            }
            (Type::Map(k, v), Value::Map(pairs)) => {
                if pairs.iter().next().is_some() && !matches!(**k, Type::Str | Type::Any) {
                    return text(format!("{}: the type is {}, but the keys of JSON are texts", path, m));
                }
                let mut out = crate::collections::MapData::new();
                for (key, item) in pairs.iter() {
                    out.insert(key.clone(), shaped(item.clone(), Some(v), env, &format!("{}.{}", path, display(key)), extra, make)?);
                }
                return Ok(Value::Map(Rc::new(out)));
            }
            (Type::Set(_), _) => return text(format!("{}: a set cannot be made from JSON", path)),
            (Type::Tuple(_), _) => return text(format!("{}: a tuple cannot be made from JSON", path)),
            (Type::Nominal(name), _) => {
                let class = env.get(name).map_err(|_| Stop::Text(format!("{}: unknown name: {}", path, name)))?;
                if members.len() == 1 || matches!(value, Value::Map(_)) || matches!((&value, &class), (Value::Str(_), Value::EnumType(_))) {
                    return object(value, &class, path, extra, make);
                }
            }
            _ => {}
        }
    }
    text(format!("{}: expected {}, got {}", path, of, got(&value)))
}

/// The value of the JSON as an object of `shape`, or as a list of them when it is `[Class]`.
pub fn read<F>(value: Value, shape: &Value, extra: bool, make: Make<F>) -> Result<Value, Stop<F>> {
    let (class, many) = match shape {
        Value::List(l) if l.len() == 1 => (l[0].clone(), true),
        other => (other.clone(), false),
    };
    let Value::Record(record) = &class else { return text("the second argument is a class or a list with one class: User or [User]".into()) };
    if !many {
        return object(value, &class, "$", extra, make);
    }
    let Value::List(items) = &value else { return text(format!("$: expected a list of {}, got {}", record.name, got(&value))) };
    let mut out = Vec::with_capacity(items.len());
    for (i, item) in items.iter().enumerate() {
        out.push(object(item.clone(), &class, &format!("$[{}]", i), extra, make)?);
    }
    Ok(Value::List(Rc::new(out)))
}
