//! Bytecode compiler: walks the AST and emits YBC v3 exactly as `Builder` in `yumiscript_core/bytecode.py` does (same
//! instructions, same chunk order, same positions), then writes the payload with Python's `json.dumps` formatting, so
//! a program compiled here is byte-for-byte the program the reference compiler writes.
use crate::lexer::SourceError;
use crate::parser::{self, Kind, Lit, Node, Params, Part, Pos};
use crate::types::Type;
use num_bigint::BigInt;
use num_traits::Signed;
use std::cell::Cell;
use std::collections::{HashMap, HashSet};
use std::fmt::Write;
use std::rc::Rc;

pub const MAGIC: &[u8] = b"YUMISCBC\x03\n";
use crate::vm::{MAX_BYTES, MAX_CHUNKS, MAX_INSNS};

#[derive(Clone)]
struct Label(Rc<Cell<Option<usize>>>);

impl Label {
    fn new() -> Label {
        Label(Rc::new(Cell::new(None)))
    }
}

/// An instruction operand: JSON-like, with jump targets that are filled in once the chunk is complete.
#[derive(Clone)]
enum A {
    Null,
    Bool(bool),
    Int(i64),
    Big(BigInt),
    Float(f64),
    Str(String),
    List(Vec<A>),
    Label(Label),
}

struct Instr {
    op: &'static str,
    arg: A,
    line: u32,
    col: u32,
}

struct Chunk {
    name: String,
    params: Vec<(String, A)>,
    result: A,
    code: Vec<Instr>,
    region: bool,
}

struct Loop {
    start: Label,
    finish: Label,
    depth: usize,
}

/// State of the chunk being built (`Builder` in the reference).
struct B {
    index: usize,
    depth: usize,
    loops: Vec<Loop>,
    region: bool,
    /// Does the function promise list[float]?
    floats: bool,
}

struct Cx {
    chunks: Vec<Chunk>,
    facts: Facts,
}

/// What a file says about places that take list[float] (docs/yep/YEP-0027-whole-numbers-for-float.md): a call, an
/// assignment or a result that writes a list there marks it, and only such a one. The same rule as `Facts` in the reference.
#[derive(Default)]
struct Facts {
    /// name -> has one of that name a parameter or a field that takes list[float]?
    functions: HashMap<String, bool>,
    /// names that hold values
    variables: HashSet<String>,
    /// variables that take list[float]
    lists: HashSet<String>,
    /// names of modules of the library
    library: HashSet<String>,
}

fn takes_floats(t: &Option<Type>) -> bool {
    t.as_ref().is_some_and(Type::takes_floats)
}

/// What a list or a map literal has, without the keys.
fn written_items(node: &Node) -> Option<Vec<&Node>> {
    match &node.kind {
        Kind::List(items) => Some(items.iter().collect()),
        Kind::Map(pairs) => Some(pairs.iter().map(|(_, v)| v).collect()),
        _ => None,
    }
}

/// A list or a map literal in which a whole number may stand, also deeper inside.
fn is_written(node: &Node) -> bool {
    let Some(items) = written_items(node) else { return false };
    items.iter().any(|item| match &item.kind {
        Kind::Literal(lit) => matches!(lit, Lit::Int(_)),
        Kind::List(_) | Kind::Map(_) => is_written(item),
        Kind::Tuple(_) | Kind::Set(_) | Kind::Template(_) | Kind::Lambda { .. } => false,
        _ => true,
    })
}

fn closed(node: &Node) -> bool {
    match written_items(node) {
        Some(items) => items.iter().all(|item| closed(item)),
        None => matches!(node.kind, Kind::Literal(_) | Kind::Tuple(_) | Kind::Set(_) | Kind::Template(_) | Kind::Lambda { .. } | Kind::Unary { .. }),
    }
}

/// Which of the lists and maps inside of a literal are written there too: false none is there, true all that are there, else
/// [number of items, place, its shape, place, its shape, ...]. The others are values that existed before, and those are never converted.
fn written_shape(node: &Node) -> A {
    let items = written_items(node).unwrap_or_default();
    let mut shape = vec![int(items.len())];
    for (at, item) in items.iter().enumerate() {
        if written_items(item).is_some() {
            shape.push(int(at));
            shape.push(written_shape(item));
        }
    }
    if shape.len() == 1 || closed(node) {
        return A::Bool(shape.len() > 1);
    }
    A::List(shape)
}

impl Facts {
    fn callee(&mut self, name: &str, takes: bool) {
        *self.functions.entry(name.to_string()).or_insert(false) |= takes;
    }

    fn params(&mut self, params: &Params) {
        self.variables.extend(params.names.iter().map(|(k, _)| k.clone()));
        for (_, value) in &params.defaults {
            self.look(value);
        }
    }

    fn all<'a>(&mut self, nodes: impl IntoIterator<Item = &'a Node>) {
        for node in nodes {
            self.look(node);
        }
    }

    fn look(&mut self, node: &Node) {
        match &node.kind {
            Kind::Fn { name, params, body, .. } => {
                self.callee(name, params.names.iter().any(|(_, t)| takes_floats(t)));
                self.params(params);
                self.all(body);
            }
            Kind::Lambda { params, body, .. } => {
                self.params(params);
                self.all(body);
            }
            Kind::Record(r) => {
                // the fields of the parent may stand in another file
                self.callee(&r.name, r.parent.is_some() || r.params.names.iter().any(|(_, t)| takes_floats(t)));
                self.all(r.params.defaults.iter().map(|(_, value)| value));
                for method in &r.methods {
                    self.params(&method.params);
                    self.all(method.body.iter().flatten());
                }
                self.all(r.own.iter().map(|(_, _, _, value)| value));
            }
            Kind::Declare { name, value, annotation, .. } => {
                self.variables.insert(name.clone());
                if takes_floats(annotation) {
                    self.lists.insert(name.clone());
                }
                self.look(value);
            }
            Kind::StdImport { alias, .. } => {
                self.library.insert(alias.clone());
            }
            Kind::For { name, seq, body, place } => {
                self.variables.insert(name.clone());
                self.variables.extend(place.iter().cloned());
                self.look(seq);
                self.all(body);
            }
            Kind::Try { body, name, handler, fin } => {
                self.variables.extend(name.iter().cloned());
                self.all(body.iter().chain(handler.iter().flatten()).chain(fin.iter().flatten()));
            }
            Kind::IndexAssign { keys, value, .. } => self.all(keys.iter().chain([&**value])),
            Kind::FieldIndexAssign { target, keys, value, .. } => self.all([&**target].into_iter().chain(keys).chain([&**value])),
            Kind::Assign { value, .. } | Kind::Expr(value) | Kind::Throw(value) => self.look(value),
            Kind::If { cond, yes, no } => self.all([&**cond].into_iter().chain(yes).chain(no)),
            Kind::While { cond, body } => self.all([&**cond].into_iter().chain(body)),
            Kind::MemberAssign { target, value, .. } => self.all([&**target, &**value]),
            Kind::Match { subject, arms, default } => {
                self.look(subject);
                for arm in arms {
                    self.all(arm.patterns.iter().chain(&arm.condition).chain(&arm.body));
                }
                self.all(default);
            }
            Kind::Return(value) => self.all(value.iter().map(|v| &**v)),
            Kind::Template(parts) => {
                for part in parts {
                    if let Part::Expr(e) = part {
                        self.look(e);
                    }
                }
            }
            Kind::List(items) | Kind::Tuple(items) | Kind::Set(items) | Kind::Group(items) => self.all(items),
            Kind::Map(pairs) => self.all(pairs.iter().flat_map(|(k, v)| [k, v])),
            Kind::Member { object, .. } => self.look(object),
            Kind::Index { object, index } => self.all([&**object, &**index]),
            Kind::Choose { cond, yes, no } => self.all([&**cond, &**yes, &**no]),
            Kind::Once { value, body, .. } => self.all([&**value, &**body]),
            Kind::Change { hidden, call, store } => self.all(hidden.iter().chain([&**call, &**store])),
            Kind::Call { callee, args } => self.all([&**callee].into_iter().chain(args)),
            Kind::NamedCall { callee, args, named } => self.all([&**callee].into_iter().chain(args).chain(named.iter().map(|(_, v)| v))),
            Kind::Unary { operand, .. } => self.look(operand),
            Kind::Binary { left, right, .. } => self.all([&**left, &**right]),
            Kind::Is { value, .. } => self.look(value),
            Kind::Import { .. } | Kind::PkgImport { .. } | Kind::Enum { .. } | Kind::Break | Kind::Continue | Kind::Literal(_) | Kind::Name(_) | Kind::Super(_) => {}
        }
    }

    /// May the function that is called here have a place for list[float]?
    fn takes(&self, callee: &Node) -> bool {
        match &callee.kind {
            Kind::Name(name) => self.variables.contains(name) || self.functions.get(name).copied().unwrap_or(false),
            Kind::Member { object, name } => {
                let library = matches!(&object.kind, Kind::Name(base) if self.library.contains(base) && !self.variables.contains(base));
                !library && !crate::methods::is_name(name)
            }
            _ => true,
        }
    }
}

fn encode_type(t: &Option<Type>) -> A {
    match t {
        None => A::Null,
        Some(t) => encode(t),
    }
}

fn encode(t: &Type) -> A {
    let pair = |name: &str, args: Vec<A>| A::List(vec![A::Str(name.into()), A::List(args)]);
    match t {
        Type::Int => pair("int", vec![]),
        Type::Float => pair("float", vec![]),
        Type::Str => pair("str", vec![]),
        Type::Bool => pair("bool", vec![]),
        Type::Null => pair("null", vec![]),
        Type::Any => pair("any", vec![]),
        Type::List(x) => pair("list", vec![encode(x)]),
        Type::Tuple(x) => pair("tuple", vec![encode(x)]),
        Type::Set(x) => pair("set", vec![encode(x)]),
        Type::Map(k, v) => pair("map", vec![encode(k), encode(v)]),
        Type::Union(items) => pair("union", items.iter().map(encode).collect()),
        Type::Nominal(name) => pair("nominal", vec![A::Str(name.clone())]),
    }
}

fn int(n: usize) -> A {
    A::Int(n as i64)
}

fn names(items: impl Iterator<Item = String>) -> A {
    A::List(items.map(A::Str).collect())
}

impl Cx {
    /// Start a chunk; its index is its place in the table, fixed at creation like in the reference.
    fn begin(&mut self, name: &str, params: Vec<(String, A)>, result: A, region: bool) -> B {
        self.chunks.push(Chunk { name: name.to_string(), params, result, code: Vec::new(), region });
        B { index: self.chunks.len() - 1, depth: 0, loops: Vec::new(), region, floats: false }
    }

    fn emit(&mut self, b: &B, op: &'static str, arg: A, pos: Pos) {
        self.chunks[b.index].code.push(Instr { op, arg, line: pos.0, col: pos.1 });
    }

    /// The lists and maps among the values on the stack that are written here: how deep they lie, [depth, shape] when there are lists or maps in them.
    fn written<'a>(&mut self, b: &B, nodes: impl ExactSizeIterator<Item = &'a Node>, pos: Pos) {
        let count = nodes.len();
        let deep: Vec<A> = nodes.enumerate().filter(|(_, node)| is_written(node)).map(|(i, node)| match written_shape(node) {
            A::Bool(false) => int(count - i),
            shape => A::List(vec![int(count - i), shape]),
        }).collect();
        if !deep.is_empty() {
            self.emit(b, "WRITTEN", A::List(deep), pos);
        }
    }

    /// The value on top of the stack for a place that says `spec`.
    fn placed(&mut self, b: &B, value: &Node, spec: &Option<Type>, pos: Pos) {
        if takes_floats(spec) {
            self.written(b, std::iter::once(value), pos);
        }
    }

    fn mark(&mut self, b: &B, label: &Label) {
        label.0.set(Some(self.chunks[b.index].code.len()));
    }

    fn scoped(&mut self, b: &mut B, body: &[Node], pos: Pos) {
        self.emit(b, "ENTER", A::Null, pos);
        b.depth += 1;
        self.statements(b, body);
        b.depth -= 1;
        self.emit(b, "LEAVE", A::Null, pos);
    }

    fn statements(&mut self, b: &mut B, nodes: &[Node]) {
        for node in nodes {
            self.statement(b, node);
            if matches!(node.kind, Kind::Return(_) | Kind::Break | Kind::Continue) {
                break;
            }
        }
    }

    fn function(&mut self, name: &str, params: &Params, body: &[Node], result: &Option<Type>, pos: Pos) -> usize {
        let signature: Vec<(String, A)> = params.names.iter().map(|(k, t)| (k.clone(), encode_type(t))).collect();
        let mut child = self.begin(name, signature.clone(), encode_type(result), false);
        child.floats = takes_floats(result);
        for (index, (key, spec)) in signature.iter().enumerate() {
            let finish = Label::new();
            let default = params.defaults.iter().find(|(k, _)| k == key);
            self.emit(&child, "PARAM", A::List(vec![int(index), A::Label(finish.clone()), A::Bool(default.is_some())]), pos);
            if let Some((_, value)) = default {
                self.expr(&mut child, value);
                self.placed(&child, value, &params.names[index].1, pos);
                self.emit(&child, "DECLARE", A::List(vec![A::Str(key.clone()), A::Bool(false), spec.clone()]), pos);
            }
            self.mark(&child, &finish);
        }
        self.statements(&mut child, body);
        self.emit(&child, "CONST", A::Null, pos);
        self.emit(&child, "RETURN", A::Null, pos);
        child.index
    }

    fn closure(&mut self, b: &B, name: &str, params: &Params, body: &[Node], result: &Option<Type>, pos: Pos) {
        let index = self.function(name, params, body, result, pos);
        self.emit(b, "CLOSURE", int(index), pos);
    }

    fn record(&mut self, b: &B, r: &parser::RecordNode, pos: Pos) {
        let mut fields = Vec::new();
        for (name, spec) in &r.params.names {
            let mut chunk = A::Null;
            if let Some((_, value)) = r.params.defaults.iter().find(|(k, _)| k == name) {
                let mut child = self.begin("<field default>", vec![], A::Null, false);
                self.expr(&mut child, value);
                self.placed(&child, value, spec, pos);
                self.emit(&child, "RETURN", A::Null, pos);
                chunk = int(child.index);
            }
            fields.push(A::List(vec![A::Str(name.clone()), encode_type(spec), chunk]));
        }
        let mut functions = Vec::new();
        for m in &r.methods {
            let chunk = match &m.body {
                Some(body) => int(self.function(&m.name, &m.params, body, &m.result, pos)),
                None => A::Null,
            };
            let spec = A::List(m.params.names.iter().map(|(p, t)| A::List(vec![A::Str(p.clone()), encode_type(t)])).collect());
            let optional = names(m.params.defaults.iter().map(|(k, _)| k.clone()));
            functions.push(A::List(vec![A::Str(m.name.clone()), spec, optional, encode_type(&m.result), chunk]));
        }
        let parent = match &r.parent {
            Some(p) => A::Str(p.clone()),
            None => A::Null,
        };
        let mut arg = vec![A::Str(r.kind.into()), A::Str(r.name.clone()), A::List(fields), parent, names(r.interfaces.iter().cloned()), A::List(functions)];
        let mut own = Vec::new();
        for (name, changes, contract, value) in &r.own {
            let mut child = self.begin("<field default>", vec![], A::Null, false);
            self.expr(&mut child, value);
            self.placed(&child, value, contract, pos);
            self.emit(&child, "RETURN", A::Null, pos);
            own.push(A::List(vec![A::Str(name.clone()), A::Bool(*changes), encode_type(contract), int(child.index)]));
        }
        if !own.is_empty() {
            arg.push(A::List(own));
        }
        self.emit(b, "RECORD", A::List(arg), pos);
    }

    fn protected(&mut self, b: &B, body: &Option<Vec<Node>>, pos: Pos) -> A {
        match body {
            None => A::Null,
            Some(body) => {
                let mut child = self.begin("<protected>", vec![], A::Null, true);
                child.floats = b.floats;
                self.statements(&mut child, body);
                self.emit(&child, "HALT", A::Null, pos);
                int(child.index)
            }
        }
    }

    fn statement(&mut self, b: &mut B, node: &Node) {
        let pos = node.pos;
        match &node.kind {
            Kind::Declare { name, value, mutable, annotation } => {
                self.expr(b, value);
                self.placed(b, value, annotation, pos);
                self.emit(b, "DECLARE", A::List(vec![A::Str(name.clone()), A::Bool(*mutable), encode_type(annotation)]), pos);
            }
            Kind::StdImport { module, alias } | Kind::PkgImport { module, alias } | Kind::Import { path: module, alias } => {
                let op = match &node.kind {
                    Kind::StdImport { .. } => "STANDARD",
                    Kind::Import { .. } => "FILE",
                    _ => "PACKAGE",
                };
                self.emit(b, op, A::Str(module.clone()), pos);
                self.emit(b, "DECLARE", A::List(vec![A::Str(alias.clone()), A::Bool(false), A::Null]), pos);
            }
            Kind::IndexAssign { name, keys, value } => {
                self.emit(b, "MUTABLE", A::Str(name.clone()), pos);
                for key in keys {
                    self.expr(b, key);
                }
                self.expr(b, value);
                self.emit(b, "UPDATE", A::List(vec![A::Str(name.clone()), int(keys.len())]), pos);
            }
            Kind::FieldIndexAssign { target, field, keys, value } => {
                // OBJECT.FIELD[KEYS] = VALUE: a copy of the field is changed and put back; everything is computed before the field is read
                let text = |s: &str| A::Str(s.to_string());
                self.emit(b, "ENTER", A::Null, pos);
                self.expr(b, target);
                self.emit(b, "CHECK_INSTANCE", A::Null, pos);
                self.emit(b, "DECLARE", A::List(vec![text("\u{1}o"), A::Bool(false), A::Null]), pos);
                let mut parts: Vec<String> = (0..keys.len()).map(|i| format!("\u{1}k{}", i)).collect();
                parts.push("\u{1}v".into());
                for (part, name) in keys.iter().chain([&**value]).zip(&parts) {
                    self.expr(b, part);
                    self.emit(b, "DECLARE", A::List(vec![text(name), A::Bool(false), A::Null]), pos);
                }
                self.emit(b, "LOAD", text("\u{1}o"), pos);
                self.emit(b, "MEMBER", text(field), pos);
                self.emit(b, "DECLARE", A::List(vec![text("\u{1}f"), A::Bool(true), A::Null]), pos);
                self.emit(b, "MUTABLE", text("\u{1}f"), pos);
                for name in &parts {
                    self.emit(b, "LOAD", text(name), pos);
                }
                self.emit(b, "UPDATE", A::List(vec![text("\u{1}f"), int(keys.len())]), pos);
                self.emit(b, "LOAD", text("\u{1}o"), pos);
                self.emit(b, "LOAD", text("\u{1}f"), pos);
                self.emit(b, "SET_MEMBER", text(field), pos);
                self.emit(b, "LEAVE", A::Null, pos);
            }
            Kind::Assign { name, value } => {
                if let Kind::Binary { op: "+", left, right } = &value.kind {
                    if let (Kind::Name(l), Kind::Name(r)) = (&left.kind, &right.kind) {
                        if l == name {
                            let arg = A::List(vec![
                                A::Str(name.clone()),
                                A::Str(r.clone()),
                                A::Int(left.pos.0 as i64),
                                A::Int(left.pos.1 as i64),
                                A::Int(right.pos.0 as i64),
                                A::Int(right.pos.1 as i64),
                                A::Int(value.pos.0 as i64),
                                A::Int(value.pos.1 as i64),
                            ]);
                            self.emit(b, "ADD_STORE", arg, pos);
                            return;
                        }
                    }
                }
                self.expr(b, value);
                if self.facts.lists.contains(name) {
                    self.written(b, std::iter::once(&**value), pos);
                }
                self.emit(b, "STORE", A::Str(name.clone()), pos);
            }
            Kind::Expr(e) => {
                self.expr(b, e);
                self.emit(b, "DROP", A::Null, pos);
            }
            Kind::If { cond, yes, no } => {
                let (otherwise, finish) = (Label::new(), Label::new());
                self.expr(b, cond);
                self.emit(b, "JFALSE", A::Label(otherwise.clone()), pos);
                self.scoped(b, yes, pos);
                self.emit(b, "JUMP", A::Label(finish.clone()), pos);
                self.mark(b, &otherwise);
                if !no.is_empty() {
                    self.scoped(b, no, pos);
                }
                self.mark(b, &finish);
            }
            Kind::While { .. } | Kind::For { .. } => {
                let (start, finish, after) = (Label::new(), Label::new(), Label::new());
                let is_for = matches!(node.kind, Kind::For { .. });
                if let Kind::For { seq, place, .. } = &node.kind {
                    self.expr(b, seq);
                    self.emit(b, "ITER", if place.is_some() { A::Bool(true) } else { A::Null }, pos);
                }
                self.mark(b, &start);
                b.loops.push(Loop { start: start.clone(), finish: finish.clone(), depth: b.depth });
                match &node.kind {
                    Kind::While { cond, body } => {
                        self.expr(b, cond);
                        self.emit(b, "JFALSE", A::Label(finish.clone()), pos);
                        self.scoped(b, body, pos);
                    }
                    Kind::For { name, body, place, .. } => {
                        let mut arg = vec![A::Label(after.clone()), A::Str(name.clone())];
                        arg.extend(place.iter().map(|p| A::Str(p.clone())));
                        self.emit(b, "NEXT_BIND", A::List(arg), pos);
                        b.depth += 1;
                        self.statements(b, body);
                        b.depth -= 1;
                        self.emit(b, "LEAVE", A::Null, pos);
                    }
                    _ => unreachable!(),
                }
                b.loops.pop();
                self.emit(b, "JUMP", A::Label(start), pos);
                self.mark(b, &finish);
                if is_for {
                    self.emit(b, "DROP", A::Null, pos);
                }
                self.mark(b, &after);
            }
            Kind::Record(r) => self.record(b, r, pos),
            Kind::Enum { name, members } => {
                self.emit(b, "ENUM", A::List(vec![A::Str(name.clone()), names(members.iter().cloned())]), pos);
            }
            Kind::MemberAssign { target, name, value } => {
                self.expr(b, target);
                self.emit(b, "CHECK_INSTANCE", A::Null, pos);
                self.expr(b, value);
                self.written(b, std::iter::once(&**value), pos);
                self.emit(b, "SET_MEMBER", A::Str(name.clone()), pos);
            }
            Kind::Match { subject, arms, default } => {
                let end = Label::new();
                self.expr(b, subject);
                for arm in arms {
                    let next_arm = Label::new();
                    let fits = Label::new();
                    for (i, pattern) in arm.patterns.iter().enumerate() {
                        self.emit(b, "DUP", A::Null, pos);
                        match &pattern.kind {
                            Kind::Name(name) if crate::types::kind_named(name).is_some() => self.emit(b, "KIND", A::Str(name.clone()), pattern.pos),
                            kind => {
                                self.expr(b, pattern);
                                let op = if matches!(kind, Kind::Literal(_)) { "==" } else { "case" };
                                self.emit(b, "BINARY", A::Str(op.into()), pos);
                            }
                        }
                        if i + 1 == arm.patterns.len() {
                            self.emit(b, "JFALSE", A::Label(next_arm.clone()), pos);
                        } else {
                            let other = Label::new();
                            self.emit(b, "JFALSE", A::Label(other.clone()), pos);
                            self.emit(b, "JUMP", A::Label(fits.clone()), pos);
                            self.mark(b, &other);
                        }
                    }
                    self.mark(b, &fits);
                    if let Some(condition) = &arm.condition {
                        self.expr(b, condition);
                        self.emit(b, "JFALSE", A::Label(next_arm.clone()), pos);
                    }
                    self.emit(b, "DROP", A::Null, pos);
                    self.scoped(b, &arm.body, pos);
                    self.emit(b, "JUMP", A::Label(end.clone()), pos);
                    self.mark(b, &next_arm);
                }
                self.emit(b, "DROP", A::Null, pos);
                self.scoped(b, default, pos);
                self.mark(b, &end);
            }
            Kind::Try { body, name, handler, fin } => {
                let targets = match b.loops.last() {
                    Some(l) => A::List(vec![A::Label(l.start.clone()), A::Label(l.finish.clone()), int(b.depth - l.depth)]),
                    None => A::Null,
                };
                let body = self.protected(b, &Some(body.clone()), pos);
                let handler = self.protected(b, handler, pos);
                let fin = self.protected(b, fin, pos);
                let name = match name {
                    Some(n) => A::Str(n.clone()),
                    None => A::Null,
                };
                self.emit(b, "TRY", A::List(vec![body, name, handler, fin, targets]), pos);
            }
            Kind::Throw(value) => {
                self.expr(b, value);
                self.emit(b, "THROW", A::Null, pos);
            }
            Kind::Break | Kind::Continue => {
                let is_break = matches!(node.kind, Kind::Break);
                let Some(l) = b.loops.last() else {
                    self.emit(b, "SIGNAL", A::Str(if is_break { "break" } else { "continue" }.into()), pos);
                    return;
                };
                let (leave, target) = (b.depth - l.depth, if is_break { l.finish.clone() } else { l.start.clone() });
                for _ in 0..leave {
                    self.emit(b, "LEAVE", A::Null, pos);
                }
                self.emit(b, "JUMP", A::Label(target), pos);
            }
            Kind::Fn { name, params, body, result } => {
                self.closure(b, name, params, body, result, pos);
                self.emit(b, "DECLARE", A::List(vec![A::Str(name.clone()), A::Bool(false), A::Null]), pos);
            }
            Kind::Return(value) => {
                match value {
                    None => self.emit(b, "CONST", A::Null, pos),
                    Some(v) => {
                        self.expr(b, v);
                        if b.floats {
                            self.written(b, std::iter::once(&**v), pos);
                        }
                    }
                }
                if b.region {
                    self.emit(b, "SIGNAL", A::Str("return".into()), pos);
                } else {
                    self.emit(b, "RETURN", A::Null, pos);
                }
            }
            _ => unreachable!("the parser only builds statements here"),
        }
    }

    fn expr(&mut self, b: &mut B, node: &Node) {
        let pos = node.pos;
        match &node.kind {
            Kind::Literal(lit) => {
                let arg = match lit {
                    Lit::Null => A::Null,
                    Lit::Bool(v) => A::Bool(*v),
                    Lit::Int(v) => A::Big(v.clone()),
                    Lit::Float(v) => A::Float(*v),
                    Lit::Str(v) => A::Str(v.clone()),
                };
                self.emit(b, "CONST", arg, pos);
            }
            Kind::Lambda { params, body, result } => self.closure(b, "<lambda>", params, body, result, pos),
            Kind::Template(parts) => {
                for part in parts {
                    match part {
                        Part::Text(text) => self.emit(b, "CONST", A::Str(text.clone()), pos),
                        Part::Expr(e) => {
                            self.expr(b, e);
                            self.emit(b, "TEXT", A::Null, pos);
                        }
                    }
                }
                self.emit(b, "JOIN", int(parts.len()), pos);
            }
            Kind::Name(name) => self.emit(b, "LOAD", A::Str(name.clone()), pos),
            Kind::List(items) | Kind::Tuple(items) | Kind::Set(items) => {
                for item in items {
                    self.expr(b, item);
                }
                let op = match node.kind {
                    Kind::List(_) => "LIST",
                    Kind::Tuple(_) => "TUPLE",
                    _ => "SET",
                };
                self.emit(b, op, int(items.len()), pos);
            }
            Kind::Map(pairs) => {
                self.emit(b, "MAP", A::Null, pos);
                for (key, value) in pairs {
                    self.expr(b, key);
                    self.expr(b, value);
                    self.emit(b, "PAIR", A::Null, pos);
                }
            }
            Kind::Member { object, name } => {
                self.expr(b, object);
                self.emit(b, "MEMBER", A::Str(name.clone()), pos);
            }
            Kind::Index { object, index } => {
                self.expr(b, object);
                self.expr(b, index);
                self.emit(b, "INDEX", A::Null, pos);
            }
            Kind::Call { callee, args } => {
                self.expr(b, callee);
                self.emit(b, "CHECK_CALL", A::Null, pos);
                for a in args {
                    self.expr(b, a);
                }
                if self.facts.takes(callee) {
                    self.written(b, args.iter(), pos);
                }
                self.emit(b, "CALL", int(args.len()), pos);
            }
            Kind::NamedCall { callee, args, named } => {
                self.expr(b, callee);
                self.emit(b, "CHECK_CALL", A::Null, pos);
                for a in args {
                    self.expr(b, a);
                }
                self.emit(b, "CHECK_NAMED", int(args.len()), pos);
                for (_, a) in named {
                    self.expr(b, a);
                }
                if self.facts.takes(callee) {
                    let all: Vec<&Node> = args.iter().chain(named.iter().map(|(_, a)| a)).collect();
                    self.written(b, all.into_iter(), pos);
                }
                self.emit(b, "NAMED", A::List(vec![int(args.len()), names(named.iter().map(|(k, _)| k.clone()))]), pos);
            }
            Kind::Choose { cond, yes, no } => {
                let (other, end) = (Label::new(), Label::new());
                self.expr(b, cond);
                self.emit(b, "JFALSE", A::Label(other.clone()), pos);
                self.expr(b, yes);
                self.emit(b, "JUMP", A::Label(end.clone()), pos);
                self.mark(b, &other);
                self.expr(b, no);
                self.mark(b, &end);
            }
            Kind::Once { name, value, body } => {
                self.emit(b, "ENTER", A::Null, pos);
                self.expr(b, value);
                self.emit(b, "DECLARE", A::List(vec![A::Str(name.clone()), A::Bool(false), A::Null]), pos);
                self.expr(b, body);
                self.emit(b, "LEAVE", A::Null, pos);
            }
            Kind::Change { hidden, call, store } => {
                // docs/yep/YEP-0014-methods-of-values.md: a list or a map gets its changed copy, any other value the ordinary call
                let Kind::Call { callee, args } = &call.kind else { unreachable!("the parser puts a call here") };
                let Kind::Member { object, name } = &callee.kind else { unreachable!("the parser puts a member here") };
                let made = |kind: Kind| Node { kind, pos };
                let hide = |word: &str, args: Vec<Node>| made(Kind::Call { callee: Box::new(made(Kind::Name(format!("\u{1}{}", word)))), args });
                let name = made(Kind::Literal(Lit::Str(name.clone())));
                let (other, end) = (Label::new(), Label::new());
                self.emit(b, "ENTER", A::Null, pos);
                self.statements(b, hidden);
                self.expr(b, &hide("changes", vec![(**object).clone(), name.clone()]));
                self.emit(b, "JFALSE", A::Label(other.clone()), pos);
                self.expr(b, &hide("change", vec![name, made(Kind::List(args.clone())), (**object).clone()]));
                self.emit(b, "DUP", A::Null, pos);
                self.emit(b, "CONST", A::Big(0.into()), pos);
                self.emit(b, "INDEX", A::Null, pos);
                self.emit(b, "DECLARE", A::List(vec![A::Str("\u{1}r".into()), A::Bool(false), A::Null]), pos);
                self.statement(b, store);
                self.emit(b, "CONST", A::Big(1.into()), pos);
                self.emit(b, "INDEX", A::Null, pos);
                self.emit(b, "JUMP", A::Label(end.clone()), pos);
                self.mark(b, &other);
                self.expr(b, call);
                self.mark(b, &end);
                self.emit(b, "LEAVE", A::Null, pos);
            }
            Kind::Super(name) => self.emit(b, "SUPER", A::Str(name.clone()), pos),
            Kind::Is { value, of } => {
                self.expr(b, value);
                self.emit(b, "IS", encode(of), pos);
            }
            Kind::Unary { op, operand } => {
                self.expr(b, operand);
                self.emit(b, "UNARY", A::Str((*op).into()), pos);
            }
            Kind::Binary { op, left, right } => {
                if *op == "and" || *op == "or" {
                    let finish = Label::new();
                    self.expr(b, left);
                    self.emit(b, "BOOL", A::Null, pos);
                    self.emit(b, if *op == "and" { "AND" } else { "OR" }, A::Label(finish.clone()), pos);
                    self.expr(b, right);
                    self.emit(b, "BOOL", A::Null, pos);
                    self.mark(b, &finish);
                    return;
                }
                // fold small integer arithmetic only: anything that can raise or be expensive runs at its own place
                if matches!(*op, "+" | "-" | "*") {
                    if let (Kind::Literal(Lit::Int(x)), Kind::Literal(Lit::Int(y))) = (&left.kind, &right.kind) {
                        if x.bits().max(y.bits()) < 128 {
                            let value = match *op {
                                "+" => x + y,
                                "-" => x - y,
                                _ => x * y,
                            };
                            self.emit(b, "CONST", A::Big(value), pos);
                            return;
                        }
                    }
                }
                self.expr(b, left);
                self.expr(b, right);
                self.emit(b, "BINARY", A::Str((*op).into()), pos);
            }
            _ => unreachable!("the parser only builds expressions here"),
        }
    }
}

fn json_string(out: &mut String, text: &str) {
    out.push('"');
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 || (c as u32) > 0x7e => {
                let mut units = [0u16; 2];
                for unit in c.encode_utf16(&mut units) {
                    let _ = write!(out, "\\u{:04x}", unit);
                }
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

fn json_arg(out: &mut String, arg: &A) -> Result<(), String> {
    match arg {
        A::Null => out.push_str("null"),
        A::Bool(v) => out.push_str(if *v { "true" } else { "false" }),
        A::Int(v) => {
            let _ = write!(out, "{}", v);
        }
        A::Big(v) => {
            let _ = write!(out, "{}", v);
        }
        A::Float(v) => {
            if !v.is_finite() {
                return Err("invalid operand for CONST".into());
            }
            out.push_str(&crate::value::float_repr(*v));
        }
        A::Str(v) => json_string(out, v),
        A::List(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                json_arg(out, item)?;
            }
            out.push(']');
        }
        A::Label(l) => {
            let _ = write!(out, "{}", l.0.get().expect("every jump target is marked"));
        }
    }
    Ok(())
}

/// Compile source text to the bytes of an `.ybc` file. `file` is the name recorded for error coordinates.
pub fn compile(source: &str, file: &str) -> Result<Vec<u8>, SourceError> {
    let nodes = parser::parse(source)?;
    let mut facts = Facts::default();
    facts.all(&nodes);
    let mut cx = Cx { chunks: Vec::new(), facts };
    let mut main = cx.begin("<main>", vec![], A::Null, false);
    cx.statements(&mut main, &nodes);
    let halt = nodes.last().map(|n| n.pos).unwrap_or((1, 1));
    cx.emit(&main, "HALT", A::Null, halt);
    let too_big = |what: &str| SourceError::at(format!("invalid YumiScript bytecode: {}", what), 0, 0);
    if cx.chunks.len() > MAX_CHUNKS {
        return Err(too_big("invalid chunk table"));
    }
    if cx.chunks.iter().map(|c| c.code.len()).sum::<usize>() > MAX_INSNS {
        return Err(too_big("instruction limit exceeded"));
    }
    let mut out = String::new();
    out.push('[');
    json_string(&mut out, file);
    out.push_str(",[");
    for (i, chunk) in cx.chunks.iter().enumerate() {
        if i > 0 {
            out.push(',');
        }
        out.push_str("{\"name\":");
        json_string(&mut out, &chunk.name);
        out.push_str(",\"params\":[");
        for (k, (name, spec)) in chunk.params.iter().enumerate() {
            if k > 0 {
                out.push(',');
            }
            out.push('[');
            json_string(&mut out, name);
            out.push(',');
            json_arg(&mut out, spec).map_err(|e| too_big(&e))?;
            out.push(']');
        }
        out.push_str("],\"result\":");
        json_arg(&mut out, &chunk.result).map_err(|e| too_big(&e))?;
        out.push_str(",\"code\":[");
        for (k, ins) in chunk.code.iter().enumerate() {
            if k > 0 {
                out.push(',');
            }
            out.push('[');
            json_string(&mut out, ins.op);
            out.push(',');
            json_arg(&mut out, &ins.arg).map_err(|e| too_big(&e))?;
            let _ = write!(out, ",{},{}]", ins.line, ins.col);
        }
        out.push(']');
        if chunk.region {
            out.push_str(",\"region\":true");
        }
        out.push('}');
    }
    out.push_str("]]");
    let mut blob = MAGIC.to_vec();
    blob.extend_from_slice(out.as_bytes());
    if blob.len() > MAX_BYTES {
        return Err(too_big("file too large"));
    }
    Ok(blob)
}

/// Is `value` below zero? (kept for the constant folder's callers that need a sign check)
#[allow(dead_code)]
fn negative(value: &BigInt) -> bool {
    value.is_negative()
}
