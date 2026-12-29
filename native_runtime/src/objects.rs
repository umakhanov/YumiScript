//! Classes, structs, interfaces, enums and objects: declaration, member access and assignment.
//! Mirrors `RecordType`, `Instance` and `EnumType` in `yumiscript_core/runtime.py`; the order of checks is kept so the same
//! program fails with the same message.
use crate::types::{check, Type};
use crate::value::*;
use std::rc::Rc;

pub struct MethodSpec {
    pub key: String,
    pub params: Vec<(String, Option<Rc<Type>>)>,
    pub optional: Vec<String>,
    pub result: Option<Rc<Type>>,
    pub body: Option<usize>,
}

/// The `RECORD` operand.
pub struct RecordSpec {
    pub kind: Kind,
    pub name: String,
    pub fields: Vec<(String, Option<Rc<Type>>, Option<usize>)>,
    pub parent: Option<String>,
    pub interfaces: Vec<String>,
    pub methods: Vec<MethodSpec>,
    pub own: Vec<(String, bool, Option<Rc<Type>>, usize)>,
}

impl Clone for Field {
    fn clone(&self) -> Field {
        Field { name: self.name.clone(), ty: self.ty.clone(), owner: self.owner.clone(), default: self.default, own: self.own }
    }
}

/// Do two contracts mean the same?  The same class can be Order in one file and shop.Order in another.
fn same_contract(a: &Type, there: &Rc<Env>, b: &Type, here: &Rc<Env>) -> bool {
    match (a, b) {
        (Type::Nominal(x), Type::Nominal(y)) => {
            if x == y && Rc::ptr_eq(there, here) {
                return true;
            }
            match (there.get(x), here.get(y)) {
                (Ok(Value::Record(x)), Ok(Value::Record(y))) => x.id == y.id,
                (Ok(Value::EnumType(x)), Ok(Value::EnumType(y))) => x.id == y.id,
                _ => false,
            }
        }
        (Type::Union(x), Type::Union(y)) => x.len() == y.len() && x.iter().zip(y).all(|(x, y)| same_contract(x, there, y, here)),
        (Type::List(x), Type::List(y)) | (Type::Tuple(x), Type::Tuple(y)) | (Type::Set(x), Type::Set(y)) => same_contract(x, there, y, here),
        (Type::Map(k, v), Type::Map(l, w)) => same_contract(k, there, l, here) && same_contract(v, there, w, here),
        _ => a == b,
    }
}

fn compatible(parent: &Method, child: &Method) -> Rt<()> {
    let same = |a: &Option<Rc<Type>>, b: &Option<Rc<Type>>| match (a, b) {
        (None, None) => true,
        (Some(a), Some(b)) => same_contract(a, &parent.owner.env, b, &child.owner.env),
        _ => false,
    };
    let params = parent.params.len() == child.params.len() && parent.params.iter().zip(&child.params).all(|(a, b)| a.0 == b.0 && same(&a.1, &b.1));
    if !params || !same(&parent.result, &child.result) || !parent.optional.iter().all(|k| child.optional.contains(k)) {
        return err("incompatible method signature");
    }
    Ok(())
}

fn declaration(env: &Env, name: &str) -> Rt<Value> {
    env.get(name)
}

thread_local! {
    /// The classes of the program by their number: a scope knows only the number of the class whose method runs in it.
    static RECORDS: std::cell::RefCell<std::collections::HashMap<usize, Rc<RecordType>>> = Default::default();
}

/// `super.NAME`: the method that the class of the running method would have without its own.
pub fn above(env: &Env, name: &str) -> Rt<Value> {
    let base = env.owner.get().and_then(|id| RECORDS.with(|all| all.borrow().get(&id).and_then(|r| r.base.clone())));
    let Some(base) = base else { return err("super stands outside of a method") };
    if base.fields.iter().any(|f| f.name == name) {
        return err(format!("super is for methods; the field is self.{}", name));
    }
    let Some((_, method)) = base.methods.iter().find(|(k, _)| k == name) else {
        return err(format!("unknown member: {}", name));
    };
    let Some(chunk) = method.body else {
        return err(format!("{} is abstract in {}: there is nothing to call", name, method.owner.name));
    };
    authorize(name, method.owner.id, env.owner.get())?;
    let scope = Env::with_owner(Some(method.owner.env.clone()), method.owner.id);
    scope.define("self", env.get("self")?, false)?;
    Ok(Value::Closure(Rc::new(Closure { chunk, scope, unit: method.owner.unit })))
}

/// Declare a record in `env` (the `RECORD` instruction).
pub fn declare_record(spec: &RecordSpec, env: &Rc<Env>, unit: Unit) -> Rt<Value> {
    let base = match &spec.parent {
        Some(name) => Some(declaration(env, name)?),
        None => None,
    };
    let mut interfaces = Vec::new();
    for name in &spec.interfaces {
        interfaces.push(declaration(env, name)?);
    }
    // a repeated field name keeps its first position and its last type, like a dict built from pairs
    let mut own: Vec<(String, Option<Rc<Type>>, Option<usize>)> = Vec::new();
    for (key, ty, default) in &spec.fields {
        match own.iter_mut().find(|f| &f.0 == key) {
            Some(f) => {
                f.1 = ty.clone();
                if default.is_some() {
                    f.2 = *default;
                }
            }
            None => own.push((key.clone(), ty.clone(), *default)),
        }
    }
    let base = match base {
        None => None,
        Some(Value::Record(r)) if matches!(r.kind, Kind::Class | Kind::Abstract) => Some(r),
        Some(_) => return err("extends requires a class"),
    };
    let mut contracts = Vec::new();
    for item in &interfaces {
        match item {
            Value::Record(r) if r.kind == Kind::Interface => contracts.push(r.clone()),
            _ => return err("implements requires an interface"),
        }
    }
    let id = next_id();
    let owner = Rc::new(Owner { id, name: spec.name.clone(), env: env.clone(), unit });
    let mut lineage = vec![id];
    lineage.extend(contracts.iter().map(|c| c.id));
    let mut fields: Vec<Field> = Vec::new();
    let mut methods: Vec<(String, Method)> = Vec::new();
    if let Some(b) = &base {
        lineage.extend(b.lineage.iter().copied());
        fields = b.fields.clone();
        methods = b.methods.clone();
    }
    if own.iter().any(|(k, _, _)| k == "self" || fields.iter().any(|f| &f.name == k) || methods.iter().any(|(m, _)| m == k)) {
        return err("duplicate or reserved field");
    }
    // what a caller gives comes first (that of the parent in front), then the own fields (docs/yep/YEP-0026-classes.md)
    let held: Vec<Field> = fields.iter().filter(|f| f.own.is_some()).cloned().collect();
    fields.retain(|f| f.own.is_none());
    for (key, ty, default) in own {
        fields.push(Field { name: key, ty, owner: owner.clone(), default, own: None });
    }
    let given = fields.len();
    fields.extend(held);
    for (key, changes, ty, chunk) in &spec.own {
        if fields.iter().any(|f| &f.name == key) || methods.iter().any(|(m, _)| m == key) {
            return err(format!("duplicate member: {}", key));
        }
        fields.push(Field { name: key.clone(), ty: ty.clone(), owner: owner.clone(), default: Some(*chunk), own: Some(*changes) });
    }
    let mut requirements: Vec<(String, Method)> = Vec::new();
    for interface in &contracts {
        for (key, method) in &interface.methods {
            match requirements.iter_mut().find(|(k, _)| k == key) {
                Some(slot) => {
                    compatible(&slot.1, method)?;
                    slot.1 = method.clone();
                }
                None => requirements.push((key.clone(), method.clone())),
            }
        }
    }
    let mut seen: Vec<&str> = Vec::new();
    for m in &spec.methods {
        if fields.iter().any(|f| f.name == m.key) || seen.contains(&m.key.as_str()) {
            return err(format!("duplicate member: {}", m.key));
        }
        seen.push(&m.key);
        let method = Method { owner: owner.clone(), params: m.params.clone(), optional: m.optional.clone(), result: m.result.clone(), body: m.body };
        match methods.iter_mut().find(|(k, _)| k == &m.key) {
            Some(slot) => {
                compatible(&slot.1, &method)?;
                slot.1 = method;
            }
            None => methods.push((m.key.clone(), method)),
        }
    }
    for (key, method) in requirements {
        match methods.iter_mut().find(|(k, _)| k == &key) {
            Some(slot) => compatible(&method, &slot.1)?,
            None => methods.push((key, method)),
        }
    }
    if matches!(spec.kind, Kind::Struct | Kind::Class) && methods.iter().any(|(_, m)| m.body.is_none()) {
        return err(format!("{} has unimplemented methods", spec.name));
    }
    let record = Rc::new(RecordType { id, base, given, kind: spec.kind, name: spec.name.clone(), fields, methods, lineage });
    RECORDS.with(|all| all.borrow_mut().insert(id, record.clone()));
    Ok(Value::Record(record))
}

/// Declare an enum in `env` (the `ENUM` instruction).
pub fn declare_enum(name: &str, members: &[String]) -> Value {
    let id = next_id();
    let mut items: Vec<(String, Rc<EnumItem>)> = Vec::new();
    for m in members {
        let item = Rc::new(EnumItem { enum_id: id, enum_name: name.to_string(), name: m.clone() });
        match items.iter_mut().find(|(k, _)| k == m) {
            Some(slot) => slot.1 = item,
            None => items.push((m.clone(), item)),
        }
    }
    Value::EnumType(Rc::new(EnumDecl { id, name: name.to_string(), members: items }))
}

fn authorize(name: &str, owner: usize, caller: Option<usize>) -> Rt<()> {
    if name.starts_with('_') && caller != Some(owner) {
        return err(format!("private member: {}", name));
    }
    Ok(())
}

/// `value.name`: a field, a bound method or an enum member.
pub fn member(value: &Value, name: &str, caller: Option<usize>) -> Rt<Value> {
    match value {
        Value::Object(o) => {
            let record = &o.record;
            if let Some(i) = record.fields.iter().position(|f| f.name == name) {
                authorize(name, record.fields[i].owner.id, caller)?;
                return Ok(o.fields.borrow()[i].clone());
            }
            let Some((_, method)) = record.methods.iter().find(|(k, _)| k == name) else {
                return err(format!("unknown member: {}", name));
            };
            authorize(name, method.owner.id, caller)?;
            let scope = Env::with_owner(Some(method.owner.env.clone()), method.owner.id);
            scope.define("self", value.clone(), false)?;
            match method.body {
                Some(chunk) => Ok(Value::Closure(Rc::new(Closure { chunk, scope, unit: method.owner.unit }))),
                None => err(format!("{} has unimplemented methods", record.name)),
            }
        }
        Value::Buf(b) => crate::buffers::member(b, name),
        Value::EnumType(e) => match e.members.iter().find(|(k, _)| k == name) {
            Some((_, item)) => Ok(Value::EnumItem(item.clone())),
            None => err(format!("unknown enum member: {}", name)),
        },
        Value::EnumItem(e) if name == "name" => Ok(Value::str(&e.name)),
        Value::Module(scope) => {
            if name.starts_with('_') || !scope.values.borrow().contains_key(name) {
                return err(format!("unknown public module member: {}", name));
            }
            scope.get(name)
        }
        _ => crate::methods::method_of(value, name),
    }
}

/// `receiver.name = value`.
pub fn set_member(receiver: &Value, name: &str, value: Value, caller: Option<usize>) -> Rt<()> {
    let Value::Object(o) = receiver else {
        return err("field assignment requires an object");
    };
    let record = &o.record;
    let position = record.fields.iter().position(|f| f.name == name);
    let Some(i) = position.filter(|_| record.kind != Kind::Struct) else {
        return err(format!("field cannot be assigned: {}", name));
    };
    let field = &record.fields[i];
    authorize(name, field.owner.id, caller)?;
    if field.own == Some(false) {
        return err(format!("field cannot be assigned: {}", name));
    }
    let value = match &field.ty {
        Some(t) => check(t, value, name, &field.owner.env)?,
        None => crate::types::plain(value),
    };
    o.fields.borrow_mut()[i] = value;
    Ok(())
}
