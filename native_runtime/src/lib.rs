//! Independent YumiScript toolchain: a lexer, parser and bytecode compiler for `.yus` source and a runtime for `.ybc` v3
//! bytecode, in Rust, with no Python. `yumiscript-rt` runs bytecode; `yumiscript` also compiles source.
pub mod buffers;
pub mod builtins;
pub mod collections;
pub mod compiler;
pub mod driver;
pub mod json;
pub mod jsonvalue;
pub mod lexer;
pub mod methods;
pub mod objects;
pub mod ops;
pub mod parser;
pub mod shaped;
pub mod stdlib;
pub mod types;
pub mod unicode_data;
pub mod value;
pub mod vm;
