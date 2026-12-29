//! `yumiscript`: the independent command-line tool. It reads `.yus` source, compiles it with the Rust frontend and runs it on
//! the Rust runtime; no Python is involved. Only commands that work are listed (see `yumiscript help`).
use yumiscript_rt::{compiler, driver};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

/// Keep in step with `yumiscript_core/version.py` (a test compares them).
const VERSION: &str = "1.0.0";

const COMMANDS: &str = "run, compile, check, build, version, help";

/// A program built with `yumiscript build` is this executable followed by its bytecode and a trailer:
/// `[bytecode][length: u64 little endian][TRAILER]`. This is a bytecode-plus-VM bundle, not machine code.
const TRAILER: &[u8] = b"YUMISCBUNDLE1\n";
/// Version 2 carries linked modules too: `[u64 entry length][entry][u64 count]([u64 length][module])*` before the
/// length and trailer. Version 1 bundles (a single program) still run.
const TRAILER2: &[u8] = b"YUMISCBUNDLE2\n";

fn embedded_program() -> Option<(bool, Vec<u8>)> {
    use std::io::{Read, Seek, SeekFrom};
    let mut file = std::fs::File::open(std::env::current_exe().ok()?).ok()?;
    let size = file.seek(SeekFrom::End(0)).ok()?;
    let tail = (TRAILER.len() + 8) as u64;
    if size < tail {
        return None;
    }
    file.seek(SeekFrom::Start(size - tail)).ok()?;
    let mut end = vec![0u8; tail as usize];
    file.read_exact(&mut end).ok()?;
    let linked = match &end[8..] {
        t if t == TRAILER => false,
        t if t == TRAILER2 => true,
        _ => return None,
    };
    let length = u64::from_le_bytes(end[..8].try_into().ok()?);
    if length > size - tail {
        return None;
    }
    file.seek(SeekFrom::Start(size - tail - length)).ok()?;
    let mut payload = vec![0u8; length as usize];
    file.read_exact(&mut payload).ok()?;
    Some((linked, payload))
}

fn take_block(data: &[u8], at: &mut usize) -> Option<Vec<u8>> {
    let end = at.checked_add(8)?;
    let length = u64::from_le_bytes(data.get(*at..end)?.try_into().ok()?) as usize;
    let stop = end.checked_add(length)?;
    let block = data.get(end..stop)?.to_vec();
    *at = stop;
    Some(block)
}

fn pack_linked(entry: &[u8], modules: &[Vec<u8>]) -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(&(entry.len() as u64).to_le_bytes());
    out.extend_from_slice(entry);
    out.extend_from_slice(&(modules.len() as u64).to_le_bytes());
    for module in modules {
        out.extend_from_slice(&(module.len() as u64).to_le_bytes());
        out.extend_from_slice(module);
    }
    out
}

fn run_embedded(linked: bool, payload: &[u8]) -> ExitCode {
    let mut argv = std::env::args();
    let program = argv.next().unwrap_or_default();
    yumiscript_rt::stdlib::set_program(&program, argv.collect());
    let entry = if linked {
        let mut at = 0;
        let parsed = (|| {
            let entry = take_block(payload, &mut at)?;
            let count_end = at.checked_add(8)?;
            let count = u64::from_le_bytes(payload.get(at..count_end)?.try_into().ok()?) as usize;
            at = count_end;
            let mut modules = std::collections::HashMap::new();
            for _ in 0..count {
                let bytes = take_block(payload, &mut at)?;
                let source = driver::load_ybc(&bytes).ok()?.source.clone();
                modules.insert(yumiscript_rt::vm::resolve(Path::new(&source)), bytes);
            }
            Some((entry, modules))
        })();
        match parsed {
            Some((entry, modules)) => {
                yumiscript_rt::vm::set_embedded(modules);
                entry
            }
            None => return fail("the program's linked modules are damaged"),
        }
    } else {
        payload.to_vec()
    };
    match driver::load_ybc(&entry) {
        Ok(program) => ExitCode::from(driver::run_program(program, 10_000_000_000, "yumiscript", false) as u8),
        Err(message) => fail(&message),
    }
}

fn usage() -> ExitCode {
    eprintln!("usage: yumiscript run FILE.yus|FILE.ybc [--max-steps N] [-- ARGS...]");
    eprintln!("       yumiscript compile FILE.yus -o OUT.ybc");
    eprintln!("       yumiscript check FILE.yus");
    eprintln!("       yumiscript build FILE.yus|FILE.ybc -o PROGRAM [--with MODULE.ybc]...   (one executable: this tool + the bytecode of the program and its files; no machine code)");
    eprintln!("       yumiscript version");
    ExitCode::from(2)
}

fn fail(message: &str) -> ExitCode {
    eprintln!("YumiScript error: {}", message);
    ExitCode::from(1)
}

/// The absolute, symlink-free path recorded in the bytecode and shown in errors, like the reference does.
fn resolved(path: &str) -> String {
    std::fs::canonicalize(path).unwrap_or_else(|_| PathBuf::from(path)).to_string_lossy().into_owned()
}

fn read_source(path: &str) -> Result<String, String> {
    std::fs::read(path).map_err(|e| e.to_string()).and_then(|b| String::from_utf8(b).map_err(|e| e.to_string()))
}

fn compile_file(path: &str) -> Result<Vec<u8>, String> {
    let source = read_source(path)?;
    let name = resolved(path);
    compiler::compile(&source, &name).map_err(|e| {
        // line 0 marks limits of the bytecode format itself, which have no source position (the reference prints them bare)
        if e.line == 0 { e.detail } else { driver::describe(&name, e.line, e.col, &e.detail, Some(&source), "") }
    })
}

fn main() -> ExitCode {
    yumiscript_rt::vm::on_a_deep_stack(start)
}

fn start() -> ExitCode {
    if let Some((linked, payload)) = embedded_program() {
        return run_embedded(linked, &payload);
    }
    let args: Vec<String> = std::env::args().skip(1).collect();
    let Some(command) = args.first().map(String::as_str) else { return usage() };
    let rest = &args[1..];
    match command {
        "version" | "--version" => {
            println!("YumiScript {} (independent: Rust frontend and runtime)", VERSION);
            ExitCode::SUCCESS
        }
        "help" | "--help" | "-h" => {
            println!("YumiScript {} - independent command line (no Python)\nCommands: {}", VERSION, COMMANDS);
            ExitCode::SUCCESS
        }
        "check" => {
            let Some(path) = rest.first() else { return usage() };
            match compile_file(path) {
                Ok(_) => ExitCode::SUCCESS,
                Err(message) => fail(&message),
            }
        }
        "compile" => {
            let (mut input, mut output) = (None, None);
            let mut it = rest.iter();
            while let Some(arg) = it.next() {
                if arg == "-o" {
                    output = it.next().cloned();
                } else if input.is_none() {
                    input = Some(arg.clone());
                } else {
                    return usage();
                }
            }
            let Some(input) = input else { return usage() };
            let output = output.unwrap_or_else(|| Path::new(&input).with_extension("ybc").to_string_lossy().into_owned());
            if resolved(&input) == resolved(&output) {
                return fail("refusing to overwrite the source file");
            }
            match compile_file(&input).and_then(|bytes| std::fs::write(&output, bytes).map_err(|e| e.to_string())) {
                Ok(()) => {
                    println!("{}", output);
                    ExitCode::SUCCESS
                }
                Err(message) => fail(&message),
            }
        }
        "build" => {
            let (mut input, mut output) = (None, None);
            let mut with: Vec<String> = Vec::new();
            let mut it = rest.iter();
            while let Some(arg) = it.next() {
                if arg == "-o" {
                    output = it.next().cloned();
                } else if arg == "--with" {
                    match it.next() {
                        Some(path) => with.push(path.clone()),
                        None => return usage(),
                    }
                } else if input.is_none() {
                    input = Some(arg.clone());
                } else {
                    return usage();
                }
            }
            let Some(input) = input else { return usage() };
            let output = output.unwrap_or_else(|| Path::new(&input).with_extension("").to_string_lossy().into_owned());
            if resolved(&input) == resolved(&output) {
                return fail("refusing to overwrite the source file");
            }
            let from_bytecode = input.ends_with(".ybc");
            let entry = if from_bytecode { std::fs::read(&input).map_err(|e| e.to_string()) } else { compile_file(&input) };
            let entry = match entry {
                Ok(b) => b,
                Err(message) => return fail(&message),
            };
            let entry_program = match driver::load_ybc(&entry) {
                Ok(p) => p,
                Err(message) => return fail(&message),
            };
            // modules by resolved path: the ones given with --with, and (when building from source) every imported file
            let mut modules: Vec<(PathBuf, Vec<u8>)> = Vec::new();
            for path in &with {
                let bytes = match std::fs::read(path) {
                    Ok(b) => b,
                    Err(e) => return fail(&format!("{}: {}", path, e)),
                };
                match driver::load_ybc(&bytes) {
                    Ok(p) if !p.source.is_empty() => modules.push((yumiscript_rt::vm::resolve(Path::new(&p.source)), bytes)),
                    Ok(_) => return fail(&format!("{}: a linked module must record the path of its source", path)),
                    Err(message) => return fail(&format!("{}: {}", path, message)),
                }
            }
            let mut queue: Vec<(String, Vec<(&'static str, String)>)> = vec![(entry_program.source.clone(), entry_program.imports())];
            let mut done = 0;
            while done < queue.len() {
                let (source, imports) = queue[done].clone();
                done += 1;
                for (kind, name) in imports {
                    match kind {
                        "package" => return fail(&format!("cannot build: the program imports package `{}` (packages are not bundled yet)", name)),
                        "std" => {
                            if let Err(f) = yumiscript_rt::stdlib::module(&name) {
                                let why = match f {
                                    yumiscript_rt::value::Fail::Error(m) | yumiscript_rt::value::Fail::Unsupported(m) | yumiscript_rt::value::Fail::Limit(m) => m,
                                    yumiscript_rt::value::Fail::Thrown(_) => String::new(),
                                };
                                return fail(&format!("cannot build: std.{} is not available in the independent runtime ({})", name, why));
                            }
                        }
                        _ => {
                            if name.is_empty() || !name.ends_with(".yus") || name.starts_with('/') || name.contains('\\') {
                                continue; // the runtime reports a bad path itself, with the reference message
                            }
                            let directory = if !source.is_empty() && Path::new(&source).is_absolute() {
                                Path::new(&source).parent().map(Path::to_path_buf).unwrap_or_default()
                            } else {
                                std::env::current_dir().unwrap_or_default()
                            };
                            let path = yumiscript_rt::vm::resolve(&directory.join(&name));
                            let found = match modules.iter().position(|(key, _)| *key == path) {
                                Some(at) => at,
                                None if from_bytecode || !with.is_empty() => {
                                    return fail(&format!("cannot build: `{}` imports {}, which is not linked (give its bytecode with --with)", Path::new(&source).display(), path.display()));
                                }
                                None => {
                                    let bytes = match compile_file(&path.to_string_lossy()) {
                                        Ok(b) => b,
                                        Err(message) => return fail(&message),
                                    };
                                    modules.push((path.clone(), bytes));
                                    modules.len() - 1
                                }
                            };
                            if !queue.iter().any(|(s, _)| Path::new(s) == path) {
                                match driver::load_ybc(&modules[found].1) {
                                    Ok(p) => queue.push((path.to_string_lossy().into_owned(), p.imports())),
                                    Err(message) => return fail(&message),
                                }
                            }
                        }
                    }
                }
            }
            let result = (|| -> std::io::Result<()> {
                let mut image = std::fs::read(std::env::current_exe()?)?;
                if image.ends_with(TRAILER) || image.ends_with(TRAILER2) {
                    return Err(std::io::Error::other("this executable is already a built program"));
                }
                let (payload, trailer) = if modules.is_empty() {
                    (entry.clone(), TRAILER)
                } else {
                    let blocks: Vec<Vec<u8>> = modules.iter().map(|(_, b)| b.clone()).collect();
                    (pack_linked(&entry, &blocks), TRAILER2)
                };
                image.extend_from_slice(&payload);
                image.extend_from_slice(&(payload.len() as u64).to_le_bytes());
                image.extend_from_slice(trailer);
                std::fs::write(&output, image)?;
                #[cfg(unix)]
                {
                    use std::os::unix::fs::PermissionsExt;
                    std::fs::set_permissions(&output, std::fs::Permissions::from_mode(0o755))?;
                }
                Ok(())
            })();
            match result {
                Ok(()) => {
                    println!("{}", output);
                    ExitCode::SUCCESS
                }
                Err(e) => fail(&e.to_string()),
            }
        }
        "run" => {
            let mut max_steps: u64 = u64::MAX;
            let mut path = None;
            let mut program_args: Vec<String> = Vec::new();
            let mut it = rest.iter();
            while let Some(arg) = it.next() {
                if arg == "--" {
                    // everything after `--` belongs to the program (std.cli.args)
                    program_args = it.by_ref().cloned().collect();
                } else if arg == "--max-steps" {
                    match it.next().and_then(|v| v.parse().ok()) {
                        Some(n) => max_steps = n,
                        None => return usage(),
                    }
                } else if path.is_none() {
                    path = Some(arg.clone());
                } else {
                    return usage();
                }
            }
            let Some(path) = path else { return usage() };
            yumiscript_rt::stdlib::set_program(&path, program_args);
            let bytes = if path.ends_with(".ybc") {
                std::fs::read(&path).map_err(|e| e.to_string())
            } else {
                compile_file(&path)
            };
            let program = match bytes.and_then(|b| driver::load_ybc(&b)) {
                Ok(p) => p,
                Err(message) => return fail(&message),
            };
            ExitCode::from(driver::run_program(program, max_steps, "yumiscript", true) as u8)
        }
        other => {
            eprintln!("yumiscript: `{}` is not available in the independent command line yet (available: {})", other, COMMANDS);
            ExitCode::from(2)
        }
    }
}
