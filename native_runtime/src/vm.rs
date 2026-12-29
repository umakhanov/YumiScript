//! Bytecode loader and interpreter (same instruction semantics as `yumiscript_core/bytecode.py` for the supported subset).
use crate::builtins;
use crate::collections::{MapData, SetData};
use crate::json::J;
use crate::ops;
use crate::objects::{self, MethodSpec, RecordSpec};
use crate::types::{self, Type};
use crate::value::*;
use std::cell::RefCell;
use std::io::Write;
use std::rc::Rc;

pub use crate::value::Fail;

/// How many calls may be open at once (docs/yep/YEP-0033-deep-recursion.md); the same number in `yumiscript_core/bytecode.py` and `selfhost/vm/yumiscript_vm.yus`.
const MAX_FRAMES: usize = 5000;

/// Runs `work` on a stack that holds MAX_FRAMES nested executions (a call inside of `try` or of a library function is one).  Only what is used is taken from the memory.
pub fn on_a_deep_stack(work: fn() -> std::process::ExitCode) -> std::process::ExitCode {
    match std::thread::Builder::new().stack_size(1 << 30).spawn(work) {
        Ok(done) => done.join().unwrap_or(std::process::ExitCode::from(101)),
        Err(_) => work(),
    }
}

/// Verifier envelope shared with `yumiscript_core/bytecode.py`, the Rust compiler and `selfhost/compiler.yus` (0.4.9; see
/// `reports/YBC_LIMITS_0.4.9.md`): safety caps on untrusted bytecode, not part of the file format.
pub const MAX_BYTES: usize = 16 * 1024 * 1024;
pub const MAX_INSNS: usize = 500_000;
pub const MAX_CHUNKS: usize = 16_384;

pub struct Instr {
    op: Op,
    line: u32,
    col: u32,
}

enum Op {
    Const(Value),
    Load(String),
    Store(String),
    Declare(String, bool, Option<Rc<Type>>),
    Member(String),
    SetMember(String),
    CheckInstance,
    Record(Box<RecordSpec>),
    Enum(String, Vec<String>),
    Enter,
    Leave,
    Drop,
    Is(Rc<Type>),
    Super(String),
    Kind(String, Type),
    Text,
    Join(usize),
    List(usize),
    Tuple(usize),
    Set(usize),
    Map,
    Pair,
    Index,
    Unary(String),
    Bool,
    Binary(String),
    Jump(usize),
    JFalse(usize),
    And(usize),
    Or(usize),
    /// true: for a loop with two names
    Iter(bool),
    /// the place after the loop, the name of the item, the name of its place in a loop with two names
    NextBind(usize, String, Option<String>),
    Next(usize),
    Closure(usize),
    CheckCall,
    Param(usize, usize, bool),
    Call(usize),
    Named(usize, Vec<String>),
    CheckNamed(usize),
    /// Which values of the stack are lists and maps that are written at the place that takes them, counted from the top.
    Written(Vec<(usize, Rc<Shape>)>),
    Return,
    Halt,
    Mutable(String),
    Dup,
    Update(String, usize),
    AddStore(String, String),
    Throw,
    Signal(Signal),
    Try(Box<TryArgs>),
    File(String),
    Package(String),
    Standard(String),
    Unsupported(String),
}

#[derive(Clone, Copy, PartialEq)]
enum Signal {
    Return,
    Break,
    Continue,
}

/// `TRY` operands: protected region chunks (body, handler, finally), the catch variable and, when the statement sits
/// inside a loop of its own chunk, where `break`/`continue` jump and how many scopes to leave.
struct TryArgs {
    body: usize,
    name: Option<String>,
    handler: Option<usize>,
    fin: Option<usize>,
    targets: Option<(usize, usize, usize)>,
}

pub struct Chunk {
    name: String,
    params: Vec<String>,
    param_types: Vec<Option<Rc<Type>>>,
    result: Option<Rc<Type>>,
    region: bool, // a protected region of try/catch/finally: runs inside its parent's scope and cannot be called
    code: Vec<Instr>,
}

pub struct Program {
    pub source: String,
    chunks: Vec<Chunk>,
}

impl Program {
    /// Every import the program contains, as `(kind, name)` with kind `file`, `package` or `std`.
    pub fn imports(&self) -> Vec<(&'static str, String)> {
        let mut found = Vec::new();
        for chunk in &self.chunks {
            for ins in &chunk.code {
                match &ins.op {
                    Op::File(n) => found.push(("file", n.clone())),
                    Op::Package(n) => found.push(("package", n.clone())),
                    Op::Standard(n) => found.push(("std", n.clone())),
                    _ => {}
                }
            }
        }
        found
    }
}

type Loaded<T> = Result<T, String>;

fn text(j: &J, what: &str) -> Loaded<String> {
    j.as_str().map(|s| s.to_string()).ok_or_else(|| format!("{} must be text", what))
}

/// `DEPTH` or `[DEPTH, SHAPE]` of the instruction WRITTEN.
fn written_place(place: &J) -> Result<(usize, Rc<Shape>), String> {
    match place.as_arr().map(|a| a.as_slice()) {
        None => Ok((index(place, "place on the stack", 1 << 16)?, Rc::new(Shape::None))),
        Some([deep, inner]) => match shape(inner)? {
            Shape::None => Err("invalid WRITTEN".into()),
            inner => Ok((index(deep, "place on the stack", 1 << 16)?, Rc::new(inner))),
        },
        _ => Err("invalid WRITTEN".into()),
    }
}

fn shape(j: &J) -> Result<Shape, String> {
    if let J::Bool(all) = j {
        return Ok(if *all { Shape::All } else { Shape::None });
    }
    let parts = j.as_arr().filter(|a| a.len() % 2 == 1).ok_or("invalid WRITTEN")?;
    let count = index(&parts[0], "number of items", 1 << 16)?;
    let places = parts[1..].chunks(2).map(|p| Ok((index(&p[0], "item", 1 << 16)?, shape(&p[1])?))).collect::<Result<Vec<_>, String>>()?;
    if places.windows(2).any(|w| w[0].0 >= w[1].0) || places.last().is_some_and(|p| p.0 >= count) {
        return Err("invalid WRITTEN".into());
    }
    Ok(Shape::Some(count, places))
}

fn index(j: &J, what: &str, limit: usize) -> Loaded<usize> {
    match j {
        J::Num(n) => n.parse::<usize>().ok().filter(|v| *v <= limit).ok_or_else(|| format!("{} out of range", what)),
        _ => Err(format!("{} must be a number", what)),
    }
}

fn constant(j: &J) -> Loaded<Value> {
    Ok(match j {
        J::Null => Value::Null,
        J::Bool(b) => Value::Bool(*b),
        J::Str(s) => Value::str(s),
        J::Num(n) => {
            if n.contains(['.', 'e', 'E']) {
                Value::Float(n.parse::<f64>().map_err(|_| "bad number".to_string())?)
            } else {
                crate::ops::norm(n.parse::<num_bigint::BigInt>().map_err(|_| "bad integer constant".to_string())?)
            }
        }
        _ => return Err("constant must be a scalar".into()),
    })
}

fn reference(j: &J, chunks: usize) -> Loaded<Option<usize>> {
    match j {
        J::Null => Ok(None),
        J::Num(n) => n.parse::<usize>().ok().filter(|v| *v > 0 && *v < chunks).map(Some).ok_or_else(|| "chunk reference out of range".to_string()),
        _ => Err("chunk reference must be a number".into()),
    }
}

fn names(j: &J, what: &str) -> Loaded<Vec<String>> {
    j.as_arr().ok_or_else(|| format!("{} must be a list", what))?.iter().map(|x| text(x, what).and_then(|t| if t.is_empty() || t.len() > 8192 { Err(format!("invalid {}", what)) } else { Ok(t) })).collect()
}

fn record_spec(arg: &J, chunks: usize) -> Loaded<RecordSpec> {
    let a = arg.as_arr().filter(|a| a.len() == 6 || a.len() == 7).ok_or("invalid RECORD")?;
    let kind = match a[0].as_str() {
        Some("class") => Kind::Class,
        Some("abstract") => Kind::Abstract,
        Some("struct") => Kind::Struct,
        Some("interface") => Kind::Interface,
        _ => return Err("invalid record kind".into()),
    };
    let name = text(&a[1], "record name")?;
    let parent = match &a[3] {
        J::Null => None,
        j => Some(text(j, "parent name")?),
    };
    let mut fields = Vec::new();
    for f in a[2].as_arr().ok_or("record fields must be a list")? {
        let f = f.as_arr().filter(|f| f.len() == 3).ok_or("invalid field")?;
        fields.push((text(&f[0], "field name")?, types::decode(&f[1])?, reference(&f[2], chunks)?));
    }
    let mut methods = Vec::new();
    for m in a[5].as_arr().ok_or("record methods must be a list")? {
        let m = m.as_arr().filter(|m| m.len() == 5).ok_or("invalid method")?;
        let mut params = Vec::new();
        for p in m[1].as_arr().ok_or("method parameters must be a list")? {
            let p = p.as_arr().filter(|p| p.len() == 2).ok_or("invalid method parameter")?;
            params.push((text(&p[0], "parameter name")?, types::decode(&p[1])?));
        }
        methods.push(MethodSpec { key: text(&m[0], "method name")?, params, optional: names(&m[2], "optional parameters")?, result: types::decode(&m[3])?, body: reference(&m[4], chunks)? });
    }
    let mut own = Vec::new();
    if let Some(list) = a.get(6) {
        for f in list.as_arr().ok_or("own fields must be a list")? {
            let f = f.as_arr().filter(|f| f.len() == 4 && matches!(f[1], J::Bool(_))).ok_or("invalid own field")?;
            let chunk = reference(&f[3], chunks)?.ok_or("invalid own field")?;
            own.push((text(&f[0], "field name")?, matches!(f[1], J::Bool(true)), types::decode(&f[2])?, chunk));
        }
    }
    Ok(RecordSpec { kind, name, fields, parent, interfaces: names(&a[4], "interfaces")?, methods, own })
}

pub fn load(root: &J) -> Loaded<Program> {
    let top = root.as_arr().filter(|a| a.len() == 2).ok_or("invalid payload")?;
    let source = text(&top[0], "source")?;
    let chunk_list = top[1].as_arr().filter(|a| !a.is_empty() && a.len() <= MAX_CHUNKS).ok_or("invalid chunk table")?;
    let count = chunk_list.len();
    let mut total_insns = 0usize;
    let mut chunks = Vec::with_capacity(count);
    for chunk in chunk_list {
        let name = text(chunk.get("name").ok_or("chunk without name")?, "chunk name")?;
        let mut params = Vec::new();
        let mut param_types = Vec::new();
        let result = match chunk.get("result") {
            Some(j) => types::decode(j)?,
            None => None,
        };
        for p in chunk.get("params").and_then(J::as_arr).ok_or("chunk without params")? {
            let pair = p.as_arr().filter(|a| a.len() == 2).ok_or("invalid parameter")?;
            params.push(text(&pair[0], "parameter name")?);
            param_types.push(types::decode(&pair[1])?);
        }
        let region = matches!(chunk.get("region"), Some(J::Bool(true)));
        let raw = chunk.get("code").and_then(J::as_arr).ok_or("chunk without code")?;
        if raw.is_empty() {
            return Err("empty code".into());
        }
        total_insns += raw.len();
        if total_insns > MAX_INSNS {
            return Err("instruction limit exceeded".into());
        }
        let mut code = Vec::with_capacity(raw.len());
        for ins in raw {
            let f = ins.as_arr().filter(|a| a.len() == 4).ok_or("invalid instruction")?;
            let opname = text(&f[0], "opcode")?;
            let arg = &f[1];
            let line = index(&f[2], "line", u32::MAX as usize)? as u32;
            let col = index(&f[3], "column", u32::MAX as usize)? as u32;
            let target = |j: &J| index(j, "jump target", raw.len() - 1);
            let op = match opname.as_str() {
                "CONST" => Op::Const(constant(arg)?),
                "LOAD" => Op::Load(text(arg, "name")?),
                "STORE" => Op::Store(text(arg, "name")?),
                "DECLARE" => {
                    let a = arg.as_arr().filter(|a| a.len() == 3).ok_or("invalid DECLARE")?;
                    Op::Declare(text(&a[0], "name")?, matches!(a[1], J::Bool(true)), types::decode(&a[2])?)
                }
                "SUPER" => Op::Super(text(arg, "name")?),
                "IS" => Op::Is(types::decode(arg)?.ok_or("malformed type")?),
                "KIND" => {
                    let name = text(arg, "kind")?;
                    let of = types::kind_named(&name).ok_or_else(|| format!("unknown kind {}", name))?;
                    Op::Kind(name, of)
                }
                "MEMBER" => Op::Member(text(arg, "name")?),
                "SET_MEMBER" => Op::SetMember(text(arg, "name")?),
                "CHECK_INSTANCE" => Op::CheckInstance,
                "RECORD" => Op::Record(Box::new(record_spec(arg, count)?)),
                "ENUM" => {
                    let a = arg.as_arr().filter(|a| a.len() == 2).ok_or("invalid ENUM")?;
                    let members = a[1].as_arr().ok_or("invalid ENUM members")?;
                    Op::Enum(text(&a[0], "enum name")?, members.iter().map(|m| text(m, "enum member")).collect::<Loaded<Vec<_>>>()?)
                }
                "ENTER" => Op::Enter,
                "LEAVE" => Op::Leave,
                "DROP" => Op::Drop,
                "TEXT" => Op::Text,
                "JOIN" => Op::Join(index(arg, "count", 1 << 20)?),
                "LIST" => Op::List(index(arg, "count", 1 << 20)?),
                "TUPLE" => Op::Tuple(index(arg, "count", 1 << 20)?),
                "SET" => Op::Set(index(arg, "count", 1 << 20)?),
                "MAP" => Op::Map,
                "PAIR" => Op::Pair,
                "INDEX" => Op::Index,
                "UNARY" => Op::Unary(text(arg, "operator")?),
                "BOOL" => Op::Bool,
                "BINARY" => Op::Binary(text(arg, "operator")?),
                "JUMP" => Op::Jump(target(arg)?),
                "JFALSE" => Op::JFalse(target(arg)?),
                "AND" => Op::And(target(arg)?),
                "OR" => Op::Or(target(arg)?),
                "ITER" => Op::Iter(matches!(arg, J::Bool(true))),
                "NEXT_BIND" => {
                    let a = arg.as_arr().filter(|a| a.len() == 2 || a.len() == 3).ok_or("invalid NEXT_BIND")?;
                    Op::NextBind(target(&a[0])?, text(&a[1], "name")?, a.get(2).map(|p| text(p, "name")).transpose()?)
                }
                "NEXT" => Op::Next(target(arg)?),
                "CLOSURE" => Op::Closure(index(arg, "chunk", count - 1)?),
                "CHECK_CALL" => Op::CheckCall,
                "WRITTEN" => {
                    let places = arg.as_arr().ok_or("invalid WRITTEN")?.iter().map(written_place).collect::<Result<Vec<_>, _>>()?;
                    if places.is_empty() || places.iter().any(|p| p.0 == 0) || places.windows(2).any(|w| w[0].0 <= w[1].0) {
                        return Err("invalid WRITTEN".into());
                    }
                    Op::Written(places)
                }
                "CHECK_NAMED" => Op::CheckNamed(index(arg, "argument count", 1 << 16)?),
                "NAMED" => {
                    let a = arg.as_arr().filter(|a| a.len() == 2).ok_or("invalid NAMED")?;
                    let names = a[1].as_arr().ok_or("invalid NAMED")?.iter().map(|n| text(n, "argument name")).collect::<Result<Vec<_>, _>>()?;
                    Op::Named(index(&a[0], "argument count", 1 << 16)?, names)
                }
                "PARAM" => {
                    let a = arg.as_arr().filter(|a| a.len() == 3).ok_or("invalid PARAM")?;
                    Op::Param(index(&a[0], "parameter", params.len().saturating_sub(1))?, target(&a[1])?, matches!(a[2], J::Bool(true)))
                }
                "CALL" => Op::Call(index(arg, "argument count", 1 << 16)?),
                "RETURN" => Op::Return,
                "HALT" => Op::Halt,
                "MUTABLE" => Op::Mutable(text(arg, "name")?),
                "DUP" => Op::Dup,
                "UPDATE" => {
                    let a = arg.as_arr().filter(|a| a.len() == 2).ok_or("invalid UPDATE")?;
                    Op::Update(text(&a[0], "name")?, index(&a[1], "count", 1 << 16)?)
                }
                "ADD_STORE" => {
                    let a = arg.as_arr().filter(|a| a.len() == 8).ok_or("invalid ADD_STORE")?;
                    Op::AddStore(text(&a[0], "name")?, text(&a[1], "name")?)
                }
                "FILE" => Op::File(text(arg, "module path")?),
                "PACKAGE" => Op::Package(text(arg, "package name")?),
                "STANDARD" => Op::Standard(text(arg, "module name")?),
                "THROW" => Op::Throw,
                "SIGNAL" => Op::Signal(match arg.as_str() {
                    Some("return") => Signal::Return,
                    Some("break") => Signal::Break,
                    Some("continue") => Signal::Continue,
                    _ => return Err("invalid SIGNAL".into()),
                }),
                "TRY" => {
                    let a = arg.as_arr().filter(|a| a.len() == 5).ok_or("invalid TRY")?;
                    let region_index = |j: &J, what: &str| index(j, what, count - 1);
                    let optional = |j: &J, what: &str| match j {
                        J::Null => Ok(None),
                        other => region_index(other, what).map(Some),
                    };
                    let name = match &a[1] {
                        J::Null => None,
                        other => Some(text(other, "catch variable")?),
                    };
                    let handler = optional(&a[2], "handler region")?;
                    if handler.is_some() && name.is_none() {
                        return Err("TRY with a handler needs a catch variable".into());
                    }
                    let targets = match &a[4] {
                        J::Null => None,
                        J::Arr(t) if t.len() == 3 => Some((target(&t[0])?, target(&t[1])?, index(&t[2], "scope count", 1 << 20)?)),
                        _ => return Err("invalid TRY loop targets".into()),
                    };
                    Op::Try(Box::new(TryArgs { body: region_index(&a[0], "protected region")?, name, handler, fin: optional(&a[3], "finally region")?, targets }))
                }
                other => Op::Unsupported(format!("instruction {}", other)),
            };
            code.push(Instr { op, line, col });
        }
        chunks.push(Chunk { name, params, param_types, result, region, code });
    }
    // Protected regions are reachable only through TRY, and TRY only names regions: otherwise a crafted file could call one.
    for chunk in &chunks {
        for ins in &chunk.code {
            match &ins.op {
                Op::Try(t) => {
                    for part in std::iter::once(Some(t.body)).chain([t.handler, t.fin]).flatten() {
                        if !chunks[part].region {
                            return Err("TRY names a chunk that is not a protected region".into());
                        }
                    }
                }
                Op::Closure(c) if chunks[*c].region => return Err("a protected region is not callable".into()),
                Op::Signal(_) if !chunk.region => return Err("invalid terminator: SIGNAL outside a protected region".into()),
                _ => {}
            }
        }
    }
    Ok(Program { source, chunks })
}

struct Frame {
    chunk: usize,
    ip: usize,
    env: Rc<Env>,
    stack: Vec<Value>,
    arguments: Vec<Option<Value>>,
    call_site: (u32, u32),
    /// The program that holds this frame's chunk, and the one the call site belongs to (they differ across modules).
    unit: Unit,
    site_unit: Unit,
    /// Scope where a result contract is resolved: the scope the function was defined in.
    result_env: Option<Rc<Env>>,
}


fn pop(stack: &mut Vec<Value>) -> Rt<Value> {
    stack.pop().ok_or_else(|| Fail::Error("invalid bytecode: stack underflow".into()))
}

fn pop_many(stack: &mut Vec<Value>, n: usize) -> Rt<Vec<Value>> {
    if stack.len() < n {
        return err("invalid bytecode: stack underflow");
    }
    let at = stack.len() - n;
    Ok(stack.split_off(at))
}

pub(crate) fn hashable(key: &Value) -> Rt<()> {
    match key {
        Value::List(_) => err("unhashable type: 'list'"),
        Value::Map(_) => err("unhashable type: 'dict'"),
        Value::Tuple(items) => items.iter().try_for_each(hashable),
        Value::Object(o) if o.is_struct() => o.fields.borrow().iter().try_for_each(hashable),
        _ => Ok(()),
    }
}

pub fn key_repr(key: &Value) -> String {
    if matches!(key, Value::Tuple(_) | Value::Set(_)) {
        return display(key); // as print shows it, like the reference and built programs
    }
    match py_repr(key) {
        Ok(text) => text,
        Err(_) => display(key),
    }
}

fn list_index(len: usize, key: &Value, noun: &str) -> Rt<usize> {
    let i = match key {
        Value::Int(i) => *i,
        Value::Bool(b) => *b as i64,
        Value::Big(_) => return err("cannot fit 'int' into an index-sized integer"),
        other if noun == "string" => return err(format!("string indices must be integers, not '{}'", other.type_name())),
        other => return err(format!("{} indices must be integers or slices, not {}", noun.trim_end_matches(" object"), other.type_name())),
    };
    let at = if i < 0 { i + len as i64 } else { i };
    if at < 0 || at >= len as i64 {
        return err(format!("{} index out of range", noun));
    }
    Ok(at as usize)
}

fn index_value(container: &Value, key: &Value) -> Rt<Value> {
    match container {
        Value::List(l) => Ok(l[list_index(l.len(), key, "list")?].clone()),
        Value::Tuple(l) => Ok(l[list_index(l.len(), key, "tuple")?].clone()),
        Value::Str(s) => {
            let chars: Vec<char> = s.chars().collect();
            Ok(Value::str(&chars[list_index(chars.len(), key, "string")?].to_string()))
        }
        Value::Map(m) => {
            hashable(key)?;
            m.get(key).cloned().ok_or_else(|| Fail::Error(key_repr(key)))
        }
        Value::Range(a, b, c) => {
            let n = range_len(*a, *b, *c) as usize;
            Ok(Value::Int(a + list_index(n, key, "range object")? as i64 * c))
        }
        other => err(format!("'{}' object is not subscriptable", other.type_name())),
    }
}

fn map_insert(map: &mut MapData, key: Value, value: Value) -> Rt<()> {
    hashable(&key)?;
    map.insert(key, value);
    Ok(())
}

fn replaced(collection: &Value, keys: &[Value], value: Value) -> Rt<Value> {
    let key = &keys[0];
    match collection {
        Value::List(l) => {
            if !matches!(key, Value::Int(_)) {
                return err("list index must be int");
            }
            let at = list_index(l.len(), key, "list assignment").map_err(|_| Fail::Error("list assignment index out of range".into()))?;
            let mut copy = l.as_ref().clone();
            copy[at] = if keys.len() > 1 { replaced(&l[at], &keys[1..], value)? } else { value };
            Ok(Value::List(Rc::new(copy)))
        }
        Value::Map(m) => {
            hashable(key)?;
            let mut copy = m.as_ref().clone();
            let new = if keys.len() > 1 {
                let inner = m.get(key).ok_or_else(|| Fail::Error(key_repr(key)))?;
                replaced(inner, &keys[1..], value)?
            } else {
                value
            };
            map_insert(&mut copy, key.clone(), new)?;
            Ok(Value::Map(Rc::new(copy)))
        }
        _ => err("index assignment requires list or map"),
    }
}

/// `replaced` for a binding that is updated in place: shared containers are copied first, unshared ones are not.
fn replace_in_place(slot: &mut Value, keys: &[Value], value: Value) -> Rt<()> {
    let key = &keys[0];
    match slot {
        Value::List(l) => {
            if !matches!(key, Value::Int(_)) {
                return err("list index must be int");
            }
            let at = list_index(l.len(), key, "list assignment").map_err(|_| Fail::Error("list assignment index out of range".into()))?;
            let items = Rc::make_mut(l);
            if keys.len() > 1 {
                replace_in_place(&mut items[at], &keys[1..], value)
            } else {
                items[at] = value;
                Ok(())
            }
        }
        Value::Map(m) => {
            hashable(key)?;
            let data = Rc::make_mut(m);
            if keys.len() > 1 {
                let inner = data.get_mut(key).ok_or_else(|| Fail::Error(key_repr(key)))?;
                replace_in_place(inner, &keys[1..], value)
            } else {
                data.insert(key.clone(), value);
                Ok(())
            }
        }
        _ => err("index assignment requires list or map"),
    }
}

fn make_iter(v: &Value, pairs: bool) -> Rt<Value> {
    let mut state = match v {
        Value::List(l) | Value::Tuple(l) => IterState::Items { items: l.clone(), at: 0 },
        Value::Set(s) => IterState::Items { items: Rc::new(s.walked()), at: 0 },
        Value::Str(s) => IterState::Chars { chars: s.chars().collect(), at: 0 },
        Value::Map(m) => IterState::Items { items: Rc::new(m.iter().map(|(k, _)| k.clone()).collect()), at: 0 },
        Value::Range(a, b, c) => IterState::Range { next: *a, stop: *b, step: *c },
        Value::Iter(_) => return Ok(v.clone()),
        // docs/yep/YEP-0031-enums-in-loops.md
        Value::EnumType(e) => IterState::Items { items: Rc::new(e.members.iter().map(|(_, item)| Value::EnumItem(item.clone())).collect()), at: 0 },
        Value::Object(o) if o.record.fields.iter().any(|f| f.name == "next") || o.record.methods.iter().any(|(k, _)| k == "next") => IterState::Object { value: v.clone(), asked: false, rounds: 0 },
        other => return err(format!("'{}' object is not iterable", other.type_name())),
    };
    if pairs && !matches!(state, IterState::Object { .. }) {
        let values = if let Value::Map(m) = v { Some(m.iter().map(|(_, x)| x.clone()).collect()) } else { None };
        state = IterState::Pairs { items: Box::new(state), rounds: 0, values };
    }
    Ok(Value::Iter(Rc::new(RefCell::new(state))))
}

/// The place and the item of the next round of `for where, what in ...`.
fn next_pair(it: &Rc<RefCell<IterState>>) -> Rt<Option<(Value, Value)>> {
    let IterState::Pairs { items, rounds, values } = &mut *it.borrow_mut() else { return err("invalid bytecode: NEXT_BIND does not fit its iterator") };
    let Some(item) = advance(items) else { return Ok(None) };
    let at = *rounds;
    *rounds += 1;
    Ok(Some(match values {
        Some(values) => (item, values[at as usize].clone()),
        None => (Value::Int(at), item),
    }))
}

fn next_item(it: &Rc<RefCell<IterState>>) -> Option<Value> {
    advance(&mut it.borrow_mut())
}

fn advance(state: &mut IterState) -> Option<Value> {
    match state {
        IterState::Range { next, stop, step } => {
            if (*step > 0 && *next < *stop) || (*step < 0 && *next > *stop) {
                let v = *next;
                *next = next.saturating_add(*step);
                Some(Value::Int(v))
            } else {
                None
            }
        }
        IterState::Items { items, at } => {
            let v = items.get(*at).cloned();
            *at += 1;
            v
        }
        IterState::Chars { chars, at } => {
            let v = chars.get(*at).map(|c| Value::str(&c.to_string()));
            *at += 1;
            v
        }
        IterState::Object { .. } | IterState::Pairs { .. } => None, // NEXT_BIND asks the object itself, and next_pair
    }
}

/// `for x in OBJECT`: the state of the walk at stack position `back` from the top, when it is one with this `asked`.
fn walk_at(s: &[Value], back: usize, wanted: bool) -> Option<(Rc<RefCell<IterState>>, Value)> {
    let Some(Value::Iter(it)) = s.len().checked_sub(back).and_then(|i| s.get(i)) else { return None };
    match &*it.borrow() {
        IterState::Object { value, asked, .. } if *asked == wanted => Some((it.clone(), value.clone())),
        _ => None,
    }
}

/// The number of the round of a loop over an object, counted here.
fn count_round(it: &Rc<RefCell<IterState>>) -> i64 {
    let IterState::Object { rounds, .. } = &mut *it.borrow_mut() else { return 0 };
    *rounds += 1;
    *rounds - 1
}

fn set_asked(it: &Rc<RefCell<IterState>>, now: bool) {
    if let IterState::Object { asked, .. } = &mut *it.borrow_mut() {
        *asked = now;
    }
}

/// How a run stops early: an error (with the position of the instruction), or a `return`, `break` or `continue` that
/// leaves a protected region and must be finished by the code around the `try`.
enum Flow {
    Fail(Fail, (u32, u32)),
    Break,
    Continue,
    Return(Value),
}

struct Ctx<'a> {
    remaining: u64,
    out: &'a mut dyn Write,
    /// The program of the instruction that ran last: where a failure is reported.
    unit: Unit,
    /// Source file of the first failure that is still travelling up (kept while `finally` blocks run).
    failure_source: Option<String>,
    /// Who called the function that failed, the innermost call first (docs/yep/YEP-0024-who-called.md): the lines, each with how often it came in a row.
    calls: Vec<(String, usize)>,
    /// The failure is told at the place of the call (a contract): the innermost frame is the called function and counts as closed.
    at_call: bool,
    /// Scope with the built-in names; every module scope is a child of it.
    root: Rc<Env>,
    /// Imported modules by resolved path: a module runs once, later imports share it.
    modules: std::collections::HashMap<std::path::PathBuf, Value>,
    /// Standard-library modules already created, by name.
    standard: std::collections::HashMap<String, Value>,
    /// Modules being loaded now (the entry program first), to report circular imports.
    active: Vec<std::path::PathBuf>,
}

/// A failure with the position and the source file it belongs to.
pub type Failure = (Fail, (u32, u32), String, String);

pub fn run(program: Program, max_steps: u64, out: &mut dyn Write) -> Result<(), Failure> {
    let root = Env::new(None);
    for name in crate::methods::HIDDEN {
        root.define(name, Value::Builtin(name), false).map_err(|f| (f, (0, 0), String::new(), String::new()))?;
    }
    for name in builtins::NAMES {
        root.define(name, Value::Builtin(name), false).map_err(|f| (f, (0, 0), String::new(), String::new()))?;
    }
    for name in builtins::UNSUPPORTED_NAMES {
        root.define(name, Value::Builtin(name), false).map_err(|f| (f, (0, 0), String::new(), String::new()))?;
    }
    // programs live as long as the run: closures and classes point back to theirs
    // like the reference, an absolute source path is resolved and is what errors and relative imports use
    let mut program = program;
    let entry = (!program.source.is_empty() && std::path::Path::new(&program.source).is_absolute()).then(|| resolve(std::path::Path::new(&program.source)));
    if let Some(path) = &entry {
        program.source = path.to_string_lossy().into_owned();
    }
    let unit: Unit = Box::leak(Box::new(program));
    let mut ctx = Ctx { remaining: max_steps, out, unit, failure_source: None, calls: Vec::new(), at_call: false, root: root.clone(), modules: Default::default(), standard: Default::default(), active: entry.into_iter().collect() };
    let first = Frame { chunk: 0, ip: 0, env: Env::new(Some(root)), stack: Vec::new(), arguments: Vec::new(), call_site: (0, 0), unit, site_unit: unit, result_env: None };
    match exec(&mut ctx, first, 0) {
        Ok(_) => Ok(()),
        Err(Flow::Fail(fail, at)) => {
            let source = ctx.failure_source.take().unwrap_or_else(|| ctx.unit.source.clone());
            Err((fail, at, source, who_called(&ctx.calls)))
        }
        Err(_) => Err((Fail::Error("invalid bytecode: return, break or continue outside a function or loop".into()), (0, 0), ctx.unit.source.clone(), String::new())),
    }
}

/// The lines about the open calls: at most ten, of a longer path the middle is left out.
fn who_called(calls: &[(String, usize)]) -> String {
    let mut lines: Vec<String> = calls.iter().map(|(line, often)| if *often > 1 { format!("{} ({} times)", line, often) } else { line.clone() }).collect();
    if lines.len() > 10 {
        let last = calls.len() - 1;
        let left_out: usize = calls[8..last].iter().map(|(_, often)| often).sum();
        lines.splice(8..last, [format!("  ... {} more calls", left_out)]);
    }
    lines.iter().map(|line| format!("\n{}", line)).collect()
}

/// Run `entry` (and the functions it calls) until it halts. `depth` is the number of frames of the callers that started
/// this run (a protected region runs as a nested call), so the frame limit counts them like the reference does.
fn exec(ctx: &mut Ctx, entry: Frame, depth: usize) -> Result<Value, Flow> {
    let mut frames = vec![entry];
    let result = exec_frames(ctx, &mut frames, depth);
    if matches!(result, Err(Flow::Fail(..))) {
        for frame in frames.iter().rev().skip(ctx.at_call as usize) {
            // (a region of `try`, a file and a default value are run, not called)
            if frame.call_site != (0, 0) {
                let name = match frame.unit.chunks[frame.chunk].name.as_str() {
                    "<lambda>" => "fn",
                    name => name,
                };
                let source = &frame.site_unit.source;
                let line = format!("  {} called at {}{}{}:{}", name, source, if source.is_empty() { "" } else { ":" }, frame.call_site.0, frame.call_site.1);
                match ctx.calls.last_mut() {
                    Some((same, often)) if *same == line => *often += 1,
                    _ => ctx.calls.push((line, 1)),
                }
            }
        }
        ctx.at_call = false;
    }
    if matches!(result, Err(Flow::Fail(..))) && ctx.failure_source.is_none() {
        ctx.failure_source = Some(ctx.unit.source.clone());
    }
    result
}

fn exec_frames(ctx: &mut Ctx, frames: &mut Vec<Frame>, depth: usize) -> Result<Value, Flow> {
    while !frames.is_empty() {
        let frame_count = frames.len();
        let frame = frames.last_mut().expect("a running frame");
        let program = frame.unit;
        if !std::ptr::eq(program, ctx.unit) {
            ctx.unit = program;
        }
        let chunk = &program.chunks[frame.chunk];
        let Some(instr) = chunk.code.get(frame.ip) else {
            return Err(Flow::Fail(Fail::Error("invalid bytecode: ran past the end of a function".into()), (0, 0)));
        };
        let at = (instr.line, instr.col);
        frame.ip += 1;
        if ctx.remaining == 0 {
            return Err(Flow::Fail(Fail::Limit("VM instruction limit exceeded".into()), at));
        }
        ctx.remaining -= 1;
        let mut asks = false;
        let outcome: Rt<Option<Value>> = (|| {
            let s = &mut frame.stack;
            match &instr.op {
                Op::Halt => return Ok(Some(Value::Null)),
                Op::Const(v) => s.push(v.clone()),
                Op::Load(name) => s.push(frame.env.get(name)?),
                Op::Store(name) => {
                    let v = pop(s)?;
                    frame.env.set(name, v)?
                }
                Op::Written(places) => {
                    for (deep, shape) in places {
                        let at = s.len().checked_sub(*deep).ok_or_else(|| Fail::Error("invalid bytecode: stack underflow".into()))?;
                        if let Value::List(_) | Value::Map(_) = &s[at] {
                            s[at] = Value::Written(Rc::new((s[at].clone(), shape.clone())));
                        }
                    }
                }
                Op::Declare(name, mutable, annotation) => {
                    let v = pop(s)?;
                    frame.env.define_typed(name, v, *mutable, annotation.clone())?
                }
                Op::Member(name) => {
                    let v = pop(s)?;
                    let member = objects::member(&v, name, frame.env.owner.get())?;
                    if let Value::Method(m) = &member {
                        if !matches!(chunk.code.get(frame.ip).map(|i| &i.op), Some(Op::CheckCall)) {
                            return err(format!("'{}' is a method, call it: .{}()", m.name, m.name));
                        }
                    }
                    s.push(member)
                }
                Op::CheckInstance => match s.last() {
                    Some(Value::Object(_)) => {}
                    _ => return err("field assignment requires an object"),
                },
                Op::SetMember(name) => {
                    let value = pop(s)?;
                    let receiver = pop(s)?;
                    objects::set_member(&receiver, name, value, frame.env.owner.get())?
                }
                Op::Record(spec) => {
                    let record = objects::declare_record(spec, &frame.env, program)?;
                    frame.env.define(&spec.name, record, false)?
                }
                Op::Enum(name, members) => frame.env.define(name, objects::declare_enum(name, members), false)?,
                Op::Enter => frame.env = Env::new(Some(frame.env.clone())),
                Op::Leave => match frame.env.parent.clone() {
                    Some(p) => frame.env = p,
                    None => return err("invalid bytecode: LEAVE without ENTER"),
                },
                Op::Drop => {
                    pop(s)?;
                }
                Op::Super(name) => s.push(objects::above(&frame.env, name)?),
                Op::Is(of) => {
                    let v = pop(s)?;
                    s.push(Value::Bool(of.accepts(&v, &frame.env)?))
                }
                Op::Kind(name, of) => {
                    let v = pop(s)?;
                    // a name that the program gave to something of its own counts by its value
                    let fits = match frame.env.get_own(name) {
                        Some(own) => ops::binary("case", &v, &own)?,
                        None => Value::Bool(of.accepts(&v, &frame.env)?),
                    };
                    s.push(fits)
                }
                Op::Text => {
                    let v = pop(s)?;
                    check_text(&v)?;
                    s.push(Value::str(&display(&v)))
                }
                Op::Join(n) => {
                    let parts = pop_many(s, *n)?;
                    let mut joined = String::new();
                    for p in &parts {
                        match p {
                            Value::Str(t) => joined.push_str(t),
                            _ => return err("sequence item is not a string"),
                        }
                    }
                    s.push(Value::str(&joined))
                }
                Op::List(n) => {
                    let items = pop_many(s, *n)?;
                    s.push(Value::List(Rc::new(items)))
                }
                Op::Tuple(n) => {
                    let items = pop_many(s, *n)?;
                    s.push(Value::Tuple(Rc::new(items)))
                }
                Op::Set(n) => {
                    let items = pop_many(s, *n)?;
                    let mut set = SetData::default();
                    for item in items {
                        hashable(&item)?;
                        set.insert(item);
                    }
                    s.push(Value::Set(Rc::new(set)))
                }
                Op::Map => s.push(Value::Map(Rc::new(MapData::new()))),
                Op::Pair => {
                    let value = pop(s)?;
                    let key = pop(s)?;
                    match s.last_mut() {
                        Some(Value::Map(m)) => map_insert(Rc::make_mut(m), key, value)?,
                        _ => return err("invalid bytecode: PAIR needs a map"),
                    }
                }
                Op::Index => {
                    let key = pop(s)?;
                    let container = pop(s)?;
                    s.push(index_value(&container, &key)?)
                }
                Op::Unary(op) => {
                    let v = pop(s)?;
                    s.push(ops::unary(op, &v)?)
                }
                Op::Bool => {
                    let v = pop(s)?;
                    s.push(Value::Bool(v.truthy()))
                }
                Op::Binary(op) => {
                    let rhs = pop(s)?;
                    let lhs = pop(s)?;
                    s.push(ops::binary(op, &lhs, &rhs)?)
                }
                Op::Jump(t) => frame.ip = *t,
                Op::JFalse(t) => {
                    if !pop(s)?.truthy() {
                        frame.ip = *t
                    }
                }
                Op::And(t) | Op::Or(t) => {
                    let top = s.last().ok_or_else(|| Fail::Error("invalid bytecode: stack underflow".into()))?.truthy();
                    if top == matches!(instr.op, Op::Or(_)) {
                        frame.ip = *t
                    } else {
                        s.pop();
                    }
                }
                Op::Iter(pairs) => {
                    let v = pop(s)?;
                    s.push(make_iter(&v, *pairs)?)
                }
                Op::NextBind(..) if walk_at(s, 1, false).is_some() => {
                    // next() is called below, with this instruction as the place it returns to
                    let (it, value) = walk_at(s, 1, false).unwrap();
                    set_asked(&it, true);
                    s.push(crate::objects::member(&value, "next", None)?);
                    frame.ip -= 1;
                    asks = true
                }
                Op::NextBind(t, name, place) if walk_at(s, 2, true).is_some() => {
                    let item = pop(s)?;
                    let (it, value) = walk_at(s, 1, true).unwrap();
                    set_asked(&it, false);
                    match item {
                        Value::Null | Value::Bool(false) => {
                            s.pop();
                            frame.ip = *t
                        }
                        item => {
                            frame.env = Env::new(Some(frame.env.clone()));
                            let round = count_round(&it);
                            if let Some(place) = place {
                                frame.env.define(place, Value::Int(round), false)?
                            }
                            frame.env.define(name, if matches!(item, Value::Bool(true)) { value } else { item }, false)?
                        }
                    }
                }
                Op::NextBind(t, name, Some(place)) => {
                    let Some(Value::Iter(it)) = s.last().cloned() else { return err("invalid bytecode: NEXT_BIND needs an iterator") };
                    match next_pair(&it)? {
                        None => {
                            s.pop();
                            frame.ip = *t
                        }
                        Some((at, v)) => {
                            frame.env = Env::new(Some(frame.env.clone()));
                            frame.env.define(place, at, false)?;
                            frame.env.define(name, v, false)?
                        }
                    }
                }
                Op::NextBind(t, name, None) => {
                    let Some(Value::Iter(it)) = s.last().cloned() else { return err("invalid bytecode: NEXT_BIND needs an iterator") };
                    match next_item(&it) {
                        None => {
                            s.pop();
                            frame.ip = *t
                        }
                        Some(v) => {
                            frame.env = Env::new(Some(frame.env.clone()));
                            frame.env.define(name, v, false)?
                        }
                    }
                }
                Op::Next(t) => {
                    let Some(Value::Iter(it)) = s.last().cloned() else { return err("invalid bytecode: NEXT needs an iterator") };
                    match next_item(&it) {
                        None => {
                            s.pop();
                            frame.ip = *t
                        }
                        Some(v) => s.push(v),
                    }
                }
                Op::Closure(c) => s.push(Value::Closure(Rc::new(Closure { chunk: *c, scope: frame.env.clone(), unit: program }))),
                Op::CheckCall => match s.last() {
                    Some(Value::Closure(_)) | Some(Value::Builtin(_)) | Some(Value::Record(_)) | Some(Value::Bound(_)) | Some(Value::Method(_)) => {}
                    _ => return err("value is not callable"),
                },
                Op::Mutable(name) => {
                    if !frame.env.is_mutable(name)? {
                        return err(format!("{} is immutable; declare with var to reassign", name));
                    }
                }
                Op::Dup => {
                    let v = s.last().cloned().ok_or_else(|| Fail::Error("invalid bytecode: stack underflow".into()))?;
                    s.push(v)
                }
                Op::Update(name, count) => {
                    let value = pop(s)?;
                    let keys = pop_many(s, *count)?;
                    if keys.is_empty() {
                        return err("invalid bytecode: UPDATE without keys");
                    }
                    // Containers are copied only when shared (`Rc::make_mut`), so updating a variable that nothing else
                    // holds changes it in place. A contract on the variable needs the old path: the new value must
                    // be checked before it replaces the old one.
                    let mut pending = Some(value);
                    let done = frame.env.with_binding(name, |b| {
                        if b.mutable && b.annotation.is_none() {
                            Some(replace_in_place(&mut b.value, &keys, pending.take().expect("a value to store")))
                        } else {
                            None
                        }
                    })?;
                    match done {
                        Some(result) => result?,
                        None => {
                            let current = frame.env.get(name)?;
                            frame.env.set(name, replaced(&current, &keys, pending.take().expect("a value to store"))?)?
                        }
                    }
                }
                Op::AddStore(name, rhs) => {
                    let left = frame.env.get(name)?;
                    let right = frame.env.get(rhs)?;
                    frame.env.set(name, ops::binary("+", &left, &right)?)?
                }
                Op::Param(i, jump, optional) => {
                    // errors here are reported at the call site, like the reference
                    if let Some(Some(v)) = frame.arguments.get(*i) {
                        frame.env.define_typed(&chunk.params[*i], v.clone(), false, chunk.param_types[*i].clone()).map_err(at_call_site)?;
                        frame.ip = *jump;
                    } else if !*optional {
                        return Err(Fail::Limit(format!("\u{0}site\u{0}{}: missing argument {}", chunk.name, chunk.params[*i])));
                    }
                }
                Op::Return => {
                    let v = pop(s)?;
                    // (what a field takes is asked where it is made)
                    let made = match &frame.result_env {
                        Some(env) => check_result(chunk, v, env).map_err(at_call_site)?,
                        None => v,
                    };
                    return Ok(Some(made));
                }
                Op::CheckNamed(n) => {
                    let at = s.len().checked_sub(n + 1).ok_or_else(|| Fail::Error("invalid bytecode: stack underflow".into()))?;
                    if !matches!(&s[at], Value::Closure(_) | Value::Record(_) | Value::Method(_)) && !matches!(&s[at], Value::Builtin(name) if name.to_string() == "print" || ["std.json.parse", "std.json.load", "std.files.read_text", "std.collections.sorted"].contains(&name.to_string().as_str())) {
                        return err("named arguments require a YumiScript function");
                    }
                }
                Op::Call(_) | Op::Named(..) | Op::Try(_) | Op::Signal(_) | Op::File(_) | Op::Standard(_) => {} // performed after this block, where the frame stack can change
                Op::Throw => {
                    let v = pop(s)?;
                    return Err(Fail::Thrown(v));
                }
                Op::Package(name) => return Err(Fail::Unsupported(format!("package import `{}` (needs the package manager: yumiscript.lock checks are not ported yet)", name))),
                Op::Unsupported(what) => return Err(Fail::Unsupported(what.clone())),
            }
            Ok(None)
        })();
        let mut value = match outcome {
            Ok(v) => v,
            Err(Fail::Limit(m)) if m.starts_with("\u{0}site\u{0}") => {
                ctx.unit = frame.site_unit;
                ctx.at_call = true;
                return Err(Flow::Fail(Fail::Error(m["\u{0}site\u{0}".len()..].to_string()), frame.call_site));
            }
            Err(f) => return Err(Flow::Fail(f, at)),
        };
        if let Op::Signal(kind) = &instr.op {
            let flow = match kind {
                Signal::Return => Flow::Return(pop(&mut frame.stack).map_err(|f| Flow::Fail(f, at))?),
                Signal::Break => Flow::Break,
                Signal::Continue => Flow::Continue,
            };
            return Err(flow);
        }
        if let Op::Standard(name) = &instr.op {
            let module = match ctx.standard.get(name) {
                Some(m) => m.clone(),
                None => {
                    let scope = crate::stdlib::module(name).map_err(|f| Flow::Fail(f, at))?;
                    let module = Value::Module(scope);
                    ctx.standard.insert(name.clone(), module.clone());
                    module
                }
            };
            frame.stack.push(module);
            continue;
        }
        if let Op::File(spec) = &instr.op {
            let module = import_file(ctx, spec, program, depth + frame_count, at)?;
            frame.stack.push(module);
            continue;
        }
        if let Op::Try(t) = &instr.op {
            let scope = frame.env.clone();
            let inside = depth + frame_count;
            let region = |ctx: &mut Ctx, index: usize, caught: Option<(&str, Value)>| -> Result<(), Flow> {
                if inside >= MAX_FRAMES {
                    return Err(Flow::Fail(Fail::Limit("VM call frame limit exceeded".into()), at));
                }
                let env = Env::new(Some(scope.clone()));
                if let Some((name, value)) = caught {
                    env.define(name, value, false).map_err(|f| Flow::Fail(f, at))?;
                }
                exec(ctx, Frame { chunk: index, ip: 0, env, stack: Vec::new(), arguments: Vec::new(), call_site: (0, 0), unit: program, site_unit: program, result_env: None }, inside).map(|_| ())
            };
            let mut result = region(ctx, t.body, None);
            if let (Err(Flow::Fail(fail, pos)), Some(handler)) = (&result, t.handler) {
                // errors and thrown values are catchable; budget errors and unsupported features never are
                let caught = match fail {
                    Fail::Thrown(v) => Some(v.clone()),
                    Fail::Error(m) => {
                        let source = ctx.failure_source.clone().unwrap_or_else(|| program.source.clone());
                        Some(Value::str(&if source.is_empty() { format!("{}:{}: {}", pos.0, pos.1, m) } else { format!("{}:{}:{}: {}", source, pos.0, pos.1, m) }))
                    }
                    Fail::Limit(_) | Fail::Unsupported(_) => None,
                };
                if let Some(value) = caught {
                    ctx.failure_source = None; // the failure is handled
                    ctx.calls.clear();
                    result = region(ctx, handler, Some((t.name.as_deref().unwrap_or(""), value)));
                }
            }
            if let Some(fin) = t.fin {
                // `finally` also runs while an error, return, break or continue passes through, but not when the
                // instruction budget is spent (the reference skips it too) and not for unsupported features
                let stopping = matches!(&result, Err(Flow::Fail(Fail::Unsupported(_), _)));
                if ctx.remaining != 0 && !stopping {
                    // a failure that is still travelling keeps its own source file while `finally` runs
                    let travelling = ctx.failure_source.take();
                    let calls = std::mem::take(&mut ctx.calls);
                    match region(ctx, fin, None) {
                        Err(flow) => result = Err(flow),
                        Ok(()) => {
                            ctx.failure_source = travelling;
                            ctx.calls = calls;
                        }
                    }
                }
            }
            match result {
                Ok(()) => continue,
                Err(flow @ (Flow::Break | Flow::Continue)) => match t.targets {
                    None => return Err(flow),
                    Some((start, finish, leave)) => {
                        for _ in 0..leave {
                            match frame.env.parent.clone() {
                                Some(p) => frame.env = p,
                                None => return Err(Flow::Fail(Fail::Error("invalid bytecode: LEAVE without ENTER".into()), at)),
                            }
                        }
                        frame.ip = if matches!(flow, Flow::Break) { finish } else { start };
                        continue;
                    }
                },
                Err(Flow::Return(v)) => {
                    if chunk.region {
                        return Err(Flow::Return(v));
                    }
                    let v = check_result(chunk, v, frame.result_env.as_ref().unwrap_or(&frame.env)).map_err(|f| {
                        ctx.unit = frame.site_unit;
                        ctx.at_call = true;
                        Flow::Fail(f, frame.call_site)
                    })?;
                    frames.pop();
                    match frames.last_mut() {
                        Some(caller) => caller.stack.push(v),
                        None => return Ok(v),
                    }
                    continue;
                }
                Err(fail) => return Err(fail),
            }
        }
        let call = match &instr.op {
            Op::Call(n) => Some((*n, &[][..])),
            _ if asks => Some((0, &[][..])),
            Op::Named(n, names) => Some((*n, names.as_slice())),
            _ => None,
        };
        if let Some((n, names)) = call {
            let mut named = pop_many(&mut frame.stack, names.len()).map_err(|f| Flow::Fail(f, at))?;
            let mut args = pop_many(&mut frame.stack, n).map_err(|f| Flow::Fail(f, at))?;
            let mut fun = pop(&mut frame.stack).map_err(|f| Flow::Fail(f, at))?;
            // collections.sorted(xs, key, reverse) is xs.sort(key, reverse) for everything that can be walked
            if !args.is_empty() && args.len() + names.len() > 1 && matches!(&fun, Value::Builtin(name) if name.to_string() == "std.collections.sorted") {
                let value = match args.remove(0) {
                    Value::Written(w) => w.0.clone(),
                    other => other,
                };
                let items = crate::stdlib::sequence("std.collections.sorted", &value).map_err(|f| Flow::Fail(f, at))?;
                fun = Value::Method(Rc::new(crate::methods::Method { value: Value::List(Rc::new(items)), name: "sort" }));
            }
            if !matches!(fun, Value::Closure(_) | Value::Record(_)) {
                for given in args.iter_mut().chain(named.iter_mut()) {
                    if let Value::Written(w) = given {
                        *given = w.0.clone();
                    }
                }
            }
            match fun {
                Value::Closure(c) => {
                    if depth + frames.len() >= MAX_FRAMES {
                        return Err(Flow::Fail(Fail::Limit("VM call frame limit exceeded".into()), at));
                    }
                    let frame = closure_frame(&c, args, &names, named, at, program)?;
                    frames.push(frame);
                    continue;
                }
                Value::Record(r) => {
                    let result = construct(ctx, &r, args, &names, named, depth + frames.len(), at)?;
                    frame_stack(frames).push(result);
                    continue;
                }
                Value::Method(m) => {
                    let args = crate::methods::placed(&m, args, &names, named).map_err(|f| Flow::Fail(f, at))?;
                    let inner = depth + frames.len();
                    let mut stopped = None;
                    // an error inside a function of the program keeps its own place
                    let mut ask = |f: &Value, given: Vec<Value>| call_value(ctx, f, given, inner, at, program).map_err(|flow| {
                        stopped = Some(flow);
                        Fail::Error(String::new())
                    });
                    let result = crate::methods::call(&m, &args, &mut ask);
                    let result = match (result, stopped) {
                        (_, Some(flow)) => return Err(flow),
                        (Err(f), None) => return Err(Flow::Fail(f, at)),
                        (Ok(v), None) => v,
                    };
                    ctx.unit = program;
                    frame_stack(frames).push(result);
                    continue;
                }
                Value::Bound(_) if !names.is_empty() => return Err(Flow::Fail(Fail::Error("named arguments require a YumiScript function".into()), at)),
                Value::Bound(b) => {
                    let result = crate::buffers::call_method(&b.buffer, &b.method, &args).map_err(|f| Flow::Fail(f, at))?;
                    frame_stack(frames).push(result);
                    continue;
                }
                Value::Builtin(name) if name.to_string() == "print" && names.len() == 1 && names[0] == "end" => {
                    let result = builtins::print(&args, &named[0], &mut *ctx.out).map_err(|f| Flow::Fail(f, at))?;
                    frame_stack(frames).push(result);
                    continue;
                }
                Value::Builtin(name) if name.to_string() == "std.json.load" || name.to_string() == "std.json.parse" && args.len() + names.len() > 1 => {
                    let result = parse_shaped(ctx, &name.to_string(), args, names, named, depth + frames.len(), at)?;
                    frame_stack(frames).push(result);
                    continue;
                }
                Value::Builtin(name) if !names.is_empty() && name.to_string() == "std.files.read_text" => {
                    let mut slots: Vec<Option<Value>> = args.into_iter().map(Some).collect();
                    slots.resize(slots.len().max(2), None);
                    for (key, value) in names.iter().zip(named) {
                        match ["path", "limit"].iter().position(|n| n == key) {
                            Some(i) if slots[i].is_none() => slots[i] = Some(value),
                            _ => return Err(Flow::Fail(Fail::Error(format!("std.files.read_text: unexpected argument {}", key)), at)),
                        }
                    }
                    if slots[0].is_none() {
                        return Err(Flow::Fail(Fail::Error("std.files.read_text: missing argument path".into()), at));
                    }
                    let given: Vec<Value> = slots.into_iter().map(|v| v.unwrap_or(Value::Null)).collect();
                    let result = builtins::call(name, &given, &mut *ctx.out).map_err(|f| Flow::Fail(f, at))?;
                    frame_stack(frames).push(result);
                    continue;
                }
                Value::Builtin(_) if !names.is_empty() => return Err(Flow::Fail(Fail::Error("named arguments require a YumiScript function".into()), at)),
                Value::Builtin(name) => {
                    let result = builtins::call(name, &args, &mut *ctx.out).map_err(|f| Flow::Fail(f, at))?;
                    frame_stack(frames).push(result);
                    continue;
                }
                _ => return Err(Flow::Fail(Fail::Error("value is not callable".into()), at)),
            }
        }
        if let Some(v) = value.take() {
            if matches!(instr.op, Op::Halt) {
                return Ok(Value::Null);
            }
            frames.pop();
            match frames.last_mut() {
                Some(caller) => caller.stack.push(v),
                None => return Ok(v),
            }
        }
    }
    Ok(Value::Null)
}

/// The frame of a call of a function of the program.
fn closure_frame(c: &Closure, args: Vec<Value>, names: &[String], named: Vec<Value>, at: (u32, u32), program: Unit) -> Result<Frame, Flow> {
    let callee = &c.unit.chunks[c.chunk];
    if args.len() > callee.params.len() {
        return Err(Flow::Fail(Fail::Error(format!("{} expects at most {} arguments", callee.name, callee.params.len())), at));
    }
    let scope = Env::new(Some(c.scope.clone()));
    let mut arguments: Vec<Option<Value>> = args.into_iter().map(Some).collect();
    arguments.resize(callee.params.len(), None);
    for (name, value) in names.iter().zip(named) {
        let Some(slot) = callee.params.iter().position(|p| p == name) else {
            return Err(Flow::Fail(Fail::Error(format!("{}: unknown argument {}", callee.name, name)), at));
        };
        if arguments[slot].is_some() {
            return Err(Flow::Fail(Fail::Error(format!("{}: duplicate argument {}", callee.name, name)), at));
        }
        arguments[slot] = Some(value);
    }
    let first_is_param = matches!(callee.code.first().map(|i| &i.op), Some(Op::Param(..)));
    if !callee.params.is_empty() && !first_is_param {
        for (i, name) in callee.params.iter().enumerate() {
            match &arguments[i] {
                Some(v) => scope.define_typed(name, v.clone(), false, callee.param_types[i].clone()).map_err(|f| Flow::Fail(f, at))?,
                None => return Err(Flow::Fail(Fail::Error(format!("{}: missing argument {}", callee.name, name)), at)),
            }
        }
    }
    Ok(Frame { chunk: c.chunk, ip: 0, env: scope, stack: Vec::new(), arguments, call_site: at, unit: c.unit, site_unit: program, result_env: Some(c.scope.clone()) })
}

/// Call a value from inside a built-in method (`xs.map(f)`).
fn call_value(ctx: &mut Ctx, f: &Value, args: Vec<Value>, depth: usize, at: (u32, u32), program: Unit) -> Result<Value, Flow> {
    let fail = |f: Fail| Flow::Fail(f, at);
    match f {
        Value::Closure(c) => {
            if depth >= MAX_FRAMES {
                return Err(fail(Fail::Limit("VM call frame limit exceeded".into())));
            }
            let frame = closure_frame(c, args, &[], Vec::new(), at, program)?;
            exec(ctx, frame, depth)
        }
        Value::Record(r) => construct(ctx, r, args, &[], Vec::new(), depth, at),
        Value::Bound(b) => crate::buffers::call_method(&b.buffer, &b.method, &args).map_err(fail),
        Value::Builtin(name) => builtins::call(name, &args, &mut *ctx.out).map_err(fail),
        _ => Err(fail(Fail::Error("value is not callable".into()))),
    }
}

/// Errors found while binding arguments or checking a result belong to the call site, like in the reference.
fn at_call_site(f: Fail) -> Fail {
    match f {
        Fail::Error(m) => Fail::Limit(format!("\u{0}site\u{0}{}", m)),
        other => other,
    }
}

fn check_result(chunk: &Chunk, value: Value, env: &Env) -> Rt<Value> {
    match &chunk.result {
        Some(t) => types::check(t, value, &format!("{} return", chunk.name), env),
        None => Ok(types::plain(value)),
    }
}

/// Call a class or struct: bind the arguments to its fields, evaluating defaults in order, and check every field.
fn construct(ctx: &mut Ctx, record: &Rc<RecordType>, args: Vec<Value>, names: &[String], named: Vec<Value>, depth: usize, at: (u32, u32)) -> Result<Value, Flow> {
    let fail = |m: String| Flow::Fail(Fail::Error(m), at);
    let field_count = record.fields.len();
    if matches!(record.kind, Kind::Abstract | Kind::Interface) {
        return Err(fail(format!("cannot construct {} {}", record.kind.name(), record.name)));
    }
    if args.len() > record.given {
        return Err(fail(format!("{}: too many constructor arguments", record.name)));
    }
    if let Some(at) = record.fields[..args.len()].iter().position(|f| record.closed(f)) {
        let field = &record.fields[at];
        let more = record.fields[at + 1..record.given].iter().find(|f| !record.closed(f)).map_or(String::new(), |f| format!("; give {} by name", f.name));
        return Err(fail(format!("{}: argument {} would go into {}, which is private in {}{}", record.name, at + 1, field.name, field.owner.name, more)));
    }
    let mut values: Vec<Option<Value>> = vec![None; field_count];
    for (slot, value) in values.iter_mut().zip(args) {
        *slot = Some(value);
    }
    // a repeated keyword keeps its last value, as the reference builds a dict of keyword arguments
    let mut keywords: Vec<(&String, Value)> = Vec::new();
    for (key, value) in names.iter().zip(named) {
        match keywords.iter_mut().find(|(k, _)| *k == key) {
            Some(slot) => slot.1 = value,
            None => keywords.push((key, value)),
        }
    }
    for (key, value) in keywords {
        match record.fields.iter().position(|f| &f.name == key) {
            Some(i) if values[i].is_none() && i < record.given && !record.closed(&record.fields[i]) => values[i] = Some(value),
            _ => return Err(fail(format!("invalid constructor argument: {}", key))),
        }
    }
    make_object(ctx, record, values, depth, at)
}

/// `json.parse(text, Class, extra = false)` and `json.load(path, Class, extra = false, limit = null)` (docs/yep/YEP-0026-classes.md).
fn parse_shaped(ctx: &mut Ctx, name: &str, args: Vec<Value>, names: &[String], named: Vec<Value>, depth: usize, at: (u32, u32)) -> Result<Value, Flow> {
    let from_file = name == "std.json.load";
    let fail = |m: String| Flow::Fail(Fail::Error(m), at);
    let mut slots: Vec<Option<Value>> = args.into_iter().map(Some).collect();
    let most = if from_file { 4 } else { 3 };
    if slots.len() > most {
        return Err(fail(format!("{}: expected at most {} arguments", name, most)));
    }
    slots.resize(4, None);
    for (key, value) in names.iter().zip(named) {
        match [if from_file { "path" } else { "text" }, "shape", "extra", if from_file { "limit" } else { "" }].iter().position(|n| n == key) {
            Some(i) if slots[i].is_none() => slots[i] = Some(value),
            _ => return Err(fail(format!("{}: unexpected argument {}", name, key))),
        }
    }
    let limit = slots[3].take().unwrap_or(Value::Null);
    let extra = slots[2].take().is_some_and(|v| v.truthy());
    let shape = slots[1].take().unwrap_or(Value::Null);
    let Some(Value::Str(mut text)) = slots[0].take() else { return Err(Flow::Fail(Fail::Unsupported(format!("{}: argument that is not text", name)), at)) };
    let mut name = name.to_string();
    if from_file {
        let path = text.clone();
        if let Value::Str(inside) = crate::stdlib::json_file(&name, &path, limit).map_err(|f| Flow::Fail(f, at))? {
            text = inside;
        }
        name = format!("{}: {}", name, path);
    }
    let name = name.as_str();
    let value = crate::jsonvalue::parse(name, &text).map_err(|f| Flow::Fail(f, at))?;
    if matches!(shape, Value::Null) {
        return Ok(value);
    }
    let mut make = |record: &Rc<RecordType>, values: Vec<Option<Value>>| make_object(ctx, record, values, depth, at);
    crate::shaped::read(value, &shape, extra, &mut make).map_err(|stop| match stop {
        crate::shaped::Stop::Text(text) => fail(format!("{}: {}", name, text)),
        crate::shaped::Stop::Flow(flow) => flow,
    })
}

/// The object: what is `None` in `values` is worked out from the top.
fn make_object(ctx: &mut Ctx, record: &Rc<RecordType>, mut values: Vec<Option<Value>>, depth: usize, at: (u32, u32)) -> Result<Value, Flow> {
    let fail = |m: String| Flow::Fail(Fail::Error(m), at);
    let mut resolved: Vec<Value> = Vec::with_capacity(record.fields.len());
    for (i, field) in record.fields.iter().enumerate() {
        let value = match values[i].take() {
            Some(v) => v,
            None => match field.default {
                Some(chunk) => {
                    let scope = Env::new(Some(field.owner.env.clone()));
                    for (earlier, item) in record.fields.iter().zip(&resolved) {
                        scope.define(&earlier.name, item.clone(), false).map_err(|f| Flow::Fail(f, at))?;
                    }
                    exec(ctx, Frame { chunk, ip: 0, env: scope, stack: Vec::new(), arguments: Vec::new(), call_site: (0, 0), unit: field.owner.unit, site_unit: ctx.unit, result_env: None }, depth)?
                }
                None => return Err(fail(format!("{}: missing argument {}", record.name, field.name))),
            },
        };
        let value = match &field.ty {
            Some(t) => types::check(t, value, &field.name, &field.owner.env).map_err(|f| Flow::Fail(f, at))?,
            None => types::plain(value),
        };
        resolved.push(value);
    }
    Ok(Value::Object(Rc::new(Instance { record: record.clone(), fields: RefCell::new(resolved) })))
}

fn frame_stack(frames: &mut [Frame]) -> &mut Vec<Value> {
    &mut frames.last_mut().expect("a running frame").stack
}

// ---------------------------------------------------------------------------------------------------------------------
// Imports of other `.yus` files. Same rules as `Loader` in `yumiscript_core/runtime.py`: the path is relative to the
// importing file, must end in `.yus` or `.yumiscript`, is resolved (symlinks, `..`), a module runs once and later imports share its
// scope, a module that is still loading cannot be imported again, and a failed load is not cached.
// ---------------------------------------------------------------------------------------------------------------------

/// Like Python's `Path.resolve()` without `strict`: symlinks and `..` are resolved as far as the path exists, the rest is
/// joined and normalised textually.
pub fn resolve(path: &std::path::Path) -> std::path::PathBuf {
    use std::path::{Component, PathBuf};
    let absolute = if path.is_absolute() { path.to_path_buf() } else { std::env::current_dir().unwrap_or_default().join(path) };
    let mut tail: Vec<std::ffi::OsString> = Vec::new();
    let mut head = absolute;
    loop {
        if let Ok(real) = std::fs::canonicalize(&head) {
            let mut out = real;
            for part in tail.into_iter().rev() {
                if part == ".." {
                    out.pop();
                } else if part != "." {
                    out.push(part);
                }
            }
            return out;
        }
        match head.components().next_back() {
            Some(Component::Normal(name)) => tail.push(name.to_os_string()),
            Some(Component::ParentDir) => tail.push("..".into()),
            Some(Component::CurDir) => {}
            _ => {
                let mut out = PathBuf::from("/");
                for part in tail.into_iter().rev() {
                    if part == ".." {
                        out.pop();
                    } else {
                        out.push(part);
                    }
                }
                return out;
            }
        }
        if !head.pop() {
            return head;
        }
    }
}

/// Python's `str(OSError)` for the file errors a module read can hit: `[Errno 2] No such file or directory: '/x.yumiscript'`.
pub(crate) fn os_message(error: &std::io::Error, path: &std::path::Path) -> String {
    let text = error.to_string();
    let reason = text.split(" (os error").next().unwrap_or(&text).to_string();
    let shown = path.to_string_lossy();
    let quoted = if shown.contains('\'') && !shown.contains('"') { format!("\"{}\"", shown) } else { format!("'{}'", shown.replace('\\', "\\\\").replace('\'', "\\'")) };
    match error.raw_os_error() {
        Some(code) => format!("[Errno {}] {}: {}", code, reason, quoted),
        None => reason,
    }
}

/// `Path(spec).suffix` as Python computes it.
fn suffix(spec: &str) -> &str {
    let name = spec.split('/').filter(|p| !p.is_empty() && *p != ".").next_back().unwrap_or("");
    match name.rfind('.') {
        Some(i) if i > 0 && i + 1 < name.len() => &name[i..],
        _ => "",
    }
}

/// Modules linked into a built program (`yumiscript build`): resolved path -> bytecode. A linked module is used instead of
/// reading the source from disk, so a built compiler runs without its sources.
static EMBEDDED: std::sync::OnceLock<std::collections::HashMap<std::path::PathBuf, Vec<u8>>> = std::sync::OnceLock::new();

pub fn set_embedded(modules: std::collections::HashMap<std::path::PathBuf, Vec<u8>>) {
    let _ = EMBEDDED.set(modules);
}

fn import_file(ctx: &mut Ctx, spec: &str, from: Unit, depth: usize, at: (u32, u32)) -> Result<Value, Flow> {
    use std::path::{Path, PathBuf};
    let fail = |m: String| Flow::Fail(Fail::Error(m), at);
    let bytes = spec.as_bytes();
    let anchored = spec.starts_with('/') || (bytes.len() >= 2 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':');
    if spec.is_empty() || spec.contains('\0') || !matches!(suffix(spec), ".yus") || anchored || spec.contains('\\') {
        return Err(fail("expected a relative .yus path with / separators".into()));
    }
    let directory: PathBuf = if !from.source.is_empty() && Path::new(&from.source).is_absolute() {
        Path::new(&from.source).parent().map(Path::to_path_buf).unwrap_or_default()
    } else {
        std::env::current_dir().unwrap_or_default()
    };
    let path = resolve(&directory.join(spec));
    if let Some(module) = ctx.modules.get(&path) {
        return Ok(module.clone());
    }
    if ctx.active.contains(&path) {
        let names: Vec<String> = ctx.active.iter().chain(std::iter::once(&path)).map(|p| p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()).collect();
        return Err(fail(format!("circular import: {}", names.join(" -> "))));
    }
    let name = path.to_string_lossy().into_owned();
    let too_deep = || Flow::Fail(Fail::Limit("VM call frame limit exceeded".into()), at);
    let bytes = if let Some(linked) = EMBEDDED.get().and_then(|m| m.get(&path)) {
        if depth >= MAX_FRAMES {
            return Err(too_deep());
        }
        linked.clone()
    } else {
        let source = match std::fs::read(&path) {
            Ok(raw) => match String::from_utf8(raw) {
                Ok(text) => text,
                Err(e) => return Err(fail(format!("'utf-8' codec can't decode byte 0x{:02x} in position {}: invalid utf-8", e.as_bytes()[e.utf8_error().valid_up_to()], e.utf8_error().valid_up_to()))),
            },
            Err(e) => return Err(fail(os_message(&e, &path))),
        };
        // text mode reads: \r\n and a lone \r become \n
        let source = if source.contains('\r') { source.replace("\r\n", "\n").replace('\r', "\n") } else { source };
        if depth >= MAX_FRAMES {
            return Err(too_deep());
        }
        match crate::compiler::compile(&source, &name) {
            Ok(b) => b,
            Err(e) if e.line == 0 => return Err(fail(e.detail)),
            Err(e) => {
                ctx.failure_source = Some(name);
                return Err(Flow::Fail(Fail::Error(e.detail), (e.line, e.col)));
            }
        }
    };
    let program = match crate::driver::load_ybc(&bytes) {
        Ok(p) => p,
        Err(m) => return Err(fail(m)),
    };
    let unit: Unit = Box::leak(Box::new(program));
    let scope = Env::new(Some(ctx.root.clone()));
    ctx.active.push(path.clone());
    let frame = Frame { chunk: 0, ip: 0, env: scope.clone(), stack: Vec::new(), arguments: Vec::new(), call_site: (0, 0), unit, site_unit: unit, result_env: None };
    let outcome = exec(ctx, frame, depth);
    ctx.active.pop();
    match outcome {
        Ok(_) => {
            let module = Value::Module(scope);
            ctx.modules.insert(path, module.clone());
            Ok(module)
        }
        Err(flow @ Flow::Fail(..)) => Err(flow),
        Err(_) => Err(fail("invalid bytecode: return, break or continue outside a function or loop".into())),
    }
}
