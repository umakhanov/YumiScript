//! Parser for `.yus` source: a port of `Parser` in `yumiscript_core/frontend.py` with the same grammar, the same checks and
//! the same error messages and positions. It produces the AST the bytecode compiler walks.
use crate::lexer::{lex, Piece, SourceError, Token, Val};
use crate::types::Type;
use num_bigint::BigInt;

pub type Pos = (u32, u32);

#[derive(Debug, Clone)]
pub struct Node {
    pub kind: Kind,
    pub pos: Pos,
}

#[derive(Debug, Clone)]
pub enum Lit {
    Null,
    Bool(bool),
    Int(BigInt),
    Float(f64),
    Str(String),
}

#[derive(Debug, Clone)]
pub enum Part {
    Text(String),
    Expr(Node),
}

#[derive(Debug, Clone, Default)]
pub struct Params {
    /// Parameter names with their optional contracts, in order.
    pub names: Vec<(String, Option<Type>)>,
    /// Default value expressions by parameter name, in order.
    pub defaults: Vec<(String, Node)>,
}

#[derive(Debug, Clone)]
pub struct MethodNode {
    pub name: String,
    pub params: Params,
    pub result: Option<Type>,
    pub body: Option<Vec<Node>>,
}

#[derive(Debug, Clone)]
pub struct RecordNode {
    pub kind: &'static str,
    pub name: String,
    pub params: Params,
    pub parent: Option<String>,
    pub interfaces: Vec<String>,
    pub methods: Vec<MethodNode>,
    /// Fields that no caller gives: name, can it change, contract, value.
    pub own: Vec<(String, bool, Option<Type>, Node)>,
}

/// `case 1, 2 if CONDITION { ... }` (docs/yep/YEP-0029-several-values-in-a-case.md)
#[derive(Debug, Clone)]
pub struct Arm {
    pub patterns: Vec<Node>,
    pub condition: Option<Node>,
    pub body: Vec<Node>,
}

#[derive(Debug, Clone)]
pub enum Kind {
    // statements
    Declare { name: String, value: Box<Node>, mutable: bool, annotation: Option<Type> },
    Import { path: String, alias: String },
    StdImport { module: String, alias: String },
    PkgImport { module: String, alias: String },
    IndexAssign { name: String, keys: Vec<Node>, value: Box<Node> },
    FieldIndexAssign { target: Box<Node>, field: String, keys: Vec<Node>, value: Box<Node> },
    Assign { name: String, value: Box<Node> },
    Expr(Box<Node>),
    If { cond: Box<Node>, yes: Vec<Node>, no: Vec<Node> },
    While { cond: Box<Node>, body: Vec<Node> },
    For { name: String, seq: Box<Node>, body: Vec<Node>, place: Option<String> },
    Record(Box<RecordNode>),
    Enum { name: String, members: Vec<String> },
    MemberAssign { target: Box<Node>, name: String, value: Box<Node> },
    Match { subject: Box<Node>, arms: Vec<Arm>, default: Vec<Node> },
    Try { body: Vec<Node>, name: Option<String>, handler: Option<Vec<Node>>, fin: Option<Vec<Node>> },
    Throw(Box<Node>),
    Break,
    Continue,
    Fn { name: String, params: Params, body: Vec<Node>, result: Option<Type> },
    Return(Option<Box<Node>>),
    // expressions
    Literal(Lit),
    Lambda { params: Params, body: Vec<Node>, result: Option<Type> },
    Template(Vec<Part>),
    Name(String),
    List(Vec<Node>),
    Tuple(Vec<Node>),
    Set(Vec<Node>),
    Map(Vec<(Node, Node)>),
    Member { object: Box<Node>, name: String },
    Index { object: Box<Node>, index: Box<Node> },
    Choose { cond: Box<Node>, yes: Box<Node>, no: Box<Node> },
    /// A value that is computed once and read several times (docs/yep/YEP-0016-between.md).
    Once { name: String, value: Box<Node>, body: Box<Node> },
    Change { hidden: Vec<Node>, call: Box<Node>, store: Box<Node> },
    /// Several statements in place of one; `program` takes them apart.
    Group(Vec<Node>),
    Call { callee: Box<Node>, args: Vec<Node> },
    NamedCall { callee: Box<Node>, args: Vec<Node>, named: Vec<(String, Node)> },
    Unary { op: &'static str, operand: Box<Node> },
    Binary { op: &'static str, left: Box<Node>, right: Box<Node> },
    /// `super.NAME`, only called (docs/yep/YEP-0026-classes.md)
    Super(String),
    /// `value is TYPE` (docs/yep/YEP-0026-classes.md)
    Is { value: Box<Node>, of: Type },
}

type Res<T> = Result<T, SourceError>;

const PRIMITIVE_NAMES: &[&str] = &["int", "float", "str", "bool", "null"];

fn precedence(kind: &str) -> i32 {
    match kind {
        "or" => 1,
        "and" => 2,
        "==" | "!=" => 3,
        "<" | ">" | "<=" | ">=" | "in" | "not in" => 4,
        "+" | "-" => 5,
        "*" | "/" | "%" => 6,
        "**" => 8,
        _ => -1,
    }
}

/// What `super` is here.
#[derive(Clone, PartialEq)]
enum Above {
    Nothing,
    Variable,
    Parent,
    /// The name of a class without a parent.
    NoParent(String),
}

// the limits of selfhost/parser.yus: levels of values and blocks, steps of a + b + ... and a.b.c..., ?. behind each other, types in types
const MAX_NESTING: usize = 1000;
const MAX_STEPS: usize = 5000;
const MAX_NULLS: usize = 100;
const MAX_TYPES: usize = 100;

pub struct Parser {
    ts: Vec<Token>,
    i: usize,
    in_function: bool,
    loop_depth: usize,
    // how deep the parser is: values, blocks, `?.` behind each other, types in types
    nesting: usize,
    blocks_open: usize,
    nulls: usize,
    types_open: usize,
    type_names: Vec<String>,
    /// The names that the file declares anywhere, the names of its imports so far, and the std module names that it uses with their first tokens.
    bound: std::collections::HashSet<String>,
    above: Above,
    modules: Vec<String>,
    /// those of them that are files or packages: ALIAS.NAME can be a type
    file_modules: Vec<String>,
    std_used: Vec<(String, Token)>,
    /// May braces with parts follow a value here?  Not in `if VALUE {`, where they begin the block of the `if` (docs/yep/YEP-0035-parts-in-braces.md)
    parts_may: bool,
    parts_open: usize,
    /// the same for the names of std.ui, which count on in a list that a loop makes there
    names_open: usize,
    /// where the brackets of the calls around this place begin that may have braces behind them
    open_calls: Vec<usize>,
    parts_line: u32,
    /// why no `return` may stand here, when it is not that a function is missing
    no_return: &'static str,
    /// the { of `add(a, b) {`, where no function `add` is: more likely the word fn is missing than that parts are meant
    no_return_at: Option<Pos>,
    /// the names that the file declares anywhere, looked for when a bare name of std.ui stands in it
    below: Option<std::collections::HashSet<String>>,
}

const NO_COMMA: &str = "no comma between parts: each of them stands on a line of its own";

/// Words that begin a block in other languages.
const OTHER_BLOCKS: &[&str] = &[
    "do", "loop", "forever", "repeat", "unless", "until", "switch", "function", "def", "func", "elif", "elseif", "elsif", "foreach", "begin", "main", "init", "constructor", "try", "catch", "finally",
    "class", "struct", "enum", "interface", "match", "case", "with", "using", "defer", "async", "namespace", "module",
];

/// The calls of std.ui that give one part, never null and never a list.
const ALWAYS: &[&str] = &[
    "title", "heading", "text", "words", "span", "link", "link_to", "button", "row", "column", "grid", "card", "field", "area", "choice", "date", "toggle", "slider", "form", "submit", "hidden",
    "picture", "icon", "table", "list", "region", "menu", "item", "tabs", "fold", "popup", "popup_button", "slot", "video", "progress",
];

type Words = std::collections::HashMap<String, Vec<String>>;

/// The generated lists of `selfhost/partnames.yus`: a name of std.ui -> its own parameters that are words of a look (none when it takes no look); the words of a look; what moves a part -> its parameters.
fn part_words<T>(ask: impl FnOnce(&std::collections::HashMap<String, Option<Vec<String>>>, &std::collections::HashSet<String>, &Words) -> T) -> T {
    use crate::json::J;
    fn read(start: &str) -> Vec<(String, J)> {
        let line = include_str!("../../selfhost/partnames.yus").lines().find_map(|l| l.strip_prefix(start)).unwrap_or("{}");
        if let Ok(J::Obj(pairs)) = crate::json::parse(line) { pairs } else { Vec::new() }
    }
    fn texts(value: J) -> Option<Vec<String>> {
        let J::Arr(items) = value else { return None };
        Some(items.into_iter().filter_map(|i| if let J::Str(s) = i { Some(s) } else { None }).collect())
    }
    thread_local! {
        static LISTS: (std::collections::HashMap<String, Option<Vec<String>>>, std::collections::HashSet<String>, Words) = (
            read("let PARTS = ").into_iter().map(|(name, own)| (name, texts(own))).collect(),
            read("let STYLES = ").into_iter().map(|(name, _)| name).collect(),
            read("let EFFECTS = ").into_iter().map(|(name, words)| (name, texts(words).unwrap_or_default())).collect(),
        );
    }
    LISTS.with(|l| ask(&l.0, &l.1, &l.2))
}

/// The names of std.ui, which need no `ui.` where parts are made: the generated list of `selfhost/partnames.yus`.
fn is_part_name(name: &str) -> bool {
    thread_local! {
        static NAMES: std::collections::HashSet<&'static str> = {
            let line = include_str!("../../selfhost/partnames.yus").lines().find_map(|l| l.strip_prefix("let PARTS = {")).unwrap_or("");
            line.split('"').skip(1).step_by(2).collect()
        };
    }
    NAMES.with(|names| names.contains(name))
}

/// The std modules whose names need no import (docs/yep/YEP-0013-imports.md): the generated list of `selfhost/analyzer_std.yus`.
fn is_std_name(name: &str) -> bool {
    thread_local! {
        static NAMES: std::collections::HashSet<&'static str> = {
            let line = include_str!("../../selfhost/analyzer_std.yus").lines().find_map(|l| l.strip_prefix("let STD_MODULES = [")).unwrap_or("");
            line.split('"').skip(1).step_by(2).filter(|n| !n.starts_with('_') && *n != "clib").collect()
        };
    }
    NAMES.with(|names| names.contains(name))
}

pub fn parse(source: &str) -> Res<Vec<Node>> {
    Parser { ts: lex(source)?, i: 0, in_function: false, loop_depth: 0, nesting: 0, blocks_open: 0, nulls: 0, types_open: 0, type_names: Vec::new(), bound: Default::default(), above: Above::Nothing, modules: Vec::new(), file_modules: Vec::new(), std_used: Vec::new(), parts_may: true, parts_open: 0, names_open: 0, open_calls: Vec::new(), parts_line: 0, no_return: "return outside a function", no_return_at: None, below: None }.program("EOF")
}

fn node(kind: Kind, t: &Token) -> Node {
    Node { kind, pos: (t.line, t.col) }
}

/// Is there a call anywhere in this expression?
fn has_call(n: &Node) -> bool {
    match &n.kind {
        Kind::Call { .. } | Kind::NamedCall { .. } => true,
        Kind::Template(parts) => parts.iter().any(|p| matches!(p, Part::Expr(e) if has_call(e))),
        Kind::List(xs) | Kind::Tuple(xs) | Kind::Set(xs) => xs.iter().any(has_call),
        Kind::Map(pairs) => pairs.iter().any(|(k, v)| has_call(k) || has_call(v)),
        Kind::Member { object, .. } => has_call(object),
        Kind::Index { object, index } => has_call(object) || has_call(index),
        Kind::Unary { operand, .. } => has_call(operand),
        Kind::Binary { left, right, .. } => has_call(left) || has_call(right),
        Kind::Is { value, .. } => has_call(value),
        Kind::Literal(_) | Kind::Name(_) => false,
        _ => true,
    }
}

/// `FIRST OP B OP C ...`: every value is computed once, from the left, and nothing after the first false.
fn chain(t: &Token, first: Node, ops: &[&'static str], mut rest: Vec<Node>, depth: usize) -> Node {
    let next = rest.remove(0);
    let binary = |op, left, right| node(Kind::Binary { op, left: Box::new(left), right: Box::new(right) }, t);
    if ops.len() == 1 {
        return binary(ops[0], first, next);
    }
    let held = has_call(&next);
    let (name, before) = (format!("\u{1}b{}", depth), format!("\u{1}a{}", depth));
    let keep_first = held && !matches!(first.kind, Kind::Literal(_));
    let here = if keep_first { Node { kind: Kind::Name(before.clone()), pos: first.pos } } else { first.clone() };
    let second = if held { Node { kind: Kind::Name(name.clone()), pos: next.pos } } else { next.clone() };
    let more = chain(t, second.clone(), &ops[1..], rest, depth + 1);
    let mut made = binary("and", binary(ops[0], here, second), more);
    if held {
        made = node(Kind::Once { name, value: Box::new(next), body: Box::new(made) }, t);
        if keep_first {
            made = node(Kind::Once { name: before, value: Box::new(first), body: Box::new(made) }, t);
        }
    }
    made
}

/// Can it be written twice?  What has a call in it is worked out once, under a hidden name.
fn calm_place(n: &Node) -> bool {
    match &n.kind {
        Kind::Name(_) => true,
        Kind::Member { object, .. } => calm_place(object),
        Kind::Index { object, index } => calm_place(object) && matches!(index.kind, Kind::Literal(_) | Kind::Name(_)),
        _ => false,
    }
}

fn held(t: &Token, value: &Node) -> Node {
    if calm_place(value) { value.clone() } else { Node { kind: Kind::Name(format!("\u{1}q{}:{}", t.line, t.col)), pos: value.pos } }
}

/// `VALUE ?? OTHER` and `VALUE?.NAME` (docs/yep/YEP-0030-short-ways-with-null.md) are `if VALUE == null { ... } else { ... }`: `make` gives the two answers.
fn unless_null(t: &Token, value: Node, make: impl FnOnce(Node) -> (Node, Node)) -> Node {
    let here = held(t, &value);
    let (yes, no) = make(here.clone());
    let cond = node(Kind::Binary { op: "==", left: Box::new(here.clone()), right: Box::new(node(Kind::Literal(Lit::Null), t)) }, t);
    let made = node(Kind::Choose { cond: Box::new(cond), yes: Box::new(yes), no: Box::new(no) }, t);
    match here.kind {
        Kind::Name(name) if name.starts_with('\u{1}') && !calm_place(&value) => node(Kind::Once { name, value: Box::new(value), body: Box::new(made) }, t),
        _ => made,
    }
}

/// A target whose parts are computed once: the declarations of hidden names (they start with \x01, no program can write them) and the target made of them; the parts that
/// nothing can change meanwhile (`calm`: what follows has no call) stay.
fn settle(t: &Token, target: Node, calm: bool) -> Res<(Vec<Node>, Node)> {
    let mut hidden: Vec<Node> = Vec::new();
    let mut keys = Vec::new();
    let mut base = target;
    while let Kind::Index { object, index } = base.kind {
        keys.insert(0, *index);
        base = *object;
    }
    let mut once = |part: Node| -> Node {
        match &part.kind {
            Kind::Literal(_) => return part,
            Kind::Name(name) if calm || name == "self" => return part,
            _ => {}
        }
        let name = format!("\u{1}{}", hidden.len());
        let pos = part.pos;
        hidden.push(node(Kind::Declare { name: name.clone(), value: Box::new(part), mutable: false, annotation: None }, t));
        Node { kind: Kind::Name(name), pos }
    };
    let mut now = match base.kind {
        Kind::Member { object, name } => Node { kind: Kind::Member { object: Box::new(once(*object)), name }, pos: base.pos },
        Kind::Name(name) => Node { kind: Kind::Name(name), pos: base.pos },
        _ => return Err(SourceError::at("assignment requires an indexed variable", t.line, t.col)),
    };
    for key in keys {
        now = node(Kind::Index { object: Box::new(now), index: Box::new(once(key)) }, t);
    }
    Ok((hidden, now))
}

/// `TARGET = VALUE`
fn assignment(t: &Token, target: Node, value: Node) -> Res<Node> {
    let value = Box::new(value);
    let mut keys = Vec::new();
    let mut base = target;
    while let Kind::Index { object, index } = base.kind {
        keys.insert(0, *index);
        base = *object;
    }
    Ok(node(
        match (base.kind, keys.is_empty()) {
            (Kind::Name(name), true) => Kind::Assign { name, value },
            (Kind::Name(name), false) => Kind::IndexAssign { name, keys, value },
            (Kind::Member { object, name }, true) => Kind::MemberAssign { target: object, name, value },
            (Kind::Member { object, name }, false) => Kind::FieldIndexAssign { target: object, field: name, keys, value },
            _ => return Err(SourceError::at("assignment requires an indexed variable", t.line, t.col)),
        },
        t,
    ))
}

fn literal(lit: Lit, t: &Token) -> Node {
    node(Kind::Literal(lit), t)
}

fn hidden_call(t: &Token, name: &str, args: Vec<Node>) -> Node {
    node(Kind::Call { callee: Box::new(node(Kind::Name(format!("\u{1}{}", name)), t)), args }, t)
}

/// `if true { ... }`: statements with hidden names of their own.
fn own_block(statements: Vec<Node>, t: &Token) -> Node {
    node(Kind::If { cond: Box::new(literal(Lit::Bool(true), t)), yes: statements, no: Vec::new() }, t)
}

/// `TARGET op= VALUE` (docs/yep/YEP-0009-compound-assignment.md) as an ordinary assignment.
fn compound(t: &Token, target: Node, op: &'static str, value: Node) -> Res<Node> {
    let (mut hidden, target) = settle(t, target, !has_call(&value))?;
    let value = node(Kind::Binary { op, left: Box::new(target.clone()), right: Box::new(value) }, t);
    let done = assignment(t, target, value)?;
    if hidden.is_empty() {
        return Ok(done);
    }
    hidden.push(done);
    Ok(own_block(hidden, t))
}

/// The pieces of the text of an f-string: texts and a name for each `$name` (`$$` is the character `$`).
fn text_parts(text: &str, t: &Token, parts: &mut Vec<Part>) {
    let chars: Vec<char> = text.chars().collect();
    let (mut position, mut at) = (0usize, 0usize);
    while at < chars.len() {
        if chars[at] == '$' {
            if chars.get(at + 1) == Some(&'$') {
                parts.push(Part::Text(chars[position..at].iter().collect()));
                parts.push(Part::Text("$".into()));
                at += 2;
                position = at;
                continue;
            }
            if chars.get(at + 1).is_some_and(|c| crate::lexer::is_id_start(*c)) {
                let mut end = at + 2;
                while end < chars.len() && crate::lexer::is_word(chars[end]) {
                    end += 1;
                }
                parts.push(Part::Text(chars[position..at].iter().collect()));
                parts.push(Part::Expr(node(Kind::Name(chars[at + 1..end].iter().collect()), t)));
                at = end;
                position = at;
                continue;
            }
        }
        at += 1;
    }
    parts.push(Part::Text(chars[position..].iter().collect()));
}

/// The statements of the braces, each value put into the list `name`; parts: a list is its items and null is nothing.
fn gathered(lines: Vec<Node>, name: &str, parts: bool) -> Vec<Node> {
    let mut out = Vec::new();
    for one in lines {
        let pos = one.pos;
        let at = |kind: Kind| Node { kind, pos };
        match one.kind {
            Kind::Expr(value) => {
                let it = format!("\u{1}v{}:{}", pos.0, pos.1);
                let read = || Box::new(at(Kind::Name(it.clone())));
                let add = |more: Node| at(Kind::Assign { name: name.to_string(), value: Box::new(at(Kind::Binary { op: "+", left: Box::new(at(Kind::Name(name.to_string()))), right: Box::new(more) })) });
                if !parts {
                    out.push(add(at(Kind::List(vec![*value]))));
                    continue;
                }
                out.push(at(Kind::Declare { name: it.clone(), value, mutable: false, annotation: None }));
                let some = at(Kind::Binary { op: "!=", left: read(), right: Box::new(at(Kind::Literal(Lit::Null))) });
                let single = at(Kind::If { cond: Box::new(some), yes: vec![add(at(Kind::List(vec![*read()])))], no: Vec::new() });
                out.push(at(Kind::If { cond: Box::new(at(Kind::Is { value: read(), of: Type::List(Box::new(Type::Any)) })), yes: vec![add(*read())], no: vec![single] }));
            }
            Kind::If { cond, yes, no } => out.push(at(Kind::If { cond, yes: gathered(yes, name, parts), no: gathered(no, name, parts) })),
            Kind::While { cond, body } => out.push(at(Kind::While { cond, body: gathered(body, name, parts) })),
            Kind::For { name: item, seq, body, place } => out.push(at(Kind::For { name: item, seq, body: gathered(body, name, parts), place })),
            Kind::Try { body, name: problem, handler, fin } => out.push(at(Kind::Try { body: gathered(body, name, parts), name: problem, handler: handler.map(|h| gathered(h, name, parts)), fin })),
            Kind::Match { subject, arms, default } => {
                let arms = arms.into_iter().map(|arm| Arm { body: gathered(arm.body, name, parts), ..arm }).collect();
                out.push(at(Kind::Match { subject, arms, default: gathered(default, name, parts) }))
            }
            kind => out.push(at(kind)),
        }
    }
    out
}

impl Parser {
    fn t(&self) -> &Token {
        &self.ts[self.i]
    }
    fn peek(&self, ahead: usize) -> &Token {
        self.ts.get(self.i + ahead).unwrap_or_else(|| self.ts.last().expect("EOF token"))
    }
    fn take(&mut self) -> Token {
        let t = self.ts[self.i].clone();
        self.i += 1;
        t
    }
    fn accept(&mut self, kind: &str) -> Option<Token> {
        if self.t().kind == kind { Some(self.take()) } else { None }
    }
    fn fail<T>(&self, message: impl Into<String>) -> Res<T> {
        Err(SourceError::at(message, self.t().line, self.t().col))
    }
    /// `match (x) {`, as other languages write it, is no call of a function `match`: behind the value a block begins on the same line.
    fn block_follows(&self) -> bool {
        let (mut depth, mut i) = (0i32, self.i + 1);
        while !matches!(self.ts[i].kind, "NL" | "EOF") {
            match self.ts[i].kind {
                "{" if depth == 0 => return matches!(self.ts[i - 1].kind, ")" | "]" | "ID" | "NUMBER" | "STRING" | "FSTRING" | "true" | "false" | "null"),
                "(" | "[" | "{" => depth += 1,
                ")" | "]" | "}" => depth -= 1,
                _ => {}
            }
            i += 1;
        }
        false
    }
    fn not_deeper(&self, count: usize, most: usize) -> Res<()> {
        if count > most {
            return self.fail("maximum nesting or recursion depth exceeded");
        }
        Ok(())
    }
    fn need(&mut self, kind: &str) -> Res<Token> {
        if self.t().kind != kind {
            return self.fail(format!("expected {}, got {}", kind, self.t().kind));
        }
        Ok(self.take())
    }
    fn bind(&mut self) -> Res<Token> {
        let token = self.need("ID")?;
        self.bound.insert(token.text().to_string());
        if token.text() == "super" {
            self.above = Above::Variable;
        }
        Ok(token)
    }
    fn skip(&mut self) {
        while self.accept("NL").is_some() {}
    }
    fn program(&mut self, end: &str) -> Res<Vec<Node>> {
        let mut out = Vec::new();
        self.skip();
        while self.t().kind != end {
            if self.t().kind == "EOF" {
                if self.parts_open > 0 {
                    return self.fail(format!("a }} is missing: the braces of a part begin in line {} and end nowhere", self.parts_line));
                }
                return self.fail(format!("expected {}", end));
            }
            let statement = self.statement()?;
            match statement.kind {
                Kind::Group(many) => out.extend(many),
                _ => out.push(statement),
            }
            if self.t().kind != end && self.t().kind != "NL" {
                return self.fail(match self.t().kind {
                    "," if self.parts_open > 0 => NO_COMMA,
                    ":" if self.parts_open > 0 => "in these braces stand parts, not names with values",
                    _ if self.parts_open > 0 => "each part stands on a line of its own",
                    _ => "expected newline or semicolon",
                });
            }
            self.skip();
        }
        if end == "EOF" {
            // a std module that is used and not declared anywhere is imported (docs/yep/YEP-0013-imports.md)
            let used = std::mem::take(&mut self.std_used);
            let implied = used.iter().filter(|(name, _)| !self.bound.contains(name)).map(|(name, token)| node(Kind::StdImport { module: name.clone(), alias: name.clone() }, token));
            out.splice(0..0, implied.collect::<Vec<_>>());
        }
        Ok(out)
    }
    /// `make`, where braces with parts may follow a value or may not
    fn within<T>(&mut self, may: bool, make: impl FnOnce(&mut Self) -> Res<T>) -> Res<T> {
        let before = std::mem::replace(&mut self.parts_may, may);
        let made = make(self);
        self.parts_may = before;
        made
    }
    /// a value behind which a block begins: `if VALUE {`
    fn header(&mut self) -> Res<Node> {
        self.within(false, |p| p.expr(0))
    }
    fn block(&mut self) -> Res<Vec<Node>> {
        self.need("{")?;
        self.blocks_open += 1;
        self.not_deeper(self.blocks_open, MAX_NESTING)?;
        let out = self.within(true, |p| p.program("}"))?;
        self.blocks_open -= 1;
        self.need("}")?;
        Ok(out)
    }
    fn scoped_block(&mut self, function: bool) -> Res<Vec<Node>> {
        let previous = (self.in_function, self.loop_depth);
        if function {
            self.in_function = true;
            self.loop_depth = 0;
        } else {
            self.loop_depth += 1;
        }
        let result = self.block();
        (self.in_function, self.loop_depth) = previous;
        result
    }

    fn type_spec(&mut self) -> Res<Type> {
        let mut members = Vec::new();
        self.types_open += 1;
        self.not_deeper(self.types_open, MAX_TYPES)?;
        loop {
            members.push(self.type_atom()?);
            if self.accept("?").is_some() {
                members.push(Type::Null);
            }
            if self.accept("|").is_none() {
                break;
            }
        }
        self.types_open -= 1;
        Ok(if members.len() == 1 { members.remove(0) } else { Type::Union(members) })
    }

    /// The rest of ALIAS.NAME, a class, interface or enum of an imported file (docs/yep/YEP-0021-types-of-other-files.md): one text with a point; else the name itself.
    fn of_file(&mut self, name: String) -> Res<String> {
        if self.file_modules.contains(&name) && self.accept(".").is_some() {
            return Ok(format!("{}.{}", name, self.need("ID")?.text()));
        }
        Ok(name)
    }

    fn type_atom(&mut self) -> Res<Type> {
        let token = self.take();
        let name = token.value_text();
        if token.kind == "ID" && self.type_names.contains(&name) && self.t().kind != "[" {
            return Ok(Type::Nominal(name));
        }
        if token.kind == "ID" && self.t().kind == "." && self.file_modules.contains(&name) {
            return Ok(Type::Nominal(self.of_file(name)?));
        }
        let known = PRIMITIVE_NAMES.contains(&name.as_str()) || matches!(name.as_str(), "list" | "map" | "tuple" | "set" | "any");
        if (token.kind != "ID" && token.kind != "null") || !known {
            return Err(SourceError::at(format!("unknown type: {}", name), token.line, token.col));
        }
        let arity = match name.as_str() {
            "list" | "tuple" | "set" => 1,
            "map" => 2,
            _ => 0,
        };
        let mut args = Vec::new();
        if arity > 0 && self.t().kind != "[" {
            args = vec![Type::Any; arity]; // list, map, set, tuple alone: of anything
        } else if arity > 0 {
            self.need("[")?;
            for i in 0..arity {
                if i > 0 {
                    self.need(",")?;
                }
                args.push(self.type_spec()?);
            }
            self.need("]")?;
        }
        let mut args = args.into_iter();
        let mut next = || Box::new(args.next().expect("type argument"));
        Ok(match name.as_str() {
            "int" => Type::Int,
            "float" => Type::Float,
            "str" => Type::Str,
            "bool" => Type::Bool,
            "null" => Type::Null,
            "any" => Type::Any,
            "list" => Type::List(next()),
            "tuple" => Type::Tuple(next()),
            "set" => Type::Set(next()),
            _ => {
                let key = next();
                Type::Map(key, next())
            }
        })
    }

    fn annotation(&mut self) -> Res<Option<Type>> {
        if self.accept(":").is_some() { Ok(Some(self.type_spec()?)) } else { Ok(None) }
    }
    fn word(&self, name: &str) -> bool {
        self.t().kind == "ID" && self.t().text() == name
    }
    fn need_word(&mut self, name: &str) -> Res<Token> {
        if !self.word(name) {
            return self.fail(format!("expected {}", name));
        }
        Ok(self.take())
    }
    fn clause(&mut self, word: &str) -> Option<Token> {
        let position = self.i;
        self.skip();
        if self.word(word) {
            return Some(self.take());
        }
        self.i = position;
        None
    }

    fn parameters(&mut self) -> Res<Params> {
        self.need("(")?;
        let mut params = Params::default();
        while self.t().kind != ")" {
            let token = self.bind()?;
            let name = token.text().to_string();
            if params.names.iter().any(|(n, _)| *n == name) {
                return Err(SourceError::at(format!("duplicate parameter {}", name), token.line, token.col));
            }
            let annotation = self.annotation()?;
            params.names.push((name.clone(), annotation));
            if self.accept("=").is_some() {
                let value = self.expr(0)?;
                params.defaults.push((name, value));
            } else if !params.defaults.is_empty() {
                return Err(SourceError::at("required parameter after default parameter", token.line, token.col));
            }
            if self.accept(",").is_none() {
                break;
            }
        }
        self.need(")")?;
        Ok(params)
    }

    /// what a function does: `{ ... }`, or `=> VALUE`, which is a `return` (docs/yep/YEP-0002-function-literals.md, YEP-0037-short-functions.md)
    fn body_of(&mut self, place: &Token, literal: bool) -> Res<Vec<Node>> {
        if self.t().kind == "{" || self.t().kind != "=>" && !literal {
            return self.scoped_block(true);
        }
        self.need("=>")?;
        let value = self.expr(0)?;
        Ok(vec![node(Kind::Return(Some(Box::new(value))), place)])
    }
    fn call_args(&mut self, token: &Token, callee: Node) -> Res<Node> {
        let known = self.open_calls.len();
        if self.parts_may {
            self.open_calls.push(self.i - 1);
        }
        let made = self.within(true, |p| p.call_args_(token, callee));
        self.open_calls.truncate(known);
        made
    }
    fn call_args_(&mut self, token: &Token, callee: Node) -> Res<Node> {
        let (mut positional, mut named): (Vec<Node>, Vec<(String, Node)>) = (Vec::new(), Vec::new());
        while self.t().kind != ")" {
            if self.t().kind == "ID" && self.peek(1).kind == "=" {
                let key = self.take();
                self.take();
                let name = key.text().to_string();
                if named.iter().any(|(n, _)| *n == name) {
                    return Err(SourceError::at(format!("duplicate argument {}", name), key.line, key.col));
                }
                let value = self.expr(0)?;
                named.push((name, value));
            } else {
                if !named.is_empty() {
                    return self.fail("positional argument after named argument");
                }
                positional.push(self.expr(0)?);
            }
            if self.accept(",").is_none() {
                break;
            }
        }
        self.need(")")?;
        let callee = Box::new(callee);
        Ok(if named.is_empty() {
            node(Kind::Call { callee, args: positional }, token)
        } else {
            node(Kind::NamedCall { callee, args: positional, named }, token)
        })
    }

    fn reserved(name: &str) -> bool {
        PRIMITIVE_NAMES.contains(&name) || matches!(name, "list" | "map" | "any")
    }

    fn record(&mut self, token: &Token, kind: &'static str) -> Res<Node> {
        let name = self.bind()?.text().to_string();
        if Parser::reserved(&name) {
            return Err(SourceError::at("reserved type name", token.line, token.col));
        }
        self.type_names.push(name.clone());
        let outside = self.above.clone();
        let params = if self.t().kind == "(" { self.parameters()? } else { Params::default() };
        self.above = outside.clone();
        let mut parent = None;
        let mut interfaces = Vec::new();
        if self.word("extends") {
            self.take();
            let name = self.need("ID")?.text().to_string();
            parent = Some(self.of_file(name)?);
        }
        if self.word("implements") {
            self.take();
            loop {
                let name = self.need("ID")?.text().to_string();
                let name = self.of_file(name)?;
                interfaces.push(name);
                if self.accept(",").is_none() {
                    break;
                }
            }
        }
        if (kind == "interface" || kind == "struct") && (parent.is_some() || !interfaces.is_empty()) {
            return self.fail(format!("{} cannot declare inheritance", kind));
        }
        if kind == "interface" && !params.names.is_empty() {
            return self.fail("interfaces cannot declare fields");
        }
        let mut methods = Vec::new();
        let mut own = Vec::new();
        if kind != "struct" || self.t().kind == "{" {
            self.need("{")?;
            self.skip();
            while self.t().kind != "}" {
                if matches!(self.t().kind, "let" | "var") {
                    // a field that the caller does not give (docs/yep/YEP-0026-classes.md)
                    if kind == "interface" {
                        return self.fail("interfaces cannot declare fields");
                    }
                    if kind == "struct" && self.t().kind == "var" {
                        return self.fail("a field of a struct cannot change: write let");
                    }
                    let changes = self.take().kind == "var";
                    let held = self.need("ID")?;
                    if held.text() == "self" {
                        return Err(SourceError::at("duplicate or reserved field", held.line, held.col));
                    }
                    let contract = self.annotation()?;
                    self.need("=")?;
                    let value = self.expr(0)?;
                    own.push((held.text().to_string(), changes, contract, value));
                    if self.t().kind != "}" {
                        self.need("NL")?;
                        self.skip();
                    }
                    continue;
                }
                let mut abstract_method = kind == "interface";
                if self.word("abstract") {
                    self.take();
                    abstract_method = true;
                }
                self.need("fn")?;
                let method = self.need("ID")?;
                if outside != Above::Variable {
                    self.above = if parent.is_some() { Above::Parent } else { Above::NoParent(name.clone()) };
                }
                let arguments = self.parameters()?;
                if arguments.names.iter().any(|(n, _)| n == "self") {
                    return Err(SourceError::at("self is implicit", method.line, method.col));
                }
                let result = if self.accept("->").is_some() { Some(self.type_spec()?) } else { None };
                let place = self.t().clone();
                let body = if abstract_method { None } else { Some(self.body_of(&place, false)?) };
                self.above = outside.clone();
                methods.push(MethodNode { name: method.text().to_string(), params: arguments, result, body });
                if self.t().kind != "}" {
                    self.need("NL")?;
                    self.skip();
                }
            }
            self.take();
        }
        Ok(node(Kind::Record(Box::new(RecordNode { kind, name, params, parent, interfaces, methods, own })), token))
    }

    fn match_block(&mut self, token: &Token) -> Res<Node> {
        let subject = self.header()?;
        self.need("{")?;
        self.skip();
        let mut arms = Vec::new();
        let mut default = Vec::new();
        while self.word("case") {
            self.take();
            let mut patterns = vec![self.header()?];
            while self.accept(",").is_some() {
                self.skip();
                patterns.push(self.header()?);
            }
            let condition = if self.accept("if").is_some() { Some(self.header()?) } else { None };
            arms.push(Arm { patterns, condition, body: self.block()? });
            self.skip();
        }
        if self.accept("else").is_some() {
            default = self.block()?;
            self.skip();
        }
        self.need("}")?;
        Ok(node(Kind::Match { subject: Box::new(subject), arms, default }, token))
    }

    fn statement(&mut self) -> Res<Node> {
        let t = self.t().clone();
        let k = t.kind;
        if k == "ID" && matches!(t.text(), "class" | "interface" | "struct" | "enum") && self.peek(1).kind == "ID" {
            self.take();
            if t.text() != "enum" {
                let kind = match t.text() {
                    "class" => "class",
                    "interface" => "interface",
                    _ => "struct",
                };
                return self.record(&t, kind);
            }
            let name = self.bind()?.text().to_string();
            if Parser::reserved(&name) {
                return self.fail("reserved type name");
            }
            self.type_names.push(name.clone());
            self.need("{")?;
            self.skip();
            let mut names: Vec<String> = Vec::new();
            while self.t().kind != "}" {
                let item = self.need("ID")?;
                if names.iter().any(|n| n == item.text()) {
                    return Err(SourceError::at("duplicate enum member", item.line, item.col));
                }
                names.push(item.text().to_string());
                self.skip();
                if self.accept(",").is_none() {
                    break;
                }
                self.skip();
            }
            self.need("}")?;
            return Ok(node(Kind::Enum { name, members: names }, &t));
        }
        if self.word("abstract") && matches!(&self.peek(1).value, Val::Text(v) if v == "class") {
            self.take();
            self.need_word("class")?;
            return self.record(&t, "abstract");
        }
        if self.word("match") && (!matches!(self.peek(1).kind, "=" | "(" | "NL" | "EOF" | "}") || self.peek(1).kind == "(" && self.block_follows()) {
            self.take();
            return self.match_block(&t);
        }
        if k == "ID" && t.text() == "import" && self.peek(1).kind == "STRING" {
            self.take();
            let path = self.take().text().to_string();
            if self.t().kind != "ID" || self.t().text() != "as" {
                return self.fail("expected as");
            }
            self.take();
            let alias = self.bind()?.text().to_string();
            self.modules.push(alias.clone());
            self.file_modules.push(alias.clone());
            return Ok(node(Kind::Import { path, alias }, &t));
        }
        if self.word("import") && self.peek(1).kind == "ID" && matches!(self.peek(1).text(), "std" | "pkg") {
            self.take();
            return self.imports(&t);
        }
        if self.word("try") && self.peek(1).kind == "{" {
            self.take();
            let body = self.block()?;
            let (mut handler, mut fin, mut name) = (None, None, None);
            if self.clause("catch").is_some() {
                name = Some(if self.t().kind == "{" { "\u{1}e".to_string() } else { self.bind()?.text().to_string() });
                handler = Some(self.block()?);
            }
            if self.clause("finally").is_some() {
                fin = Some(self.block()?);
            }
            if handler.is_none() && fin.is_none() {
                return self.fail("expected catch or finally");
            }
            return Ok(node(Kind::Try { body, name, handler, fin }, &t));
        }
        if self.word("throw") && !matches!(self.peek(1).kind, "=" | "NL" | "EOF" | "}") && !(self.peek(1).kind == "(" && self.bound.contains("throw")) {
            self.take();
            let value = self.expr(0)?;
            return Ok(node(Kind::Throw(Box::new(value)), &t));
        }
        if k == "let" || k == "var" {
            self.take();
            // (let (a, b) = value, the brackets of `for (a, b) in`: docs/yep/YEP-0039-pairs-in-loops.md)
            let round = self.t().kind == "(" && self.peek(1).kind == "ID" && self.peek(2).kind == ",";
            if round {
                self.take();
            }
            let mut names = vec![(self.bind()?.text().to_string(), self.annotation()?)];
            while self.accept(",").is_some() {
                names.push((self.bind()?.text().to_string(), self.annotation()?));
            }
            if round {
                self.need(")")?;
            }
            self.need("=")?;
            let declared = |(name, annotation), value| node(Kind::Declare { name, value: Box::new(value), mutable: k == "var", annotation }, &t);
            if names.len() == 1 {
                let value = self.expr(0)?;
                return Ok(declared(names.remove(0), value));
            }
            let (mut made, parts) = self.unpack(&t, names.len())?;
            made.extend(names.into_iter().zip(parts).map(|(name, part)| declared(name, part)));
            return Ok(node(Kind::Group(made), &t));
        }
        if k == "fn" && self.peek(1).kind == "ID" {
            self.take();
            let name = self.bind()?.text().to_string();
            let outer = self.above.clone();
            let params = self.parameters()?;
            let result = if self.accept("->").is_some() { Some(self.type_spec()?) } else { None };
            let place = self.t().clone();
            let body = self.body_of(&place, false)?;
            self.above = outer;
            return Ok(node(Kind::Fn { name, params, body, result }, &t));
        }
        if k == "if" {
            self.take();
            let cond = self.header()?;
            let yes = self.block()?;
            let mut no = Vec::new();
            let old = self.i;
            self.skip();
            if self.accept("else").is_some() {
                no = if self.t().kind == "if" { vec![self.statement()?] } else { self.block()? };
            } else {
                self.i = old;
            }
            return Ok(node(Kind::If { cond: Box::new(cond), yes, no }, &t));
        }
        if k == "while" {
            self.take();
            let cond = self.header()?;
            let body = self.scoped_block(false)?;
            return Ok(node(Kind::While { cond: Box::new(cond), body }, &t));
        }
        if k == "for" {
            self.take();
            let (mut name, mut begin) = self.loop_name()?;
            let mut place = None;
            if self.accept(",").is_some() {
                // for WHERE, WHAT in ... (docs/yep/YEP-0006-for-with-two-names.md)
                let at = self.t().clone();
                let (second, more) = self.loop_name()?;
                if second == name {
                    return Err(SourceError::at(format!("duplicate loop variable {}", name), at.line, at.col));
                }
                begin.extend(more);
                place = Some(std::mem::replace(&mut name, second));
            }
            self.need("in")?;
            let seq = self.header()?;
            begin.extend(self.scoped_block(false)?);
            let body = begin;
            return Ok(node(Kind::For { name, seq: Box::new(seq), body, place }, &t));
        }
        if k == "return" {
            if !self.in_function {
                if let Some((line, col)) = self.no_return_at {
                    return Err(SourceError::at("expected newline or semicolon", line, col));
                }
                return self.fail(self.no_return);
            }
            self.take();
            let value = if matches!(self.t().kind, "NL" | "}" | "EOF") { None } else { Some(Box::new(self.expr(0)?)) };
            return Ok(node(Kind::Return(value), &t));
        }
        if k == "break" || k == "continue" {
            if self.loop_depth == 0 {
                return self.fail(if self.parts_open > 0 { "the braces of a part cannot end a loop around them" } else { "loop control outside a loop" });
            }
            self.take();
            return Ok(node(if k == "break" { Kind::Break } else { Kind::Continue }, &t));
        }
        if k == "ID" && self.peek(1).kind == "=" {
            let name = self.take().text().to_string();
            self.take();
            let value = self.expr(0)?;
            return Ok(node(Kind::Assign { name, value: Box::new(value) }, &t));
        }
        let expr = self.expr(0)?;
        if let Some(op) = [("+=", "+"), ("-=", "-"), ("*=", "*"), ("/=", "/")].iter().find(|(k, _)| *k == self.t().kind) {
            self.take();
            let value = self.expr(0)?;
            return compound(&t, expr, op.1, value);
        }
        if self.t().kind == "," && self.parts_open > 0 && self.peek(1).kind == "NL" {
            return self.fail(NO_COMMA);
        }
        if self.t().kind == "," {
            // a, b = b, a (docs/yep/YEP-0012-unpacking.md)
            let mut targets = vec![expr];
            let comma = self.t().clone();
            while self.accept(",").is_some() {
                targets.push(self.expr(0)?);
            }
            if self.parts_open > 0 && self.t().kind != "=" {
                return Err(SourceError::at(NO_COMMA, comma.line, comma.col));
            }
            self.need("=")?;
            for target in &targets {
                assignment(&t, target.clone(), literal(Lit::Null, &t))?;
            }
            let (mut made, parts) = self.unpack(&t, targets.len())?;
            for (target, part) in targets.into_iter().zip(parts) {
                made.push(assignment(&t, target, part)?);
            }
            return Ok(own_block(made, &t));
        }
        if self.accept("=").is_some() {
            assignment(&t, expr.clone(), literal(Lit::Null, &t))?;
            let value = self.expr(0)?;
            return assignment(&t, expr, value);
        }
        Ok(node(Kind::Expr(Box::new(expr)), &t))
    }

    /// `import std.json, std.files as f`: the name of a module is its own when there is no `as` (docs/yep/YEP-0013-imports.md)
    fn imports(&mut self, t: &Token) -> Res<Node> {
        let mut out = Vec::new();
        loop {
            let namespace = self.take().text().to_string();
            self.need(".")?;
            let place = self.need("ID")?;
            let module = place.text().to_string();
            let (alias, at) = if self.word("as") {
                self.take();
                (self.bind()?.text().to_string(), if out.is_empty() { t } else { &place })
            } else {
                (module.clone(), &place)
            };
            self.bound.insert(alias.clone());
            self.modules.push(alias.clone());
            if namespace == "pkg" {
                self.file_modules.push(alias.clone());
            }
            out.push(node(if namespace == "std" { Kind::StdImport { module, alias } } else { Kind::PkgImport { module, alias } }, at));
            if self.accept(",").is_none() {
                break;
            }
            if !self.word("std") && !self.word("pkg") {
                return self.fail("expected std.NAME or pkg.NAME");
            }
        }
        Ok(if out.len() == 1 { out.remove(0) } else { node(Kind::Group(out), t) })
    }

    /// What stands after `a, b =`: the declarations of hidden names and an expression for each of the `count` names.
    fn unpack(&mut self, t: &Token, count: usize) -> Res<(Vec<Node>, Vec<Node>)> {
        let mut values = vec![self.expr(0)?];
        while self.accept(",").is_some() {
            values.push(self.expr(0)?);
        }
        let mut before = Vec::new();
        let mut hold = |i: usize, value: Node| {
            let name = format!("\u{1}{}:{}:{}", t.line, t.col, i);
            before.push(node(Kind::Declare { name: name.clone(), value: Box::new(value), mutable: false, annotation: None }, t));
            node(Kind::Name(name), t)
        };
        let number = |i: usize| literal(Lit::Int(BigInt::from(i)), t);
        if values.len() == 1 {
            let whole = hold(0, hidden_call(t, "unpack", vec![values.remove(0), number(count)]));
            let parts = (0..count).map(|i| node(Kind::Index { object: Box::new(whole.clone()), index: Box::new(number(i)) }, t)).collect();
            return Ok((before, parts));
        }
        if values.len() != count {
            return Err(SourceError::at(format!("{} names, but {} values", count, values.len()), t.line, t.col));
        }
        let parts = values.into_iter().enumerate().map(|(i, value)| hold(i, value)).collect();
        Ok((before, parts))
    }

    /// The name behind `for`, or (a, b) for values that are lists of two (docs/yep/YEP-0039-pairs-in-loops.md): the name, what stands at the beginning of the body.
    fn loop_name(&mut self) -> Res<(String, Vec<Node>)> {
        let t = self.t().clone();
        if t.kind != "(" || self.peek(1).kind != "ID" || self.peek(2).kind != "," {
            return Ok((self.bind()?.text().to_string(), Vec::new()));
        }
        self.take();
        let mut names = vec![self.bind()?.text().to_string()];
        while self.accept(",").is_some() {
            let next = self.bind()?;
            if names.iter().any(|n| n == next.text()) {
                return Err(SourceError::at(format!("duplicate loop variable {}", next.text()), next.line, next.col));
            }
            names.push(next.text().to_string());
        }
        self.need(")")?;
        let (hidden, whole) = (format!("\u{1}t{}:{}", t.line, t.col), format!("\u{1}{}:{}:0", t.line, t.col));
        let number = |i: usize| literal(Lit::Int(BigInt::from(i)), &t);
        let declare = |name: String, value: Node| node(Kind::Declare { name, value: Box::new(value), mutable: false, annotation: None }, &t);
        let mut begin = vec![declare(whole.clone(), hidden_call(&t, "unpack", vec![node(Kind::Name(hidden.clone()), &t), number(names.len())]))];
        for (i, name) in names.into_iter().enumerate() {
            begin.push(declare(name, node(Kind::Index { object: Box::new(node(Kind::Name(whole.clone()), &t)), index: Box::new(number(i)) }, &t)));
        }
        Ok((hidden, begin))
    }

    /// `TARGET.add(...)`, `.insert`, `.remove` may change the target (docs/yep/YEP-0014-methods-of-values.md).
    fn changing(&mut self, t: &Token, call: Node) -> Res<Node> {
        let Kind::Call { callee, args } = &call.kind else { return Ok(call) };
        let Kind::Member { object, name: method } = &callee.kind else { return Ok(call) };
        if !matches!(method.as_str(), "add" | "insert" | "remove") {
            return Ok(call);
        }
        let mut base = &**object;
        while let Kind::Index { object, .. } = &base.kind {
            base = object;
        }
        if !matches!(base.kind, Kind::Name(_) | Kind::Member { .. }) {
            return Ok(call);
        }
        if let Kind::Name(name) = &object.kind {
            if name == "self" || self.modules.contains(name) || self.std_used.iter().any(|(n, _)| n == name) && !self.bound.contains(name) {
                return Ok(call);
            }
        }
        let (hidden, target) = settle(t, (**object).clone(), !args.iter().any(has_call))?;
        let store = Box::new(assignment(t, target.clone(), node(Kind::Name("\u{1}r".into()), t))?);
        let callee = Box::new(Node { kind: Kind::Member { object: Box::new(target), name: method.clone() }, pos: callee.pos });
        Ok(node(Kind::Change { hidden, call: Box::new(node(Kind::Call { callee, args: args.clone() }, t)), store }, t))
    }

    fn branch(&mut self) -> Res<Node> {
        self.need("{")?;
        self.skip();
        let value = self.within(true, |p| p.expr(0))?;
        self.skip();
        if self.t().kind != "}" {
            return self.fail("a branch of an if that gives a value is one expression");
        }
        self.take();
        Ok(value)
    }

    /// `if C { A } else { B }` as a value (docs/yep/YEP-0011-if-as-a-value.md)
    fn choice(&mut self, t: &Token) -> Res<Node> {
        let cond = Box::new(self.header()?);
        let yes = Box::new(self.branch()?);
        self.skip();
        if self.accept("else").is_none() {
            return self.fail("an if that gives a value needs an else");
        }
        let no = Box::new(if self.t().kind == "if" {
            let inner = self.take();
            self.choice(&inner)?
        } else {
            self.branch()?
        });
        Ok(node(Kind::Choose { cond, yes, no }, t))
    }

    /// `LEFT[index]` or `LEFT[from:to]` (docs/yep/YEP-0010-slices.md)
    fn part(&mut self, t: &Token, left: Node) -> Res<Node> {
        self.within(true, |p| p.part_(t, left))
    }
    fn part_(&mut self, t: &Token, left: Node) -> Res<Node> {
        self.take();
        let start = if self.t().kind == ":" { literal(Lit::Null, t) } else { self.expr(0)? };
        if self.accept(":").is_none() {
            self.need("]")?;
            return Ok(node(Kind::Index { object: Box::new(left), index: Box::new(start) }, t));
        }
        let stop = if self.t().kind == "]" { literal(Lit::Null, t) } else { self.expr(0)? };
        self.need("]")?;
        Ok(hidden_call(t, "cut", vec![left, start, stop]))
    }

    fn expr(&mut self, minimum: i32) -> Res<Node> {
        self.nesting += 1;
        self.not_deeper(self.nesting, MAX_NESTING)?;
        let made = self.expr_inner(minimum)?;
        self.nesting -= 1;
        Ok(made)
    }

    fn expr_inner(&mut self, minimum: i32) -> Res<Node> {
        let t = self.take();
        let k = t.kind;
        let mut left = match k {
            "NUMBER" => node(
                Kind::Literal(match &t.value {
                    Val::Int(i) => Lit::Int(i.clone()),
                    Val::Float(f) => Lit::Float(*f),
                    _ => unreachable!("a number token carries a number"),
                }),
                &t,
            ),
            "STRING" => node(Kind::Literal(Lit::Str(t.text().to_string())), &t),
            "true" => node(Kind::Literal(Lit::Bool(true)), &t),
            "false" => node(Kind::Literal(Lit::Bool(false)), &t),
            "null" => node(Kind::Literal(Lit::Null), &t),
            "FSTRING" => {
                let mut parts = Vec::new();
                match &t.parts {
                    None => text_parts(t.text(), &t, &mut parts),
                    Some(pieces) => {
                        for piece in pieces.iter() {
                            match piece {
                                Piece::Text(text) => text_parts(text, &t, &mut parts),
                                Piece::Code(tokens) => {
                                    let outer = (std::mem::replace(&mut self.ts, tokens.clone()), self.i, std::mem::take(&mut self.open_calls));
                                    self.i = 0;
                                    let mut value = self.expr(0)?;
                                    if self.t().kind == "FORMAT" {
                                        let format = self.take();
                                        let spec = node(Kind::Literal(Lit::Str(format.text().to_string())), &format);
                                        value = hidden_call(&format, "form", vec![value, spec]);
                                    }
                                    parts.push(Part::Expr(value));
                                    self.need("}")?;
                                    (self.ts, self.i, self.open_calls) = outer;
                                }
                            }
                        }
                    }
                }
                node(Kind::Template(parts), &t)
            }
            "fn" => {
                let outer = self.above.clone();
                let params = self.parameters()?;
                let result = if self.accept("->").is_some() { Some(self.type_spec()?) } else { None };
                let body = self.body_of(&t, true)?;
                self.above = outer;
                node(Kind::Lambda { params, body, result }, &t)
            }
            "if" => self.choice(&t)?,
            "ID" => {
                if is_std_name(t.text()) && !self.std_used.iter().any(|(name, _)| name == t.text()) {
                    self.std_used.push((t.text().to_string(), t.clone()));
                }
                if t.text() == "super" && matches!(self.above, Above::Parent | Above::NoParent(_)) && self.t().kind == "." {
                    if let Above::NoParent(class) = &self.above {
                        return Err(SourceError::at(format!("{} has no parent, so there is no super", class), t.line, t.col));
                    }
                    let dot = self.take();
                    let name = self.need("ID")?.text().to_string();
                    if self.t().kind != "(" {
                        return Err(SourceError::at(format!("super is for calls: super.{}(...)", name), t.line, t.col));
                    }
                    node(Kind::Super(name), &dot)
                } else if is_part_name(t.text()) && self.is_bare_part(t.text()) {
                    if !self.std_used.iter().any(|(name, _)| name == "ui") {
                        self.std_used.push(("ui".to_string(), t.clone()));
                    }
                    node(Kind::Member { object: Box::new(node(Kind::Name("ui".to_string()), &t)), name: t.text().to_string() }, &t)
                } else {
                    node(Kind::Name(t.text().to_string()), &t)
                }
            }
            "-" | "+" | "!" | "not" => {
                let operand = self.expr(if k == "-" || k == "+" { 7 } else { 3 })?;
                node(Kind::Unary { op: k, operand: Box::new(operand) }, &t)
            }
            "(" => {
                if self.accept(")").is_some() {
                    node(Kind::Tuple(Vec::new()), &t)
                } else {
                    let first = self.within(true, |p| p.expr(0))?;
                    if self.accept(",").is_some() {
                        let mut items = vec![first];
                        items.extend(self.items(")")?);
                        node(Kind::Tuple(items), &t)
                    } else {
                        self.need(")")?;
                        first
                    }
                }
            }
            "@" => {
                self.need("{")?;
                let items = self.items("}")?;
                node(Kind::Set(items), &t)
            }
            "[" if self.t().kind == "for" => self.looped()?,
            "[" => {
                let items = self.items("]")?;
                node(Kind::List(items), &t)
            }
            "{" => {
                let mut pairs = Vec::new();
                self.skip_lines();
                if self.t().kind != "}" {
                    loop {
                        let key = self.within(true, |p| p.expr(0))?;
                        self.need(":")?;
                        self.skip_lines();
                        let value = self.within(true, |p| p.expr(0))?;
                        pairs.push((key, value));
                        self.skip_lines();
                        if self.accept(",").is_none() {
                            break;
                        }
                        self.skip_lines();
                        if self.t().kind == "}" {
                            break;
                        }
                    }
                }
                self.need("}")?;
                node(Kind::Map(pairs), &t)
            }
            _ => return Err(SourceError::at(format!("expected expression, got {}", k), t.line, t.col)),
        };
        let mut steps = 0;
        loop {
            left = self.chain_of(&t, left)?;
            steps += 1;
            self.not_deeper(steps, MAX_STEPS)?;
            let op = self.t().kind;
            if minimum <= 4 && self.pair("?") {
                left = self.instead(left)?;
                continue;
            }
            if op == "ID" && minimum <= 6 && self.t().text() == "div" {
                // `a div b` (docs/yep/YEP-0017-div.md): the word stands where only an operator can
                self.take();
                self.skip_lines();
                let right = self.expr(7)?;
                left = hidden_call(&t, "div", vec![left, right]);
                continue;
            }
            if op == "ID" && minimum <= 4 && self.t().text() == "is" {
                // a word only here, where no name can stand
                let word = self.take();
                if matches!(self.t().kind, "NUMBER" | "STRING" | "FSTRING" | "true" | "false") {
                    return Err(SourceError::at("`is` asks for a type; two values are compared with ==", word.line, word.col));
                }
                let of = self.type_spec()?;
                left = node(Kind::Is { value: Box::new(left), of }, &word);
                continue;
            }
            let op = if op == "not" && self.peek(1).kind == "in" { "not in" } else { op };
            let p = precedence(op);
            if p < minimum {
                break;
            }
            if p == 3 || p == 4 {
                left = self.comparison(&t, left)?;
                continue;
            }
            self.take();
            self.skip_lines();
            let right = self.expr(if op == "**" { p } else { p + 1 })?;
            left = node(Kind::Binary { op, left: Box::new(left), right: Box::new(right) }, &t);
        }
        Ok(left)
    }

    /// Do `?.` or `??` stand here?  Both characters without a space between them.
    fn pair(&self, second: &str) -> bool {
        let here = self.t();
        if here.kind != "?" {
            return false;
        }
        let after = self.peek(1);
        after.kind == second && after.line == here.line && after.col == here.col + 1
    }

    fn instead(&mut self, left: Node) -> Res<Node> {
        self.take();
        let t = self.take();
        self.skip_lines();
        let other = self.expr(5)?;
        Ok(unless_null(&t, left, |value| (other, value)))
    }

    /// `LEFT?[KEY]` and the rest of its chain: null when LEFT is null or has no such key or place; `LEFT?[A:B]`: null when LEFT is null.
    fn maybe_part(&mut self, start: &Token, left: Node) -> Res<Node> {
        self.take();
        let t = self.t().clone();
        let here = held(&t, &left);
        let null = || node(Kind::Literal(Lit::Null), &t);
        let key = match self.part(&t, here.clone())? {
            Node { kind: Kind::Index { index, .. }, .. } => *index,
            cut => {
                let rest = self.chain_of(start, cut)?;
                return Ok(unless_null(&t, left, |_| (null(), rest)));
            }
        };
        let calm = matches!(key.kind, Kind::Literal(_) | Kind::Name(_));
        let name = if calm { key.clone() } else { Node { kind: Kind::Name(format!("\u{1}j{}:{}", t.line, t.col)), pos: key.pos } };
        let rest = self.chain_of(start, node(Kind::Index { object: Box::new(here.clone()), index: Box::new(name.clone()) }, &t))?;
        let cond = Box::new(hidden_call(&t, "gap", vec![here.clone(), name.clone()]));
        let there = node(Kind::Choose { cond, yes: Box::new(null()), no: Box::new(rest) }, &t);
        let made = match name.kind {
            Kind::Name(name) if !calm => {
                let inner = node(Kind::Once { name, value: Box::new(key), body: Box::new(there) }, &t);
                let cond = Box::new(node(Kind::Binary { op: "==", left: Box::new(here.clone()), right: Box::new(null()) }, &t));
                node(Kind::Choose { cond, yes: Box::new(null()), no: Box::new(inner) }, &t)
            }
            _ => there,
        };
        Ok(match here.kind {
            Kind::Name(name) if !calm_place(&left) => node(Kind::Once { name, value: Box::new(left), body: Box::new(made) }, &t),
            _ => made,
        })
    }

    /// What stands behind a value: `.NAME`, `(...)`, `[...]`, and after `?.NAME` everything else of the chain: nothing of it is worked out when the value is null.
    /// `CALL { ... }`: what stands in the braces belongs to it (docs/yep/YEP-0035-parts-in-braces.md; selfhost/parser.yus has the same)
    fn with_parts(&mut self, t: &Token, left: Node) -> Res<Node> {
        let here = self.t().clone();
        let (callee, args, mut named) = match left.kind {
            Kind::Call { callee, args } => (callee, args, Vec::new()),
            Kind::NamedCall { callee, args, named } => (callee, args, named),
            _ => (Box::new(left), Vec::new(), Vec::new()),
        };
        if named.iter().any(|(name, _)| name == "children") {
            return self.fail("the parts stand in the braces already: leave children = ... out");
        }
        let name = format!("\u{1}p{}:{}", here.line, here.col);
        let called = if let Kind::Name(called) = &callee.kind { Some(called.clone()) } else { None };
        let unknown = called.as_ref().is_some_and(|c| !self.is_declared(c));
        if unknown && called.is_some_and(|c| OTHER_BLOCKS.contains(&c.as_str())) {
            return self.fail("expected newline or semicolon");
        }
        let before = (self.in_function, self.loop_depth, self.no_return);
        let at_before = std::mem::replace(&mut self.no_return_at, if unknown { Some((here.line, here.col)) } else { None });
        (self.in_function, self.loop_depth, self.no_return) = (false, 0, "no return in the braces of a part: a value on a line of its own is a part");
        if self.parts_open == 0 {
            self.parts_line = here.line;
        }
        self.parts_open += 1;
        self.names_open += 1;
        let lines = self.block()?;
        self.parts_open -= 1;
        self.names_open -= 1;
        (self.in_function, self.loop_depth, self.no_return) = before;
        self.no_return_at = at_before;
        let parts = if lines.iter().all(|one| matches!(&one.kind, Kind::Expr(value) if self.is_always_part(value))) {
            node(Kind::List(lines.into_iter().map(|one| if let Kind::Expr(value) = one.kind { *value } else { one }).collect()), &here)
        } else {
            let mut body = vec![node(Kind::Declare { name: name.clone(), value: Box::new(node(Kind::List(Vec::new()), &here)), mutable: true, annotation: None }, &here)];
            body.extend(gathered(lines, &name, true));
            body.push(node(Kind::Return(Some(Box::new(node(Kind::Name(name), &here)))), &here));
            node(Kind::Call { callee: Box::new(node(Kind::Lambda { params: Params::default(), body, result: None }, &here)), args: Vec::new() }, &here)
        };
        named.push(("children".to_string(), parts));
        Ok(self.styled(node(Kind::NamedCall { callee, args, named }, t)))
    }
    /// `card(padding = 20, tilt = 8)`: what is said about the look of a part goes to its parameter `style`, what moves it is put around it (docs/yep/YEP-0038-looks-by-name.md)
    fn styled(&self, call: Node) -> Node {
        let pos = call.pos;
        let at = |kind: Kind| Node { kind, pos };
        let Kind::NamedCall { callee, args, named } = call.kind else { return call };
        let own = match &callee.kind {
            Kind::Member { name, .. } if self.is_of_ui(&callee) => part_words(|parts, _, _| parts.get(name).cloned().flatten()),
            _ => None,
        };
        let Some(own) = own else { return at(Kind::NamedCall { callee, args, named }) };
        let (mut looks, mut moves, mut rest) = (Vec::new(), Vec::new(), Vec::new());
        for (name, value) in named {
            if name == "id" && !own.contains(&name) {
                moves.push(("mark".to_string(), value));
                continue;
            }
            let (is_look, is_move) = part_words(|_, styles, effects| (styles.contains(&name) && !own.contains(&name), effects.contains_key(&name)));
            if is_move && (name != "hover" || matches!(value.kind, Kind::Literal(_))) {
                moves.push((name, value));
            } else if is_look {
                looks.push((at(Kind::Literal(Lit::Str(name))), value));
            } else {
                rest.push((name, value));
            }
        }
        if !looks.is_empty() {
            let looks = at(Kind::Map(looks));
            match rest.iter().position(|(name, _)| name == "style") {
                Some(i) => {
                    let before = std::mem::replace(&mut rest[i].1, at(Kind::Break));
                    rest[i].1 = at(Kind::Binary { op: "+", left: Box::new(before), right: Box::new(looks) });
                }
                None => rest.push(("style".to_string(), looks)),
            }
        }
        let mut made = at(if rest.is_empty() { Kind::Call { callee, args } } else { Kind::NamedCall { callee, args, named: rest } });
        for (name, value) in moves {
            let words = part_words(|_, _, effects| effects[&name].clone());
            let around = Box::new(at(Kind::Member { object: Box::new(at(Kind::Name("ui".to_string()))), name }));
            let word = |key: &Node| match &key.kind {
                Kind::Literal(Lit::Str(s)) if words.contains(s) => Some(s.clone()),
                _ => None,
            };
            made = at(match value.kind {
                Kind::Literal(Lit::Bool(true)) => Kind::Call { callee: around, args: vec![made] },
                Kind::Map(pairs) if !pairs.is_empty() && pairs.iter().all(|(key, _)| word(key).is_some()) => {
                    let named = pairs.into_iter().filter_map(|(key, v)| word(&key).map(|k| (k, v))).collect();
                    Kind::NamedCall { callee: around, args: vec![made], named }
                }
                kind => Kind::Call { callee: around, args: vec![made, Node { kind, pos: value.pos }] },
            });
        }
        made
    }
    /// `[for x in xs { x * 2 }]`: a list made by a loop (docs/yep/YEP-0036-lists-by-loops.md); every value of a line is an item as it is, null and lists too
    fn looped(&mut self) -> Res<Node> {
        let here = self.t().clone();
        let name = format!("\u{1}l{}:{}", here.line, here.col);
        let before = (self.in_function, self.loop_depth, self.no_return, self.parts_open, self.parts_may);
        (self.in_function, self.loop_depth, self.no_return, self.parts_open, self.parts_may) =
            (false, 0, "no return in a list that a loop makes: a value on a line of its own is an item", 0, true);
        let at_before = self.no_return_at.take();
        let lines = vec![self.statement()?];
        self.no_return_at = at_before;
        (self.in_function, self.loop_depth, self.no_return, self.parts_open, self.parts_may) = before;
        self.skip_lines();
        self.need("]")?;
        let mut body = vec![node(Kind::Declare { name: name.clone(), value: Box::new(node(Kind::List(Vec::new()), &here)), mutable: true, annotation: None }, &here)];
        body.extend(gathered(lines, &name, false));
        body.push(node(Kind::Return(Some(Box::new(node(Kind::Name(name), &here)))), &here));
        Ok(node(Kind::Call { callee: Box::new(node(Kind::Lambda { params: Params::default(), body, result: None }, &here)), args: Vec::new() }, &here))
    }
    fn is_always_part(&self, value: &Node) -> bool {
        let (Kind::Call { callee, args } | Kind::NamedCall { callee, args, .. }) = &value.kind else { return false };
        let Kind::Member { name, .. } = &callee.kind else { return false };
        self.is_of_ui(callee) && (ALWAYS.contains(&name.as_str()) || part_words(|_, _, effects| effects.contains_key(name)) && args.first().is_some_and(|a| self.is_always_part(a)))
    }
    /// ui.NAME, where `ui` is the library
    fn is_of_ui(&self, callee: &Node) -> bool {
        let Kind::Member { object, .. } = &callee.kind else { return false };
        matches!(&object.kind, Kind::Name(from) if from == "ui")
            && (!self.bound.contains("ui") || self.modules.iter().any(|m| m == "ui"))
            && !self.file_modules.iter().any(|m| m == "ui")
    }
    /// NAME(...) or NAME { ... } with a name of std.ui, where parts are made; a name of the program is stronger, also one that stands further below
    fn is_bare_part(&mut self, name: &str) -> bool {
        if !matches!(self.t().kind, "(" | "{") {
            return false;
        }
        // (card(size = fluid(20, 40)) { ... }: the brackets belong to a call with braces)
        if self.names_open == 0 && !(self.parts_may && self.braces_behind(self.i)) && !self.open_calls.iter().any(|at| self.braces_behind(*at)) {
            return false;
        }
        !self.is_declared(name)
    }
    /// Does a { follow at this place, or behind the brackets that begin here?
    fn braces_behind(&self, from: usize) -> bool {
        if self.ts[from].kind == "{" {
            return true;
        }
        let (mut at, mut depth) = (from, 0i32);
        loop {
            match self.ts[at].kind {
                "EOF" => return false,
                "(" | "[" | "{" => depth += 1,
                ")" | "]" | "}" => depth -= 1,
                _ => {}
            }
            at += 1;
            if depth == 0 {
                return self.ts[at].kind == "{";
            }
        }
    }
    /// Does the file declare this name anywhere, above or below?
    fn is_declared(&mut self, name: &str) -> bool {
        if self.bound.contains(name) {
            return true;
        }
        let ts = &self.ts;
        let below = self.below.get_or_insert_with(|| {
            let declares = |t: &Token| matches!(t.kind, "fn" | "let" | "var") || t.kind == "ID" && matches!(t.text(), "class" | "struct" | "enum" | "interface" | "as");
            ts.windows(2).filter(|pair| pair[1].kind == "ID" && declares(&pair[0])).map(|pair| pair[1].text().to_string()).collect()
        });
        below.contains(name)
    }
    fn chain_of(&mut self, start: &Token, mut left: Node) -> Res<Node> {
        let mut steps = 0;
        loop {
            let op = self.t().kind;
            steps += 1;
            self.not_deeper(steps, MAX_STEPS)?;
            if op == "." {
                let dot = self.take();
                let name = self.need("ID")?.text().to_string();
                left = node(Kind::Member { object: Box::new(left), name }, &dot);
            } else if op == "(" {
                self.take();
                let mut call = self.call_args(start, left)?;
                // (braces with parts belong to the call: with_parts looks at its words)
                if self.t().kind != "{" || !self.parts_may {
                    call = self.styled(call);
                }
                left = self.changing(start, call)?;
            } else if op == "{" && self.parts_may && matches!(left.kind, Kind::Name(_) | Kind::Member { .. } | Kind::Call { .. } | Kind::NamedCall { .. }) {
                left = self.with_parts(start, left)?;
            } else if op == "[" {
                left = self.part(start, left)?;
            } else if self.pair("[") {
                self.nulls += 1;
                self.not_deeper(self.nulls, MAX_NULLS)?;
                let made = self.maybe_part(start, left)?;
                self.nulls -= 1;
                return Ok(made);
            } else if self.pair(".") {
                self.nulls += 1;
                self.not_deeper(self.nulls, MAX_NULLS)?;
                self.take();
                let dot = self.take();
                let name = self.need("ID")?.text().to_string();
                let here = held(&dot, &left);
                let rest = self.chain_of(start, node(Kind::Member { object: Box::new(here), name }, &dot))?;
                self.nulls -= 1;
                return Ok(unless_null(&dot, left, |_| (node(Kind::Literal(Lit::Null), &dot), rest)));
            } else {
                return Ok(left);
            }
        }
    }

    /// `A OP B OP C ...`: a chain like `0 < x < 10` (docs/yep/YEP-0016-between.md), else the binary operators by their precedence
    fn comparison(&mut self, t: &Token, left: Node) -> Res<Node> {
        let mut operands = vec![left];
        let mut starts = vec![t.clone()];
        let mut ops: Vec<&'static str> = Vec::new();
        loop {
            let op = self.t().kind;
            let op = if op == "not" && self.peek(1).kind == "in" { "not in" } else { op };
            if !matches!(precedence(op), 3 | 4) {
                break;
            }
            if op == "not in" {
                self.take();
            }
            self.take();
            self.skip_lines();
            starts.push(self.t().clone());
            ops.push(op);
            self.not_deeper(ops.len(), MAX_NESTING)?;
            let mut right = self.expr(5)?;
            while self.pair("?") {
                right = self.instead(right)?;
            }
            operands.push(right);
        }
        if ops.len() > 1 && ops.iter().all(|op| matches!(*op, "<" | "<=" | ">" | ">=" | "==")) {
            let first = operands.remove(0);
            return Ok(chain(t, first, &ops, operands, 0));
        }
        for level in [4, 3] {
            let mut i = 0;
            while i < ops.len() {
                if precedence(ops[i]) == level {
                    let right = operands.remove(i + 1);
                    let op = ops.remove(i);
                    let here = std::mem::replace(&mut operands[i], node(Kind::Literal(Lit::Null), t));
                    operands[i] = node(Kind::Binary { op, left: Box::new(here), right: Box::new(right) }, &starts[i]);
                    starts.remove(i + 1);
                } else {
                    i += 1;
                }
            }
        }
        Ok(operands.remove(0))
    }

    /// Line ends where a map, a set or an expression cannot end yet (YEP-0003); a `;` still ends the statement.
    fn skip_lines(&mut self) {
        while self.t().kind == "NL" && matches!(&self.t().value, Val::Text(text) if text == "\n") {
            self.take();
        }
    }
    fn items(&mut self, end: &str) -> Res<Vec<Node>> {
        self.within(true, |p| p.items_(end))
    }
    fn items_(&mut self, end: &str) -> Res<Vec<Node>> {
        let mut out = Vec::new();
        self.skip_lines();
        if self.t().kind != end {
            loop {
                out.push(self.expr(0)?);
                self.skip_lines();
                if self.accept(",").is_none() {
                    break;
                }
                self.skip_lines();
                if self.t().kind == end {
                    break;
                }
            }
        }
        self.need(end)?;
        Ok(out)
    }
}
