//! Shared command-line plumbing: reading `.ybc` files, running a program with YumiScript' exit codes, and rendering errors with
//! a short source excerpt like `yumiscript_core/diagnostic.py` does.
use crate::{json, value, vm};
use std::io::Write;
use std::path::Path;

pub const MAGIC: &[u8] = b"YUMISCBC\x03\n";

/// Parse the bytes of an `.ybc` v3 file into a runnable program.
pub fn load_ybc(data: &[u8]) -> Result<vm::Program, String> {
    if data.len() > vm::MAX_BYTES {
        return Err("invalid bytecode: file too large".into());
    }
    if !data.starts_with(MAGIC) {
        return Err("invalid bytecode: unsupported magic or format version (v3 only)".into());
    }
    std::str::from_utf8(&data[MAGIC.len()..])
        .map_err(|e| e.to_string())
        .and_then(json::parse)
        .and_then(|j| vm::load(&j))
        .map_err(|e| format!("invalid bytecode: {}", e))
}

fn expand_tabs(text: &str) -> String {
    let mut out = String::new();
    let mut column = 0;
    for c in text.chars() {
        if c == '\t' {
            let fill = 4 - column % 4;
            out.push_str(&" ".repeat(fill));
            column += fill;
        } else {
            out.push(c);
            column += 1;
        }
    }
    out
}

/// `file:line:col: detail`, plus the source line with a caret and a hint, as the reference prints it.
pub fn describe(file: &str, line: u32, col: u32, detail: &str, inline: Option<&str>, calls: &str) -> String {
    let mut result = if file.is_empty() { format!("{}:{}: {}", line, col, detail) } else { format!("{}:{}:{}: {}", file, line, col, detail) };
    let mut text: Option<String> = None;
    if !file.is_empty() && line <= 100_000 {
        let path = Path::new(file);
        if path.extension().is_some_and(|e| e == "yus" || e == "yumiscript") && path.is_file() && std::fs::metadata(path).map(|m| m.len() <= 1024 * 1024).unwrap_or(false) {
            if let Ok(content) = std::fs::read_to_string(path) {
                text = content.split_inclusive('\n').nth(line as usize - 1).map(|l| l.trim_end_matches(['\r', '\n']).to_string());
            }
        }
    } else if let Some(source) = inline {
        text = source.split('\n').nth(line as usize - 1).map(str::to_string);
    }
    if let Some(line_text) = text {
        let chars: Vec<char> = line_text.chars().collect();
        let offset = (col as usize).saturating_sub(1).min(chars.len());
        let start = offset.saturating_sub(60);
        let rest: Vec<char> = chars[start..chars.len().min(start + 160)].to_vec();
        let clean: String = rest.iter().map(|c| if !c.is_control() || *c == '\t' { *c } else { '?' }).collect();
        let before: String = rest[..offset - start].iter().collect();
        result.push_str(&format!("\n  {}\n  {}^", expand_tabs(&clean), " ".repeat(expand_tabs(&before).chars().count())));
    }
    result.push_str(calls);
    if detail_matches_closing(detail) {
        result.push_str("\n  Hint: check the matching opening and closing brackets.");
    } else if detail.ends_with(", incompatible value of type list") && detail.contains("list[float]") {
        result.push_str("\n  Hint: a list that exists keeps its whole numbers. Write xs.map(float) to give a list of floats.");
    } else if detail.ends_with(", incompatible value of type dict") && detail.contains("map[") && detail.contains("float]") {
        result.push_str("\n  Hint: a map that exists keeps its whole numbers. Where it is made, write them as 1.0 or float(n).");
    } else if detail.contains("incompatible value of type") {
        result.push_str("\n  Hint: check the annotation and the value. Convert it explicitly if needed.");
    } else if detail.starts_with("unknown standard module") {
        result.push_str("\n  Hint: check the name after std. See STANDARD_LIBRARY.md.");
    } else if detail.contains("No such file or directory") {
        result.push_str("\n  Hint: check the file path. Relative imports start in the importing file's directory.");
    }
    result
}

/// `expected [)\]}](?:,|$)` anywhere in the message.
fn detail_matches_closing(detail: &str) -> bool {
    let bytes = detail.as_bytes();
    let needle = b"expected ";
    (0..bytes.len()).any(|i| {
        bytes[i..].starts_with(needle) && matches!(bytes.get(i + 9), Some(b')') | Some(b']') | Some(b'}')) && matches!(bytes.get(i + 10), None | Some(b','))
    })
}

/// Run a loaded program, write its output and report an error the way `yumiscript` does. Returns the process exit code:
/// 0 success, 1 a YumiScript error, 3 a feature this runtime does not implement (never a silent fallback).
pub fn run_program(program: vm::Program, max_steps: u64, tool: &str, rich: bool) -> i32 {
    let stdout = std::io::stdout();
    let mut out = std::io::BufWriter::with_capacity(64 * 1024, stdout.lock());
    let result = vm::run(program, max_steps, &mut out);
    let _ = out.flush();
    let report = |source: &str, detail: &str, pos: (u32, u32), calls: &str| -> String {
        if rich {
            describe(source, pos.0, pos.1, detail, None, calls)
        } else if source.is_empty() {
            format!("{}:{}: {}{}", pos.0, pos.1, detail, calls)
        } else {
            format!("{}:{}:{}: {}{}", source, pos.0, pos.1, detail, calls)
        }
    };
    match result {
        Ok(()) => 0,
        Err((vm::Fail::Error(m), pos, source, calls)) | Err((vm::Fail::Limit(m), pos, source, calls)) => {
            eprintln!("YumiScript error: {}", report(&source, &m, pos, &calls));
            1
        }
        Err((vm::Fail::Thrown(v), pos, source, calls)) => {
            eprintln!("YumiScript error: {}", report(&source, &format!("uncaught exception: {}", value::display(&v)), pos, &calls));
            1
        }
        Err((vm::Fail::Unsupported(m), pos, source, _)) => {
            eprintln!("{}: not supported yet at {}:{}:{}: {}", tool, source, pos.0, pos.1, m);
            eprintln!("(this feature still needs the reference runtime: `yumiscript run` of the Python implementation)");
            3
        }
    }
}
