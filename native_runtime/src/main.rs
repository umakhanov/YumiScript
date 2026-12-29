//! yumiscript-rt: runs YumiScript bytecode (.ybc v3) without Python. Anything outside the supported subset stops the program with
//! exit code 3 and a message, never with a wrong result.
use yumiscript_rt::driver;
use std::process::ExitCode;

fn usage() -> ExitCode {
    eprintln!("usage: yumiscript-rt [--max-steps N] PROGRAM.ybc   (bytecode from `yumiscript compile`)");
    ExitCode::from(2)
}

fn main() -> ExitCode {
    yumiscript_rt::vm::on_a_deep_stack(start)
}

fn start() -> ExitCode {
    let mut max_steps: u64 = u64::MAX;
    let mut path = None;
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--version" => {
                println!("yumiscript-rt {} (reads .ybc v3)", env!("CARGO_PKG_VERSION"));
                return ExitCode::SUCCESS;
            }
            "--max-steps" => match args.next().and_then(|v| v.parse().ok()) {
                Some(n) => max_steps = n,
                None => return usage(),
            },
            "-h" | "--help" => return usage(),
            other if path.is_none() && !other.starts_with("--") => path = Some(other.to_string()),
            _ => return usage(),
        }
    }
    let Some(path) = path else { return usage() };
    let data = match std::fs::read(&path) {
        Ok(d) => d,
        Err(e) => {
            eprintln!("YumiScript error: {}", e);
            return ExitCode::from(1);
        }
    };
    let program = match driver::load_ybc(&data) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("YumiScript error: {}", e);
            return ExitCode::from(1);
        }
    };
    ExitCode::from(driver::run_program(program, max_steps, "yumiscript-rt", false) as u8)
}
