//! Hash-indexed dictionaries and sets.
//!
//! Entries keep their insertion order (the order a map prints and iterates in, as in the reference). Lookup goes through a
//! hash index that is built only once a collection outgrows `LINEAR`, because for a handful of entries a scan is faster.
//! `hash_value` agrees with `value::equal`: values that compare equal (1, 1.0 and true, or two equal tuples) hash alike.
use crate::value::{equal, range_len, Value};
use num_bigint::BigInt;
use std::collections::hash_map::RandomState;
use std::collections::HashMap;
use std::hash::{BuildHasher, BuildHasherDefault, Hasher};
use std::ops::Deref;
use std::rc::Rc;

/// Up to this many entries a lookup scans; beyond it the index is used.
const LINEAR: usize = 8;
const NONE: u32 = u32::MAX;

/// The index maps an already well mixed hash to the newest entry with that hash; older ones are chained through `next`.
#[derive(Default)]
struct PassThrough(u64);

impl Hasher for PassThrough {
    fn finish(&self) -> u64 {
        self.0
    }
    fn write(&mut self, bytes: &[u8]) {
        for b in bytes {
            self.0 = self.0.rotate_left(8) ^ *b as u64;
        }
    }
    fn write_u64(&mut self, n: u64) {
        self.0 = n;
    }
}

#[derive(Clone, Default)]
struct Index {
    heads: HashMap<u64, u32, BuildHasherDefault<PassThrough>>,
    next: Vec<u32>,
}

impl Index {
    fn build<'a>(keys: impl Iterator<Item = &'a Value>) -> Index {
        let mut index = Index::default();
        for (at, key) in keys.enumerate() {
            index.add(hash_value(key), at);
        }
        index
    }
    fn add(&mut self, hash: u64, at: usize) {
        let head = self.heads.insert(hash, at as u32).unwrap_or(NONE);
        self.next.push(head);
    }
    fn find<'a>(&self, hash: u64, key: &Value, key_at: impl Fn(usize) -> &'a Value) -> Option<usize> {
        let mut at = *self.heads.get(&hash)?;
        while at != NONE {
            if equal(key_at(at as usize), key) {
                return Some(at as usize);
            }
            at = self.next[at as usize];
        }
        None
    }
}

/// A dictionary: ordered entries and, for larger ones, a hash index.
#[derive(Clone, Default)]
pub struct MapData {
    entries: Vec<(Value, Value)>,
    index: Option<Index>,
}

impl MapData {
    pub fn new() -> MapData {
        MapData::default()
    }
    pub fn len(&self) -> usize {
        self.entries.len()
    }
    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }
    pub fn iter(&self) -> std::slice::Iter<'_, (Value, Value)> {
        self.entries.iter()
    }
    fn position(&self, key: &Value) -> Option<usize> {
        match &self.index {
            None => self.entries.iter().position(|(k, _)| equal(k, key)),
            Some(index) => index.find(hash_value(key), key, |at| &self.entries[at].0),
        }
    }
    pub fn get(&self, key: &Value) -> Option<&Value> {
        self.position(key).map(|at| &self.entries[at].1)
    }
    pub fn get_mut(&mut self, key: &Value) -> Option<&mut Value> {
        let at = self.position(key)?;
        Some(&mut self.entries[at].1)
    }
    /// Set `key` (the caller has checked that it is hashable): an existing key keeps its position.
    pub fn insert(&mut self, key: Value, value: Value) {
        if let Some(at) = self.position(&key) {
            self.entries[at].1 = value;
            return;
        }
        match &mut self.index {
            Some(index) => index.add(hash_value(&key), self.entries.len()),
            None if self.entries.len() >= LINEAR => {
                let mut index = Index::build(self.entries.iter().map(|(k, _)| k));
                index.add(hash_value(&key), self.entries.len());
                self.index = Some(index);
            }
            None => {}
        }
        self.entries.push((key, value));
    }
}

/// A set: distinct items in first-seen order, with a hash index for larger ones.
#[derive(Clone, Default)]
pub struct SetData {
    items: Vec<Value>,
    index: Option<Index>,
}

impl Deref for SetData {
    type Target = [Value];
    fn deref(&self) -> &[Value] {
        &self.items
    }
}

impl SetData {
    /// Build a set from items the caller has checked to be hashable; later duplicates are dropped.
    pub fn from_items(items: Vec<Value>) -> SetData {
        let mut set = SetData::default();
        for item in items {
            set.insert(item);
        }
        set
    }
    /// The items as a loop meets them: a set of whole numbers from the smallest on, any other in the order in which they were added (as in built programs, `rt_iter`).
    pub fn walked(&self) -> Vec<Value> {
        let mut items = self.to_vec();
        if items.iter().all(|v| matches!(v, Value::Int(_) | Value::Big(_))) {
            items.sort_by(|a, b| if matches!(crate::ops::binary("<", a, b), Ok(Value::Bool(true))) { std::cmp::Ordering::Less } else { std::cmp::Ordering::Greater });
        }
        items
    }
    pub fn contains(&self, item: &Value) -> bool {
        match &self.index {
            None => self.items.iter().any(|x| equal(x, item)),
            Some(index) => index.find(hash_value(item), item, |at| &self.items[at]).is_some(),
        }
    }
    pub fn insert(&mut self, item: Value) {
        if self.contains(&item) {
            return;
        }
        match &mut self.index {
            Some(index) => index.add(hash_value(&item), self.items.len()),
            None if self.items.len() >= LINEAR => {
                let mut index = Index::build(self.items.iter());
                index.add(hash_value(&item), self.items.len());
                self.index = Some(index);
            }
            None => {}
        }
        self.items.push(item);
    }
}

thread_local! {
    // Random per run, so a crafted set of keys cannot force collisions. The order of entries never depends on the hash.
    static STATE: RandomState = RandomState::new();
    // The same for numbers: two random words, the second one odd.
    static INTEGERS: (u64, u64) = STATE.with(|state| (state.hash_one(1u8), state.hash_one(2u8) | 1));
}

// the formula of rt_hash_word in selfhost/native/rt/map.yus, for everything but texts
fn mix(x: u64) -> u64 {
    INTEGERS.with(|key| {
        let product = (x ^ key.0) as i64 as i128 * key.1 as i64 as i128;
        let h = (product as u64 ^ (product >> 64) as u64).wrapping_mul(0x9e37_79b9_7f4a_7c15);
        h ^ (h >> 32)
    })
}

fn hash_big(b: &BigInt) -> u64 {
    let (sign, digits) = b.to_u64_digits();
    let mut h = hash_int(sign as i64 + 0x51);
    for d in digits {
        h = hash_int((h ^ d) as i64);
    }
    h
}

fn hash_int(i: i64) -> u64 {
    mix(i as u64)
}

/// Hash consistent with `equal`. Lists and maps are not hashable (the caller rejects them first); they hash to 0 here.
pub fn hash_value(v: &Value) -> u64 {
    match v {
        Value::Null => 0x9e37_79b9,
        Value::Bool(b) => hash_int(*b as i64),
        Value::Int(i) => hash_int(*i),
        Value::Big(b) => hash_big(b),
        Value::Float(f) => {
            if f.is_nan() {
                0x7ff8_0000
            } else if f.fract() == 0.0 && f.is_finite() {
                if *f >= -9.223_372_036_854_775_808e18 && *f < 9.223_372_036_854_775_808e18 {
                    hash_int(*f as i64)
                } else {
                    num_traits::FromPrimitive::from_f64(*f).map(|b: BigInt| hash_big(&b)).unwrap_or(0)
                }
            } else if f.is_infinite() {
                hash_int(f.to_bits() as i64)
            } else {
                hash_int((f.to_bits() ^ 0xf10a7) as i64)
            }
        }
        Value::Str(s) => STATE.with(|state| state.hash_one(&**s)),
        Value::Tuple(items) => items.iter().fold(mix(items.len() as u64 + 0x7001), |h, x| mix(h ^ hash_value(x))),
        // order does not matter for a set: add the element hashes
        Value::Set(items) => items.iter().fold(mix(items.len() as u64 + 0x5e7), |h, x| h.wrapping_add(hash_value(x))),
        Value::Range(a, b, c) => {
            let n = range_len(*a, *b, *c);
            match n {
                0 => 0x7a0,
                1 => mix(hash_int(*a) ^ 1),
                _ => mix(mix(hash_int(*a) ^ n as u64) ^ hash_int(*c)),
            }
        }
        Value::Closure(x) => ptr_hash(Rc::as_ptr(x) as usize),
        Value::Object(x) if x.is_struct() => x.fields.borrow().iter().fold(mix(x.record.id as u64 + 0x57), |h, item| mix(h ^ hash_value(item))),
        Value::Object(x) => ptr_hash(Rc::as_ptr(x) as usize),
        Value::Module(x) => ptr_hash(Rc::as_ptr(x) as usize),
        Value::Record(x) => ptr_hash(Rc::as_ptr(x) as usize),
        Value::EnumType(x) => ptr_hash(Rc::as_ptr(x) as usize),
        Value::EnumItem(x) => ptr_hash(Rc::as_ptr(x) as usize),
        Value::Iter(x) => ptr_hash(Rc::as_ptr(x) as *const u8 as usize),
        Value::Builtin(name) => STATE.with(|state| state.hash_one(name)),
        Value::Buf(x) => ptr_hash(Rc::as_ptr(x) as *const u8 as usize),
        Value::Method(x) => ptr_hash(Rc::as_ptr(x) as *const u8 as usize),
        Value::Bound(x) => ptr_hash(Rc::as_ptr(&x.buffer) as *const u8 as usize) ^ STATE.with(|state| state.hash_one(&x.method)),
        Value::List(_) | Value::Written(_) | Value::Map(_) => 0,
    }
}

fn ptr_hash(address: usize) -> u64 {
    mix(address as u64)
}

/// A fast hasher for the short names of scopes (the standard SipHash is built to resist attackers, which scope lookups
/// do not need: names come from the program text, and a clash only costs a slower lookup).
#[derive(Default, Clone, Copy)]
pub struct NameHasher(u64);

impl std::hash::Hasher for NameHasher {
    fn write(&mut self, bytes: &[u8]) {
        let mut h = self.0;
        let mut chunks = bytes.chunks_exact(8);
        for c in &mut chunks {
            h = (h.rotate_left(5) ^ u64::from_le_bytes(c.try_into().unwrap())).wrapping_mul(0x517c_c1b7_2722_0a95);
        }
        let mut tail = 0u64;
        for (i, b) in chunks.remainder().iter().enumerate() {
            tail |= (*b as u64) << (8 * i);
        }
        self.0 = (h.rotate_left(5) ^ tail).wrapping_mul(0x517c_c1b7_2722_0a95);
    }
    fn finish(&self) -> u64 {
        self.0 ^ (self.0 >> 29)
    }
}

pub type NameMap<V> = std::collections::HashMap<String, V, std::hash::BuildHasherDefault<NameHasher>>;
