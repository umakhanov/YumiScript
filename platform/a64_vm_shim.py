#!/usr/bin/env python3
"""A stand-in for the Rust VM (YUMI_NATIVE_VM) that makes stage G's native test suites build for AArch64 and run under qemu, unchanged.

    A64_YUMIC=<native yumic> A64_REAL_VM=<real yumiscript VM> YUMI_NATIVE_VM=platform/a64_vm_shim.py python3 -m unittest test_native_xxx

The suites compile with `VM run [--max-steps N] selfhost/native/native_main.yus -- SOURCE OUTPUT [flags]` and execute OUTPUT.  This shim recognises exactly that command, builds with
`yumic build SOURCE -o OUTPUT.a64 --target=aarch64-linux [flags]` (a missing --profile means v1, as in native_main, and is therefore refused) and moves the AArch64 ELF to OUTPUT.
Every other command is passed to the real VM.  Use it through platform/a64_run_suite.py, which also makes the suites execute AArch64 files under qemu.  Tests that inspect the x86-64
code itself, run under chroot/strace or compare compiler error texts fail for reasons that have nothing to do with code generation; they are listed in docs/PLATFORMS.md, never hidden."""
import os
import stat
import subprocess
import sys

args = sys.argv[1:]
if args[:1] == ["run"] and "--" in args and any(a.endswith("native_main.yus") for a in args[:args.index("--")]):
    i = args.index("--")
    source, output, flags = args[i + 1], args[i + 2], args[i + 3:]
    if not any(f.startswith("--profile=") for f in flags):
        flags = flags + ["--profile=v1"]
    # native_main writes the modules' real paths into error positions unless told otherwise: the same as `yumic build --absolute-paths`
    if not any(f == "--reproducible" or f.startswith("--remap-path-prefix=") for f in flags):
        flags = flags + ["--absolute-paths"]
    done = subprocess.run([os.environ["A64_YUMIC"], "build", source, "-o", output + ".a64", "--target=aarch64-linux", *flags], capture_output=True, text=True)
    sys.stderr.write(done.stderr)
    if done.returncode != 0:
        sys.stderr.write(done.stdout)               # yumic prints diagnostics on stdout, the VM-hosted native_main on stderr
    else:
        sys.stdout.write(done.stdout)
    if done.returncode == 0:
        os.replace(output + ".a64", output)          # the AArch64 ELF itself; platform/a64_run_suite.py runs it under qemu
    sys.exit(done.returncode)
real = os.environ["A64_REAL_VM"]
os.execv(real, [real] + args)
