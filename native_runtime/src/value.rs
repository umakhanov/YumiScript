//! Values and their Python-compatible text form, so output matches the reference runtime byte for byte.
use std::cell::RefCell;
use num_bigint::BigInt;
use num_traits::{Signed, Zero};
use std::rc::Rc;
use crate::collections::{MapData, SetData};
use crate::types::Type;

pub type Rt<T> = Result<T, Fail>;

/// Runtime failure. `Error` mirrors a YumiScript error; `Limit` is a budget error; `Unsupported` means the program uses
/// something this runtime does not implement yet (never silently ignored).
pub enum Fail {
    Error(String),
    /// A value raised by `throw`: catchable like an error, printed as `uncaught exception: ...` when nothing catches it.
    Thrown(Value),
    Limit(String),
    Unsupported(String),
}

pub fn err<T>(message: impl Into<String>) -> Rt<T> {
    Err(Fail::Error(message.into()))
}

/// Which of the lists and maps inside of a literal are written there too (yumiscript_core/contracts.py written_shape). The others are values that existed before, and
/// those are never converted.
pub enum Shape {
    None,
    All,
    /// The number of items, and the places with their shapes.
    Some(usize, Vec<(usize, Shape)>),
}

impl Shape {
    /// The shape of item `at` of `count`; nothing for one that is not written there.
    pub fn item(&self, at: usize, count: usize) -> Option<&Shape> {
        match self {
            Shape::None => None,
            Shape::All => Some(self),
            // (a key that is written twice: the places are not those of the text any more)
            Shape::Some(n, places) if *n == count => places.binary_search_by_key(&at, |p| p.0).ok().map(|i| &places[i].1),
            Shape::Some(..) => None,
        }
    }
}

#[derive(Clone)]
pub enum Value {
    Null,
    Bool(bool),
    Int(i64),
    /// An integer outside the 64-bit range (never a value that fits `Int`: see `ops::norm`).
    Big(Rc<BigInt>),
    Float(f64),
    Str(Rc<str>),
    List(Rc<Vec<Value>>),
    /// A list or a map that is written at the place that takes it, `f([1, 2])`. It lives until that place has looked at it: `types::check` and `types::plain` take the mark off.
    Written(Rc<(Value, Rc<Shape>)>),
    /// Immutable ordered sequence `(a, b)`.
    Tuple(Rc<Vec<Value>>),
    /// Immutable set `@{a, b}`: no duplicates (by `equal`), first occurrence kept; order is not observable.
    Set(Rc<SetData>),
    Map(Rc<MapData>),
    Range(i64, i64, i64),
    Closure(Rc<Closure>),
    Builtin(&'static str),
    Iter(Rc<RefCell<IterState>>),
    /// An instance of a class or struct; mutable through the shared reference (identity semantics).
    Object(Rc<Instance>),
    /// A class, abstract class, struct or interface: callable when it is constructible.
    Record(Rc<RecordType>),
    EnumType(Rc<EnumDecl>),
    EnumItem(Rc<EnumItem>),
    /// An imported module: its top-level scope; only names without a leading `_` are visible from outside.
    Module(Rc<Env>),
    /// A growth buffer (list builder, string builder, byte buffer): mutable, with identity semantics.
    Buf(crate::buffers::BufRef),
    /// A method taken from a buffer (`b.push`), callable.
    Bound(Rc<crate::buffers::Bound>),
    /// A method taken from a text, a list or a map (`xs.first`), callable.
    Method(Rc<crate::methods::Method>),
}

/// A compiled program that stays alive for the whole run: functions and classes point back to the one they came from.
pub type Unit = &'static crate::vm::Program;

thread_local! {
    static NEXT_ID: std::cell::Cell<usize> = const { std::cell::Cell::new(1) };
}

/// Unique identity for a declaration (record or enum) within this run.
pub fn next_id() -> usize {
    NEXT_ID.with(|c| {
        let id = c.get();
        c.set(id + 1);
        id
    })
}

/// Where a record was declared: its scope and identity. Private members belong to the declaring record.
pub struct Owner {
    pub id: usize,
    pub name: String,
    pub env: Rc<Env>,
    /// The program whose chunks hold this record's methods and field defaults.
    pub unit: Unit,
}

pub struct Field {
    pub name: String,
    pub ty: Option<Rc<Type>>,
    pub owner: Rc<Owner>,
    /// Chunk that computes the default value, evaluated in a scope that sees the earlier fields.
    pub default: Option<usize>,
    /// `None`: a caller gives it; `Some(changes)`: written with `let` or `var` in the body of the class, worked out for every object.
    pub own: Option<bool>,
}

impl RecordType {
    /// A private field of a parent that has a default value is no argument of the heir.
    pub fn closed(&self, field: &Field) -> bool {
        field.name.starts_with('_') && field.default.is_some() && field.owner.id != self.id
    }
}

#[derive(Clone)]
pub struct Method {
    pub owner: Rc<Owner>,
    pub params: Vec<(String, Option<Rc<Type>>)>,
    pub optional: Vec<String>,
    pub result: Option<Rc<Type>>,
    pub body: Option<usize>,
}

#[derive(Clone, Copy, PartialEq)]
pub enum Kind {
    Class,
    Abstract,
    Struct,
    Interface,
}

impl Kind {
    pub fn name(self) -> &'static str {
        match self {
            Kind::Class => "class",
            Kind::Abstract => "abstract",
            Kind::Struct => "struct",
            Kind::Interface => "interface",
        }
    }
}

pub struct RecordType {
    pub id: usize,
    pub base: Option<Rc<RecordType>>,
    /// How many of the fields a caller gives: they come first.
    pub given: usize,
    pub kind: Kind,
    pub name: String,
    pub fields: Vec<Field>,
    pub methods: Vec<(String, Method)>,
    /// Identities of the record itself, its interfaces and everything its base class belongs to.
    pub lineage: Vec<usize>,
}

pub struct Instance {
    pub record: Rc<RecordType>,
    /// Values in the order of `record.fields`.
    pub fields: RefCell<Vec<Value>>,
}

impl Instance {
    pub fn is_struct(&self) -> bool {
        matches!(self.record.kind, Kind::Struct)
    }
}

pub struct EnumDecl {
    pub id: usize,
    pub name: String,
    pub members: Vec<(String, Rc<EnumItem>)>,
}

pub struct EnumItem {
    pub enum_id: usize,
    pub enum_name: String,
    pub name: String,
}

pub struct Closure {
    pub chunk: usize,
    pub scope: Rc<Env>,
    pub unit: Unit,
}

pub enum IterState {
    Range { next: i64, stop: i64, step: i64 },
    Items { items: Rc<Vec<Value>>, at: usize },
    Chars { chars: Vec<char>, at: usize },
    /// `for x in OBJECT` (YEP-0004); `asked`: its next() is running or has just returned.
    Object { value: Value, asked: bool, rounds: i64 },
    /// `for where, what in ...` (YEP-0006) over anything but an object; `values`: those of a map, whose keys `items` walks.
    Pairs { items: Box<IterState>, rounds: i64, values: Option<Vec<Value>> },
}

pub struct Binding {
    pub value: Value,
    pub mutable: bool,
    pub annotation: Option<Rc<Type>>,
}

pub struct Env {
    pub parent: Option<Rc<Env>>,
    pub values: RefCell<crate::collections::NameMap<Binding>>,
    /// The record whose method (or default value) runs in this scope: grants access to its private members.
    pub owner: std::cell::Cell<Option<usize>>,
}

impl Env {
    pub fn new(parent: Option<Rc<Env>>) -> Rc<Env> {
        let owner = std::cell::Cell::new(parent.as_ref().and_then(|p| p.owner.get()));
        Rc::new(Env { parent, values: RefCell::new(Default::default()), owner })
    }
    pub fn with_owner(parent: Option<Rc<Env>>, owner: usize) -> Rc<Env> {
        let env = Env::new(parent);
        env.owner.set(Some(owner));
        env
    }
    pub fn define(&self, name: &str, value: Value, mutable: bool) -> Rt<()> {
        self.define_typed(name, value, mutable, None)
    }
    /// Declare a name; a contract, when present, is checked now and again on every assignment.
    pub fn define_typed(&self, name: &str, value: Value, mutable: bool, annotation: Option<Rc<Type>>) -> Rt<()> {
        if self.values.borrow().contains_key(name) {
            return err(format!("{} already declared in this scope", name));
        }
        let value = match &annotation {
            Some(t) => crate::types::check(t, value, name, self)?,
            None => crate::types::plain(value),
        };
        self.values.borrow_mut().insert(name.to_string(), Binding { value, mutable, annotation });
        Ok(())
    }
    /// Run `f` on the binding of `name` where it lives.
    pub fn with_binding<R>(&self, name: &str, f: impl FnOnce(&mut Binding) -> R) -> Rt<R> {
        let mut scope = self;
        loop {
            if let Some(b) = scope.values.borrow_mut().get_mut(name) {
                return Ok(f(b));
            }
            match &scope.parent {
                Some(p) => scope = p,
                None => return err(format!("unknown name: {}", name)),
            }
        }
    }
    /// ALIAS.NAME as a type: the import, also where a variable of the same name hides it.
    fn of_module(&self, alias: &str, name: &str) -> Rt<Value> {
        let mut scope = self;
        loop {
            if let Some(Binding { value: Value::Module(m), .. }) = scope.values.borrow().get(alias) {
                return match m.values.borrow().get(name) {
                    Some(b) if !name.starts_with('_') => Ok(b.value.clone()),
                    _ => err(format!("unknown public module member: {}", name)),
                };
            }
            match &scope.parent {
                Some(p) => scope = p,
                None => return err(format!("unknown name: {}", alias)),
            }
        }
    }
    /// The value of a name that the program declared: the outermost scope has the built-in ones.
    pub fn get_own(&self, name: &str) -> Option<Value> {
        let mut scope = self;
        while let Some(parent) = &scope.parent {
            if let Some(b) = scope.values.borrow().get(name) {
                return Some(b.value.clone());
            }
            scope = parent;
        }
        None
    }
    pub fn get(&self, name: &str) -> Rt<Value> {
        if let Some((alias, member)) = name.split_once('.') {
            return self.of_module(alias, member);
        }
        let mut scope = self;
        loop {
            if let Some(b) = scope.values.borrow().get(name) {
                return Ok(b.value.clone());
            }
            match &scope.parent {
                Some(p) => scope = p,
                None => return err(format!("unknown name: {}", name)),
            }
        }
    }
    pub fn is_mutable(&self, name: &str) -> Rt<bool> {
        let mut scope = self;
        loop {
            if let Some(b) = scope.values.borrow().get(name) {
                return Ok(b.mutable);
            }
            match &scope.parent {
                Some(p) => scope = p,
                None => return err(format!("unknown name: {}", name)),
            }
        }
    }
    pub fn set(&self, name: &str, value: Value) -> Rt<()> {
        let mut scope = self;
        loop {
            let mut values = scope.values.borrow_mut();
            if let Some(b) = values.get_mut(name) {
                if !b.mutable {
                    return err(format!("{} is immutable; declare with var to reassign", name));
                }
                // fast path: one lookup, no contract to check
                let Some(t) = b.annotation.clone() else {
                    b.value = crate::types::plain(value);
                    return Ok(());
                };
                drop(values);
                let value = crate::types::check(&t, value, name, self)?;
                if let Some(b) = scope.values.borrow_mut().get_mut(name) {
                    b.value = value;
                }
                return Ok(());
            }
            drop(values);
            match &scope.parent {
                Some(p) => scope = p,
                None => return err(format!("unknown name: {}", name)),
            }
        }
    }
}

impl Value {
    pub fn str(s: &str) -> Value {
        Value::Str(Rc::from(s))
    }
    pub fn type_name(&self) -> &'static str {
        match self {
            Value::Null => "NoneType",
            Value::Bool(_) => "bool",
            Value::Int(_) | Value::Big(_) => "int",
            Value::Float(_) => "float",
            Value::Str(_) => "str",
            Value::List(_) => "list",
            Value::Written(w) => w.0.type_name(),
            Value::Tuple(_) => "tuple",
            Value::Set(_) => "frozenset",
            Value::Map(_) => "dict",
            Value::Range(..) => "range",
            Value::Closure(_) => "Function",
            Value::Builtin(_) => "Function",
            Value::Iter(_) => "iterator",
            Value::Object(_) => "Instance",
            Value::Module(_) => "Module",
            Value::Record(_) => "Function",
            Value::EnumType(_) => "EnumType",
            Value::EnumItem(_) => "EnumItem",
            Value::Buf(b) => b.borrow().label(),
            Value::Bound(_) | Value::Method(_) => "Function",
        }
    }
    pub fn truthy(&self) -> bool {
        match self {
            Value::Null => false,
            Value::Bool(b) => *b,
            Value::Int(i) => *i != 0,
            Value::Big(b) => !b.is_zero(),
            Value::Float(f) => *f != 0.0,
            Value::Str(s) => !s.is_empty(),
            Value::List(l) | Value::Tuple(l) => !l.is_empty(),
            Value::Set(l) => !l.is_empty(),
            Value::Map(m) => !m.is_empty(),
            _ => true,
        }
    }
}

/// Python `==`: bool, int and float compare as numbers; containers compare element-wise; maps ignore order.
pub fn equal(a: &Value, b: &Value) -> bool {
    use Value::*;
    match (a, b) {
        (Null, Null) => true,
        (Str(x), Str(y)) => x == y,
        (List(x), List(y)) => x.len() == y.len() && x.iter().zip(y.iter()).all(|(p, q)| equal(p, q)),
        (Tuple(x), Tuple(y)) => x.len() == y.len() && x.iter().zip(y.iter()).all(|(p, q)| equal(p, q)),
        (Set(x), Set(y)) => x.len() == y.len() && x.iter().all(|p| y.contains(p)),
        (Map(x), Map(y)) => {
            x.len() == y.len() && x.iter().all(|(k, v)| y.get(k).is_some_and(|v2| equal(v, v2)))
        }
        (Range(a, b, c), Range(d, e, f)) => range_len(*a, *b, *c) == range_len(*d, *e, *f)
            && (range_len(*a, *b, *c) == 0 || (a == d && (range_len(*a, *b, *c) == 1 || c == f))),
        (Big(x), Big(y)) => x == y,
        (Closure(x), Closure(y)) => Rc::ptr_eq(x, y),
        // a struct is a value: two are equal when their fields are
        (Object(x), Object(y)) => Rc::ptr_eq(x, y) || x.is_struct() && Rc::ptr_eq(&x.record, &y.record) && x.fields.borrow().iter().zip(y.fields.borrow().iter()).all(|(p, q)| equal(p, q)),
        (Module(x), Module(y)) => Rc::ptr_eq(x, y),
        (Buf(x), Buf(y)) => Rc::ptr_eq(x, y),
        (Method(x), Method(y)) => Rc::ptr_eq(x, y),
        (Bound(x), Bound(y)) => Rc::ptr_eq(&x.buffer, &y.buffer) && x.method == y.method,
        (Record(x), Record(y)) => Rc::ptr_eq(x, y),
        (EnumType(x), EnumType(y)) => Rc::ptr_eq(x, y),
        (EnumItem(x), EnumItem(y)) => Rc::ptr_eq(x, y),
        (Builtin(x), Builtin(y)) => x == y,
        (Big(x), Float(f)) | (Float(f), Big(x)) => exact_cmp_float(x, *f) == Some(std::cmp::Ordering::Equal),
        _ => match (number(a), number(b)) {
            (Some(Num::I(x)), Some(Num::I(y))) => x == y,
            (Some(Num::I(i)), Some(Num::F(f))) | (Some(Num::F(f)), Some(Num::I(i))) => exact_cmp_float(&BigInt::from(i), f) == Some(std::cmp::Ordering::Equal),
            (Some(x), Some(y)) => x.f() == y.f(),
            _ => false,
        },
    }
}

/// Exact comparison of an integer with a float, as Python does it (no rounding of the integer). None for NaN.
pub fn exact_cmp_float(b: &BigInt, f: f64) -> Option<std::cmp::Ordering> {
    use std::cmp::Ordering::*;
    if f.is_nan() {
        return None;
    }
    if f.is_infinite() {
        return Some(if f > 0.0 { Less } else { Greater });
    }
    let whole = f.trunc();
    let whole_big = num_traits::FromPrimitive::from_f64(whole).unwrap_or_else(BigInt::zero);
    Some(match b.cmp(&whole_big) {
        Equal => {
            let frac = f - whole;
            if frac > 0.0 {
                Less
            } else if frac < 0.0 {
                Greater
            } else {
                Equal
            }
        }
        other => other,
    })
}

pub fn big_is_huge(b: &BigInt) -> bool {
    b.bits() > 14_000 && b.abs().to_string().len() > 4300
}

#[derive(Clone, Copy)]
pub enum Num {
    I(i64),
    F(f64),
}

impl Num {
    pub fn f(self) -> f64 {
        match self {
            Num::I(i) => i as f64,
            Num::F(f) => f,
        }
    }
}

pub fn number(v: &Value) -> Option<Num> {
    match v {
        Value::Bool(b) => Some(Num::I(*b as i64)),
        Value::Int(i) => Some(Num::I(*i)),
        Value::Float(f) => Some(Num::F(*f)),
        _ => None,
    }
}

/// Python `repr(float)`: shortest round-trip digits; scientific form outside 1e-4 <= |x| < 1e16.
/// Both Rust and Python print the shortest digits that read back as the same float. When the float lies exactly halfway
/// between two such digit strings (900719925474099.25), Python takes the one with an even last digit, Rust the upper one.
fn even_tie(x: f64, digits: String) -> String {
    let n = digits.len();
    let last = digits.as_bytes()[n - 1];
    if (last - b'0') % 2 == 0 {
        return digits;
    }
    let exact = format!("{:.*e}", n + 40, x); // exact decimal expansion
    let (mantissa, _) = exact.split_once('e').unwrap();
    let all: String = mantissa.chars().filter(|c| *c != '.').collect();
    let tail = &all[n..];
    if !(tail.starts_with('5') && tail[1..].bytes().all(|b| b == b'0')) {
        return digits;
    }
    let mut lower = digits.clone().into_bytes();
    lower[n - 1] -= 1;
    let lower = String::from_utf8(lower).unwrap();
    let text = format!("{}.{}e{}", &lower[..1], &lower[1..], exact.split_once('e').unwrap().1);
    match text.parse::<f64>() {
        Ok(f) if f == x => lower,
        _ => digits,
    }
}

pub fn float_repr(x: f64) -> String {
    if x.is_nan() {
        return "nan".into();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf".into() } else { "-inf".into() };
    }
    if x == 0.0 {
        return if x.is_sign_negative() { "-0.0".into() } else { "0.0".into() };
    }
    let sci = format!("{:e}", x.abs()); // like 1.2345e-7
    let (mantissa, exp) = sci.split_once('e').unwrap();
    let exp: i32 = exp.parse().unwrap();
    let mut digits: String = mantissa.chars().filter(|c| *c != '.').collect();
    digits = even_tie(x.abs(), digits);
    let sign = if x < 0.0 { "-" } else { "" };
    if (-4..16).contains(&exp) {
        let n = digits.len() as i32;
        let point = exp + 1; // digits before the decimal point
        let body = if point <= 0 {
            format!("0.{}{}", "0".repeat((-point) as usize), digits)
        } else if point >= n {
            format!("{}{}.0", digits, "0".repeat((point - n) as usize))
        } else {
            format!("{}.{}", &digits[..point as usize], &digits[point as usize..])
        };
        format!("{}{}", sign, body)
    } else {
        let m = if digits.len() > 1 { format!("{}.{}", &digits[..1], &digits[1..]) } else { digits.clone() };
        format!("{}{}e{}{:02}", sign, m, if exp < 0 { "-" } else { "+" }, exp.abs())
    }
}

/// YumiScript `display`: strings raw, null/true/false, lists and maps with displayed elements.
pub fn display(v: &Value) -> String {
    match v {
        Value::Null => "null".into(),
        Value::Bool(true) => "true".into(),
        Value::Bool(false) => "false".into(),
        Value::Int(i) => i.to_string(),
        Value::Big(b) => b.to_string(),
        Value::Float(f) => float_repr(*f),
        Value::Str(s) => s.to_string(),
        Value::Written(w) => display(&w.0),
        Value::List(l) => format!("[{}]", l.iter().map(display).collect::<Vec<_>>().join(", ")),
        Value::Tuple(l) => format!("({}{})", l.iter().map(display).collect::<Vec<_>>().join(", "), if l.len() == 1 { "," } else { "" }),
        Value::Set(l) => {
            let mut parts: Vec<String> = l.iter().map(display).collect();
            parts.sort();
            format!("@{{{}}}", parts.join(", "))
        }
        Value::Map(m) => format!(
            "{{{}}}",
            m.iter().map(|(k, v)| format!("{}: {}", display(k), display(v))).collect::<Vec<_>>().join(", ")
        ),
        Value::Range(a, b, c) => if *c == 1 { format!("range({}, {})", a, b) } else { format!("range({}, {}, {})", a, b, c) },
        Value::Closure(_) => "<function>".into(),
        Value::Builtin(_) => "<function>".into(),
        Value::Iter(_) => "<iterator>".into(),
        Value::Object(o) if o.is_struct() => {
            // what a caller gives, as it is written; `...` stands for private fields
            let given = || o.record.fields[..o.record.given].iter();
            let mut shown: Vec<String> = given().zip(o.fields.borrow().iter()).filter(|(f, _)| !f.name.starts_with('_')).map(|(_, v)| display(v)).collect();
            if given().any(|f| f.name.starts_with('_')) {
                shown.push("...".into());
            }
            format!("{}({})", o.record.name, shown.join(", "))
        }
        Value::Object(o) => format!("<{}>", o.record.name),
        Value::Module(_) => "<module>".into(),
        Value::EnumItem(e) => format!("{}.{}", e.enum_name, e.name),
        Value::Record(_) => "<function>".into(),
        // the reference prints a memory address here, which no other runtime can reproduce
        Value::EnumType(e) => format!("<enum {}>", e.name),
        Value::Buf(b) => crate::buffers::show(&b.borrow()),
        Value::Method(_) => "<function>".to_string(),
        Value::Bound(_) => "<function>".into(),
    }
}

pub fn range_len(start: i64, stop: i64, step: i64) -> i64 {
    if step > 0 && start < stop {
        ((stop as i128 - start as i128 - 1) / step as i128 + 1) as i64
    } else if step < 0 && start > stop {
        ((start as i128 - stop as i128 - 1) / (-(step as i128)) + 1) as i64
    } else {
        0
    }
}

/// Python `repr(str)` for error messages.
pub fn str_repr(s: &str) -> String {
    let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
    let mut out = String::new();
    out.push(quote);
    for c in s.chars() {
        match c {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if (c as u32) < 0x20 || c as u32 == 0x7f => out.push_str(&format!("\\x{:02x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push(quote);
    out
}

/// Python refuses to turn an integer of more than 4300 digits into text (the reference does too, with a message that
/// differs between Python versions), so yumiscript-rt stops instead of printing it.
pub fn check_text(v: &Value) -> Rt<()> {
    match v {
        Value::Big(b) if big_is_huge(b) => Err(Fail::Unsupported("integer with more than 4300 digits to text (limit of the reference runtime)".into())),
        Value::List(l) | Value::Tuple(l) => l.iter().try_for_each(check_text),
        Value::Set(l) => l.iter().try_for_each(check_text),
        Value::Map(m) => m.iter().try_for_each(|(k, x)| check_text(k).and_then(|_| check_text(x))),
        _ => Ok(()),
    }
}

/// Python `repr` of a value, as it appears in error messages (KeyError shows the key this way).
pub fn py_repr(v: &Value) -> Rt<String> {
    Ok(match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Str(s) => str_repr(s),
        Value::List(l) => format!("[{}]", l.iter().map(py_repr).collect::<Rt<Vec<_>>>()?.join(", ")),
        Value::Tuple(l) => {
            let parts = l.iter().map(py_repr).collect::<Rt<Vec<_>>>()?;
            format!("({}{})", parts.join(", "), if l.len() == 1 { "," } else { "" })
        }
        Value::Set(_) => return Err(Fail::Unsupported("text form of a set depends on its internal order".into())),
        Value::Map(m) => {
            let parts = m.iter().map(|(k, x)| Ok(format!("{}: {}", py_repr(k)?, py_repr(x)?))).collect::<Rt<Vec<_>>>()?;
            format!("{{{}}}", parts.join(", "))
        }
        other => display(other),
    })
}
