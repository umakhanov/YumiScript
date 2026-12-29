#!/bin/bash -eu
# ClusterFuzzLite / OSS-Fuzz build: the Atheris harness of the Python reference front end and bytecode loader.
cd "$SRC/yumiscript"
compile_python_fuzzer fuzzing/python/fuzz_frontend.py --add-data yumiscript_core:yumiscript_core
